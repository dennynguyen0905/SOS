"""Cửa hàng, vòng đời sự cố, severity; chuyển JSON sang JSONB và dọn URL ảnh.

Gồm cả bước chuyển DỮ LIỆU:
- Tạo một cửa hàng cho mỗi giá trị `cameras.location` khác nhau, suy ra `area`
  theo tên, rồi gán `cameras.store_id`. **Cần người xem lại thủ công** vì tách
  bằng chuỗi dễ sai.
- Suy `alerts.status` từ `is_acknowledged`, `alerts.severity` từ hành vi/mức.
- Đổi URL ảnh tuyệt đối (`http://host:8002/snapshots/x.jpg`) thành đường dẫn
  tương đối (`/snapshots/x.jpg`) để xem được qua domain/HTTPS.

Revision ID: 0002
Revises: 0001
"""
import json
import re
import time
import unicodedata
from typing import Optional, Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0002"
down_revision: Union[str, None] = "0001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_ABS_SNAPSHOT = re.compile(r"^https?://[^/]+(/snapshots/.+)$", re.IGNORECASE)
_DISTRICT = re.compile(r"Qu[âậ]n\s*(\d+)", re.IGNORECASE)

def _fold(text: str) -> str:
    """
    Bỏ dấu tiếng Việt bằng chuẩn hoá Unicode (NFD + loại dấu kết hợp).

    Dùng unicodedata thay vì bảng ký tự gõ tay — bảng tay rất dễ lệch độ dài
    và `str.maketrans` sẽ ném ValueError ngay khi nạp file migration.
    """
    if not text:
        return ""
    # đ/Đ không tách được bằng NFD nên xử lý riêng.
    text = text.replace("đ", "d").replace("Đ", "D")
    decomposed = unicodedata.normalize("NFD", text)
    return "".join(c for c in decomposed if not unicodedata.combining(c))


def _slug(text: str) -> str:
    s = _fold(text).lower()
    s = re.sub(r"[^a-z0-9]+", "-", s).strip("-")
    return s[:40] or "store"


def _derive_area(location: str) -> Optional[str]:
    """Suy khu vực từ chuỗi địa điểm tự do. Không chắc thì để trống."""
    if not location:
        return None
    m = _DISTRICT.search(location)
    if m:
        return f"Quận {m.group(1)}"
    folded = _fold(location).lower()
    if "hoi so" in folded:
        return "Hội Sở"
    return None


def _normalize(url) -> Optional[str]:
    if not isinstance(url, str) or not url:
        return url
    if url.startswith("data:"):
        return url
    m = _ABS_SNAPSHOT.match(url)
    if m:
        return m.group(1)
    return url


def upgrade() -> None:
    bind = op.get_bind()
    is_pg = bind.dialect.name == "postgresql"
    json_type = postgresql.JSONB() if is_pg else sa.JSON()

    # ── 1. Bảng cửa hàng ─────────────────────────────────────────────────────
    op.create_table(
        "stores",
        sa.Column("id", sa.String(50), primary_key=True),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("area", sa.String(100), nullable=True),
        sa.Column("address", sa.String(500), nullable=True),
        sa.Column("phone", sa.String(50), nullable=True),
        sa.Column("lat", sa.Float(), nullable=True),
        sa.Column("lon", sa.Float(), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.Float(), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
    )
    op.create_index("ix_stores_area", "stores", ["area"])

    # ── 2. Camera ────────────────────────────────────────────────────────────
    op.add_column("cameras", sa.Column("store_id", sa.String(50), nullable=True))
    op.create_foreign_key(
        "fk_cameras_store_id", "cameras", "stores", ["store_id"], ["id"]
    )
    op.create_index("ix_cameras_store_id", "cameras", ["store_id"])
    op.add_column("cameras", sa.Column("detection_interval_ms", sa.Integer(), nullable=True))

    # ── 3. Người dùng ────────────────────────────────────────────────────────
    op.add_column(
        "users",
        sa.Column(
            "must_change_password", sa.Boolean(),
            nullable=False, server_default=sa.false(),
        ),
    )

    # ── 4. Vòng đời sự cố + severity ─────────────────────────────────────────
    op.add_column("alerts", sa.Column("severity", sa.Integer(), nullable=True))
    op.add_column("alerts", sa.Column("status", sa.String(20), nullable=True))
    op.add_column("alerts", sa.Column("resolution", sa.String(20), nullable=True))
    op.add_column("alerts", sa.Column("reviewed_by", sa.String(36), nullable=True))
    op.add_column("alerts", sa.Column("reviewed_at", sa.Float(), nullable=True))
    op.create_foreign_key(
        "fk_alerts_reviewed_by", "alerts", "users", ["reviewed_by"], ["id"]
    )
    op.create_index("ix_alerts_severity", "alerts", ["severity"])
    op.create_index("ix_alerts_status", "alerts", ["status"])
    op.create_index("ix_alerts_camera_ack", "alerts", ["camera_id", "is_acknowledged"])
    op.create_index("ix_alerts_status_ts", "alerts", ["status", "timestamp"])

    # ── 5. JSON → JSONB (chỉ PostgreSQL) ─────────────────────────────────────
    if is_pg:
        for table, column in (
            ("alerts", "behaviors"),
            ("alerts", "snapshots"),
            ("alerts", "raw_payload"),
            ("audit_logs", "details"),
        ):
            op.execute(
                f'ALTER TABLE {table} ALTER COLUMN {column} '
                f'TYPE jsonb USING {column}::text::jsonb'
            )

    # ── 6. Chuyển dữ liệu: tạo cửa hàng từ location ──────────────────────────
    now = time.time()
    rows = bind.execute(sa.text(
        "SELECT location, MIN(lat) AS lat, MIN(lon) AS lon, COUNT(*) AS n "
        "FROM cameras WHERE location IS NOT NULL AND location <> '' "
        "GROUP BY location ORDER BY location"
    )).fetchall()

    used_ids: set[str] = set()
    for row in rows:
        area = _derive_area(row.location)
        base = f"store-{_slug(area or row.location)}"
        store_id, n = base, 2
        while store_id in used_ids:
            store_id, n = f"{base}-{n}", n + 1
        used_ids.add(store_id)

        bind.execute(
            sa.text(
                "INSERT INTO stores (id, name, area, lat, lon, is_active, created_at, notes) "
                "VALUES (:id, :name, :area, :lat, :lon, true, :created_at, :notes)"
            ),
            {
                "id": store_id,
                "name": row.location,
                "area": area,
                "lat": row.lat,
                "lon": row.lon,
                "created_at": now,
                "notes": "Tự tạo khi migration từ cameras.location — cần kiểm tra lại "
                         "tên, khu vực, địa chỉ và số điện thoại.",
            },
        )
        bind.execute(
            sa.text("UPDATE cameras SET store_id = :sid WHERE location = :loc"),
            {"sid": store_id, "loc": row.location},
        )

    # ── 7. Chuyển dữ liệu: status + severity + URL ảnh ───────────────────────
    bind.execute(sa.text(
        "UPDATE alerts SET status = CASE WHEN is_acknowledged THEN 'resolved' "
        "ELSE 'new' END WHERE status IS NULL"
    ))
    bind.execute(sa.text(
        "UPDATE alerts SET resolution = 'confirmed' "
        "WHERE status = 'resolved' AND resolution IS NULL"
    ))

    alerts = bind.execute(sa.text(
        "SELECT id, alert_level, behaviors, snapshots FROM alerts"
    )).fetchall()

    for a in alerts:
        behaviors = a.behaviors
        if isinstance(behaviors, str):
            try:
                behaviors = json.loads(behaviors)
            except ValueError:
                behaviors = []

        severity = 2 if a.alert_level == "robbery" else 1
        for b in behaviors or []:
            if isinstance(b, dict) and (
                b.get("auto_robbery") or b.get("behavior") in ("weapon", "gunshot")
            ):
                severity = 3
                break

        snapshots = a.snapshots
        if isinstance(snapshots, str):
            try:
                snapshots = json.loads(snapshots)
            except ValueError:
                snapshots = []
        new_snapshots = None
        if isinstance(snapshots, list):
            fixed = [_normalize(s) for s in snapshots]
            if fixed != snapshots:
                new_snapshots = fixed

        if new_snapshots is None:
            bind.execute(
                sa.text("UPDATE alerts SET severity = :sev WHERE id = :id"),
                {"sev": severity, "id": a.id},
            )
        else:
            bind.execute(
                sa.text(
                    "UPDATE alerts SET severity = :sev, snapshots = CAST(:snaps AS "
                    + ("jsonb" if is_pg else "json")
                    + ") WHERE id = :id"
                ),
                {
                    "sev": severity,
                    "snaps": json.dumps(new_snapshots, ensure_ascii=False),
                    "id": a.id,
                },
            )


def downgrade() -> None:
    bind = op.get_bind()
    is_pg = bind.dialect.name == "postgresql"

    op.drop_index("ix_alerts_status_ts", table_name="alerts")
    op.drop_index("ix_alerts_camera_ack", table_name="alerts")
    op.drop_index("ix_alerts_status", table_name="alerts")
    op.drop_index("ix_alerts_severity", table_name="alerts")
    op.drop_constraint("fk_alerts_reviewed_by", "alerts", type_="foreignkey")
    for col in ("reviewed_at", "reviewed_by", "resolution", "status", "severity"):
        op.drop_column("alerts", col)

    op.drop_column("users", "must_change_password")

    op.drop_column("cameras", "detection_interval_ms")
    op.drop_index("ix_cameras_store_id", table_name="cameras")
    op.drop_constraint("fk_cameras_store_id", "cameras", type_="foreignkey")
    op.drop_column("cameras", "store_id")

    op.drop_index("ix_stores_area", table_name="stores")
    op.drop_table("stores")

    if is_pg:
        for table, column in (
            ("alerts", "behaviors"),
            ("alerts", "snapshots"),
            ("alerts", "raw_payload"),
            ("audit_logs", "details"),
        ):
            op.execute(
                f"ALTER TABLE {table} ALTER COLUMN {column} TYPE json USING {column}::text::json"
            )
