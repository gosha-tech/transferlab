#!/usr/bin/env python3
"""Find genuinely free, identity-verified football portraits on Wikimedia Commons.

No name-only image assignment: require exact birth date and normalized identity
in Wikidata. Only accept Commons files with machine-readable open-image licence
and keep author, licence URL and file page for clickable attribution.

Progressively inspect a subset of profiles each daily run; never pretend that
an unlicensed or unidentified picture is the player.
"""
import gzip
import argparse,datetime as dt,html as entities,json,os,pathlib,re,time,unicodedata,urllib.parse,urllib.error,urllib.request
from collections import defaultdict
from email.utils import parsedate_to_datetime
from functools import lru_cache
from zipfile import ZipFile

ROOT=pathlib.Path(__file__).resolve().parents[1]
OUT=ROOT/'data'/'commons_photos.json'
REVIEWED=ROOT/'data'/'verified_commons_photos.json'
PROFILE_CACHE=ROOT/'data'/'profile_enrichment.json'
API_WD='https://www.wikidata.org/w/api.php'
API_COMMONS='https://commons.wikimedia.org/w/api.php'
API_WDQS='https://query.wikidata.org/sparql'
UA='TransferLab/6.1 (noncommercial football portraits; github.com/gosha-tech/transferlab)'
BIRTH_FIELD='P569'
IMAGE_FIELD='P18'
LAST_REQUEST=0.0
class Quota(Exception):
    def __init__(self,status,retry_after='',service='Wikimedia'):
        super().__init__(service+' HTTP '+str(status))
        self.retry_at=None
        try:
            if re.fullmatch(r'\d+',retry_after):
                self.retry_at=dt.datetime.now(dt.timezone.utc)+dt.timedelta(seconds=int(retry_after))
            elif retry_after:
                self.retry_at=parsedate_to_datetime(retry_after).astimezone(dt.timezone.utc)
        except (ValueError,TypeError,OverflowError):
            pass
def norm(v):
    t=unicodedata.normalize('NFKD',str(v or '').lower())
    return re.sub(r'[^a-z0-9а-я]','', ''.join(c for c in t if not unicodedata.combining(c)))
def get(url,params):
    global LAST_REQUEST
    wait=float(os.getenv('WIKIMEDIA_REQUEST_INTERVAL','2.0'))-(time.monotonic()-LAST_REQUEST)
    if LAST_REQUEST and wait>0:time.sleep(wait)
    LAST_REQUEST=time.monotonic()
    if url in (API_WD, API_COMMONS):
        params = {**params, 'maxlag': '5'}
    service = urllib.parse.urlsplit(url).netloc
    uri=url+'?'+urllib.parse.urlencode(params)
    req=urllib.request.Request(uri,headers={'User-Agent':UA,'Accept':'application/json','Accept-Encoding':'gzip'})
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req,timeout=22) as resp:
                if resp.headers.get('Content-Encoding') == 'gzip':
                    with gzip.GzipFile(fileobj=resp) as stream:
                        result = json.load(stream)
                else:
                    result = json.load(resp)
                if isinstance(result, dict) and (error := result.get('error')):
                    code = error.get('code') if isinstance(error, dict) else None
                    if code == 'cirrussearch-too-busy-error':
                        raise OSError('Wikidata search is temporarily busy')
                    if code in ('maxlag', 'ratelimited', 'readonly'):
                        raise Quota(429 if code == 'ratelimited' else 503,
                                    resp.headers.get('Retry-After') or '', service)
                    raise RuntimeError('Wikimedia returned an API error')
                return result
        except urllib.error.HTTPError as e:
            if e.code not in (403,429,503):raise
            # Never cut a provider-specified wait short or fall through to
            # individual queries after a batch has been throttled.
            header=e.headers.get('Retry-After') or ''
            if e.code in (403,429) or header or attempt==2:
                raise Quota(e.code,header,service) from e
            time.sleep(6.0*(attempt+1))
        except (OSError, EOFError) as exc:
            if attempt == 2:
                raise RuntimeError(service+' transport unavailable') from exc
            time.sleep(4.0*(attempt+1))
def claim_value(item,prop):
    for snak in item.get('claims',{}).get(prop,[]) or []:
        try:
            v=snak['mainsnak']['datavalue']['value']
            if v is not None:return v
        except (TypeError,KeyError):pass
    return None
def wikidata_match(name,birth,search,entities_dict):
    candidates=[]
    for result in search.get('search',[]) or []:
        iid=result.get('id')
        item=entities_dict.get(iid) or {}
        if not item.get('claims'):continue
        born=claim_value(item,BIRTH_FIELD)
        if not isinstance(born,dict):continue
        timestamp=str(born.get('time') or '')
        m=re.search(r'(\d{4})-(\d{2})-(\d{2})',timestamp)
        if not m or '-'.join(m.groups())!=str(birth):continue
        possible=[result.get('label'),result.get('display',{}).get('label',{}).get('value')]
        possible.extend(x.get('value') for xs in item.get('aliases',{}).values() for x in xs)
        if norm(name) not in {norm(x) for x in possible if x}:continue
        file=claim_value(item,IMAGE_FIELD)
        if not isinstance(file,str) or not file.strip():continue
        candidates.append((iid,file))
    # If two different same-name/same-birthday people were found, do not guess.
    return candidates[0] if len(set(x[0] for x in candidates))==1 else None
def plain(v):
    return entities.unescape(re.sub('<[^>]+>','',str(v or ''))).strip()[:170]
@lru_cache(maxsize=1)
def public_domain_reviews():
    path = ROOT/'data'/'verified_commons_rights.json'
    return json.loads(path.read_bytes()) if path.is_file() else {}


def licence_ok(meta, asset=None):
    value = lambda key: str((meta.get(key) or {}).get('value') or '').strip()
    label = value('LicenseShortName')
    licence = ' '.join(label.lower().split())
    link = urllib.parse.urlsplit(value('LicenseUrl'))
    artist = plain(value('Artist') or value('Credit') or '')
    path = link.path.lower().rstrip('/')
    if (licence.startswith('public domain') or licence in ('pd', 'pdm')
            or path.startswith('/publicdomain/mark/')):
        # Public Domain Mark and generic labels are descriptive. Accept only
        # an individual rights review bound to the exact Commons revision.
        asset = asset or {}
        review = public_domain_reviews().get(asset.get('sha1'))
        if not review or asset.get('file_page') != review['file_page']:
            return None
        media = urllib.parse.urlsplit(asset.get('url') or '')
        if not is_media_url(asset.get('url')) or media.path != review['original_path']:
            return None
        return {key: review[key] for key in ('licence','licence_url','artist','rights_source')}
    if link.scheme not in ('https', 'http') or link.netloc != 'creativecommons.org':
        return None
    cc = re.fullmatch(r'cc (by(?:-sa)?) ([0-9]+\.[0-9]+)(?: ([a-z]{2}))?', licence)
    if cc:
        family, version, country = cc.groups()
        prefix = f'/licenses/{family}/{version}'
        if country:
            prefix += '/' + country
        if not artist or not (path == prefix or path.startswith(prefix + '/deed.') or path == prefix + '/legalcode'):
            return None
    elif licence == 'cc0':
        if not (path == '/publicdomain/zero/1.0' or path.startswith('/publicdomain/zero/1.0/deed.')
                or path == '/publicdomain/zero/1.0/legalcode'):
            return None
    else:
        return None
    return {'licence': label, 'licence_url': link._replace(scheme='https').geturl(),
            'artist': artist or 'CC0 contributor'}


def photo_rights(asset):
    if (not is_media_url(asset.get('url'))
            or not str(asset.get('file_page') or '').startswith('https://commons.wikimedia.org/wiki/File:')):
        return None
    return licence_ok({key: {'value': asset.get(field)} for key, field in (
        ('Artist','artist'), ('LicenseShortName','licence'), ('LicenseUrl','licence_url'),
    )}, asset)


def licensed_cache(photos):
    result = {}
    for pid, asset in photos.items():
        if isinstance(asset, dict) and (rights := photo_rights(asset)):
            result[str(pid)] = {**asset, **rights}
    return result


def is_media_url(url):
    if not isinstance(url,str):
        return False
    parsed=urllib.parse.urlsplit(url)
    return parsed.scheme=='https' and parsed.netloc in ('thumb.wikimedia.org','upload.wikimedia.org')


def original_digest(asset):
    digest = str(asset.get('sha1') or '').strip().lower()
    return digest if re.fullmatch(r'[0-9a-f]{40}', digest) else ''


def portrait_keys(asset):
    """Keys for the original Commons image, regardless of thumbnail or alias."""
    digest = original_digest(asset)
    keys = {('sha1', digest)} if digest else set()
    filenames = [asset.get('file')]
    page = urllib.parse.urlsplit(asset.get('file_page') or '')
    if page.hostname == 'commons.wikimedia.org' and page.path.startswith('/wiki/File:'):
        filenames.append(urllib.parse.unquote(page.path.removeprefix('/wiki/File:')))
    media = asset.get('url')
    if is_media_url(media):
        parts = urllib.parse.urlsplit(media).path.split('/')
        if parts[1:3] == ['wikipedia', 'commons']:
            filenames.append(urllib.parse.unquote(parts[-2 if parts[3:4] == ['thumb'] else -1]))
    for name in filenames:
        if name:
            canonical = unicodedata.normalize('NFC', ' '.join(name.removeprefix('File:').replace('_', ' ').split()))
            if canonical:
                keys.add(('commons_file', canonical.casefold()))
    return keys


def portrait_owners(*catalogues):
    owners = defaultdict(set)
    for catalogue in catalogues:
        for pid, asset in catalogue.items():
            if not isinstance(asset, dict):
                continue
            for key in portrait_keys(asset):
                owners[key].add(str(pid))
    return owners


def require_distinct_portraits(*catalogues):
    for ids in portrait_owners(*catalogues).values():
        if len(ids) > 1:
            raise ValueError('Existing Commons image assigned to multiple profiles: ' + ', '.join(sorted(ids)))


def select_new_portraits(candidates, *existing, observed=()):
    """Only assign an image when all known claims belong to one player."""
    if not candidates:
        return {}
    # Keep legacy assignments, but verify their original hashes before adding
    # another player: a renamed copy cannot be ruled out by a URL alone.
    hashed = portrait_owners(*({pid: asset for pid, asset in catalogue.items() if original_digest(asset)}
                               for catalogue in existing))
    for catalogue in existing:
        for pid, asset in catalogue.items():
            if not original_digest(asset) and not any(str(pid) in hashed[key] for key in portrait_keys(asset)):
                raise ValueError(f'Confirm the original Commons hash for existing profile {pid} before adding portraits')
    owners = portrait_owners(*existing, *observed, candidates)
    return licensed_cache({pid: asset for pid, asset in candidates.items() if isinstance(asset, dict) and original_digest(asset)
                           and all(owners[key] == {str(pid)} for key in portrait_keys(asset))})


def read_reviewed_manifest():
    return json.loads(REVIEWED.read_bytes()) if REVIEWED.is_file() else {}


def reviewed_claims(manifest):
    return {str(entry['player_id']): entry for entry in manifest.get('photos') or [] if entry.get('player_id')}


def reviewed_photos(players,manifest,as_of=None):
    """Apply individually reviewed Commons files to verified profile IDs."""
    today=as_of or dt.date.today()
    by_id={str(p['id']):p for p in players}
    result={}
    for entry in manifest.get('photos') or []:
        pid=str(entry.get('player_id') or '')
        person=by_id.get(pid)
        birth=entry.get('birth')
        if (not person or not birth or str(person.get('birth') or '')[:10]!=birth
            or norm(person.get('name'))!=norm(entry.get('name'))):
            continue
        url=entry.get('url')
        file_page=str(entry.get('file_page') or '')
        if not is_media_url(url) or not file_page.startswith('https://commons.wikimedia.org/wiki/File:'):
            continue
        try:
            captured=dt.date.fromisoformat(str(entry.get('taken_on') or ''))
        except ValueError:
            continue
        if captured>today:
            continue
        rights=photo_rights(entry)
        if rights:
            result[pid]={'url':url,'file_page':file_page,'sha1':entry.get('sha1'),**rights,'taken_on':captured.isoformat(),
                         'context':entry.get('context'),'identity_proof':'Reviewed Commons file and exact profile ID'}
    require_distinct_portraits(result)
    return result


def portrait_catalog(players, cache, reviewed):
    # Pages also exports the raw cache. Check every claim before filtering the
    # rows used by player cards so an excluded row cannot leak as a duplicate.
    require_distinct_portraits(cache, reviewed_claims(reviewed))
    return {**licensed_cache(cache), **reviewed_photos(players, reviewed)}


def commons_assets(filenames):
    valid={name.replace('_',' ').casefold() for name in filenames
           if name and len(name)<=180 and '|' not in name}
    if not valid:
        return {}
    data=get(API_COMMONS,{
      'action':'query','titles':'|'.join('File:'+name for name in sorted(set(filenames))
                                      if name.replace('_',' ').casefold() in valid),
      'format':'json','prop':'imageinfo','iiprop':'url|extmetadata|mime|size|sha1','iiurlwidth':'250',
      'iiextmetadatafilter':'Artist|Credit|LicenseShortName|LicenseUrl'
    })
    pages=(data.get('query') or {}).get('pages') or {}
    result={}
    for p in pages.values():
        filename=str(p.get('title') or '').removeprefix('File:')
        key=filename.replace('_',' ').casefold()
        if key not in valid:
            continue
        for info in p.get('imageinfo',[]) or []:
            for url in (info.get('thumburl'),info.get('url')):
                if not is_media_url(url):
                    continue
                asset = {'url':url,'file':filename,
                         **{field:info.get(field) for field in ('width','height','mime','sha1')},
                         'file_page':'https://commons.wikimedia.org/wiki/File:'+urllib.parse.quote(filename.replace(' ','_'))}
                if rights := licence_ok(info.get('extmetadata') or {}, asset):
                    result[key] = {**asset, **rights}
                    break
    return result


def verify_commons(filename,qid):
    photo=commons_assets([filename]).get(filename.replace('_',' ').casefold())
    if photo:
        return dict(photo,wikidata_id=qid,identity_proof='Wikidata DOB+name+P18')
    return None


def transfermarkt_id(player):
    value=str(player.get('tm_player_id') or '')
    return value if re.fullmatch(r'[1-9]\d{0,9}',value) else None


def external_photo_bindings(players,bindings):
    by_tm={}
    for row in bindings:
        tm=row.get('tm',{}).get('value')
        if tm not in players:
            continue
        p=players[tm]
        birth=str(row.get('dob',{}).get('value') or '')[:10]
        item=re.fullmatch(r'https?://www\.wikidata\.org/entity/(Q\d+)',row.get('person',{}).get('value',''))
        image=re.fullmatch(r'https?://commons\.wikimedia\.org/wiki/Special:FilePath/(.+)',
                           row.get('photo',{}).get('value',''))
        if (item and image and birth==str(p.get('birth') or '')[:10]
            and re.fullmatch(r'\d{4}-\d\d-\d\d',birth)):
            by_tm.setdefault(tm,set()).add((item[1],urllib.parse.unquote(image[1])))
    return {tm:next(iter(items)) for tm,items in by_tm.items() if len(items)==1}


def lookup_external_batch(players):
    by_tm={}
    ambiguous=set()
    for p in players:
        tm=transfermarkt_id(p)
        if tm in by_tm:
            ambiguous.add(tm)
        if tm:
            by_tm[tm]=p
    for tm in ambiguous:
        del by_tm[tm]
    if not by_tm:
        return {}
    values=' '.join(json.dumps(tm) for tm in by_tm)
    query='SELECT ?person ?tm ?dob ?photo WHERE { VALUES ?tm { '+values+' } '\
          '?person wdt:P2446 ?tm; wdt:P569 ?dob; wdt:P18 ?photo. }'
    response=get(API_WDQS,{'format':'json','query':query})
    bindings=(response.get('results') or {}).get('bindings')
    if not isinstance(bindings,list):
        raise RuntimeError('Unexpected Wikidata query result')
    matches=external_photo_bindings(by_tm,bindings)
    assets=commons_assets([name for _,name in matches.values()])
    result={}
    for tm,(qid,name) in matches.items():
        photo=assets.get(name.replace('_',' ').casefold())
        if photo:
            pid=str(by_tm[tm]['id'])
            result[pid]=dict(photo,wikidata_id=qid,identity_proof='Wikidata Transfermarkt ID+DOB+P18')
    return result
def read_players():
    with ZipFile(ROOT/'TransferLab_RESTORED_2026-11-16.zip') as z:
        raw=z.read('index.html').decode('utf-8')
    found=re.search(r'<script id="embeddedData" type="application/json">(.*?)</script>',raw,re.S)
    if not found:raise RuntimeError('No player registry')
    players=json.loads(found.group(1))['players']
    try:
        cache=json.loads(PROFILE_CACHE.read_text(encoding='utf-8'))
        enrichment=cache.get('profiles') or {}
    except (OSError,ValueError):enrichment={}
    for p in players:
        info=enrichment.get(str(p.get('id'))) or {}
        if not p.get('birth') and info.get('birth'):p['birth']=info['birth']
    # New archived players also have verified date-of-birth + immutable TM ID.
    # Wikimedia still requires an independent Wikidata identity and open license.
    try:
        expanded=json.loads((ROOT/'data'/'catalog_expansion.json').read_text(encoding='utf-8'))
        names={norm(p.get('name')) for p in players}
        for p in expanded.get('players') or []:
            if p.get('name') and norm(p['name']) not in names:
                players.append(p);names.add(norm(p['name']))
    except (OSError,ValueError):
        pass
    return players
def lookup(p):
    name=p.get('name') or ''
    birth=str(p.get('birth') or '')[:10]
    if not name or not re.fullmatch(r'\d{4}-\d\d-\d\d',birth):return None
    search=get(API_WD,{'action':'wbsearchentities','search':name,'language':'en','type':'item','format':'json','limit':'4'})
    qids=[x.get('id') for x in search.get('search',[]) if re.fullmatch(r'Q\d+',str(x.get('id') or ''))]
    if not qids:return None
    response=get(API_WD,{'action':'wbgetentities','ids':'|'.join(qids),'props':'claims|aliases','languages':'en','format':'json'})
    possible=wikidata_match(name,birth,search,response.get('entities') or {})
    if not possible:return None
    return verify_commons(possible[1],possible[0])
def sync(batch=75,player_ids=()):
    players=read_players()
    try:cache=json.loads(OUT.read_text(encoding='utf-8'))
    except (OSError,ValueError):cache={}
    raw_cache=cache.get('photos') or {}
    previous=licensed_cache(raw_cache)
    manual_claims=reviewed_claims(read_reviewed_manifest())
    curated=licensed_cache(manual_claims)
    require_distinct_portraits(previous, curated)
    candidates={}
    missed={str(k):v for k,v in (cache.get('checked') or {}).items()}
    # Never run exhaustive sweeps after a rate limit. Increment cursor only on actual checks.
    start=int(cache.get('cursor') or 0)%len(players)
    today=dt.datetime.now(dt.timezone.utc).date()
    try:
        retry_at=dt.datetime.fromisoformat(str(cache.get('retry_at') or ''))
        if retry_at.tzinfo and retry_at>dt.datetime.now(dt.timezone.utc):
            print('Wikimedia refresh deferred until',retry_at.isoformat())
            return
    except ValueError:
        pass
    checked=0;rate_limited=None;retry_at=None
    if player_ids:
        requested=set(player_ids)
        window=[p for p in players if str(p['id']) in requested]
        unknown=requested-{str(p['id']) for p in window}
        if unknown:
            raise RuntimeError('Unknown TransferLab player IDs: '+', '.join(sorted(unknown)))
    else:
        window=[players[(start+i)%len(players)] for i in range(min(max(0,batch),len(players)))]
    pending=[]
    errors=0
    for p in window:
        pid=str(p['id'])
        if pid in previous or pid in curated:
            checked+=1
            continue
        # Retry unsuccessful identity/photo searches after two weeks. New photos,
        # corrected birth dates and improvements in Wikimedia metadata can appear.
        if pid in missed:
            try:
                last_checked=dt.date.fromisoformat(str(missed[pid])[:10])
                if not player_ids and 0 <= (today-last_checked).days < 14:
                    checked+=1
                    continue
            except ValueError:
                pass
        pending.append(p)
        checked+=1
    # The archive already has a trustworthy external player ID. A small
    # batch resolves it once in Wikidata and verifies file rights in Commons.
    linked=[p for p in pending if transfermarkt_id(p)]
    for i in range(0,len(linked),20):
        try:
            recent=lookup_external_batch(linked[i:i+20])
        except Quota as exc:
            rate_limited=str(exc)
            retry_at=exc.retry_at
            break
        except (OSError,ValueError,RuntimeError):
            errors+=1
            break
        for p in linked[i:i+20]:
            pid=str(p['id'])
            if pid in recent:
                candidates[pid]=recent[pid]
            else:
                missed[pid]=today.isoformat()
    for p in pending:
        if rate_limited:
            break
        if transfermarkt_id(p):
            continue
        pid=str(p['id'])
        try:
            photo=lookup(p)
        except Quota as exc:
            rate_limited=str(exc)
            retry_at=exc.retry_at
            break
        except (OSError,ValueError,RuntimeError):
            errors+=1
            continue
        if photo:
            candidates[pid]=photo
        else:missed[pid]=dt.datetime.now(dt.timezone.utc).date().isoformat()
    accepted=select_new_portraits(candidates, previous, curated, observed=(raw_cache, manual_claims))
    for pid in candidates.keys()-accepted.keys():
        missed[pid]=today.isoformat()
    previous.update(accepted)
    successes=len(accepted)
    output={'source':'Wikidata + Wikimedia Commons image metadata',
            'checked_at':dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds'),
            'photos':previous,'checked':missed,
            'cursor':start if player_ids or rate_limited else (start+checked)%len(players),
            'matched':len(previous),'rate_limited':rate_limited,
            'roster_total':len(players),'new_this_run':successes,'request_errors':errors,
            'retry_at':retry_at.isoformat() if retry_at else None}
    OUT.parent.mkdir(exist_ok=True,parents=True)
    temp=OUT.with_suffix('.tmp')
    temp.write_text(json.dumps(output,ensure_ascii=False,separators=(',',':'))+'\n',encoding='utf-8')
    temp.replace(OUT)
    print('Wikimedia verified photos:',len(previous),'new:',successes,
          'checked_this_run:',checked,'rate_limited:',bool(rate_limited),'request_errors:',errors)
def selftest():
    item={'claims':{'P569':[{'mainsnak':{'datavalue':{'value':{'time':'+2000-05-28T00:00:00Z'}}}}],
                    'P18':[{'mainsnak':{'datavalue':{'value':'Foden photo.jpg'}}}]},
          'aliases':{'en':[{'value':'Phil Foden'}]}}
    result=wikidata_match('Phil Foden','2000-05-28',{'search':[{'id':'Q123','label':'Phil Foden'}]},{'Q123':item})
    assert result==('Q123','Foden photo.jpg')
    assert wikidata_match('Phil Foden','2000-05-29',{'search':[{'id':'Q123','label':'Phil Foden'}]},{'Q123':item}) is None
    rights={'LicenseShortName':{'value':'CC BY-SA 4.0'},
            'LicenseUrl':{'value':'https://creativecommons.org/licenses/by-sa/4.0/'},
            'Artist':{'value':'<a>A Photographer</a>'}}
    assert licence_ok(rights)['artist']=='A Photographer'
    assert licence_ok({'LicenseShortName':{'value':'All rights reserved'}}) is None
    assert licence_ok({'LicenseShortName':{'value':'CC BY 4.0'}}) is None
    assert licence_ok({**rights,'LicenseUrl':{'value':'https://creativecommons.org/licenses/by-nc/4.0/'}}) is None
    assert licence_ok({**rights,'LicenseUrl':{'value':'https://creativecommons.org/publicdomain/mark/1.0/'}}) is None
    test_rights_on_import_and_cache()
    test_daily_import_duplicates()
    sample={'player_id':'example','name':'Example Player','birth':'2000-05-28',
            'file_page':'https://commons.wikimedia.org/wiki/File:Example.jpg',
            'url':'https://thumb.wikimedia.org/wikipedia/commons/thumb/a/ab/Example.jpg/250px-Example.jpg',
            'artist':'A Photographer','licence':'CC BY-SA 4.0',
            'licence_url':'https://creativecommons.org/licenses/by-sa/4.0/','taken_on':'2026-10-01'}
    profile={'id':'example','name':'Example Player','birth':'2000-05-28'}
    assert reviewed_photos([profile],{'photos':[sample]},dt.date(2026,12,2))['example']['url']==sample['url']
    assert not reviewed_photos([dict(profile,birth='2000-05-29')],{'photos':[sample]})
    assert not is_media_url('https://thumb.wikimedia.org.evil.example/a.jpg')
    binding={'tm':{'value':'123'},'person':{'value':'http://www.wikidata.org/entity/Q123'},
             'dob':{'value':'2000-05-28T00:00:00Z'},
             'photo':{'value':'http://commons.wikimedia.org/wiki/Special:FilePath/A%20photo.jpg'}}
    assert external_photo_bindings({'123':{'birth':'2000-05-28'}},[binding])=={'123':('Q123','A photo.jpg')}
    assert not external_photo_bindings({'123':{'birth':'2000-05-29'}},[binding])
    import io
    from unittest.mock import patch as mock_patch
    response=io.BytesIO(gzip.compress(b'{"entities":{}}'))
    response.headers={'Content-Encoding':'gzip'}
    with mock_patch('urllib.request.urlopen', return_value=response):
        assert get(API_WD, {'action':'wbgetentities'}) == {'entities':{}}
    print('Wikidata player identity / Commons license parsing PASS')
def test_rights_on_import_and_cache():
    from unittest.mock import patch as mock_patch

    proof_sha, proof = next(iter(public_domain_reviews().items()))
    file_page = proof['file_page']
    asset = {'file_page': file_page, 'url': 'https://upload.wikimedia.org'+proof['original_path'],
             'sha1': proof_sha, 'licence':'Public domain', 'licence_url':'https://commons.wikimedia.org/wiki/Commons:Licensing'}
    assert photo_rights(asset)['rights_source'] == proof['rights_source']
    assert not photo_rights(dict(asset, sha1='another-revision'))
    assert not photo_rights(dict(asset, url=asset['url'].replace('/d/d6/', '/a/ab/')))
    assert licensed_cache({'verified':asset,'unverified':dict(asset,sha1=None)}).keys() == {'verified'}
    filename = urllib.parse.unquote(file_page.rsplit('File:',1)[1]).replace('_',' ')
    info = {'url':asset['url'],'sha1':proof_sha,
            'extmetadata':{'LicenseShortName':{'value':'Public Domain Mark 1.0'}}}
    with mock_patch(__name__+'.get', return_value={'query':{'pages':{'1':{
            'title':'File:'+filename,'imageinfo':[dict(info,sha1='other'),info],
    }}}}):
        assert commons_assets([filename])[filename.casefold()]['rights_source'] == proof['rights_source']


def test_daily_import_duplicates():
    """Replay the daily importer with duplicate Commons originals under new names."""
    from hashlib import sha1
    from tempfile import TemporaryDirectory
    import sys
    from unittest.mock import patch as mock_patch

    def image(title, contents, **extra):
        from urllib.parse import quote
        name = title.replace(' ', '_')
        file_page = 'https://commons.wikimedia.org/wiki/File:' + quote(name)
        url = 'https://upload.wikimedia.org/wikipedia/commons/a/ab/' + quote(name)
        return {'file': title, 'file_page': file_page, 'url': url, 'sha1': sha1(contents).hexdigest(),
                'licence': 'CC BY 4.0', 'licence_url': 'https://creativecommons.org/licenses/by/4.0/',
                'artist': 'Example Photographer', **extra}

    existing = image('Kept portrait.jpg', b'existing Commons bytes')
    manual = image('Reviewed portrait.jpg', b'manually reviewed bytes', player_id='manual')
    candidates = {
        'digest_alias': image('Different title.jpg', b'existing Commons bytes'),
        'file_alias': image('Different metadata.jpg', b'new revision of the same Commons file',
                            file_page='https://commons.wikimedia.org/wiki/File:Kept%20portrait.jpg',
                            url='https://upload.wikimedia.org/wikipedia/commons/thumb/a/ab/Kept_portrait.jpg/250px-Kept_portrait.jpg'),
        'reviewed_alias': image('New caption.jpg', b'manually reviewed bytes'),
        'batch_duplicate': image('Batch title.jpg', b'new shared content'),
        'individual_duplicate': image('Unrelated local title.jpg', b'new shared content'),
        'disallowed_claim': image('Unapproved title.jpg', b'contested bytes', licence='Public domain'),
        'contested': image('Approved title.jpg', b'contested bytes'),
        'old_unlicensed_alias': image('Alternate claim.jpg', b'unverified legacy content'),
        'no_digest': image('Missing hash.jpg', b'a source that does not confirm hash', sha1=None),
        'unique': image('Distinct player.jpg', b'unrelated bytes'),
    }
    linked = {'digest_alias', 'file_alias', 'reviewed_alias', 'batch_duplicate',
              'disallowed_claim', 'contested', 'no_digest'}
    players = [{'id': pid, 'tm_player_id': str(i) if pid in linked else None}
               for i, pid in enumerate(candidates, 1)]
    with TemporaryDirectory() as folder:
        out = pathlib.Path(folder) / 'photos.json'
        reviewed = pathlib.Path(folder) / 'reviewed.json'
        unchecked = image('Legacy unverified image.jpg', b'unverified legacy content', licence='Public domain')
        out.write_text(json.dumps({'photos': {'known': existing, 'unchecked': unchecked}}), encoding='utf-8')
        reviewed.write_text(json.dumps({'photos': [manual]}), encoding='utf-8')
        namespace = sys.modules[__name__]
        with mock_patch.multiple(namespace, create=True, OUT=out, REVIEWED=reviewed,
                                 read_players=lambda: players,
                                 lookup_external_batch=lambda rows: {p['id']: candidates[p['id']] for p in rows},
                                 lookup=lambda player: candidates[player['id']]):
            sync(batch=len(players))
        saved = json.loads(out.read_bytes())
        assert saved['photos'] == {'known': existing, 'unique': candidates['unique']}, saved['photos'].keys()
        assert saved['matched'] == 2 and saved['new_this_run'] == 1
        assert set(saved['checked']) == candidates.keys() - {'unique'}

    person = {'id': 'manual', 'name': 'Example Player', 'birth': '2000-04-05'}
    reviewed_data = {'photos': [{**manual, 'name': person['name'], 'birth': person['birth'],
                                'taken_on': '2025-01-01'}]}
    alias = candidates['reviewed_alias']
    for cached in (alias, dict(alias, licence='Public domain')):
        try:
            portrait_catalog([person], {'another': cached}, reviewed_data)
        except ValueError:
            pass
        else:
            raise AssertionError('The public cache contained a duplicate of a manually verified portrait')


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--self-test',action='store_true')
    parser.add_argument('--batch',type=int,default=int(os.getenv('WIKIMEDIA_BATCH','240')))
    parser.add_argument('--player-id',action='append',default=[])
    args=parser.parse_args()
    if args.self_test:selftest()
    else:sync(batch=args.batch,player_ids=args.player_id)
if __name__=='__main__':main()
