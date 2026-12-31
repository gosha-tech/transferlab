"""Compare the supplied V8 and the Pages subpath in an isolated browser."""
from contextlib import contextmanager
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import mimetypes
import os
from pathlib import Path
import shutil
from threading import Thread
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright


@contextmanager
def local_pages(reference, candidate):
    class Local(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            route = urlsplit(self.path).path
            base, name = ((candidate, route[len('/transferlab/'):]) if route.startswith('/transferlab/')
                          else (reference, route[1:]))
            file = base/(name or 'index.html')
            if not file.is_file() or file.resolve().parent != base.resolve():
                self.send_error(404)
                return
            payload = file.read_bytes()
            self.send_response(200)
            mime = mimetypes.guess_type(str(file))[0] or 'application/octet-stream'
            self.send_header('Content-Type', mime if file.suffix != '.js' else 'text/javascript')
            self.send_header('Content-Length', str(len(payload)))
            self.send_header('Cache-Control', 'no-store')
            self.end_headers()
            self.wfile.write(payload)

    with ThreadingHTTPServer(('127.0.0.1', 0), Local) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield f'http://127.0.0.1:{server.server_port}/'
        finally:
            server.shutdown()
            thread.join()


def exercise(browser, url, output, mobile, original):
    mode = 'mobile' if mobile else 'desktop'
    name = mode + ('-original' if original else '-candidate')
    context = browser.new_context(viewport={'width': 390, 'height': 844} if mobile else
                                  {'width': 1440, 'height': 960}, is_mobile=mobile, has_touch=mobile,
                                  locale='en-US', timezone_id='UTC', reduced_motion='reduce',
                                  service_workers='block')
    page = context.new_page()
    page.set_default_timeout(12000)
    errors, images, geometry = [], {}, {}
    # No external site, account or portrait request can leave this test.
    context.route('**/*', lambda r: r.continue_() if r.request.url.startswith(url) else r.abort())
    page.on('pageerror', lambda e: errors.append(str(e)))
    page.on('response', lambda r: errors.append(f'{r.status} {r.url}') if r.status >= 400 else None)

    def snap(screen):
        page.evaluate('window.scrollTo(0,0)')
        page.evaluate('document.fonts.ready')
        # V8 inserts the image node on load. A timer can sample the initials
        # or the low-resolution placeholder before the portrait is decoded.
        page.wait_for_function("""() => [...document.querySelectorAll('[data-portrait]')].every(p=>{
          const box=p.getBoundingClientRect()
          if(!box.height || box.bottom<=0 || box.top>=innerHeight) return true
          const bundled=JSON.parse(p.dataset.urls).some(([url])=>!url.startsWith('https:'))
          const img=p.querySelector('img')
          return !bundled || (p.dataset.loaded && img?.complete && img.naturalWidth>0)
        })""")
        page.evaluate("""async () => {
          await Promise.all([...document.images].map(img=>img.decode()))
          await new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)))
        }""")
        layout = page.evaluate("""() => ['header','#app','#app h1','nav'].map(s=>{
            const r=document.querySelector(s)?.getBoundingClientRect()
            return r?[r.x,r.y,r.width,r.height].map(Math.round):null})""")
        if screen in ('home', 'ru', 'yamal'):
            geometry[screen] = layout
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth + 1'), (name, screen, layout)
        # Asynchronous raster tiles can still be replaced after decode().
        # Compare the complete frames, without masks or a tolerance.
        previous = None
        for _ in range(8):
            page.wait_for_timeout(125)
            buf = page.screenshot(animations='disabled', caret='hide')
            if buf == previous:
                break
            previous = buf
        else:
            raise AssertionError(f'Unstable {name} / {screen}')
        (output/f'{name}-{screen}.png').write_bytes(buf)
        images[screen] = sha256(buf).hexdigest()

    def go(fragment, selector):
        page.evaluate('(v)=>location.hash=v', fragment)
        page.locator(selector).first.wait_for()

    def saved_data_round_trip():
        # Disposable context only. The test observation is never a site input.
        page.clock.set_fixed_time('2027-01-15T10:00:00Z')
        go('january/seed-0001', '#fee-entry')
        page.select_option('#fee-kind', value='loan')
        page.fill('#fee-to', 'Local QA')
        page.fill('#fee-date', '2026-12-30')
        page.click('#fee-entry button.primary')
        page.wait_for_function("localStorage.getItem('tl2.deals.2027-01')?.includes('Local QA')")
        go('saved', '.local-transfer summary')
        page.click('.local-transfer summary')
        with page.expect_download() as download:
            page.click('#back-up')
        backup = download.value.path().read_bytes()
        page.evaluate("localStorage.clear()")
        page.reload()
        page.click('.local-transfer summary')
        page.set_input_files('#local-file', {'name': 'backup.json', 'mimeType': 'application/json',
                                              'buffer': backup})
        page.click('#local-merge')
        page.wait_for_function("localStorage.getItem('tl2.deals.2027-01')?.includes('Local QA')")
        assert page.evaluate("JSON.parse(localStorage.getItem('tl2.saved'))") == ['seed-0001']
        assert page.evaluate("JSON.parse(localStorage.getItem('tl2.compare'))") == ['seed-0001', '494595']

    try:
        page.goto(url, wait_until='load')
        page.locator('#app .title').wait_for()
        assert 'Yamal' in page.locator('#app').inner_text()
        # Also retain first-paint evidence. Cold rasterisation of individual
        # transparent thumbnails can differ across Chromium runs. Compare
        # both languages after the same trip through the language switcher.
        snap('cold')
        page.locator('[data-language=ru]').click()
        page.wait_for_function("document.documentElement.lang==='ru'")
        snap('ru')
        page.locator('[data-language=en]').click()
        page.wait_for_function("document.documentElement.lang==='en'")
        snap('home')
        for term in ('Ямаль', 'Yamal'):
            page.fill('#query', term)
            page.locator('#hits a[href="#player/seed-0001"]').first.wait_for()
        page.locator('#hits a[href="#player/seed-0001"]').first.click()
        page.wait_for_selector('#stats')
        assert 'Yamal' in page.inner_text('#app') and 'Statistical Twins' in page.inner_text('#app')
        assert page.locator('.chart[data-series] svg').count() > 0
        assert page.locator('#cup option').count() >= 3
        snap('yamal')
        page.select_option('#cup', value='0')
        assert page.locator('#stats').inner_text().strip()
        page.locator('#app [data-save="seed-0001"]').first.click()
        page.reload()
        page.wait_for_selector('#stats')
        assert 'seed-0001' in page.evaluate("JSON.parse(localStorage.getItem('tl2.saved'))")
        page.locator('#app [data-add="seed-0001"]').first.click()
        page.wait_for_selector('#find')
        go('player/494595', '#app [data-add="494595"]')
        page.locator('#app [data-add="494595"]').first.click()
        page.wait_for_selector('#find')
        page.wait_for_function("['Yamal','Wirtz'].every(s=>document.querySelector('#app').innerText.includes(s))")
        assert page.evaluate("JSON.parse(localStorage.getItem('tl2.compare'))") == ['seed-0001','494595']
        snap('compare')
        go('gems', '#results a.who')
        assert 'Hidden Gems' in page.inner_text('#app')
        snap('gems')
        go('january', '#win-q')
        page.wait_for_selector('#win-results a.win-hit')
        snap('window')
        go('players/!800k-now', '#results a.who')
        assert page.locator('#played').get_attribute('aria-pressed') == 'true'
        if not original:
            saved_data_round_trip()
        assert not errors, errors
        return {'images': images, 'layout': geometry}
    except Exception:
        page.screenshot(path=output/f'{name}-failure.png')
        print(name, page.url, errors, page.locator('#app').inner_text()[:170])
        raise
    finally:
        context.close()


def compare(reference, candidate, output):
    output.mkdir(parents=True, exist_ok=True)
    chrome = os.environ.get('TRANSFERLAB_CHROMIUM') or shutil.which('google-chrome') or shutil.which('chromium')
    report = {}
    with local_pages(reference, candidate) as url, sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True, executable_path=chrome,
                                     args=['--disable-gpu', '--disable-checker-imaging'])
        try:
            for mobile in (True, False):
                mode = 'mobile' if mobile else 'desktop'
                old = exercise(browser, url, output, mobile, True)
                new = exercise(browser, url+'transferlab/', output, mobile, False)
                equal = [key for key, digest in old['images'].items() if new['images'][key] == digest]
                report[mode] = {'original': old, 'candidate': new, 'pixel_identical': equal}
                print(mode, 'identical screenshots:', equal)
                (output/'comparison.json').write_text(json.dumps(report, indent=2), encoding='utf8')
                # Updated stats may change comparison text. The static homepage
                # must remain identical in both languages on the same machine.
                assert old['layout']['home'] == new['layout']['home']
                assert {'home','ru'} <= set(equal), (mode, old['layout'], new['layout'])
        finally:
            browser.close()


if __name__ == '__main__':
    import sys
    compare(*map(Path, sys.argv[1:]))
