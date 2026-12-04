"""Startup upgrades for an existing database (there is no migration framework: only additive, idempotent steps)."""
import re

from sqlalchemy import inspect, text
from sqlalchemy.orm import Session

from app.models import Device, Hardware, Software

# Columns added to tables that earlier releases already created: (table, column, definition).
ADDED_COLUMNS = [
    ("devices", "health", "VARCHAR(20) NOT NULL DEFAULT 'unknown'"),
    ("devices", "config", "JSON"),
    ("devices", "signal_active", "BOOLEAN NOT NULL DEFAULT 1"),
]

SLUG_MAX = 49
# The old endpoints called an entry stale after five minutes; a device counts as offline after three intervals.
LEGACY_INTERVAL_S = 100


def ensure_columns(engine) -> None:
    inspector = inspect(engine)
    with engine.begin() as conn:
        for table, column, definition in ADDED_COLUMNS:
            if not inspector.has_table(table):
                continue
            if column not in {c["name"] for c in inspector.get_columns(table)}:
                conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {column} {definition}"))


def slugify(name: str, kind: str, taken: set) -> str:
    """A valid, unused device slug for a legacy entry name."""
    base = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:SLUG_MAX].strip("-")
    if len(base) < 2:
        base = f"{kind}-{base or 'x'}"[:SLUG_MAX]
    slug, n = base, 1
    while slug in taken:
        n += 1
        suffix = f"-{n}"
        slug = base[:SLUG_MAX - len(suffix)].rstrip("-") + suffix
    return slug


def migrate_legacy_devices(db: Session) -> int:
    """Copy the rows of the old software and hardware tables into devices. Safe to run on every start: an entry that
    already has a device is skipped. The old tables are left untouched. Returns how many devices were created."""
    taken = {slug for (slug,) in db.query(Device.slug)}
    present = {(kind, name) for kind, name in db.query(Device.type, Device.name)}
    created = 0
    for kind, model in (("hardware", Hardware), ("software", Software)):
        for row in db.query(model).order_by(model.name):
            if (kind, row.name) in present:
                continue
            slug = slugify(row.name, kind, taken)
            taken.add(slug)
            db.add(Device(slug=slug, name=row.name, type=kind, is_active=row.server_enabled,
                          signal_active=row.is_active, health=row.health, last_seen=row.last_heartbeat,
                          state=row.details, config=getattr(row, "config", None),
                          expected_interval_s=LEGACY_INTERVAL_S))
            created += 1
    if created:
        db.commit()
    return created
