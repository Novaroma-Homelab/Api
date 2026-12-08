from datetime import datetime

from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import Session

from app.migrations import ensure_columns, migrate_legacy_devices, slugify
from app.models import Device, Hardware, Software

# The devices table exactly as the previous release created it (before health, config and signal_active).
OLD_DEVICES = """CREATE TABLE devices (id INTEGER NOT NULL, slug VARCHAR(50) NOT NULL, name VARCHAR(100) NOT NULL,
  type VARCHAR(30) NOT NULL, token_hash VARCHAR(64), is_active BOOLEAN NOT NULL, expected_interval_s INTEGER NOT NULL,
  last_seen DATETIME, watched_until DATETIME, state JSON, PRIMARY KEY (id))"""


# ---- slugs ----------------------------------------------------------------------------------------------------

def test_slugify_makes_a_valid_slug_from_any_legacy_name():
    assert slugify('My_Pi Box.v2', 'hardware', set()) == 'my-pi-box-v2'
    assert slugify('a', 'hardware', set()) == 'hardware-a'
    assert slugify('___', 'software', set()) == 'software-x'


def test_slugify_keeps_slugs_unique_and_within_the_length_limit():
    assert slugify('pi', 'hardware', {'pi'}) == 'pi-2'
    assert slugify('pi', 'hardware', {'pi', 'pi-2'}) == 'pi-3'
    long_name = 'x' * 80
    first = slugify(long_name, 'software', set())
    second = slugify(long_name, 'software', {first})
    assert len(first) <= 49 and len(second) <= 49 and first != second


# ---- upgrading an existing database ---------------------------------------------------------------------------

def test_ensure_columns_upgrades_an_old_devices_table_and_keeps_its_rows(tmp_path):
    engine = create_engine(f'sqlite:///{tmp_path}/old.db')
    with engine.begin() as conn:
        conn.execute(text(OLD_DEVICES))
        conn.execute(text('CREATE UNIQUE INDEX ix_devices_slug ON devices (slug)'))
        conn.execute(text("INSERT INTO devices (slug, name, type, is_active, expected_interval_s) "
                          "VALUES ('discobox', 'Discobox', 'discobox', 1, 30)"))
    ensure_columns(engine)
    ensure_columns(engine)                                  # running it again changes nothing
    assert {'health', 'config', 'signal_active'} <= {c['name'] for c in inspect(engine).get_columns('devices')}
    with Session(engine) as session:
        device = session.query(Device).one()
        assert (device.slug, device.health, device.config, device.signal_active) == ('discobox', 'unknown', None, True)


def test_ensure_columns_does_nothing_when_there_is_no_devices_table(tmp_path):
    ensure_columns(create_engine(f'sqlite:///{tmp_path}/empty.db'))


# ---- moving software and hardware rows into devices -----------------------------------------------------------

def test_rows_become_devices_with_everything_carried_over(db):
    seen = datetime(2026, 12, 1, 12, 0, 0)
    db.add_all([
        Hardware(name='pi', health='ok', last_heartbeat=seen, config={'ip': '10.0.0.5'}, details={'cpu': 3},
                 is_active=False, server_enabled=True),
        Software(name='my_svc', health='warning', last_heartbeat=None, details={'q': 1},
                 is_active=True, server_enabled=False),
    ])
    db.commit()
    assert migrate_legacy_devices(db) == 2
    hw = db.query(Device).filter_by(type='hardware', name='pi').one()
    assert (hw.slug, hw.health, hw.last_seen, hw.config, hw.state) == ('pi', 'ok', seen, {'ip': '10.0.0.5'}, {'cpu': 3})
    assert (hw.signal_active, hw.is_active, hw.expected_interval_s, hw.token_hash) == (False, True, 100, None)
    sw = db.query(Device).filter_by(type='software', name='my_svc').one()
    assert (sw.slug, sw.health, sw.last_seen, sw.config, sw.state) == ('my-svc', 'warning', None, None, {'q': 1})
    assert (sw.signal_active, sw.is_active) == (True, False)


def test_names_that_collide_get_distinct_slugs_and_the_legacy_name_is_kept(db):
    db.add(Device(slug='pi', name='Some other device', type='generic', expected_interval_s=30))
    db.add_all([Hardware(name='pi'), Software(name='pi'), Hardware(name='my_pi'), Hardware(name='my-pi')])
    db.commit()
    assert migrate_legacy_devices(db) == 4
    slugs = {(d.type, d.name): d.slug for d in db.query(Device).filter(Device.type != 'generic')}
    assert slugs[('hardware', 'pi')] == 'pi-2' and slugs[('software', 'pi')] == 'pi-3'
    assert slugs[('hardware', 'my-pi')] != slugs[('hardware', 'my_pi')]
    assert len(set(slugs.values())) == 4


def test_migrating_twice_changes_nothing_and_leaves_the_old_tables_alone(db):
    db.add_all([Hardware(name='pi'), Software(name='svc')])
    db.commit()
    assert migrate_legacy_devices(db) == 2
    assert migrate_legacy_devices(db) == 0
    assert db.query(Device).count() == 2
    assert db.query(Hardware).count() == 1 and db.query(Software).count() == 1


def test_an_entry_that_is_already_a_device_is_not_duplicated(db):
    db.add(Device(slug='pi', name='pi', type='hardware', expected_interval_s=100))
    db.add(Hardware(name='pi'))
    db.commit()
    assert migrate_legacy_devices(db) == 0
    assert db.query(Device).count() == 1
