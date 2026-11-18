"""Baseline: cấu trúc DB như bản SOS-Monitor cũ (4 bảng, chưa có cửa hàng).

DB đang chạy đã có đúng 4 bảng này (do `Base.metadata.create_all` tạo), nên
với DB đó hãy chạy `alembic stamp 0001` thay vì `upgrade`. Với DB trắng thì
`alembic upgrade head` sẽ chạy cả file này.

Revision ID: 0001
Revises:
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0001"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "users",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("username", sa.String(100), nullable=False),
        sa.Column("password_hash", sa.String(255), nullable=False),
        sa.Column("full_name", sa.String(200), nullable=False),
        sa.Column("email", sa.String(200), nullable=True),
        sa.Column("role", sa.String(50), nullable=False, server_default="viewer"),
        sa.Column("is_active", sa.Boolean(), nullable=True, server_default=sa.true()),
        sa.Column("created_at", sa.Float(), nullable=True),
        sa.Column("last_login", sa.Float(), nullable=True),
        sa.Column("created_by", sa.String(36), sa.ForeignKey("users.id"), nullable=True),
    )
    op.create_index("ix_users_username", "users", ["username"], unique=True)

    op.create_table(
        "cameras",
        sa.Column("id", sa.String(50), primary_key=True),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("location", sa.String(500), nullable=False),
        sa.Column("type", sa.String(50), nullable=False, server_default="ngan_hang"),
        sa.Column("lat", sa.Float(), nullable=False),
        sa.Column("lon", sa.Float(), nullable=False),
        sa.Column("rtsp_url", sa.String(500), nullable=True),
        sa.Column("stream_api_url", sa.String(500), nullable=True),
        sa.Column("webhook_key", sa.String(200), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=True, server_default=sa.true()),
        sa.Column("is_online", sa.Boolean(), nullable=True, server_default=sa.false()),
        sa.Column("last_heartbeat", sa.Float(), nullable=True),
        sa.Column("created_at", sa.Float(), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
    )

    op.create_table(
        "alerts",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("camera_id", sa.String(50), sa.ForeignKey("cameras.id"), nullable=False),
        sa.Column("alert_level", sa.String(20), nullable=False),
        sa.Column("total_score", sa.Integer(), nullable=False),
        sa.Column("behaviors", sa.JSON(), nullable=True),
        sa.Column("timestamp", sa.Float(), nullable=False),
        sa.Column("stream_url", sa.String(500), nullable=True),
        sa.Column("stream_token", sa.String(200), nullable=True),
        sa.Column("stream_expires_at", sa.Float(), nullable=True),
        sa.Column("snapshots", sa.JSON(), nullable=True),
        sa.Column("is_acknowledged", sa.Boolean(), nullable=True, server_default=sa.false()),
        sa.Column("acknowledged_by", sa.String(36), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("acknowledged_at", sa.Float(), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("raw_payload", sa.JSON(), nullable=True),
    )
    op.create_index("ix_alerts_camera_id", "alerts", ["camera_id"])
    op.create_index("ix_alerts_timestamp", "alerts", ["timestamp"])
    op.create_index("ix_alerts_is_acknowledged", "alerts", ["is_acknowledged"])

    op.create_table(
        "audit_logs",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("action", sa.String(100), nullable=False),
        sa.Column("resource_type", sa.String(50), nullable=True),
        sa.Column("resource_id", sa.String(100), nullable=True),
        sa.Column("details", sa.JSON(), nullable=True),
        sa.Column("timestamp", sa.Float(), nullable=True),
        sa.Column("ip_address", sa.String(50), nullable=True),
    )
    op.create_index("ix_audit_logs_timestamp", "audit_logs", ["timestamp"])


def downgrade() -> None:
    op.drop_table("audit_logs")
    op.drop_table("alerts")
    op.drop_table("cameras")
    op.drop_table("users")
