"""The public endpoint tree page (/endpoints) and the spec it reads (/openapi.json)."""
import os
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
JS_DIR = ROOT / 'tests' / 'js'
client = TestClient(app, raise_server_exceptions=False)


def spec():
    app.openapi_schema = None
    return client.get('/openapi.json').json()


def test_the_endpoint_page_is_public_html_that_is_indexable():
    response = client.get('/endpoints')
    assert response.status_code == 200 and response.headers['content-type'].startswith('text/html')
    assert 'role="tree"' in response.text and '/openapi.json' in response.text and '/logo.webp' in response.text
    assert 'x-robots-tag' not in response.headers


def test_the_endpoint_page_is_in_the_sitemap_and_the_homepage_links_to_it():
    assert '/endpoints</loc>' in client.get('/sitemap.xml').text
    assert 'href="/endpoints"' in client.get('/').text


def test_openapi_is_public_and_says_who_may_call_each_operation():
    paths = spec()['paths']
    role = lambda method, path: paths[path][method]['x-required-role']
    assert role('get', '/v1/health') == 'public' and role('post', '/v1/auth/tokens') == 'public'
    assert role('get', '/v1/weather/current') == 'user' and role('get', '/v1/devices/{slug}/state') == 'user'
    assert role('post', '/v1/users') == 'admin' and role('get', '/v1/health/components') == 'admin'
    assert role('delete', '/v1/devices/{slug}') == 'superAdmin'
    assert role('delete', '/v1/users/{user_id}') == 'Root'
    assert role('post', '/v1/devices/{slug}/sync') == 'device'
    for path, operations in paths.items():
        if path.startswith('/v1/'):
            for method, operation in operations.items():
                assert operation.get('x-required-role'), f'{method} {path} has no role'


def test_deprecated_operations_name_their_replacement():
    paths = spec()['paths']
    assert paths['/weather']['get']['x-successor'] == '/v1/weather/current'
    assert paths['/auth/login']['post']['x-successor'] == '/v1/auth/tokens'
    assert paths['/settings/users/{user_id}/disable']['post']['x-successor'] == '/v1/users/{user_id}/active'
    assert paths['/hardware/{name}/heartbeat']['post']['x-successor'] == '/v1/devices'
    assert 'x-successor' not in paths['/v1/weather/current']['get']


def test_device_endpoints_explain_which_permission_they_need():
    paths = spec()['paths']
    assert 'control' in paths['/v1/devices/{slug}/commands']['post']['description']
    assert 'read' in paths['/v1/devices/{slug}/state']['get']['description']
    assert 'device token' in paths['/v1/devices/{slug}/sync']['post']['description'].lower()


@pytest.mark.skipif(shutil.which('node') is None or not (JS_DIR / 'node_modules' / 'jsdom').exists(),
                    reason='needs node and: npm install --prefix tests/js')
def test_the_page_works_in_a_dom(tmp_path):
    (tmp_path / 'page.html').write_text(client.get('/endpoints').text, encoding='utf-8')
    (tmp_path / 'openapi.json').write_text(client.get('/openapi.json').text, encoding='utf-8')
    env = {**os.environ, 'ENDPOINTS_HTML': str(tmp_path / 'page.html'), 'OPENAPI_JSON': str(tmp_path / 'openapi.json')}
    result = subprocess.run(['node', '--test', str(JS_DIR / 'endpoints.test.js')], env=env, capture_output=True,
                            text=True, timeout=180)
    assert result.returncode == 0, result.stdout[-6000:] + result.stderr[-2000:]
