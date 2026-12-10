"""The API homepage (/): the Nova Roma layout, the live status and areas, the season setting, and the system's
accessibility rules."""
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
JS_DIR = ROOT / 'tests' / 'js'
client = TestClient(app, raise_server_exceptions=False)


def page():
    return client.get('/').text


def test_the_homepage_is_public_html_and_indexable():
    response = client.get('/')
    assert response.status_code == 200 and response.headers['content-type'].startswith('text/html')
    assert 'x-robots-tag' not in response.headers
    assert '/</loc>' in client.get('/sitemap.xml').text
    assert '<title>' in response.text and 'name="description"' in response.text


def test_the_page_builds_text_only_and_has_no_inline_handlers():
    source = page()
    for banned in ('innerHTML', 'outerHTML', 'insertAdjacentHTML', 'document.write', 'eval(', 'new Function'):
        assert banned not in source, banned
    assert not re.search(r'\son[a-z]+\s*=\s*["\']', source), 'inline event handler'


def test_the_page_carries_the_design_systems_rules():
    css = ''.join(re.findall(r'<style[^>]*>(.*?)</style>', page(), flags=re.S))
    assert '--corner-radius: 24px' in css and '--radius-sm: 6px' in css
    assert '@media (prefers-reduced-motion: reduce)' in css and 'transition-duration: 0.01ms' in css
    assert '@media (prefers-contrast: more)' in css
    assert 'min-height: 44px' in css                       # touch targets on phones
    assert '#f2a93b' in css                                # the amber focus ring in dark
    assert 'text-decoration: underline' in css             # links in running text
    for season in ('fruehling', 'sommer', 'herbst', 'winter'):
        assert f'[data-season="{season}"]' in css


def test_the_old_hand_written_endpoint_list_is_gone():
    source = page()
    assert source.count('class="endpoint"') == 0 and len(source) < 60000


@pytest.mark.skipif(shutil.which('node') is None or not (JS_DIR / 'node_modules' / 'jsdom').exists(),
                    reason='needs node and: npm install --prefix tests/js')
def test_the_homepage_works_in_a_dom(tmp_path):
    (tmp_path / 'home.html').write_text(page(), encoding='utf-8')
    app.openapi_schema = None
    (tmp_path / 'openapi.json').write_text(client.get('/openapi.json').text, encoding='utf-8')
    env = {**os.environ, 'HOME_HTML': str(tmp_path / 'home.html'), 'OPENAPI_JSON': str(tmp_path / 'openapi.json')}
    result = subprocess.run(['node', '--test', str(JS_DIR / 'home.test.js')], env=env, capture_output=True, text=True,
                            timeout=300)
    assert result.returncode == 0, result.stdout[-7000:] + result.stderr[-2000:]
