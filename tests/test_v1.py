from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

# Never send startup email.
import app.notifications
app.notifications.notify_startup_success = lambda: None
app.notifications.notify_startup_error = lambda error: None
from app.main import app
from app.errors import install_error_handlers

client = TestClient(app, raise_server_exceptions=False)


def test_health_exists_at_both_paths_and_is_not_deprecated():
    legacy = client.get('/health')
    assert legacy.status_code == 200 and legacy.json() == {'ok': True}
    assert 'deprecation' not in legacy.headers
    v1 = client.get('/v1/health')
    assert v1.status_code == 200 and v1.json() == {'status': 'ok'}
    assert 'deprecation' not in v1.headers


def test_legacy_paths_are_marked_deprecated_with_successor_link():
    response = client.get('/weather', params={'city': 'x'})
    assert response.status_code in (401, 403)
    assert response.headers['deprecation'] == '@1796342400'
    assert response.headers['link'] == '</v1/weather/current>; rel="successor-version"'
    assert 'deprecation' not in client.get('/v1/weather/current', params={'city': 'x'}).headers


def test_v1_errors_are_problem_details():
    response = client.get('/v1/weather/current', params={'city': 'x'})
    assert response.status_code in (401, 403)
    assert response.headers['content-type'].startswith('application/problem+json')
    body = response.json()
    assert body['type'] == 'about:blank'
    assert body['status'] == response.status_code
    assert isinstance(body['title'], str) and isinstance(body['detail'], str)


def test_legacy_errors_keep_their_old_body():
    response = client.get('/weather', params={'city': 'x'})
    assert response.headers['content-type'].startswith('application/json')
    assert set(response.json()) == {'detail'}
    assert client.get('/nope').json() == {'detail': 'Not Found'}


def test_unknown_v1_path_is_problem_404():
    response = client.get('/v1/nope')
    assert response.status_code == 404
    assert response.headers['content-type'].startswith('application/problem+json')
    assert response.json()['title'] == 'Not Found'


def test_validation_errors_never_echo_input():
    v1 = client.post('/v1/auth/tokens', json=['secret-canary'])
    assert v1.status_code == 422
    assert v1.headers['content-type'].startswith('application/problem+json')
    assert v1.json()['errors'][0]['msg'] == 'Invalid request value'
    legacy = client.post('/auth/login', json=['secret-canary'])
    assert legacy.status_code == 422
    assert isinstance(legacy.json()['detail'], list)
    assert 'secret-canary' not in v1.text + legacy.text


def test_problem_responses_keep_exception_headers():
    small = FastAPI()
    install_error_handlers(small)

    @small.get('/v1/limited')
    def limited():
        raise HTTPException(429, 'Too many requests', headers={'Retry-After': '5'})

    response = TestClient(small).get('/v1/limited')
    assert response.status_code == 429
    assert response.headers['retry-after'] == '5'
    assert response.json()['detail'] == 'Too many requests'


def test_openapi_marks_only_legacy_operations_deprecated():
    paths = app.openapi()['paths']
    assert paths['/weather']['get'].get('deprecated') is True
    assert paths['/auth/login']['post'].get('deprecated') is True
    assert not paths['/v1/weather/current']['get'].get('deprecated')
    assert not paths['/v1/auth/tokens']['post'].get('deprecated')
    assert not paths['/health']['get'].get('deprecated')
