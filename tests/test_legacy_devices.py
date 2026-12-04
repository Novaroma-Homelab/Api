"""The unversioned /hardware, /software and /settings/hardware|software endpoints, pinned as they behave today.
They must keep working unchanged while their data moves into the device model."""
from datetime import datetime, timedelta, timezone

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

# Never send startup email.
import app.notifications
app.notifications.notify_startup_success = lambda: None
app.notifications.notify_startup_error = lambda error: None
from app.main import app
from app.deps import get_db
from app.security import get_current_user
from app.models import User

KINDS = ['hardware', 'software']
BEAT_KEYS = {'name', 'health', 'last_heartbeat', 'stale', 'details', 'is_active', 'server_enabled'}
SETTINGS_KEYS = {'name', 'health', 'is_active', 'server_enabled'}


def beat_keys(kind):
    return BEAT_KEYS | ({'config'} if kind == 'hardware' else set())


def settings_keys(kind):
    return SETTINGS_KEYS | ({'config'} if kind == 'hardware' else set())


def age_heartbeat(db, kind, name, seconds):
    """Make the last heartbeat of an entry `seconds` old."""
    from app.models import Device
    row = db.query(Device).filter_by(type=kind, name=name).one()
    row.last_seen = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(seconds=seconds)
    db.commit()


class Api:
    def __init__(self, db):
        self.db = db
        self.client = TestClient(app, raise_server_exceptions=False)
        self.users, self.current = {}, None
        for name, role in [('root', 'Root'), ('admin', 'admin'), ('sadmin', 'superAdmin'), ('alice', 'user')]:
            user = User(username=name, password_hash='x', role=role, is_active=True)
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

    def register(self, kind, name='pi', **extra):
        response = self.as_('admin').post(f'/settings/{kind}', json={'name': name, **extra})
        assert response.status_code == 200, response.text
        return response.json()

    def beat(self, kind, name='pi', who='alice', **body):
        return self.as_(who).post(f'/{kind}/{name}/heartbeat', json={'health': 'ok', **body})


@pytest.fixture
def api(db):
    yield Api(db)
    app.dependency_overrides.clear()


# ---- registering ----------------------------------------------------------------------------------------------

@pytest.mark.parametrize('kind', KINDS)
def test_register_normalizes_the_name_and_returns_the_settings_shape(api, kind):
    extra = {'config': {'ip': '10.0.0.5'}} if kind == 'hardware' else {'config': {'ignored': True}}
    body = api.register(kind, ' My_Pi Box ', **extra)
    assert set(body) == settings_keys(kind)
    assert body['name'] == 'my_pi-box' and body['health'] == 'unknown'
    assert body['is_active'] is True and body['server_enabled'] is True
    if kind == 'hardware':
        assert body['config'] == {'ip': '10.0.0.5'}


@pytest.mark.parametrize('kind', KINDS)
def test_register_rejects_bad_names_duplicates_and_plain_users(api, kind):
    api.register(kind, 'pi')
    assert api.as_('admin').post(f'/settings/{kind}', json={'name': 'PI'}).status_code == 409
    assert api.as_('admin').post(f'/settings/{kind}', json={'name': '   '}).status_code == 400
    assert api.as_('admin').post(f'/settings/{kind}', json={'name': 'pi!'}).status_code == 400
    assert api.as_('alice').post(f'/settings/{kind}', json={'name': 'other'}).status_code == 403


def test_hardware_and_software_may_share_a_name(api):
    api.register('hardware', 'pi')
    api.register('software', 'pi')
    assert api.as_('alice').get('/hardware/pi').json()['name'] == 'pi'
    assert api.as_('alice').get('/software/pi').json()['name'] == 'pi'


# ---- listing and reading --------------------------------------------------------------------------------------

@pytest.mark.parametrize('kind', KINDS)
def test_settings_list_is_admin_only_and_sorted(api, kind):
    api.register(kind, 'zeta')
    api.register(kind, 'alpha')
    assert api.as_('alice').get(f'/settings/{kind}').status_code == 403
    rows = api.as_('admin').get(f'/settings/{kind}').json()
    assert [r['name'] for r in rows] == ['alpha', 'zeta'] and set(rows[0]) == settings_keys(kind)


@pytest.mark.parametrize('kind', KINDS)
def test_any_logged_in_user_can_list_and_read(api, kind):
    api.register(kind, 'pi')
    rows = api.as_('alice').get(f'/{kind}').json()
    assert [r['name'] for r in rows] == ['pi'] and set(rows[0]) == beat_keys(kind)
    one = api.as_('alice').get(f'/{kind}/pi').json()
    assert one['health'] == 'unknown' and one['last_heartbeat'] is None and one['stale'] is True
    assert api.as_('alice').get(f'/{kind}/nope').status_code == 404
    api.current = None
    assert api.client.get(f'/{kind}').status_code == 401


# ---- heartbeat ------------------------------------------------------------------------------------------------

@pytest.mark.parametrize('kind', KINDS)
def test_heartbeat_by_any_user_records_health_details_and_time(api, kind):
    api.register(kind, 'pi')
    response = api.beat(kind, health='warning', details={'cpu': 91})
    assert response.status_code == 200
    body = response.json()
    assert set(body) == beat_keys(kind)
    assert body['health'] == 'warning' and body['details'] == {'cpu': 91} and body['stale'] is False
    assert body['last_heartbeat'] is not None
    again = api.beat(kind, health='ok').json()           # details are kept when a heartbeat omits them
    assert again['health'] == 'ok' and again['details'] == {'cpu': 91}
    assert api.beat(kind, details={'cpu': 5}).json()['details'] == {'cpu': 5}


def test_hardware_heartbeat_sets_config_only_when_it_is_sent(api):
    api.register('hardware', 'pi', config={'ip': '10.0.0.5'})
    assert api.beat('hardware').json()['config'] == {'ip': '10.0.0.5'}
    assert api.beat('hardware', config={'ip': '10.0.0.9'}).json()['config'] == {'ip': '10.0.0.9'}
    assert api.beat('hardware').json()['config'] == {'ip': '10.0.0.9'}


@pytest.mark.parametrize('kind', KINDS)
def test_heartbeat_rejects_unknown_health_and_unregistered_names(api, kind):
    api.register(kind, 'pi')
    bad = api.beat(kind, health='great')
    assert bad.status_code == 400 and 'health must be' in bad.json()['detail']
    missing = api.beat(kind, name='nope')
    assert missing.status_code == 404 and 'not registered' in missing.json()['detail']


@pytest.mark.parametrize('kind', KINDS)
def test_stale_after_five_minutes_without_a_heartbeat(api, kind):
    api.register(kind, 'pi')
    api.beat(kind)
    assert api.as_('alice').get(f'/{kind}/pi').json()['stale'] is False
    age_heartbeat(api.db, kind, 'pi', 299)
    assert api.as_('alice').get(f'/{kind}/pi').json()['stale'] is False
    age_heartbeat(api.db, kind, 'pi', 301)
    assert api.as_('alice').get(f'/{kind}/pi').json()['stale'] is True


# ---- kill switches --------------------------------------------------------------------------------------------

@pytest.mark.parametrize('kind', KINDS)
def test_server_side_block_answers_503_for_read_and_heartbeat_but_not_for_the_list(api, kind):
    api.register(kind, 'pi')
    assert api.as_('sadmin').put(f'/settings/{kind}/pi', json={'server_enabled': False}).status_code == 200
    assert api.as_('alice').get(f'/{kind}/pi').status_code == 503
    blocked = api.beat(kind)
    assert blocked.status_code == 503 and 'disabled server-side' in blocked.json()['detail']
    assert [r['name'] for r in api.as_('alice').get(f'/{kind}').json()] == ['pi']


@pytest.mark.parametrize('kind', KINDS)
def test_device_side_signal_is_returned_to_the_device_in_its_heartbeat(api, kind):
    api.register(kind, 'pi')
    api.as_('sadmin').put(f'/settings/{kind}/pi', json={'is_active': False})
    body = api.beat(kind).json()
    assert body['is_active'] is False and body['server_enabled'] is True


# ---- changing and removing ------------------------------------------------------------------------------------

@pytest.mark.parametrize('kind', KINDS)
def test_update_needs_a_super_admin_and_changes_only_what_is_sent(api, kind):
    api.register(kind, 'pi')
    assert api.as_('admin').put(f'/settings/{kind}/pi', json={'is_active': False}).status_code == 403
    assert api.as_('sadmin').put(f'/settings/{kind}/nope', json={'is_active': False}).status_code == 404
    body = api.as_('sadmin').put(f'/settings/{kind}/pi', json={'is_active': False}).json()
    assert set(body) == settings_keys(kind) and body['is_active'] is False and body['server_enabled'] is True
    body = api.as_('root').put(f'/settings/{kind}/pi', json={'server_enabled': False}).json()
    assert body['is_active'] is False and body['server_enabled'] is False


def test_hardware_config_is_replaced_by_an_update_and_software_ignores_it(api):
    api.register('hardware', 'pi', config={'a': 1})
    assert api.as_('sadmin').put('/settings/hardware/pi', json={'config': {'b': 2}}).json()['config'] == {'b': 2}
    api.register('software', 'svc')
    assert 'config' not in api.as_('sadmin').put('/settings/software/svc', json={'config': {'b': 2}}).json()


@pytest.mark.parametrize('kind', KINDS)
def test_delete_needs_a_super_admin(api, kind):
    api.register(kind, 'pi')
    assert api.as_('admin').delete(f'/settings/{kind}/pi').status_code == 403
    assert api.as_('sadmin').delete(f'/settings/{kind}/nope').status_code == 404
    response = api.as_('sadmin').delete(f'/settings/{kind}/pi')
    assert response.status_code == 200 and 'removed' in response.json()['message']
    assert api.as_('alice').get(f'/{kind}/pi').status_code == 404
    assert api.as_('admin').get(f'/settings/{kind}').json() == []


# ---- the old endpoints and /v1/devices see the same data ------------------------------------------------------

@pytest.mark.parametrize('kind', KINDS)
def test_registered_entries_are_devices_that_can_adopt_a_token(api, kind):
    api.register(kind, 'my_pi')
    listed = api.as_('admin').get('/v1/devices', params={'type': kind}).json()
    assert [d['slug'] for d in listed] == ['my-pi'] and listed[0]['name'] == 'my_pi'
    token = api.as_('admin').post('/v1/devices/my-pi/token').json()['token']
    sync = api.client.post('/v1/devices/my-pi/sync', json={'health': 'warning', 'state': {'cpu': 9}},
                           headers={'Authorization': f'Bearer {token}'})
    assert sync.status_code == 200
    legacy = api.as_('alice').get(f'/{kind}/my_pi').json()
    assert legacy['health'] == 'warning' and legacy['details'] == {'cpu': 9}
    assert legacy['stale'] is False and legacy['last_heartbeat']


@pytest.mark.parametrize('kind', KINDS)
def test_an_old_style_heartbeat_shows_up_in_the_device_state(api, kind):
    api.register(kind, 'pi')
    api.beat(kind, health='error', details={'x': 1})
    state = api.as_('admin').get('/v1/devices/pi/state').json()
    assert state['health'] == 'error' and state['state'] == {'x': 1} and state['online'] is True


def test_old_paths_point_at_the_devices_endpoint_as_their_successor(api):
    for path in ('/hardware', '/software', '/settings/hardware', '/settings/software'):
        response = api.as_('admin').get(path)
        assert response.headers['link'] == '</v1/devices>; rel="successor-version"', path
        assert response.headers['deprecation']
    assert api.as_('admin').get('/settings/users').headers['link'] == '</v1/settings>; rel="successor-version"'
