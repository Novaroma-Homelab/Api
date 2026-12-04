import hashlib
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
from app.models import Device, DeviceCommand, User


def utcnow():
    return datetime.now(timezone.utc).replace(tzinfo=None)


class Api:
    """Test client whose logged-in user can be switched; device calls use their own bearer token."""

    def __init__(self, db):
        self.db = db
        self.client = TestClient(app, raise_server_exceptions=False)
        self.users = {}
        self.current = None
        for name, role in [('root', 'Root'), ('admin', 'admin'), ('sadmin', 'superAdmin'), ('alice', 'user'), ('bob', 'user')]:
            user = User(username=name, password_hash='x', role=role, is_active=True)
            db.add(user)
            db.commit()
            db.refresh(user)
            self.users[name] = user
        app.dependency_overrides[get_db] = lambda: db
        app.dependency_overrides[get_current_user] = self._logged_in_user

    def _logged_in_user(self):
        if self.current is None:
            raise HTTPException(status_code=401, detail="Not authenticated")
        return self.current

    def as_(self, name):
        self.current = self.users[name]
        return self.client

    def uid(self, name):
        return self.users[name].id

    def sync(self, slug, token, body=None):
        headers = {'Authorization': f'Bearer {token}'} if token else {}
        return self.client.post(f'/v1/devices/{slug}/sync', json=body if body is not None else {}, headers=headers)

    def make_device(self, slug='discobox', type_='discobox', interval=30):
        created = self.as_('admin').post('/v1/devices', json={'slug': slug, 'name': slug.title(), 'type': type_,
                                                              'expected_interval_s': interval})
        assert created.status_code == 201, created.text
        issued = self.as_('admin').post(f'/v1/devices/{slug}/tokens')
        assert issued.status_code == 201, issued.text
        return issued.json()['token']

    def grant(self, slug, user, level):
        response = self.as_('admin').put(f'/v1/devices/{slug}/grants/{self.uid(user)}', json={'level': level})
        assert response.status_code == 200, response.text


@pytest.fixture
def api(db):
    yield Api(db)
    app.dependency_overrides.clear()


# ---- registry -------------------------------------------------------------

def test_admin_creates_device_and_response_has_no_token(api):
    response = api.as_('admin').post('/v1/devices', json={'slug': 'discobox', 'name': 'Discobox', 'type': 'discobox'})
    assert response.status_code == 201
    body = response.json()
    assert body['slug'] == 'discobox' and body['type'] == 'discobox' and body['is_active'] is True
    assert 'token' not in body and 'token_hash' not in body


def test_create_device_rejects_duplicates_bad_slugs_and_unknown_types(api):
    api.make_device()
    assert api.as_('admin').post('/v1/devices', json={'slug': 'discobox', 'name': 'x', 'type': 'discobox'}).status_code == 409
    assert api.as_('admin').post('/v1/devices', json={'slug': 'Bad Slug', 'name': 'x', 'type': 'discobox'}).status_code == 422
    assert api.as_('admin').post('/v1/devices', json={'slug': 'box2', 'name': 'x', 'type': 'nope'}).status_code == 422


def test_plain_user_cannot_register_devices_or_issue_tokens(api):
    api.make_device()
    assert api.as_('alice').post('/v1/devices', json={'slug': 'b', 'name': 'b', 'type': 'generic'}).status_code == 403
    assert api.as_('alice').post('/v1/devices/discobox/tokens').status_code == 403


def test_devices_exist_only_under_v1(api):
    assert api.as_('admin').get('/devices').status_code == 404


# ---- tokens ---------------------------------------------------------------

def test_token_is_stored_hashed_and_rotation_revokes_the_old_one(api):
    old = api.make_device()
    device = api.db.query(Device).filter_by(slug='discobox').one()
    assert old.startswith('dvc_') and device.token_hash == hashlib.sha256(old.encode()).hexdigest()
    assert old not in device.token_hash
    new = api.as_('admin').post('/v1/devices/discobox/tokens').json()['token']
    assert new != old
    assert api.sync('discobox', old).status_code == 401
    assert api.sync('discobox', new).status_code == 200


def test_revoked_token_stops_working(api):
    token = api.make_device()
    assert api.as_('admin').delete('/v1/devices/discobox/tokens').status_code == 204
    assert api.sync('discobox', token).status_code == 401


def test_sync_rejects_missing_wrong_and_foreign_tokens(api):
    token = api.make_device('discobox')
    other = api.make_device('killerbox', 'generic')
    assert api.sync('discobox', None).status_code == 401
    assert api.sync('discobox', 'dvc_wrong').status_code == 401
    assert api.sync('discobox', other).status_code == 401
    assert api.sync('nosuchdevice', token).status_code == 401
    assert api.sync('discobox', token).status_code == 200


def test_inactive_device_cannot_sync_or_take_commands(api):
    token = api.make_device()
    api.grant('discobox', 'alice', 'control')
    assert api.as_('sadmin').patch('/v1/devices/discobox', json={'is_active': False}).status_code == 200
    assert api.sync('discobox', token).status_code == 403
    assert api.as_('alice').post('/v1/devices/discobox/commands', json={'action': 'next'}).status_code == 409


# ---- state ----------------------------------------------------------------

def test_sync_records_state_and_user_with_read_grant_sees_it(api):
    token = api.make_device()
    api.grant('discobox', 'alice', 'read')
    assert api.sync('discobox', token, {'state': {'running': True, 'volume': 8}}).status_code == 200
    body = api.as_('alice').get('/v1/devices/discobox/state').json()
    assert body['online'] is True and body['state'] == {'running': True, 'volume': 8}
    assert body['age_s'] < 5


def test_state_is_offline_after_three_missed_intervals(api):
    token = api.make_device(interval=30)
    api.sync('discobox', token, {'state': {}})
    device = api.db.query(Device).filter_by(slug='discobox').one()
    device.last_seen = utcnow() - timedelta(seconds=200)
    api.db.commit()
    assert api.as_('admin').get('/v1/devices/discobox/state').json()['online'] is False


def test_oversized_state_is_rejected(api):
    token = api.make_device()
    assert api.sync('discobox', token, {'state': {'blob': 'x' * 5000}}).status_code == 413


# ---- permissions ----------------------------------------------------------

def test_permissions_read_control_and_admin_override(api):
    api.make_device()
    assert api.as_('alice').get('/v1/devices/discobox/state').status_code == 403
    api.grant('discobox', 'alice', 'read')
    assert api.as_('alice').get('/v1/devices/discobox/state').status_code == 200
    assert api.as_('alice').post('/v1/devices/discobox/commands', json={'action': 'next'}).status_code == 403
    api.grant('discobox', 'alice', 'control')
    assert api.as_('alice').post('/v1/devices/discobox/commands', json={'action': 'next'}).status_code == 202
    assert api.as_('bob').post('/v1/devices/discobox/commands', json={'action': 'next'}).status_code == 403
    assert api.as_('admin').post('/v1/devices/discobox/commands', json={'action': 'next'}).status_code == 202


def test_listing_shows_only_devices_the_user_may_read(api):
    api.make_device('discobox')
    api.make_device('killerbox', 'generic')
    api.grant('discobox', 'alice', 'read')
    assert [d['slug'] for d in api.as_('alice').get('/v1/devices').json()] == ['discobox']
    assert sorted(d['slug'] for d in api.as_('admin').get('/v1/devices').json()) == ['discobox', 'killerbox']
    assert api.as_('bob').get('/v1/devices').json() == []


def test_grants_can_be_removed_and_only_admins_manage_them(api):
    api.make_device()
    api.grant('discobox', 'alice', 'control')
    api.grant('discobox', 'alice', 'none')
    assert api.as_('alice').get('/v1/devices/discobox/state').status_code == 403
    assert api.as_('alice').put(f"/v1/devices/discobox/grants/{api.uid('bob')}", json={'level': 'read'}).status_code == 403
    assert api.as_('admin').put('/v1/devices/discobox/grants/9999', json={'level': 'read'}).status_code == 404
    assert api.as_('admin').put(f"/v1/devices/discobox/grants/{api.uid('bob')}", json={'level': 'bogus'}).status_code == 422


# ---- commands -------------------------------------------------------------

def test_command_is_validated_against_the_device_type(api):
    api.make_device()
    api.make_device('killerbox', 'generic')
    assert api.as_('admin').post('/v1/devices/discobox/commands', json={'action': 'explode'}).status_code == 422
    assert api.as_('admin').post('/v1/devices/killerbox/commands', json={'action': 'next'}).status_code == 422


def test_console_is_root_only_and_validated(api):
    api.make_device()
    console = {'action': 'console', 'params': {'line': 'lights strip -c red'}}
    assert api.as_('admin').post('/v1/devices/discobox/commands', json=console).status_code == 403
    assert api.as_('root').post('/v1/devices/discobox/commands', json=console).status_code == 202
    bad = {'action': 'console', 'params': {'line': 'x\r\nrelay on'}}
    assert api.as_('root').post('/v1/devices/discobox/commands', json=bad).status_code == 422
    assert api.as_('root').post('/v1/devices/discobox/commands', json={'action': 'console', 'params': {'line': 'x' * 200}}).status_code == 422


def test_queue_is_limited(api):
    api.make_device()
    for _ in range(5):
        assert api.as_('admin').post('/v1/devices/discobox/commands', json={'action': 'next'}).status_code == 202
    assert api.as_('admin').post('/v1/devices/discobox/commands', json={'action': 'next'}).status_code == 429


def test_command_is_delivered_once_and_result_is_recorded(api):
    token = api.make_device()
    queued = api.as_('admin').post('/v1/devices/discobox/commands', json={'action': 'louder'})
    assert queued.status_code == 202
    cmd_id = queued.json()['id']
    assert queued.json()['status'] == 'pending'
    first = api.sync('discobox', token).json()
    assert first['commands'] == [{'id': cmd_id, 'action': 'louder'}]
    assert api.sync('discobox', token).json()['commands'] == []
    assert api.as_('admin').get(f'/v1/devices/discobox/commands/{cmd_id}').json()['status'] == 'delivered'
    api.sync('discobox', token, {'results': [{'id': cmd_id, 'ok': True}]})
    assert api.as_('admin').get(f'/v1/devices/discobox/commands/{cmd_id}').json()['status'] == 'done'


def test_failed_result_and_foreign_results(api):
    token = api.make_device('discobox')
    other = api.make_device('killerbox', 'generic')
    cmd_id = api.as_('admin').post('/v1/devices/discobox/commands', json={'action': 'next'}).json()['id']
    api.sync('discobox', token)
    api.sync('killerbox', other, {'results': [{'id': cmd_id, 'ok': True}]})
    assert api.as_('admin').get(f'/v1/devices/discobox/commands/{cmd_id}').json()['status'] == 'delivered'
    api.sync('discobox', token, {'results': [{'id': cmd_id, 'ok': False, 'message': 'busy'}]})
    body = api.as_('admin').get(f'/v1/devices/discobox/commands/{cmd_id}').json()
    assert body['status'] == 'failed' and body['result'] == 'busy'


def test_expired_commands_are_never_delivered(api):
    token = api.make_device()
    cmd_id = api.as_('admin').post('/v1/devices/discobox/commands', json={'action': 'start'}).json()['id']
    row = api.db.get(DeviceCommand, cmd_id)
    row.expires_at = utcnow() - timedelta(seconds=1)
    api.db.commit()
    assert api.sync('discobox', token).json()['commands'] == []
    assert api.as_('admin').get(f'/v1/devices/discobox/commands/{cmd_id}').json()['status'] == 'expired'


def test_device_polls_fast_while_someone_is_using_it(api):
    token = api.make_device(interval=30)
    assert api.sync('discobox', token).json()['next_sync_s'] == 30
    api.as_('admin').post('/v1/devices/discobox/commands', json={'action': 'next'})
    assert api.sync('discobox', token).json()['next_sync_s'] == 2


def test_device_cannot_use_user_endpoints_and_users_cannot_sync(api):
    token = api.make_device()
    api.current = None
    assert api.client.get('/v1/devices/discobox/state', headers={'Authorization': f'Bearer {token}'}).status_code in (401, 403)
    user_attempt = api.as_('admin').post('/v1/devices/discobox/sync', json={})
    assert user_attempt.status_code == 401


# ---- command log ----------------------------------------------------------

def add_command(api, slug='discobox', user='admin', action='next', status='pending', params=None, age_s=0, **extra):
    """Insert a command row directly (the queue limit stops the endpoint from creating many at once)."""
    device = api.db.query(Device).filter_by(slug=slug).one()
    created = utcnow() - timedelta(seconds=age_s)
    cmd = DeviceCommand(device_id=device.id, user_id=api.uid(user) if user else 9999, action=action, params=params,
                        status=status, created_at=created, expires_at=created + timedelta(seconds=30), **extra)
    api.db.add(cmd)
    api.db.commit()
    api.db.refresh(cmd)
    return cmd


def test_admin_reads_the_command_log_newest_first_with_who_and_what(api):
    token = api.make_device()
    api.grant('discobox', 'alice', 'control')
    api.as_('alice').post('/v1/devices/discobox/commands', json={'action': 'louder'})
    api.as_('root').post('/v1/devices/discobox/commands', json={'action': 'console', 'params': {'line': 'lights strip -c red'}})
    api.sync('discobox', token)
    log = api.as_('admin').get('/v1/devices/discobox/commands').json()
    first, second = log['items']
    assert (first['action'], first['user']['username'], first['params']) == ('console', 'root', {'line': 'lights strip -c red'})
    assert (second['action'], second['user']['username'], second['params']) == ('louder', 'alice', None)
    assert first['status'] == 'delivered' and first['delivered_at'] and first['created_at'] and first['expires_at']
    assert log['next_before_id'] is None


def test_log_shows_the_device_result_and_completion_time(api):
    token = api.make_device()
    cmd_id = api.as_('admin').post('/v1/devices/discobox/commands', json={'action': 'next'}).json()['id']
    api.sync('discobox', token)
    api.sync('discobox', token, {'results': [{'id': cmd_id, 'ok': False, 'message': 'busy'}]})
    item = api.as_('admin').get('/v1/devices/discobox/commands').json()['items'][0]
    assert (item['status'], item['result']) == ('failed', 'busy') and item['completed_at']


def test_only_admins_can_read_the_log(api):
    api.make_device()
    api.grant('discobox', 'alice', 'control')
    assert api.as_('alice').get('/v1/devices/discobox/commands').status_code == 403
    api.current = None
    assert api.client.get('/v1/devices/discobox/commands').status_code == 401


def test_log_is_paged_with_a_cursor(api):
    api.make_device()
    ids = [add_command(api, age_s=100 - i).id for i in range(7)]
    first = api.as_('admin').get('/v1/devices/discobox/commands', params={'limit': 3}).json()
    assert [i['id'] for i in first['items']] == ids[::-1][:3] and first['next_before_id'] == ids[4]
    second = api.as_('admin').get('/v1/devices/discobox/commands', params={'limit': 3, 'before_id': first['next_before_id']}).json()
    assert [i['id'] for i in second['items']] == ids[::-1][3:6] and second['next_before_id'] == ids[1]
    last = api.as_('admin').get('/v1/devices/discobox/commands', params={'limit': 3, 'before_id': second['next_before_id']}).json()
    assert [i['id'] for i in last['items']] == ids[::-1][6:] and last['next_before_id'] is None


def test_log_can_be_filtered_and_bounds_are_enforced(api):
    api.make_device()
    add_command(api, action='next', status='done')
    add_command(api, action='louder', status='failed')
    add_command(api, action='next', status='failed')
    admin = api.as_('admin')
    assert [i['action'] for i in admin.get('/v1/devices/discobox/commands', params={'status': 'failed'}).json()['items']] == ['next', 'louder']
    assert len(admin.get('/v1/devices/discobox/commands', params={'action': 'next'}).json()['items']) == 2
    assert len(admin.get('/v1/devices/discobox/commands', params={'status': 'failed', 'action': 'louder'}).json()['items']) == 1
    for bad in ({'status': 'bogus'}, {'limit': 0}, {'limit': 101}, {'before_id': 0}):
        assert admin.get('/v1/devices/discobox/commands', params=bad).status_code == 422


def test_log_is_per_device_and_unknown_devices_are_404(api):
    api.make_device('discobox')
    api.make_device('killerbox', 'generic')
    add_command(api, slug='discobox', action='next')
    assert api.as_('admin').get('/v1/devices/killerbox/commands').json()['items'] == []
    assert api.as_('admin').get('/v1/devices/nosuch/commands').status_code == 404


def test_log_survives_a_deleted_sender_and_expires_stale_commands(api):
    api.make_device()
    add_command(api, user=None, action='stop', status='done')
    add_command(api, action='next', status='pending', age_s=120)
    by_action = {i['action']: i for i in api.as_('admin').get('/v1/devices/discobox/commands').json()['items']}
    assert by_action['stop']['user'] == {'id': 9999, 'username': None}
    assert by_action['next']['status'] == 'expired'


def test_a_command_whose_result_never_came_back_is_marked_unconfirmed(api):
    token = api.make_device()
    cmd = add_command(api, status='delivered', age_s=1000, delivered_at=utcnow() - timedelta(seconds=900))
    assert api.as_('admin').get(f'/v1/devices/discobox/commands/{cmd.id}').json()['status'] == 'unconfirmed'
    assert api.as_('admin').get('/v1/devices/discobox/commands').json()['items'][0]['status'] == 'unconfirmed'
    api.sync('discobox', token, {'results': [{'id': cmd.id, 'ok': True}]})        # a late result is still accepted
    assert api.as_('admin').get(f'/v1/devices/discobox/commands/{cmd.id}').json()['status'] == 'done'


# ---- device kinds: hardware and software ----------------------------------------------------------------

def test_single_device_endpoint_respects_grants_and_hides_config_from_non_admins(api):
    api.make_device('pi', 'hardware')
    api.as_('sadmin').patch('/v1/devices/pi', json={'config': {'ip': '10.0.0.5'}})
    assert api.as_('alice').get('/v1/devices/pi').status_code == 403
    api.grant('pi', 'alice', 'read')
    seen = api.as_('alice').get('/v1/devices/pi').json()
    assert seen['slug'] == 'pi' and seen['type'] == 'hardware' and seen['health'] == 'unknown' and 'config' not in seen
    assert api.as_('admin').get('/v1/devices/pi').json()['config'] == {'ip': '10.0.0.5'}
    assert api.as_('admin').get('/v1/devices/nope').status_code == 404


def test_device_list_can_be_filtered_by_type(api):
    api.make_device('discobox', 'discobox')
    api.make_device('pi', 'hardware')
    api.make_device('svc', 'software')
    assert [d['slug'] for d in api.as_('admin').get('/v1/devices', params={'type': 'hardware'}).json()] == ['pi']
    assert api.as_('admin').get('/v1/devices', params={'type': 'bogus'}).status_code == 422


def test_hardware_and_software_types_take_no_commands(api):
    api.make_device('pi', 'hardware')
    api.make_device('svc', 'software')
    assert api.as_('admin').post('/v1/devices/pi/commands', json={'action': 'next'}).status_code == 422
    assert api.as_('admin').post('/v1/devices/svc/commands', json={'action': 'next'}).status_code == 422


def test_kill_switches_and_config_need_a_super_admin(api):
    api.make_device('pi', 'hardware')
    assert api.as_('admin').patch('/v1/devices/pi', json={'name': 'Renamed', 'expected_interval_s': 60}).status_code == 200
    for body in ({'is_active': False}, {'signal_active': False}, {'config': {'a': 1}}):
        assert api.as_('admin').patch('/v1/devices/pi', json=body).status_code == 403
    changed = api.as_('sadmin').patch('/v1/devices/pi', json={'signal_active': False, 'config': {'a': 1}}).json()
    assert changed['signal_active'] is False and changed['config'] == {'a': 1} and changed['is_active'] is True
    assert api.as_('root').patch('/v1/devices/pi', json={'is_active': False}).json()['is_active'] is False


def test_delete_needs_a_super_admin_and_removes_the_commands_and_grants_too(api):
    from app.models import UserGrant
    token = api.make_device()
    api.grant('discobox', 'alice', 'control')
    api.as_('alice').post('/v1/devices/discobox/commands', json={'action': 'next'})
    assert api.as_('admin').delete('/v1/devices/discobox').status_code == 403
    assert api.as_('sadmin').delete('/v1/devices/discobox').status_code == 204
    assert api.sync('discobox', token).status_code == 401
    assert api.db.query(DeviceCommand).count() == 0 and api.db.query(UserGrant).count() == 0
    assert api.as_('sadmin').get('/v1/devices/discobox').status_code == 404
    assert api.as_('sadmin').delete('/v1/devices/discobox').status_code == 404


def test_sync_carries_health_and_config_and_returns_the_device_side_signal(api):
    token = api.make_device('pi', 'hardware')
    api.as_('sadmin').patch('/v1/devices/pi', json={'config': {'ip': '1'}})
    reply = api.sync('pi', token, {'health': 'warning', 'state': {'cpu': 91}, 'config': {'ip': '2'}}).json()
    assert reply['active'] is True and reply['config'] == {'ip': '2'}
    state = api.as_('admin').get('/v1/devices/pi/state').json()
    assert (state['health'], state['state'], state['config']) == ('warning', {'cpu': 91}, {'ip': '2'})
    assert api.sync('pi', token, {'state': {}}).json()['config'] == {'ip': '2'}          # kept when not sent
    assert api.as_('admin').get('/v1/devices/pi/state').json()['health'] == 'ok'         # no health sent: presumed ok
    api.sync('pi', token, {'health': 'killed'})
    assert api.as_('admin').get('/v1/devices/pi/state').json()['health'] == 'killed'
    api.as_('sadmin').patch('/v1/devices/pi', json={'signal_active': False})
    assert api.sync('pi', token).json()['active'] is False


def test_sync_rejects_unknown_health_and_oversized_config(api):
    token = api.make_device('pi', 'hardware')
    assert api.sync('pi', token, {'health': 'great'}).status_code == 422
    assert api.sync('pi', token, {'config': {'blob': 'x' * 3000}}).status_code == 413


def test_config_stays_hidden_from_users_who_may_only_read(api):
    token = api.make_device('pi', 'hardware')
    api.sync('pi', token, {'config': {'ip': '10.0.0.5'}})
    api.grant('pi', 'alice', 'read')
    assert 'config' not in api.as_('alice').get('/v1/devices/pi/state').json()
    assert api.as_('admin').get('/v1/devices/pi/state').json()['config'] == {'ip': '10.0.0.5'}


def test_hardware_and_software_exist_only_as_legacy_paths(api):
    for path in ('/v1/hardware', '/v1/software', '/v1/settings/hardware', '/v1/settings/software'):
        assert api.as_('admin').get(path).status_code == 404
    assert api.as_('admin').get('/v1/users').status_code == 200
    assert api.as_('admin').get('/v1/settings/users').status_code == 404
    for path in ('/hardware', '/software', '/settings/hardware', '/settings/software'):
        assert api.as_('admin').get(path).status_code == 200
