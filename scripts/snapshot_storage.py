"""Read legacy JSON and store deterministic compressed provider snapshots."""
import gzip
import io
import json


def read_snapshot(path):
    compressed = path.with_suffix(path.suffix+'.gz')
    if compressed.exists():
        with gzip.open(compressed,'rt',encoding='utf-8') as stream:
            return json.load(stream)
    return json.loads(path.read_text(encoding='utf-8'))


def write_snapshot(payload, path):
    destination=path.with_suffix(path.suffix+'.gz')
    destination.parent.mkdir(exist_ok=True,parents=True)
    staging=destination.with_suffix('.tmp')
    with staging.open('wb') as output:
        with gzip.GzipFile(filename='',fileobj=output,mode='wb',mtime=0,compresslevel=6) as compressed:
            with io.TextIOWrapper(compressed,encoding='utf-8',newline='\n') as stream:
                json.dump(payload,stream,ensure_ascii=False,separators=(',',':'),allow_nan=False)
                stream.write('\n')
    staging.replace(destination)
