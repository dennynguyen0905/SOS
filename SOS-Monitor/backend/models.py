"""
Database Models - SQLAlchemy ORM for SOS Monitor
"""
import time
from datetime import datetime
from typing import Optional

from sqlalchemy import (
    Column, String, Float, Integer, Boolean, Text,
    ForeignKey, JSON, Index, func
)
from sqlalchemy.orm import DeclarativeBase, relationship


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"

    id = Column(String(36), primary_key=True)
    username = Column(String(100), unique=True, nullable=False, index=True)
    password_hash = Column(String(255), nullable=False)
    full_name = Column(String(200), nullable=False)
    email = Column(String(200), nullable=True)
    role = Column(String(50), default="viewer", nullable=False)
    is_active = Column(Boolean, default=True)
    created_at = Column(Float, default=time.time)
    last_login = Column(Float, nullable=True)
    created_by = Column(String(36), ForeignKey("users.id"), nullable=True)


class Camera(Base):
    __tablename__ = "cameras"

    id = Column(String(50), primary_key=True)
    name = Column(String(200), nullable=False)
    location = Column(String(500), nullable=False)
    type = Column(String(50), default="ngan_hang", nullable=False)
    lat = Column(Float, nullable=False)
    lon = Column(Float, nullable=False)
    rtsp_url = Column(String(500), nullable=True)
    stream_api_url = Column(String(500), nullable=True)  # SOS-Camera backend URL
    webhook_key = Column(String(200), nullable=True)
    is_active = Column(Boolean, default=True)
    is_online = Column(Boolean, default=False)
    last_heartbeat = Column(Float, nullable=True)
    created_at = Column(Float, default=time.time)
    notes = Column(Text, nullable=True)

    # Relationship
    alerts = relationship("Alert", back_populates="camera_rel", lazy="selectin")


class Alert(Base):
    __tablename__ = "alerts"

    id = Column(String(36), primary_key=True)
    camera_id = Column(String(50), ForeignKey("cameras.id"), nullable=False, index=True)
    alert_level = Column(String(20), nullable=False)  # "attention" or "robbery"
    total_score = Column(Integer, nullable=False)
    behaviors = Column(JSON, nullable=True)  # List of behavior dicts
    timestamp = Column(Float, nullable=False, index=True)
    # Stream access
    stream_url = Column(String(500), nullable=True)
    stream_token = Column(String(200), nullable=True)
    stream_expires_at = Column(Float, nullable=True)
    # Snapshots stored as base64 data URLs
    snapshots = Column(JSON, nullable=True)
    # Status
    is_acknowledged = Column(Boolean, default=False, index=True)
    acknowledged_by = Column(String(36), ForeignKey("users.id"), nullable=True)
    acknowledged_at = Column(Float, nullable=True)
    notes = Column(Text, nullable=True)
    # Raw webhook payload
    raw_payload = Column(JSON, nullable=True)

    # Relationships
    camera_rel = relationship("Camera", back_populates="alerts")
    acknowledged_user = relationship("User", foreign_keys=[acknowledged_by])


class AuditLog(Base):
    __tablename__ = "audit_logs"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(String(36), ForeignKey("users.id"), nullable=True)
    action = Column(String(100), nullable=False)
    resource_type = Column(String(50), nullable=True)
    resource_id = Column(String(100), nullable=True)
    details = Column(JSON, nullable=True)
    timestamp = Column(Float, default=time.time, index=True)
    ip_address = Column(String(50), nullable=True)
