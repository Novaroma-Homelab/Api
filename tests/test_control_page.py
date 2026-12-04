"""The Discobox website control page (site/discobox/control.html): its DOM behaviour and its contract with this API."""
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

# Never send startup email.
import app.notifications
app.notifications.notify_startup_success = lambda: None
app.notifications.notify_startup_error = lambda error: None
from app.main import app

ROOT = Path(__file__).resolve().parents[1]
PAGE = ROOT / 'site' / 'discobox' / 'control.html'
JS_DIR = ROOT / 'tests' / 'js'
SITE_ORIGIN = 'https://discobox.novaroma-homelab.uk'
client = TestClient(app, raise_server_exceptions=False)

# Every call the page makes (method, path in the OpenAPI document).
PAGE_CALLS = [('post', '/v1/auth/tokens'), ('get', '/v1/devices/{slug}/state'), ('post', '/v1/devices/{slug}/commands'),
              ('get', '/v1/devices/{slug}/commands/{command_id}'), ('get', '/v1/devices/{slug}/commands')]


def test_every_call_the_page_makes_exists_in_the_api():
    app.openapi_schema = None
    paths = client.get('/openapi.json').json()['paths']
    for method, path in PAGE_CALLS:
        assert method in paths.get(path, {}), f'{method} {path} is not in the API'


def test_the_website_origin_may_make_those_calls():
    for method, path in [('POST', '/v1/auth/tokens'), ('GET', '/v1/devices/discobox/state'),
                         ('POST', '/v1/devices/discobox/commands'), ('GET', '/v1/devices/discobox/commands/1')]:
        response = client.options(path, headers={'Origin': SITE_ORIGIN, 'Access-Control-Request-Method': method,
                                                 'Access-Control-Request-Headers': 'authorization,content-type'})
        assert response.status_code == 200, (method, path)
        assert response.headers['access-control-allow-origin'] == SITE_ORIGIN


def test_the_page_builds_text_only_and_talks_to_the_api_host_only():
    source = PAGE.read_text(encoding='utf-8')
    for banned in ('innerHTML', 'outerHTML', 'insertAdjacentHTML', 'document.write', 'eval(', 'new Function'):
        assert banned not in source, banned
    assert source.startswith('<!-- title: Control -->')
    hosts = set(re.findall(r'https?://([a-z0-9.-]+)', re.sub(r'<!--.*?-->', '', source, flags=re.S)))
    assert hosts <= {'api.novaroma-homelab.uk'}, hosts


@pytest.mark.skipif(shutil.which('node') is None or not (JS_DIR / 'node_modules' / 'jsdom').exists(),
                    reason='needs node and: npm install --prefix tests/js')
def test_the_control_page_works_in_a_dom():
    env = {**os.environ, 'CONTROL_HTML': str(PAGE)}
    result = subprocess.run(['node', '--test', str(JS_DIR / 'control.test.js')], env=env, capture_output=True, text=True,
                            timeout=300)
    assert result.returncode == 0, result.stdout[-7000:] + result.stderr[-2000:]
