import os
import pwd
import shutil
import subprocess
import tempfile
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
ENTRYPOINT = ROOT / 'docker-entrypoint.sh'
HAS_SETPRIV = shutil.which('setpriv') is not None


def compose():
    return yaml.safe_load((ROOT / 'docker-compose.yml').read_text())


def dockerfile():
    return (ROOT / 'Dockerfile').read_text()


# ---- image ----------------------------------------------------------------------------------------------------

def test_image_has_an_unprivileged_user_and_starts_through_the_entrypoint():
    text = dockerfile()
    assert 'useradd' in text and 'ENTRYPOINT ["docker-entrypoint.sh"]' in text
    assert 'HEALTHCHECK' in text
    assert ENTRYPOINT.exists() and os.access(ENTRYPOINT, os.X_OK)


def test_dockerignore_keeps_secrets_and_dev_files_out_of_the_build():
    ignored = set((ROOT / '.dockerignore').read_text().split())
    for name in ['.env', '.env.*', '.git/', 'tests/', 'docs/', 'sdk/', 'data/', '*.db', '__pycache__/']:
        assert name in ignored
    assert 'docker-entrypoint.sh' not in ignored and 'requirements.txt' not in ignored and 'app/' not in ignored


# ---- compose --------------------------------------------------------------------------------------------------

def test_api_container_is_locked_down():
    service = compose()['services']['api-gateway']
    assert service['read_only'] is True and service['init'] is True
    assert service['cap_drop'] == ['ALL'] and set(service['cap_add']) == {'CHOWN', 'SETUID', 'SETGID'}
    assert 'no-new-privileges:true' in service['security_opt']
    assert '/tmp' in service['tmpfs']


def test_database_volume_has_a_fixed_name_and_is_mounted_at_app_data():
    config = compose()
    assert any(str(volume).endswith(':/app/data') for volume in config['services']['api-gateway']['volumes'])
    assert 'GATEWAY_DATA_VOLUME' in config['volumes']['gateway-data']['name']


def test_tunnel_waits_for_a_healthy_gateway_and_its_token_is_not_on_the_command_line():
    tunnel = compose()['services']['cloudflared']
    assert tunnel['depends_on']['api-gateway']['condition'] == 'service_healthy'
    assert 'TUNNEL_TOKEN' in tunnel['environment']
    assert 'token' not in str(tunnel['command']).lower()
    assert 'no-new-privileges:true' in tunnel['security_opt']
    assert 'ports' not in tunnel


def test_published_port_can_be_bound_to_one_address():
    assert compose()['services']['api-gateway']['ports'] == ['${GATEWAY_BIND:-0.0.0.0}:8080:8080']


# ---- entrypoint -----------------------------------------------------------------------------------------------

@pytest.mark.skipif(not HAS_SETPRIV, reason='needs setpriv')
def test_entrypoint_runs_the_command_unchanged_when_not_root():
    command = ['sh', str(ENTRYPOINT), 'printf', '%s|', 'a b', 'c']
    if os.geteuid() == 0:
        command = ['setpriv', '--reuid=65534', '--regid=65534', '--clear-groups'] + command
    result = subprocess.run(command, capture_output=True, text=True, check=True)
    assert result.stdout == 'a b|c|'


@pytest.mark.skipif(os.geteuid() != 0 or not HAS_SETPRIV, reason='needs root and setpriv')
def test_entrypoint_fixes_volume_ownership_and_drops_root():
    nobody = pwd.getpwnam('nobody').pw_uid
    data = tempfile.mkdtemp()                       # root-owned, like a volume written by an older image
    Path(data, 'gateway.db').write_text('x')
    try:
        env = {**os.environ, 'APP_USER': 'nobody', 'DATA_DIR': data, 'PASSWORD_PEPPER': 'kept'}
        script = 'id -u; touch "$DATA_DIR/new" && echo writable; echo "$PASSWORD_PEPPER"'
        result = subprocess.run(['sh', str(ENTRYPOINT), 'sh', '-c', script], capture_output=True, text=True, env=env, check=True)
        assert result.stdout.split() == [str(nobody), 'writable', 'kept']
        assert os.stat(Path(data, 'gateway.db')).st_uid == nobody
    finally:
        shutil.rmtree(data)


@pytest.mark.skipif(os.geteuid() != 0 or not HAS_SETPRIV, reason='needs root and setpriv')
def test_entrypoint_still_starts_the_command_when_the_volume_cannot_be_chowned():
    env = {**os.environ, 'APP_USER': 'nobody', 'DATA_DIR': '/nonexistent-dir'}
    result = subprocess.run(['sh', str(ENTRYPOINT), 'echo', 'started'], capture_output=True, text=True, env=env, check=True)
    assert 'started' in result.stdout and 'could not change the owner' in result.stderr
