"""The /v1 resource names: nouns, plural collections, kebab-case, no verbs in paths. Everything that was renamed is
listed here, and the lint at the bottom keeps new endpoints to the same rules."""
import re

import httpx
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

# Never send startup email.
import app.notifications
app.notifications.notify_startup_success = lambda: None
app.notifications.notify_startup_error = lambda error: None
from app.main import app
from app.auth import hash_password
from app.deps import get_db
from app.models import User
from app.security import get_current_user


def operations(prefix=''):
    app.openapi_schema = None
    return {(method, path) for path, ops in app.openapi()['paths'].items() if path.startswith(prefix) for method in ops}


V1 = operations('/v1/')

RENAMED = [
    ('post', '/v1/auth/tokens'),
    ('get', '/v1/users'), ('post', '/v1/users'), ('get', '/v1/users/{user_id}'), ('put', '/v1/users/{user_id}'),
    ('delete', '/v1/users/{user_id}'), ('put', '/v1/users/{user_id}/active'),
    ('get', '/v1/apis'), ('get', '/v1/apis/{api_name}'), ('put', '/v1/apis/{api_name}'),
    ('get', '/v1/roles'), ('put', '/v1/roles/{role_name}'),
    ('get', '/v1/rate-limits'), ('get', '/v1/rate-limits/me'), ('get', '/v1/rate-limits/apis'),
    ('get', '/v1/weather/current'), ('get', '/v1/weather/forecasts/hourly'), ('get', '/v1/weather/forecasts/daily'),
    ('get', '/v1/locations'), ('get', '/v1/locations/by-ip'),
    ('get', '/v1/telephone/entries'),
    ('get', '/v1/nasa/apod'), ('get', '/v1/nasa/epic/{collection}/images'), ('get', '/v1/nasa/epic/{collection}/dates'),
    ('post', '/v1/emails'), ('post', '/v1/emails/to-users'),
    ('get', '/v1/pushcut/devices'), ('post', '/v1/pushcut/executions'),
    ('post', '/v1/pushcut/notifications/{notificationName}/deliveries'),
    ('post', '/v1/devices/{slug}/tokens'), ('delete', '/v1/devices/{slug}/tokens'),
    ('post', '/v1/devices/{slug}/sync'), ('get', '/v1/library/search'), ('get', '/v1/grade/user'), ('get', '/v1/health'),
]

GONE = [
    ('post', '/v1/auth/login'), ('get', '/v1/settings/users'), ('get', '/v1/settings/apis'), ('get', '/v1/settings/roles'),
    ('post', '/v1/users/{user_id}/enable'), ('post', '/v1/users/{user_id}/disable'), ('get', '/v1/rate-limits/all'),
    ('get', '/v1/weather'), ('get', '/v1/weather/forecast/hourly'), ('get', '/v1/geo/geocode'), ('get', '/v1/geo/ip'),
    ('get', '/v1/telephone/search'), ('get', '/v1/nasa/epic/{collection}'), ('get', '/v1/nasa/epic/{collection}/available'),
    ('post', '/v1/email/send'), ('post', '/v1/email/send-simple'), ('post', '/v1/pushcut/execute'),
    ('post', '/v1/pushcut/notifications/{notificationName}'), ('post', '/v1/devices/{slug}/token'),
]

CREATED = [('post', '/v1/auth/tokens'), ('post', '/v1/users'), ('post', '/v1/emails'), ('post', '/v1/emails/to-users'),
           ('post', '/v1/pushcut/subscriptions'), ('post', '/v1/devices/{slug}/tokens')]


@pytest.mark.parametrize('method,path', RENAMED)
def test_renamed_operations_exist(method, path):
    assert (method, path) in V1


@pytest.mark.parametrize('method,path', GONE)
def test_old_v1_names_are_gone(method, path):
    assert (method, path) not in V1


@pytest.mark.parametrize('method,path', CREATED)
def test_creating_operations_answer_201(method, path):
    responses = app.openapi()['paths'][path][method]['responses']
    assert '201' in responses and '200' not in responses


def test_unversioned_paths_keep_their_names_and_status_codes():
    app.openapi_schema = None
    paths = app.openapi()['paths']
    for method, path in [('post', '/auth/login'), ('post', '/email/send'), ('get', '/weather'), ('get', '/geo/geocode'),
                         ('get', '/settings/users'), ('get', '/rate-limits/all'), ('post', '/pushcut/execute')]:
        assert method in paths[path] and paths[path][method].get('deprecated') is True
    assert '200' in paths['/auth/login']['post']['responses'] and '201' not in paths['/auth/login']['post']['responses']


def test_every_unversioned_operation_has_a_v1_counterpart():
    from app.routes.v1 import v1_path
    app.openapi_schema = None
    ignore_prefixes = ('/v1/', '/hardware', '/software', '/settings/hardware', '/settings/software')
    ignore = {'/', '/docs', '/redoc', '/openapi.json', '/logo.webp', '/robots.txt', '/sitemap.xml', '/health'}
    checked = 0
    for path, ops in app.openapi()['paths'].items():
        if path in ignore or path.startswith(ignore_prefixes):
            continue
        for method in ops:
            if method == 'post' and path.endswith(('/enable', '/disable')):
                expected = ('put', '/v1/users/{user_id}/active')
            else:
                expected = (method, '/v1' + v1_path(path))
            assert expected in V1, f'{method} {path} has no counterpart {expected}'
            checked += 1
    assert checked > 50


# ---- the naming rules ------------------------------------------------------------------------------------------

NOT_NOUNS = {'login', 'logout', 'send', 'send-simple', 'execute', 'geocode', 'enable', 'disable', 'available',
             'all', 'get', 'list', 'create', 'update', 'delete', 'set', 'add', 'remove'}
ACCEPTED_ACTION_SEGMENTS = {'sync', 'search'}   # the device protocol endpoint and search endpoints keep their names


def test_v1_paths_are_lowercase_kebab_case_without_verbs():
    for method, path in sorted(V1):
        for segment in path.split('/')[2:]:
            if segment.startswith('{'):
                continue
            assert re.fullmatch(r'[a-z0-9]+(-[a-z0-9]+)*', segment), f'{path}: {segment!r} is not kebab-case'
            assert segment not in NOT_NOUNS or segment in ACCEPTED_ACTION_SEGMENTS, f'{path}: {segment!r} is not a noun'


# ---- behaviour behind the new names ---------------------------------------------------------------------------

class World:
    def __init__(self, db):
        self.db = db
        self.client = TestClient(app, raise_server_exceptions=False)
        self.users, self.current = {}, None
        for name, role in [('root', 'Root'), ('admin', 'admin'), ('alice', 'user')]:
            user = User(username=name, password_hash=hash_password('correct horse battery'), role=role, is_active=True)
            db.add(user)
            db.commit()
            db.refresh(user)
            self.users[name] = user
        app.dependency_overrides[get_db] = lambda: db
        app.dependency_overrides[get_current_user] = self._user

    def _user(self):
        if self.current is None:
            raise HTTPException(status_code=401, detail='Not authenticated')
        return self.current

    def as_(self, name):
        self.current = self.users[name]
        return self.client

    def uid(self, name):
        return self.users[name].id


@pytest.fixture
def world(db):
    yield World(db)
    app.dependency_overrides.clear()


def test_login_creates_a_token_and_the_old_login_still_works(world):
    body = {'username': 'alice', 'password': 'correct horse battery'}
    created = world.client.post('/v1/auth/tokens', json=body)
    assert created.status_code == 201 and created.json()['token_type'] == 'bearer' and created.json()['access_token']
    assert world.client.post('/v1/auth/tokens', json={**body, 'password': 'wrong'}).status_code == 401
    assert world.client.post('/auth/login', json=body).status_code == 200


def test_users_collection_creates_with_201_and_the_old_path_still_answers_200(world):
    payload = {'username': 'carol', 'password': 'a long enough password', 'role': 'user'}
    assert world.as_('admin').post('/v1/users', json=payload).status_code == 201
    legacy = world.as_('admin').post('/settings/users', json={**payload, 'username': 'dave'})
    assert legacy.status_code == 200
    names = [u['username'] for u in world.as_('admin').get('/v1/users').json()]
    assert 'carol' in names and 'dave' in names
    assert world.as_('alice').get('/v1/users').status_code == 403


def test_a_user_is_switched_on_and_off_with_put_active(world):
    uid = world.uid('alice')
    off = world.as_('admin').put(f'/v1/users/{uid}/active', json={'is_active': False})
    assert off.status_code == 200 and off.json()['is_active'] is False
    assert world.as_('admin').put(f'/v1/users/{uid}/active', json={'is_active': True}).json()['is_active'] is True
    assert world.as_('admin').put(f'/v1/users/{world.uid("admin")}/active', json={'is_active': False}).status_code == 400
    assert world.as_('admin').put('/v1/users/9999/active', json={'is_active': False}).status_code == 404
    assert world.as_('admin').put(f'/v1/users/{world.uid("root")}/active', json={'is_active': False}).status_code == 403
    assert world.as_('alice').put(f'/v1/users/{uid}/active', json={'is_active': False}).status_code == 403
    assert world.as_('admin').put(f'/v1/users/{uid}/active', json={'is_active': 'maybe'}).status_code == 422


def test_rate_limits_collection_is_the_admin_overview(world):
    assert world.as_('alice').get('/v1/rate-limits').status_code == 403
    assert world.as_('admin').get('/v1/rate-limits').status_code == 200


def test_weather_current_reaches_the_same_handler_as_the_old_path(world, monkeypatch):
    from app.rate_limit import check_user_rate_limit
    from app.routes.weather import check_openweather_limit
    app.dependency_overrides[check_user_rate_limit] = lambda: None
    app.dependency_overrides[check_openweather_limit] = lambda: None
    original = httpx.AsyncClient
    handler = lambda request: httpx.Response(200, json={'name': 'Zurich', 'asked': request.url.params['q']})
    monkeypatch.setattr(httpx, 'AsyncClient', lambda **kw: original(transport=httpx.MockTransport(handler), **kw))
    for path in ('/v1/weather/current', '/weather'):
        answer = world.as_('alice').get(path, params={'city': 'Zurich'})
        assert answer.status_code == 200 and answer.json() == {'name': 'Zurich', 'asked': 'Zurich'}
