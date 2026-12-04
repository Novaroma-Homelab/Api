import asyncio
import contextlib
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

# Never send startup email.
import app.notifications
app.notifications.notify_startup_success = lambda: None
app.notifications.notify_startup_error = lambda error: None
from app.main import app
from app import health
from app.health import CircuitBreaker, UpstreamUnavailable, compute_overall
from app.supervisor import Supervisor, database_watchdog
from app.deps import get_db
from app.security import get_current_user
from app.models import ApiConfig, Device, User


def utcnow():
    return datetime.now(timezone.utc).replace(tzinfo=None)


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t

    def advance(self, seconds):
        self.t += seconds


def make_breaker(clock):
    return CircuitBreaker('x', failure_threshold=3, cooldown_s=10, max_cooldown_s=40, probe_timeout_s=20, clock=clock)


# ---- circuit breaker ------------------------------------------------------

def test_breaker_degrades_then_opens_after_consecutive_failures():
    clock = Clock()
    b = make_breaker(clock)
    assert b.status == 'up' and b.allow()
    b.record_failure('503')
    assert b.status == 'degraded' and b.allow()
    b.record_success()
    b.record_failure('503')
    b.record_failure('503')
    assert b.status == 'degraded'            # the success in between reset the streak
    b.record_failure('503')
    assert b.status == 'down' and not b.allow()
    assert b.retry_in_s() == 10 and b.last_error == '503'


def test_breaker_lets_one_probe_through_after_the_cooldown_and_recovers():
    clock = Clock()
    b = make_breaker(clock)
    for _ in range(3):
        b.record_failure('500')
    clock.advance(9)
    assert not b.allow()
    clock.advance(1)
    assert b.allow()                          # the probe
    assert b.status == 'recovering' and not b.allow()   # only one probe at a time
    b.record_success()
    assert b.status == 'up' and b.recoveries == 1 and b.allow()


def test_failed_probe_reopens_with_a_longer_cooldown_up_to_the_cap():
    clock = Clock()
    b = make_breaker(clock)
    for _ in range(3):
        b.record_failure('500')
    for expected in (20, 40, 40):
        clock.advance(b.retry_in_s())
        assert b.allow()
        b.record_failure('500')
        assert b.status == 'down' and b.retry_in_s() == expected


def test_neutral_outcome_frees_the_probe_slot_without_changing_state():
    clock = Clock()
    b = make_breaker(clock)
    for _ in range(3):
        b.record_failure('500')
    clock.advance(10)
    assert b.allow()
    b.record_neutral()
    assert b.status == 'recovering' and b.allow()


def test_a_probe_that_never_reports_back_times_out():
    clock = Clock()
    b = make_breaker(clock)
    for _ in range(3):
        b.record_failure('500')
    clock.advance(10)
    assert b.allow()
    clock.advance(19)
    assert not b.allow()
    clock.advance(1)
    assert b.allow()


# ---- upstream guard -------------------------------------------------------

def test_hosts_map_to_upstream_names():
    for host, name in [('api.openweathermap.org', 'openweather'), ('pro.openweathermap.org', 'openweather'),
                       ('api.geoapify.com', 'geoapify'), ('api.ipregistry.co', 'ipregistry'),
                       ('search.ch', 'telephone'), ('api.nasa.gov', 'nasa'), ('covers.openlibrary.org', 'openlibrary'),
                       ('s3.us.archive.org', 'openlibrary'), ('api.pushcut.io', 'pushcut'), ('api.sercraft.ch', 'grade')]:
        assert health.upstream_for_host(host) == name
    assert health.upstream_for_host('example.org') is None


def _client(handler):
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def test_guard_counts_5xx_and_transport_errors_but_not_4xx():
    def handler(request):
        status = int(request.url.params.get('s', '200'))
        if status == 0:
            raise httpx.ConnectError('boom', request=request)
        return httpx.Response(status)

    async def run():
        async with _client(handler) as client:
            for status in (404, 401, 200):       # the upstream answered, so it is alive
                await client.get('https://api.nasa.gov/x', params={'s': status})
            breaker = health.breaker('nasa')
            assert breaker.status == 'up' and breaker.failures == 0
            await client.get('https://api.nasa.gov/x', params={'s': 503})
            with pytest.raises(httpx.ConnectError):
                await client.get('https://api.nasa.gov/x', params={'s': 0})
            assert breaker.status == 'degraded' and breaker.failures == 2 and breaker.last_error == 'ConnectError'

    asyncio.run(run())


def test_open_breaker_fails_fast_without_calling_the_upstream():
    calls = []

    def handler(request):
        calls.append(request.url.host)
        return httpx.Response(500)

    async def run():
        async with _client(handler) as client:
            for _ in range(5):
                await client.get('https://api.nasa.gov/x')
            assert len(calls) == 5 and health.breaker('nasa').status == 'down'
            with pytest.raises(UpstreamUnavailable) as raised:
                await client.get('https://api.nasa.gov/x')
            assert len(calls) == 5 and raised.value.retry_in_s > 0
            await client.get('https://example.org/')    # other hosts are not affected
            assert len(calls) == 6

    asyncio.run(run())


# ---- overall status -------------------------------------------------------

def comp(name, status, critical=False):
    return {'name': name, 'status': status, 'critical': critical}


def test_overall_status_rules():
    assert compute_overall([comp('a', 'up'), comp('b', 'unknown'), comp('c', 'disabled')]) == 'ok'
    assert compute_overall([comp('a', 'up'), comp('b', 'down')]) == 'degraded'
    assert compute_overall([comp('a', 'recovering')]) == 'degraded'
    assert compute_overall([comp('db', 'down', True), comp('b', 'up')]) == 'down'
    assert compute_overall([comp('db', 'recovering', True)]) == 'degraded'
    assert compute_overall([comp('db', 'degraded', True)]) == 'degraded'


# ---- endpoints ------------------------------------------------------------

@pytest.fixture
def client(db):
    users = {}
    for name, role in [('admin', 'admin'), ('alice', 'user')]:
        user = User(username=name, password_hash='x', role=role, is_active=True)
        db.add(user)
        db.commit()
        db.refresh(user)
        users[name] = user
    current = {'user': users['admin']}
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: current['user']
    test_client = TestClient(app, raise_server_exceptions=False)

    def as_(name):
        current['user'] = users[name]
        return test_client

    test_client.as_ = as_
    yield test_client
    app.dependency_overrides.clear()


def test_public_health_reports_only_the_overall_status(client):
    response = client.get('/v1/health')
    assert response.status_code == 200 and response.json() == {'status': 'ok'}


def test_public_health_is_503_when_a_critical_part_is_down(client, monkeypatch):
    def broken():
        raise RuntimeError('disk gone')
    monkeypatch.setattr(health, 'probe_database', broken)
    response = client.get('/v1/health')
    assert response.status_code == 503 and response.json() == {'status': 'down'}
    assert 'disk gone' not in response.text


def test_legacy_liveness_path_is_unchanged(client, monkeypatch):
    monkeypatch.setattr(health, 'probe_database', lambda: (_ for _ in ()).throw(RuntimeError('x')))
    assert client.get('/health').json() == {'ok': True}


def test_components_need_an_admin(client):
    assert client.as_('alice').get('/v1/health/components').status_code == 403
    assert client.as_('admin').get('/v1/health/components').status_code == 200


def test_components_list_the_database_upstreams_and_devices(client, db):
    db.add_all([ApiConfig(api_name='openweather', is_active=True, max_calls_per_hour=100),
                ApiConfig(api_name='nasa', is_active=False, max_calls_per_hour=10)])
    now = utcnow()
    db.add_all([
        Device(slug='discobox', name='D', type='discobox', expected_interval_s=30, last_seen=now),
        Device(slug='oldbox', name='O', type='generic', expected_interval_s=30, last_seen=now - timedelta(seconds=500)),
        Device(slug='newbox', name='N', type='generic', expected_interval_s=30),
        Device(slug='off', name='X', type='generic', expected_interval_s=30, is_active=False),
    ])
    db.commit()
    body = client.as_('admin').get('/v1/health/components').json()
    by = {c['name']: c for c in body['components']}
    assert by['database']['status'] == 'up' and by['database']['critical'] is True
    assert by['upstream:openweather']['status'] == 'unknown'      # nothing observed yet
    assert by['upstream:nasa']['status'] == 'disabled'
    assert by['upstream:openweather']['kind'] == 'upstream' and by['device:discobox']['kind'] == 'device'
    assert [by[f'device:{s}']['status'] for s in ('discobox', 'oldbox', 'newbox', 'off')] == ['up', 'down', 'unknown', 'disabled']
    assert body['status'] == 'degraded'                           # oldbox is down, but not critical


def test_a_devices_own_health_report_decides_its_part_status(client, db):
    now = utcnow()
    for health in ('ok', 'warning', 'error', 'killed'):
        db.add(Device(slug=f'box-{health}', name=health, type='hardware', expected_interval_s=30, last_seen=now, health=health))
    db.commit()
    by = {c['name']: c['status'] for c in client.as_('admin').get('/v1/health/components').json()['components']}
    assert [by[f'device:box-{h}'] for h in ('ok', 'warning', 'error', 'killed')] == ['up', 'degraded', 'down', 'down']


def test_an_open_breaker_shows_as_down_with_a_retry_time_and_no_secrets(client, db):
    db.add(ApiConfig(api_name='openweather', is_active=True, max_calls_per_hour=100))
    db.commit()
    for _ in range(5):
        health.breaker('openweather').record_failure('ConnectError')
    body = client.as_('admin').get('/v1/health/components').json()
    part = {c['name']: c for c in body['components']}['upstream:openweather']
    assert part['status'] == 'down' and part['last_error'] == 'ConnectError' and part['retry_in_s'] > 0
    assert body['status'] == 'degraded'


def test_which_parts_are_critical_comes_from_the_environment(client, db, monkeypatch):
    db.add(Device(slug='oldbox', name='O', type='generic', expected_interval_s=30,
                  last_seen=utcnow() - timedelta(seconds=500)))
    db.commit()
    assert client.as_('admin').get('/v1/health/components').json()['status'] == 'degraded'
    monkeypatch.setenv('HEALTH_CRITICAL', 'database,device:oldbox')
    body = client.as_('admin').get('/v1/health/components').json()
    assert body['status'] == 'down'
    assert {c['name']: c for c in body['components']}['device:oldbox']['critical'] is True
    assert client.get('/v1/health').status_code == 503


def test_open_breaker_answers_503_with_retry_after(client, monkeypatch):
    from app.rate_limit import check_user_rate_limit
    from app.routes.weather import check_openweather_limit
    app.dependency_overrides[check_user_rate_limit] = lambda: None
    app.dependency_overrides[check_openweather_limit] = lambda: None
    for _ in range(5):
        health.breaker('openweather').record_failure('503')

    def must_not_run(request):
        raise AssertionError('the upstream must not be called while the breaker is open')
    original = httpx.AsyncClient
    monkeypatch.setattr(httpx, 'AsyncClient', lambda **kw: original(transport=httpx.MockTransport(must_not_run), **kw))
    v1 = client.get('/v1/weather/current', params={'city': 'x'})
    assert v1.status_code == 503 and int(v1.headers['retry-after']) >= 1
    assert v1.headers['content-type'].startswith('application/problem+json')
    legacy = client.get('/weather', params={'city': 'x'})
    assert legacy.status_code == 503 and 'detail' in legacy.json()


def test_app_startup_runs_the_database_watchdog_and_shutdown_stops_it(client):
    from app import main as app_main
    with TestClient(app) as running:          # entering the context runs the app's startup
        by = {c['name']: c for c in running.get('/v1/health/components').json()['components']}
        assert by['task:database-watchdog']['status'] == 'up' and by['task:database-watchdog']['restarts'] == 0
    assert app_main.supervisor.state('database-watchdog')['status'] == 'stopped'


# ---- supervisor and watchdog ----------------------------------------------

def test_supervisor_restarts_a_failing_task_with_growing_delays():
    delays = []
    attempts = {'n': 0}

    async def fake_sleep(seconds):
        delays.append(seconds)

    async def flaky():
        attempts['n'] += 1
        if attempts['n'] < 3:
            raise RuntimeError('secret-canary')
        await asyncio.Event().wait()

    async def run():
        supervisor = Supervisor(sleep=fake_sleep)
        supervisor.start('flaky', flaky)
        for _ in range(50):
            await asyncio.sleep(0)
        state = supervisor.state('flaky')
        assert attempts['n'] == 3 and delays == [1, 2]
        assert state['restarts'] == 2 and state['status'] == 'up' and state['last_error'] == 'RuntimeError'
        assert 'secret-canary' not in str(state)
        await supervisor.stop()
        assert supervisor.state('flaky')['status'] == 'stopped'

    asyncio.run(run())


def test_supervisor_restarts_a_task_that_returns_and_resets_the_delay_after_a_healthy_run():
    clock = Clock()
    delays = []
    runs = {'n': 0}

    async def fake_sleep(seconds):
        delays.append(seconds)

    async def task():
        runs['n'] += 1
        if runs['n'] == 2:
            clock.advance(500)          # this run was healthy for a long time before it ended
        if runs['n'] >= 4:
            await asyncio.Event().wait()

    async def run():
        supervisor = Supervisor(sleep=fake_sleep, clock=clock)
        supervisor.start('t', task)
        for _ in range(50):
            await asyncio.sleep(0)
        assert runs['n'] == 4 and delays == [1, 1, 2]
        assert supervisor.state('t')['last_error'] == 'returned'
        await supervisor.stop()

    asyncio.run(run())


def _run_watchdog(outcomes, exit_after):
    exits = []
    state = {}
    seen = {'n': 0}

    def probe():
        if not outcomes[seen['n']]:
            raise RuntimeError('database down')

    async def fake_sleep(_):
        seen['n'] += 1
        if seen['n'] >= len(outcomes):
            raise asyncio.CancelledError

    with contextlib.suppress(asyncio.CancelledError):
        asyncio.run(database_watchdog(probe, 15, exit_after, lambda: exits.append(1), fake_sleep, state))
    return exits, state


def test_watchdog_exits_after_consecutive_failures():
    exits, state = _run_watchdog([True, False, False, False], exit_after=3)
    assert exits == [1] and state['consecutive_failures'] == 3 and state['last_error'] == 'RuntimeError'


def test_watchdog_streak_resets_on_success_and_is_off_by_default():
    assert _run_watchdog([False, True, False, False], exit_after=3)[0] == []
    assert _run_watchdog([False, False, False, False], exit_after=0)[0] == []


def test_dockerfile_has_a_healthcheck_on_the_liveness_path():
    text = (Path(__file__).resolve().parents[1] / 'Dockerfile').read_text()
    assert 'HEALTHCHECK' in text and '/health' in text
