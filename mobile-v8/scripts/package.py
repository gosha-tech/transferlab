"""Build the single-file offline app and verify the public release manifest."""
import base64
import gzip
import hashlib
import json
from pathlib import Path
import re
from zipfile import ZipFile, ZIP_DEFLATED, ZipInfo

root = Path(__file__).resolve().parents[1] / 'dist'
manifest_path = root / 'manifest.json'
manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
files = set(manifest['manifest'])
assert {p.name for p in root.iterdir()} == files | {'manifest.json'}
page_path = root / 'index.html'
zip_path = root / 'TransferLab-Android.zip'
page = page_path.read_text(encoding='utf-8')
html, links = re.subn(r'<a class="offline".*?</a>', '<span>TransferLab</span>', page, flags=re.S)
assert links == 1
css = (root / 'style.css').read_text(encoding='utf-8')
assert '<link rel="stylesheet" href="style.css">' in html
html = html.replace('<link rel="stylesheet" href="style.css">', '<style>' + css + '</style>')
scripts = r'<script defer src="([a-z]+\.js)"></script>'
names = re.findall(scripts, html)
assert names == ['ranking.js', 'chart.js', 'photos.js', 'january.js', 'language.js', 'app.js']
head, tail = re.sub(scripts, '', html).split('</body>')
boot = """globalThis.TLBundle = (() => {
  const block = file => document.getElementById('payload-' + file)
  async function read(file) {
    const node = block(file + '.json')
    if (!node) throw Error('Missing local data')
    const bytes = atob(node.textContent)
    const buffer = new Uint8Array(bytes.length)
    for (let i=0; i<buffer.length; ++i) buffer[i]=bytes.charCodeAt(i)
    const raw = new Blob([buffer]).stream().pipeThrough(new DecompressionStream('gzip'))
    return new Response(raw).json()
  }
  function photo(file) {
    const node = block(file)
    return node && 'data:image/' + file.split('.').pop() + ';base64,' + node.textContent
  }
  return {read, photo}
})()
"""
def embed(name):
    raw = (root / name).read_bytes()
    if name.endswith('.json'):
        raw = gzip.compress(raw, compresslevel=6, mtime=0)
    encoded = base64.b64encode(raw).decode('ascii')
    return f'<script type="application/octet-stream" id="payload-{name}">{encoded}</script>\n'

assets = sorted(f for f in files if f.endswith(('.json', '.png', '.webp')))
parts = [boot] + [(root / name).read_text(encoding='utf-8') for name in names]
assert all('</script' not in js.lower() for js in parts)
content = head + ''.join(map(embed, assets)) + ''.join('<script>\n' + js + '\n</script>\n' for js in parts) + '</body>' + tail
assert 'defer src=' not in content and 'href="./TransferLab-Android.zip"' not in content
with ZipFile(zip_path, 'w') as z:
    entry = ZipInfo('TransferLab.html')
    entry.external_attr = 0o100644 << 16
    z.writestr(entry, content.encode('utf-8'), compress_type=ZIP_DEFLATED, compresslevel=6)
with ZipFile(zip_path) as z:
    assert z.testzip() is None and z.namelist() == ['TransferLab.html']
    copy = z.read('TransferLab.html').decode('utf-8')
    assert copy == content
    found = []
    for item in re.finditer(r'<script type="application/octet-stream" id="payload-([^"]+)">([^<]+)</script>', copy):
        name, value = item.groups()
        raw = base64.b64decode(value, validate=True)
        if name.endswith('.json'):
            raw = gzip.decompress(raw)
        assert raw == (root / name).read_bytes(), name
        found.append(name)
    assert found == assets

size = round(zip_path.stat().st_size / 1_000_000)
page, count = re.subn(r'ZIP, \d+ megabytes', f'ZIP, {size} megabytes', page)
assert count == 1
page, count = re.subn(r'ZIP · \d+ MB', f'ZIP · {size} MB', page)
assert count == 1
page_path.write_text(page, encoding='utf-8')
manifest['manifest'] = {name: hashlib.sha256((root / name).read_bytes()).hexdigest() for name in manifest['manifest']}
manifest_path.write_text(json.dumps(manifest, separators=(',', ':')), encoding='utf-8')
print(f'Verified {len(assets)} embedded assets, {len(files)} files in manifest, ZIP {size} MB')
