from typing import Optional
from datetime import datetime
from sqlalchemy import String, Boolean, Integer, DateTime, JSON, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column
from app.db import Base

class LoginAttempt(Base):
    __tablename__ = "login_attempts"
    key: Mapped[str] = mapped_column(String(80), primary_key=True)
    window: Mapped[int] = mapped_column(Integer)
    count: Mapped[int] = mapped_column(Integer)

class TokenState(Base):
    __tablename__ = 'token_state'
    user_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    nonce: Mapped[str] = mapped_column(String(32))


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    username: Mapped[str] = mapped_column(String(50), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(200))
    role: Mapped[str] = mapped_column(String(20), default="user")  # "user", "admin", "superAdmin", "Root"
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)


class ApiConfig(Base):
    __tablename__ = "api_config"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    api_name: Mapped[str] = mapped_column(String(50), unique=True, index=True)  # e.g. "nasa", "openweather"
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    max_calls_per_hour: Mapped[int] = mapped_column(Integer, default=1000)


class RoleLimits(Base):
    __tablename__ = "role_limits"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    role_name: Mapped[str] = mapped_column(String(20), unique=True, index=True)  # "user", "admin", "superAdmin", "Root"
    max_calls_per_hour: Mapped[int] = mapped_column(Integer, default=1000)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)


class Software(Base):
    __tablename__ = "software"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(100), unique=True, index=True)
    health: Mapped[str] = mapped_column(String(20), default="unknown")  # "ok", "warning", "error", "unknown"
    last_heartbeat: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    details: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)      # device-side signal (device blocks itself)
    server_enabled: Mapped[bool] = mapped_column(Boolean, default=True) # server-side blocking (API returns 503)


class Hardware(Base):
    __tablename__ = "hardware"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(100), unique=True, index=True)
    health: Mapped[str] = mapped_column(String(20), default="unknown")  # "ok", "warning", "error", "unknown"
    last_heartbeat: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    config: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)   # free-form device config
    details: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)  # runtime health details
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)        # device-side signal (device blocks itself)
    server_enabled: Mapped[bool] = mapped_column(Boolean, default=True)   # server-side blocking (API returns 503)


class Device(Base):
    """Anything that calls in with its own token: a box, a phone app, a service."""
    __tablename__ = "devices"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    slug: Mapped[str] = mapped_column(String(50), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(100))
    type: Mapped[str] = mapped_column(String(30))  # key of app.device_types.DEVICE_TYPES
    token_hash: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)  # sha256 of the token, never the token
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    expected_interval_s: Mapped[int] = mapped_column(Integer, default=30)
    last_seen: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    watched_until: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)  # a user is looking: sync fast
    state: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    health: Mapped[str] = mapped_column(String(20), default="unknown", server_default="unknown")  # ok, warning, error, killed
    config: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)  # free-form, set by an admin or by the device
    signal_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="1")  # soft stop signal the device reads


class DeviceCommand(Base):
    """Queued command for a device; doubles as the audit log of who sent what."""
    __tablename__ = "device_commands"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    device_id: Mapped[int] = mapped_column(Integer, index=True)
    user_id: Mapped[int] = mapped_column(Integer)
    action: Mapped[str] = mapped_column(String(32))
    params: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    status: Mapped[str] = mapped_column(String(12), default="pending")  # pending, delivered, done, failed, expired
    created_at: Mapped[datetime] = mapped_column(DateTime)
    expires_at: Mapped[datetime] = mapped_column(DateTime)
    delivered_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    result: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)


class UserGrant(Base):
    """Per-user permission such as device:discobox:read or device:discobox:control."""
    __tablename__ = "user_grants"
    __table_args__ = (UniqueConstraint("user_id", "scope"),)

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(Integer, index=True)
    scope: Mapped[str] = mapped_column(String(80))
