"""Every /v1 operation documents what it answers (success and error), and every parameter has an example.

Two kinds of checks: the OpenAPI document itself (nothing undocumented, examples valid), and contract tests that call
the real endpoints and validate the live answers against the schemas the document declares."""
import re

import pytest
from fastapi.testclient import TestClient
from jsonschema import Draft202012Validator

# Never send startup email.
import app.notifications
app.notifications.notify_startup_success = lambda: None
app.notifications.notify_startup_error = lambda error: None
from app.auth import hash_password
from app.deps import get_db
from app.main import app
from app.models import ApiConfig, RoleLimits, User
from app.security import get_current_user

client = TestClient(app, raise_server_exceptions=False)
PROBLEM = 'application/problem+json'
UPSTREAM_TAGS = {'weather', 'geo', 'telephone', 'nasa', 'library', 'email', 'pushcut', 'grade'}
BINARY_OR_XML = {'application/xml', 'image/jpeg', 'application/octet-stream', '*/*'}


def spec():
    app.openapi_schema = None
    return client.get('/openapi.json').json()


SPEC = spec()


def v1_operations():
    for path, operations in SPEC['paths'].items():
        if path.startswith('/v1/'):
            for method, operation in operations.items():
                yield method, path, operation


def success(operation):
    codes = sorted(code for code in operation['responses'] if code.startswith('2'))
    assert codes, 'no success response'
    return codes[0], operation['responses'][codes[0]]


def label(method, path):
    return f'{method.upper()} {path}'


def resolve(schema):
    if '$ref' in schema:
        return SPEC['components']['schemas'][schema['$ref'].rsplit('/', 1)[1]]
    return schema


def validator(schema):
    return Draft202012Validator({**schema, 'components': SPEC['components']})


# ---- success responses ------------------------------------------------------------------------------------------

def test_every_v1_operation_documents_its_success_answer():
    bad = []
    for method, path, operation in v1_operations():
        code, response = success(operation)
        if code == '204':
            continue
        content = response.get('content') or {}
        if not content:
            bad.append(label(method, path) + ' has no body documented')
        for media, entry in content.items():
            if not entry.get('schema'):
                bad.append(f'{label(method, path)} {media} has no schema')
    assert not bad, bad


def test_json_answers_use_named_schemas_not_anonymous_objects():
    bad = []
    for method, path, operation in v1_operations():
        code, response = success(operation)
        schema = ((response.get('content') or {}).get('application/json') or {}).get('schema')
        if schema is None:
            continue
        named = '$ref' in schema or ('items' in schema and '$ref' in schema['items'])
        if not named:
            bad.append(f'{label(method, path)}: {schema}')
    assert not bad, bad


def test_binary_and_xml_answers_say_so():
    media = {path: set((success(op)[1].get('content') or {})) for method, path, op in v1_operations()}
    assert 'application/xml' in media['/v1/telephone/entries']
    assert 'image/jpeg' in media['/v1/library/covers/{type}/{identifier}']
    assert 'application/xml' in media['/v1/library/archive/capacity']


def test_every_json_success_schema_has_an_example_that_validates():
    bad = []
    for method, path, operation in v1_operations():
        code, response = success(operation)
        schema = ((response.get('content') or {}).get('application/json') or {}).get('schema')
        if schema is None:
            continue
        target = schema['items'] if schema.get('type') == 'array' else schema
        model = resolve(target)
        examples = model.get('examples') or []
        if not examples:
            bad.append(label(method, path) + ' has no example')
            continue
        for example in examples:
            payload = [example] if schema.get('type') == 'array' else example
            errors = list(validator(schema).iter_errors(payload))
            if errors:
                bad.append(f'{label(method, path)} example is invalid: {errors[0].message}')
    assert not bad, bad


def test_examples_do_not_use_placeholders():
    text = repr([s.get('examples') for s in SPEC['components']['schemas'].values() if s.get('examples')])
    assert "'string'" not in text and 'stringstring' not in text


# ---- error answers -----------------------------------------------------------------------------------------------

def codes(operation):
    return set(operation['responses'])


def test_secured_operations_document_401_and_role_guarded_ones_403():
    bad = []
    for method, path, operation in v1_operations():
        role = operation['x-required-role']
        if role in ('public', 'device'):
            continue
        if '401' not in codes(operation):
            bad.append(label(method, path) + ' lacks 401')
        if role in ('admin', 'superAdmin', 'Root') and '403' not in codes(operation):
            bad.append(label(method, path) + ' lacks 403')
    assert not bad, bad


def test_operations_with_input_document_422_as_a_problem():
    bad = []
    for method, path, operation in v1_operations():
        takes_input = operation.get('requestBody') or [p for p in operation.get('parameters', []) if p['in'] != 'header']
        if takes_input and '422' not in codes(operation):
            bad.append(label(method, path))
            continue
        if '422' in codes(operation):
            schema = operation['responses']['422']['content'][PROBLEM]['schema']
            assert schema == {'$ref': '#/components/schemas/ValidationProblem'}, label(method, path)
    assert not bad, bad


def test_upstream_operations_document_429_502_and_503():
    bad = []
    for method, path, operation in v1_operations():
        if (operation.get('tags') or [''])[0] not in UPSTREAM_TAGS or operation['x-required-role'] == 'public':
            continue
        missing = {'429', '502', '503'} - codes(operation)
        if missing:
            bad.append(f'{label(method, path)} lacks {sorted(missing)}')
    assert not bad, bad


def test_resources_with_ids_document_404():
    for path in ('/v1/devices/{slug}', '/v1/users/{user_id}', '/v1/apis/{api_name}'):
        assert '404' in SPEC['paths'][path]['get']['responses'], path


def test_the_problem_schemas_exist_and_match_what_the_api_sends():
    schemas = SPEC['components']['schemas']
    assert set(schemas['Problem']['required']) == {'type', 'title', 'status', 'detail'}
    assert 'errors' in schemas['ValidationProblem']['properties']
    login = SPEC['paths']['/v1/auth/tokens']['post']['responses']
    assert login['401']['content'][PROBLEM]['schema'] == {'$ref': '#/components/schemas/Problem'}
    # what the API really sends validates against the schema
    bad_login = client.post('/v1/auth/tokens', json={'username': 'a'})
    assert not list(validator({'$ref': '#/components/schemas/ValidationProblem'}).iter_errors(bad_login.json()))
    missing = client.get('/v1/rate-limits/me')
    assert not list(validator({'$ref': '#/components/schemas/Problem'}).iter_errors(missing.json()))


# ---- parameter examples -------------------------------------------------------------------------------------------

def test_every_path_and_query_parameter_has_an_example_or_a_default():
    bad = []
    for method, path, operation in v1_operations():
        for parameter in operation.get('parameters', []):
            if parameter['in'] not in ('path', 'query'):
                continue
            schema = parameter.get('schema', {})
            options = [o for o in schema.get('anyOf', [])] or [schema]
            has = ('example' in parameter or 'examples' in parameter or 'default' in schema
                   or any('enum' in o or 'default' in o for o in options))
            if not has:
                bad.append(f'{label(method, path)} {parameter["in"]} {parameter["name"]}')
    assert not bad, bad


def test_parameter_examples_fit_their_type():
    for method, path, operation in v1_operations():
        for parameter in operation.get('parameters', []):
            if 'example' not in parameter:
                continue
            schema = parameter['schema']
            options = schema.get('anyOf') or [schema]
            wanted = {o.get('type') for o in options} - {'null', None}
            value = parameter['example']
            kind = {bool: 'boolean', int: 'integer', float: 'number', str: 'string'}[type(value)]
            assert kind in wanted or (kind == 'integer' and 'number' in wanted), f'{label(method, path)} {parameter["name"]}={value!r}'


# ---- contract tests: the live answers match the declared schemas ------------------------------------------------

class World:
    def __init__(self, db):
        self.db = db
        self.users, self.current = {}, None
        for name, role in [('root', 'Root'), ('admin', 'admin'), ('super', 'superAdmin'), ('alice', 'user')]:
            user = User(username=name, password_hash=hash_password('correct horse battery'), role=role, is_active=True)
            db.add(user)
            db.commit()
            db.refresh(user)
            self.users[name] = user
        db.add_all([ApiConfig(api_name='openweather', is_active=True, max_calls_per_hour=1000),
                    RoleLimits(role_name='user', max_calls_per_hour=500, is_active=True)])
        db.commit()
        app.dependency_overrides[get_db] = lambda: db
        app.dependency_overrides[get_current_user] = self._user

    def _user(self):
        return self.current

    def as_(self, name):
        self.current = self.users[name]
        return client


@pytest.fixture
def world(db):
    yield World(db)
    app.dependency_overrides.clear()


def conforms(method, template, response, status=None):
    """The response body validates against the schema the OpenAPI document declares for that status."""
    operation = SPEC['paths'][template][method]
    code = str(status or response.status_code)
    assert code in operation['responses'], f'{method} {template}: {code} is not documented'
    content = operation['responses'][code].get('content') or {}
    if response.status_code == 204 or not content:
        return
    media = response.headers['content-type'].split(';')[0]
    assert media in content, f'{method} {template}: {media} is not documented for {code}'
    errors = list(validator(content[media]['schema']).iter_errors(response.json()))
    assert not errors, f'{method} {template}: {errors[0].message} at {list(errors[0].path)}\n{response.text[:300]}'


def test_users_apis_roles_and_limits_answer_as_documented(world):
    admin = world.as_('admin')
    uid = world.users['alice'].id
    conforms('get', '/v1/users', admin.get('/v1/users'))
    conforms('get', '/v1/users/{user_id}', admin.get(f'/v1/users/{uid}'))
    created = admin.post('/v1/users', json={'username': 'carol', 'password': 'a long enough password', 'role': 'user'})
    assert created.status_code == 201
    conforms('post', '/v1/users', created)
    conforms('put', '/v1/users/{user_id}', admin.put(f'/v1/users/{created.json()["id"]}', json={'role': 'user'}))
    conforms('put', '/v1/users/{user_id}/active', admin.put(f'/v1/users/{created.json()["id"]}/active', json={'is_active': False}))
    conforms('delete', '/v1/users/{user_id}', world.as_('root').delete(f'/v1/users/{created.json()["id"]}'))
    conforms('get', '/v1/apis', admin.get('/v1/apis'))
    name = admin.get('/v1/apis').json()[0]['api_name']
    conforms('get', '/v1/apis/{api_name}', admin.get(f'/v1/apis/{name}'))
    conforms('put', '/v1/apis/{api_name}', admin.put(f'/v1/apis/{name}', json={'max_calls_per_hour': 1000}))
    conforms('get', '/v1/roles', admin.get('/v1/roles'))
    conforms('put', '/v1/roles/{role_name}', admin.put('/v1/roles/user', json={'max_calls_per_hour': 500}))
    conforms('get', '/v1/rate-limits/me', world.as_('alice').get('/v1/rate-limits/me'))
    conforms('get', '/v1/rate-limits/apis', world.as_('alice').get('/v1/rate-limits/apis'))
    conforms('get', '/v1/rate-limits', world.as_('admin').get('/v1/rate-limits'))


def test_health_answers_as_documented(world):
    conforms('get', '/v1/health', client.get('/v1/health'))
    conforms('get', '/v1/health/components', world.as_('admin').get('/v1/health/components'))


def test_the_device_endpoints_answer_as_documented(world):
    admin, super_admin = world.as_('admin'), world.as_('super')
    created = admin.post('/v1/devices', json={'slug': 'box', 'name': 'Box', 'type': 'discobox', 'expected_interval_s': 30})
    assert created.status_code == 201
    conforms('post', '/v1/devices', created)
    conforms('get', '/v1/devices', admin.get('/v1/devices'))
    conforms('get', '/v1/devices/{slug}', admin.get('/v1/devices/box'))
    conforms('patch', '/v1/devices/{slug}', super_admin.patch('/v1/devices/box', json={'name': 'Box 2', 'config': {'led': True}}))
    token = admin.post('/v1/devices/box/tokens')
    conforms('post', '/v1/devices/{slug}/tokens', token)
    uid = world.users['alice'].id
    conforms('put', '/v1/devices/{slug}/grants/{user_id}', admin.put(f'/v1/devices/box/grants/{uid}', json={'level': 'control'}))
    state = world.as_('alice').get('/v1/devices/box/state')
    conforms('get', '/v1/devices/{slug}/state', state)
    command = world.as_('alice').post('/v1/devices/box/commands', json={'action': 'start'})
    assert command.status_code == 202
    conforms('post', '/v1/devices/{slug}/commands', command)
    conforms('get', '/v1/devices/{slug}/commands/{command_id}', world.as_('alice').get(f'/v1/devices/box/commands/{command.json()["id"]}'))
    conforms('get', '/v1/devices/{slug}/commands', admin.get('/v1/devices/box/commands'))
    sync = client.post('/v1/devices/box/sync', headers={'Authorization': 'Bearer ' + token.json()['token']},
                       json={'state': {'playing': True}, 'health': 'ok', 'results': []})
    assert sync.status_code == 200
    conforms('post', '/v1/devices/{slug}/sync', sync)
    assert sync.json()['commands'][0]['action'] == 'start'
    conforms('get', '/v1/devices/{slug}/commands', admin.get('/v1/devices/box/commands'))


def test_optional_fields_stay_absent_when_the_endpoint_never_sent_them(world):
    """Documenting a response must not change it: device config is only sent to admins, and only when present."""
    world.as_('admin').post('/v1/devices', json={'slug': 'box', 'name': 'Box', 'type': 'discobox'})
    world.as_('super').patch('/v1/devices/box', json={'config': {'led': True}})
    world.as_('admin').put(f'/v1/devices/box/grants/{world.users["alice"].id}', json={'level': 'read'})
    assert 'config' not in world.as_('alice').get('/v1/devices/box').json()
    assert 'config' not in world.as_('alice').get('/v1/devices/box/state').json()
    assert world.as_('admin').get('/v1/devices/box').json()['config'] == {'led': True}


def test_the_login_schemas_are_still_there():
    assert 'LoginRequest' in SPEC['components']['schemas'] and re.fullmatch(r'/v1/.*', '/v1/auth/tokens')


def test_each_error_shows_its_own_example():
    """The shared Problem schema carries a 401 example; every other status must override it."""
    for method, path, operation in v1_operations():
        for code, response in operation['responses'].items():
            entry = (response.get('content') or {}).get(PROBLEM)
            if entry and entry['schema'] == {'$ref': '#/components/schemas/Problem'}:
                assert entry['example']['status'] == int(code), f'{label(method, path)} {code}'
                assert not list(validator({'$ref': '#/components/schemas/Problem'}).iter_errors(entry['example']))
