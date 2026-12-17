"""Login has Pydantic schemas, and Swagger UI's Authorize button is a username/password form (OAuth2 password flow)
that fetches the Bearer token and applies it in one step."""
import pytest
from fastapi.testclient import TestClient

# Never send startup email.
import app.notifications
app.notifications.notify_startup_success = lambda: None
app.notifications.notify_startup_error = lambda error: None
from app.auth import hash_password
from app.deps import get_db
from app.main import app
from app.models import User

client = TestClient(app, raise_server_exceptions=False)
PASSWORD = 'correct horse battery'
FORM_PATH = '/v1/auth/oauth2/tokens'


def spec():
    app.openapi_schema = None
    return client.get('/openapi.json').json()


@pytest.fixture
def account(db):
    db.add(User(username='alice', password_hash=hash_password(PASSWORD), role='user', is_active=True))
    db.commit()
    app.dependency_overrides[get_db] = lambda: db
    yield db
    app.dependency_overrides.clear()


# ---- schemas -----------------------------------------------------------------------------------------------------

@pytest.mark.parametrize('path,status', [('/v1/auth/tokens', '201'), ('/auth/login', '200')])
def test_login_has_a_request_and_a_response_schema(path, status):
    operation = spec()['paths'][path]['post']
    assert operation['requestBody']['content']['application/json']['schema'] == {'$ref': '#/components/schemas/LoginRequest'}
    ok = operation['responses'][status]['content']['application/json']['schema']
    assert ok == {'$ref': '#/components/schemas/TokenResponse'}


def test_the_login_schemas_describe_every_field():
    schemas = spec()['components']['schemas']
    login = schemas['LoginRequest']
    assert set(login['required']) == {'username', 'password'}
    assert login['properties']['username']['maxLength'] == 50 and login['properties']['username']['minLength'] == 1
    assert login['properties']['password'].get('writeOnly') is True or login['properties']['password'].get('format') == 'password'
    assert all(login['properties'][name].get('description') for name in ('username', 'password'))
    token = schemas['TokenResponse']
    assert set(token['required']) == {'access_token', 'token_type'} and token['properties']['token_type']['const'] == 'bearer'
    assert token['properties']['access_token']['description']


def test_the_example_never_holds_a_real_looking_password():
    example = spec()['components']['schemas']['LoginRequest']['examples'][0]
    assert example == {'username': 'alice', 'password': 'YOUR_PASSWORD'}


def test_login_documents_its_failures():
    responses = spec()['paths']['/v1/auth/tokens']['post']['responses']
    for status in ('401', '422', '429'):
        assert responses[status]['description'], status


@pytest.mark.parametrize('payload', [{'username': [], 'password': 'secret-canary'}, {'username': 'a', 'password': {}},
                                     {'username': 'a', 'password': 'x' * 16385}, {'username': 'a' * 51, 'password': 'secret-canary'},
                                     {'username': '', 'password': 'secret-canary'}, {'username': 'a'}])
@pytest.mark.parametrize('path', ['/v1/auth/tokens', '/auth/login'])
def test_malformed_login_is_a_validation_error_that_never_echoes_input(path, payload):
    response = client.post(path, json=payload)
    assert response.status_code == 422
    assert 'secret-canary' not in response.text


def test_login_still_works_with_json(account):
    for path, status in (('/v1/auth/tokens', 201), ('/auth/login', 200)):
        response = client.post(path, json={'username': 'alice', 'password': PASSWORD})
        assert response.status_code == status
        assert set(response.json()) == {'access_token', 'token_type'} and response.json()['token_type'] == 'bearer'


# ---- the Authorize form ------------------------------------------------------------------------------------------

def test_swagger_gets_a_password_flow_instead_of_a_paste_a_token_box():
    schemes = spec()['components']['securitySchemes']
    assert len(schemes) == 1
    scheme = next(iter(schemes.values()))
    assert scheme['type'] == 'oauth2'
    assert scheme['flows']['password']['tokenUrl'] == FORM_PATH
    assert 'Bearer' not in {s.get('scheme') for s in schemes.values()}


def test_protected_operations_require_the_scheme_and_public_ones_do_not():
    paths = spec()['paths']
    name = next(iter(spec()['components']['securitySchemes']))
    assert paths['/v1/rate-limits/me']['get']['security'] == [{name: []}]
    assert 'security' not in paths['/v1/auth/tokens']['post'] and 'security' not in paths[FORM_PATH]['post']
    assert 'security' not in paths['/v1/health']['get']


def test_the_form_endpoint_is_public_and_returns_the_same_schema():
    operation = spec()['paths'][FORM_PATH]['post']
    assert operation['requestBody']['content']['application/x-www-form-urlencoded']
    assert operation['responses']['200']['content']['application/json']['schema'] == {'$ref': '#/components/schemas/TokenResponse'}
    assert operation['x-required-role'] == 'public' and not operation.get('deprecated')


def test_the_form_returns_a_token_that_works_on_a_protected_endpoint(account):
    response = client.post(FORM_PATH, data={'grant_type': 'password', 'username': 'alice', 'password': PASSWORD})
    assert response.status_code == 200
    body = response.json()
    assert set(body) == {'access_token', 'token_type'} and body['token_type'] == 'bearer'
    me = client.get('/v1/rate-limits/me', headers={'Authorization': 'Bearer ' + body['access_token']})
    assert me.status_code == 200


def test_the_form_works_without_a_grant_type_like_curl_users_expect(account):
    assert client.post(FORM_PATH, data={'username': 'alice', 'password': PASSWORD}).status_code == 200


def test_the_form_rejects_bad_credentials_without_telling_which_part(account):
    for data in ({'username': 'alice', 'password': 'wrong'}, {'username': 'nobody', 'password': PASSWORD}):
        response = client.post(FORM_PATH, data=data)
        assert response.status_code == 401 and response.json()['detail'] == 'Bad credentials'
        assert 'wrong' not in response.text
        assert response.headers['content-type'].startswith('application/problem+json')


def test_the_form_shares_the_login_attempt_budget(account):
    for _ in range(10):
        assert client.post(FORM_PATH, data={'username': 'alice', 'password': 'bad'}).status_code == 401
    assert client.post(FORM_PATH, data={'username': 'alice', 'password': 'bad'}).status_code == 429
    # the JSON login counts against the same account
    assert client.post('/v1/auth/tokens', json={'username': 'alice', 'password': PASSWORD}).status_code == 429


def test_the_form_rejects_a_missing_field_and_an_oversized_password(account):
    assert client.post(FORM_PATH, data={'username': 'alice'}).status_code == 422
    response = client.post(FORM_PATH, data={'username': 'alice', 'password': 'x' * 16385})
    assert response.status_code == 422 and 'xxxx' not in response.text


def test_a_missing_token_is_a_401_that_names_the_scheme():
    response = client.get('/v1/rate-limits/me')
    assert response.status_code == 401
    assert response.headers['www-authenticate'].lower() == 'bearer'


def test_a_garbage_token_is_a_401():
    assert client.get('/v1/rate-limits/me', headers={'Authorization': 'Bearer nope'}).status_code == 401
    assert client.get('/v1/rate-limits/me', headers={'Authorization': 'Basic abc'}).status_code == 401


def test_the_openapi_30_export_keeps_the_password_flow():
    exported = client.get('/openapi-3.0.json').json()
    scheme = next(iter(exported['components']['securitySchemes'].values()))
    assert scheme['type'] == 'oauth2' and scheme['flows']['password']['tokenUrl'] == FORM_PATH
    assert exported['components']['schemas']['LoginRequest']['properties']['username']['maxLength'] == 50
    assert exported['components']['schemas']['TokenResponse']['properties']['token_type']['enum'] == ['bearer']   # const is 3.1 only


def test_the_endpoint_page_and_docs_name_the_form_endpoint():
    assert FORM_PATH in spec()['paths']
