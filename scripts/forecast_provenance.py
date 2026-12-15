"""Freeze model inputs and verify forecast publication using GitHub artifact metadata."""
from datetime import date, datetime, timedelta, timezone
from hashlib import sha256
import io
import json
from pathlib import Path
import re
import urllib.request
from zipfile import ZipFile
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


REPOSITORY='gosha-tech/transferlab'
PROTOCOL='transferlab-winter-2027-v1'
FULL_SHA=re.compile(r'[0-9a-f]{40}')
DIGEST=re.compile(r'[0-9a-f]{64}')


def timestamp(value):
    if not isinstance(value,str) or 'T' not in value:
        return None
    try:
        parsed=datetime.fromisoformat(value.replace('Z','+00:00'))
    except ValueError:
        return None
    return parsed.astimezone(timezone.utc) if parsed.tzinfo is not None else None


def civil_zone(value):
    if not isinstance(value,str):
        return None
    if value=='UTC':
        return timezone.utc
    if re.fullmatch(r'[+-](?:0[0-9]|1[0-4]):[0-5][0-9]',value):
        seconds=(int(value[1:3])*60+int(value[4:]))*60
        return timezone(timedelta(seconds=seconds if value[0]=='+' else -seconds))
    try:
        return ZoneInfo(value)
    except (ValueError,ZoneInfoNotFoundError):
        return None


def canonical_json(value):
    return json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False).encode('utf-8')


def digest(value):
    return sha256(canonical_json(value)).hexdigest()


def file_digest(path):
    with path.open('rb') as stream:
        checksum=sha256()
        for block in iter(lambda:stream.read(1024*1024),b''):
            checksum.update(block)
    return checksum.hexdigest()


def capture_context(root,site,generated,revision,run_id,attempt):
    if not FULL_SHA.fullmatch(revision) or not str(run_id).isdigit() or not str(attempt).isdigit():
        raise ValueError('Forecast capture requires the actual checked-out SHA and GitHub Actions run')
    data_input=[p for p in (root/'data').iterdir() if p.is_file() and
                p.suffix in ('.json','.gz','.csv') and not p.name.startswith('valuation_forecast_snapshots.')]
    files=[site/'index.html',*sorted((site/'assets').glob('*.js')),*data_input]
    stamp=generated.isoformat(timespec='seconds')
    inputs={p.relative_to(root).as_posix():{'sha256':file_digest(p),'known_by':stamp}
            for p in sorted(files)}
    return {'protocol':PROTOCOL,'repository':REPOSITORY,'model_commit':revision,
            'run_id':str(run_id),'run_attempt':str(attempt),'generated_at':stamp,
            'inputs':inputs,'input_manifest_sha256':digest(inputs)}


def seal(snapshot,context):
    payload={**snapshot,**context}
    return {**payload,'snapshot_id':digest(payload)}


def valid_snapshot(snapshot):
    inputs=snapshot.get('inputs')
    generated=timestamp(snapshot.get('generated_at'))
    ident=snapshot.get('snapshot_id') or ''
    return bool(snapshot.get('protocol')==PROTOCOL and snapshot.get('repository')==REPOSITORY and
        FULL_SHA.fullmatch(snapshot.get('model_commit') or '') and
        re.fullmatch(r'[1-9][0-9]*',str(snapshot.get('run_id'))) and
        re.fullmatch(r'[1-9][0-9]*',str(snapshot.get('run_attempt'))) and generated and
        snapshot.get('as_of')==generated.date().isoformat() and isinstance(inputs,dict) and
        '_site/index.html' in inputs and all(isinstance(item,dict) and DIGEST.fullmatch(item.get('sha256') or '')
            and (known:=timestamp(item.get('known_by'))) is not None and known<=generated for item in inputs.values()) and
        snapshot.get('input_manifest_sha256')==digest(inputs) and
        DIGEST.fullmatch(ident) and ident==digest({k:v for k,v in snapshot.items() if k!='snapshot_id'}))


def cutoff(event):
    evidence=event.get('cutoff_evidence')
    if not isinstance(evidence,dict) or not evidence.get('first_public'):
        return None
    stamps=[]
    for key in ('first_public','completed'):
        entry=evidence.get(key)
        if entry is None:
            continue
        if not isinstance(entry,dict) or not str(entry.get('source_url') or '').startswith('https://'):
            return None
        value=entry.get('value')
        zone=civil_zone(entry.get('zone'))
        if zone is None or not isinstance(value,str):
            return None
        exact=timestamp(value)
        if exact:
            day=exact.astimezone(zone).date()
            instant=exact
        else:
            try:
                day=date.fromisoformat(value)
            except ValueError:
                return None
            if day.isoformat()!=value:
                return None
            instant=datetime.combine(day,datetime.min.time(),zone).astimezone(timezone.utc)
        stamps.append((instant,day,zone,entry['source_url']))
    return min(stamps,key=lambda stamp:stamp[0])


def evidence_from_artifact(snapshot,metadata,archive):
    if not valid_snapshot(snapshot) or metadata.get('expired') is not False:
        return None
    when=timestamp(metadata.get('created_at'))
    generated=timestamp(snapshot.get('generated_at'))
    artifact=metadata.get('id')
    server_digest=metadata.get('digest')
    if (not when or when<generated or type(artifact) is not int or artifact<1 or
            server_digest!='sha256:'+sha256(archive).hexdigest()):
        return None
    member='forecast-proof-'+snapshot['snapshot_id']+'.json'
    with ZipFile(io.BytesIO(archive)) as data:
        entries=[entry for entry in data.infolist() if entry.filename==member]
        if len(entries)!=1 or entries[0].file_size>16*1024*1024:
            return None
        if data.read(entries[0])!=canonical_json(snapshot):
            return None
    return {'first_verified_publication':when.isoformat(),'artifact_id':artifact,
            'artifact_digest':server_digest,
            'url':f'https://github.com/{REPOSITORY}/actions/runs/{snapshot["run_id"]}/artifacts/{artifact}'}


class GitHubForecastProofs:
    """Read-only join from archived bytes to GitHub-created timestamps and digests."""
    def __init__(self,token=None):
        self.token=token
        self.runs={}
        self.archives={}

    def _get(self,path,limit):
        request=urllib.request.Request(f'https://api.github.com/repos/{REPOSITORY}/actions/{path}',
            headers={'Accept':'application/vnd.github+json','User-Agent':'TransferLab-Forecast-Audit',
                     'X-GitHub-Api-Version':'2022-11-28'})
        if self.token:
            # Keep the credential off the temporary object-storage redirect.
            request.add_unredirected_header('Authorization','Bearer '+self.token)
        with urllib.request.urlopen(request,timeout=25) as response:
            data=response.read(limit+1)
        if len(data)>limit:
            raise ValueError('Forecast evidence exceeds the download size limit')
        return data

    def __call__(self,snapshot):
        if not valid_snapshot(snapshot):
            return None
        run=snapshot['run_id']
        if run not in self.runs:
            details=json.loads(self._get(f'runs/{run}',512*1024))
            if details.get('path')!='.github/workflows/pages.yml' or details.get('head_branch')!='main':
                self.runs[run]=[]
            else:
                listing=json.loads(self._get(f'runs/{run}/artifacts?per_page=100',2*1024*1024))
                self.runs[run]=sorted((item for item in listing.get('artifacts',[])
                    if item.get('name')=='transferlab-data-refresh' and item.get('expired') is False
                    and type(item.get('id')) is int), key=lambda item:item.get('created_at') or '')
        for metadata in self.runs[run]:
            ident=metadata['id']
            if ident not in self.archives:
                self.archives[ident]=self._get(f'artifacts/{ident}/zip',48*1024*1024)
                # Evaluation groups snapshots by date; retain only the current download.
                for old in tuple(self.archives):
                    if old!=ident:
                        del self.archives[old]
            receipt=evidence_from_artifact(snapshot,metadata,self.archives[ident])
            if receipt:
                return receipt
        return None
