"""scripts/fake_discobox.py: a simulated Discobox that speaks the real sync protocol, for developing the website and
the firmware without the board."""
import sys
from pathlib import Path

import httpx
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

# Never send startup email.
import app.notifications
app.notifications.notify_startup_success = lambda: None
app.notifications.notify_startup_error = lambda error: None
from app.main import app
from app.deps import get_db
from app.models import User
from app.security import get_current_user

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from fake_discobox import FakeDiscobox  # noqa: E402


class Setup:
    def __init__(self, db):
        self.client = TestClient(app, raise_server_exceptions=False)
        self.current = None
        self.users = {}
        for name, role in [('root', 'Root'), ('admin', 'admin')]:
            user = User(username=name, password_hash='x', role=role, is_active=True)
            db.add(user)
            db.commit()
            db.refresh(user)
            self.users[name] = user
        app.dependency_overrides[get_db] = lambda: db
        app.dependency_overrides[get_current_user] = self._user
        self.as_('admin').post('/v1/devices', json={'slug': 'discobox', 'name': 'Discobox', 'type': 'discobox'})
        self.token = self.as_('admin').post('/v1/devices/discobox/tokens').json()['token']
        self.device = FakeDiscobox(self.token)

    def _user(self):
        if self.current is None:
            raise HTTPException(status_code=401, detail='Not authenticated')
        return self.current

    def as_(self, name):
        self.current = self.users[name]
        return self.client

    def command(self, action, who='admin', **params):
        body = {'action': action, **({'params': params} if params else {})}
        response = self.as_(who).post('/v1/devices/discobox/commands', json=body)
        assert response.status_code == 202, response.text
        return response.json()['id']

    def status(self, command_id):
        return self.as_('admin').get(f'/v1/devices/discobox/commands/{command_id}').json()

    def state(self):
        return self.as_('admin').get('/v1/devices/discobox/state').json()


@pytest.fixture
def setup(db):
    yield Setup(db)
    app.dependency_overrides.clear()


def test_a_sync_makes_the_device_show_up_online_with_its_state(setup):
    setup.device.sync_once(setup.client)
    state = setup.state()
    assert state['online'] is True and state['health'] == 'ok'
    assert state['state']['running'] is False and state['state']['volume'] == 8 and state['state']['title']


def test_commands_are_applied_and_their_results_come_back_on_the_next_sync(setup):
    start = setup.command('start')
    nxt = setup.command('next')
    track = setup.device.track
    setup.device.sync_once(setup.client)                      # receives both commands
    assert setup.device.running is True and setup.device.track != track
    assert setup.status(start)['status'] == 'delivered'
    setup.device.sync_once(setup.client)                      # reports the results
    assert setup.status(start)['status'] == 'done' and setup.status(nxt)['status'] == 'done'
    assert setup.state()['state']['running'] is True


def test_volume_stays_between_zero_and_the_maximum(setup):
    for _ in range(40):
        setup.device.apply('louder', None)
    assert setup.device.volume == setup.device.max_volume
    for _ in range(40):
        setup.device.apply('quieter', None)
    assert setup.device.volume == 0


def test_previous_and_next_wrap_around_the_playlist(setup):
    setup.device.apply('start', None)
    first = setup.device.track
    for _ in range(len(setup.device.PLAYLIST)):
        setup.device.apply('next', None)
    assert setup.device.track == first
    setup.device.apply('prev', None)
    assert setup.device.track != first


def test_the_console_answers_and_unknown_commands_fail_with_a_reason(setup):
    ok, message = setup.device.apply('console', {'line': 'lights strip -c red'})
    assert ok and 'lights strip -c red' in message and len(message) <= 96
    ok, message = setup.device.apply('console', {'line': 'x' * 300})
    assert ok and len(message) <= 96
    ok, message = setup.device.apply('explode', None)
    assert ok is False and 'unknown' in message


def test_a_console_result_reaches_the_command_log(setup):
    cid = setup.command('console', who='root', line='relay on')
    setup.device.sync_once(setup.client)
    setup.device.sync_once(setup.client)
    assert 'relay on' in setup.status(cid)['result']


def test_the_stop_signal_makes_the_device_stop_and_report_killed(setup):
    setup.device.apply('start', None)
    setup.as_('root').patch('/v1/devices/discobox', json={'signal_active': False})
    setup.device.sync_once(setup.client)                      # learns that it must stop
    assert setup.device.running is False
    setup.device.sync_once(setup.client)
    assert setup.state()['health'] == 'killed'


def test_results_are_kept_when_a_sync_fails_and_sent_again(setup):
    cid = setup.command('next')
    setup.device.sync_once(setup.client)                      # delivered; the result is waiting to be sent
    broken = FakeDiscobox('dvc_wrong')
    broken.pending = list(setup.device.pending)
    with pytest.raises(httpx.HTTPStatusError):
        broken.sync_once(setup.client)
    assert broken.pending == setup.device.pending and broken.pending
    setup.device.sync_once(setup.client)
    assert setup.status(cid)['status'] == 'done'
