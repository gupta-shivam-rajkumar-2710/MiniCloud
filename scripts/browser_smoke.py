"""Exercise the actual dashboard against the API and simulated Docker worker."""
import os
from pathlib import Path
import sys
import tempfile
import threading
from fastapi.testclient import TestClient
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright, expect

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tests'))
from test_minicloud import FakeRunner, TOKEN
from minicloud.api import create_app
from minicloud.config import Settings
from minicloud.worker import Worker


def main():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        app = create_app(Settings(root, f'sqlite:///{root / "browser.db"}', TOKEN))
        runner = FakeRunner()
        worker = Worker(app.state.sessions, runner)
        client = TestClient(app, base_url="http://localhost")
        stop = threading.Event()
        def work():
            while not stop.is_set():
                worker.execute_next()
                worker.refresh()
                stop.wait(.1)
        worker_thread = threading.Thread(target=work, daemon=True)
        worker_thread.start()
        try:
            with sync_playwright() as p:
                exe = os.environ.get('CHROMIUM_PATH')
                browser = p.chromium.launch(headless=True, **({'executable_path':exe} if exe else {}), args=['--no-sandbox'])
                page = browser.new_page(viewport={'width':1440,'height':960}, device_scale_factor=1)
                errors = []
                page.on('pageerror', lambda e: errors.append(str(e)))
                # Fulfill requests in process: real browser UI, real ASGI API,
                # no network or external services needed for this smoke test.
                def fulfill(route):
                    req = route.request
                    parsed = urlsplit(req.url)
                    path = parsed.path + (('?' + parsed.query) if parsed.query else '')
                    response = client.request(req.method, path, headers={k:v for k,v in req.headers.items() if k not in ('host','content-length')}, content=req.post_data_buffer)
                    headers = {k:v for k,v in response.headers.items() if k not in ('content-encoding','content-length')}
                    route.fulfill(status=response.status_code, headers=headers, body=response.content)
                page.route('http://localhost/**', fulfill)
                page.goto('http://localhost/')
                page.get_by_label('Operator token').fill(TOKEN)
                page.get_by_role('button',name='Unlock console').click()
                expect(page.locator('#stat-projects')).to_have_text('0')
                page.get_by_role('button',name='New project').click()
                page.get_by_label('Project name').fill('Hello Cloud')
                page.get_by_role('button',name='Create project',exact=True).click()
                expect(page.locator('#detail-name')).to_have_text('Hello Cloud')
                page.locator('#deploy').click()
                expect(page.locator('#active-title')).to_contain_text('Release #1',timeout=12000)
                expect(page.locator('#logs')).to_contain_text('Release activated successfully',timeout=12000)
                page.locator('#runtime-tab').click()
                expect(page.locator('#logs')).to_contain_text('app output',timeout=12000)
                page.locator('#deploy').click()
                expect(page.locator('#active-title')).to_contain_text('Release #2',timeout=12000)
                page.on('dialog',lambda dialog:dialog.accept())
                page.get_by_role('button',name='Rollback',exact=True).first.click()
                expect(page.locator('#active-title')).to_contain_text('Release #3',timeout=12000)
                page.locator('#build-tab').click()
                expect(page.locator('#logs')).to_contain_text('Reusing retained image',timeout=12000)
                page.locator('#back').click()
                expect(page.locator('#stat-deployments')).to_have_text('3')
                expect(page.locator('#stat-running')).to_have_text('1')
                if os.environ.get('MINICLOUD_SCREENSHOT'):
                    page.screenshot(path=os.environ['MINICLOUD_SCREENSHOT'],full_page=True)
                page.set_viewport_size({'width':390,'height':844})
                assert page.evaluate('document.documentElement.scrollWidth <= innerWidth'), 'Mobile horizontal overflow'
                assert not errors, errors
                browser.close()
                print('Browser smoke passed: login, create, deploy, runtime logs, redeploy, rollback, overview, mobile layout.')
        finally:
            stop.set()
            worker_thread.join(timeout=3)
            client.close()
            app.state.engine.dispose()


if __name__ == '__main__':
    main()
