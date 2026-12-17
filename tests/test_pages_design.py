"""The other pages (/endpoints, /docs, /redoc, the Discobox control page) follow the current Nova Roma design system
and share the homepage's season setting (a `season` cookie, Standard by default, never picked by the month)."""
from pathlib import Path

from fastapi.testclient import TestClient

import app.notifications
app.notifications.notify_startup_success = lambda: None
app.notifications.notify_startup_error = lambda error: None
from app.main import app

ROOT = Path(__file__).resolve().parents[1]
client = TestClient(app, raise_server_exceptions=False)
SEASONS = ('fruehling', 'sommer', 'herbst', 'winter')
SWAGGER_CSS = (ROOT / 'app' / 'templates' / 'swagger-novaroma.css').read_text(encoding='utf-8')
CONTROL = (ROOT / 'site' / 'discobox' / 'control.html').read_text(encoding='utf-8')


def page(path):
    response = client.get(path)
    assert response.status_code == 200
    return response.text


def test_no_page_picks_its_season_from_the_month():
    for path in ('/endpoints', '/docs', '/redoc'):
        text = page(path)
        if path != '/endpoints':            # /endpoints uses the month only for the five-press switch, like the homepage
            assert 'getMonth' not in text, path
        assert "'spring'" not in text and "'autumn'" not in text and 'data-season="spring"' not in text, path
    assert 'getMonth' not in SWAGGER_CSS and 'data-season="spring"' not in SWAGGER_CSS and 'data-season="autumn"' not in SWAGGER_CSS


def test_every_page_reads_the_same_season_cookie():
    for path in ('/endpoints', '/docs', '/redoc'):
        text = page(path)
        assert 'season=' in text and 'fruehling' in text and 'herbst' in text, path
        assert 'Standard' in text, path


def test_the_endpoint_page_uses_the_system_tokens_and_rules():
    text = page('/endpoints')
    for needle in ['--corner-radius: 24px', '--radius-sm: 6px', '--focus-ring: #190607', '#f2a93b', 'transition-duration: 0.01ms',
                   'prefers-contrast: more', 'min-height: 44px', 'html[data-season="fruehling"]', 'html[data-season="winter"]',
                   'class="skip-link"', 'class="season-switch"', 'class="divider-header"', 'class="divider-bottom"']:
        assert needle in text, needle
    assert '26px' not in text and '21px' not in text and 'body.spring' not in text
    assert 'outline: 3px solid var(--text)' not in text


def test_the_swagger_stylesheet_uses_the_system_tokens_and_rules():
    for needle in ['--nr-corner-radius: 24px', '--nr-radius-card: 24px', '--nr-focus-ring', '#f2a93b', 'transition-duration: 0.01ms',
                   'prefers-contrast: more', 'data-season="fruehling"', 'data-season="herbst"']:
        assert needle in SWAGGER_CSS, needle
    assert '26px' not in SWAGGER_CSS and '21px' not in SWAGGER_CSS
    assert 'outline: 3px solid var(--nr-text)' not in SWAGGER_CSS


def test_the_docs_pages_have_the_site_header_with_navigation_and_a_skip_link():
    for path in ('/docs', '/redoc'):
        text = page(path)
        assert 'class="nr-skip"' in text and 'src="/logo.webp"' in text and 'alt="Novaroma Logo"' in text, path
        for target in ('href="/"', 'href="/endpoints"', 'href="/docs"', 'href="/redoc"'):
            assert target in text, (path, target)
        assert 'href="/#appearance"' in text, path             # one place for the season setting: the homepage


def test_the_homepage_marks_the_appearance_block_the_other_pages_link_to():
    assert 'id="appearance"' in page('/')


def test_redoc_theme_uses_the_season_names_of_the_system():
    text = page('/redoc')
    for season in SEASONS:
        assert season + ':' in text, season


def test_the_control_page_follows_the_system_rules():
    assert '21px' not in CONTROL and '26px' not in CONTROL
    assert 'var(--corner-radius' in CONTROL and 'var(--focus-ring' in CONTROL
    assert 'outline: 3px solid var(--text)' not in CONTROL
    assert 'var(--disabled-border' in CONTROL and 'var(--disabled-ink' in CONTROL


def test_the_authorize_dialog_shows_only_username_and_password():
    # The form login ignores client_id, client_secret and the credentials location; the dialog hides them.
    for needle in ['.auth-container .scope-def', 'label[for="client_id_password"]', 'label[for="client_secret_password"]',
                   'label[for="password_type"]']:
        assert needle in SWAGGER_CSS, needle


def test_example_values_and_inline_code_are_readable_in_the_system_colours():
    assert '.swagger-ui .highlight-code .microlight span' in SWAGGER_CSS      # syntax colours made for dark backgrounds
    assert '.swagger-ui .markdown code' in SWAGGER_CSS and '.swagger-ui .renderedMarkdown code' in SWAGGER_CSS
