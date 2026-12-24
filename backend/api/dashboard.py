"""
Dashboard.

- `GET /api/dashboard/stats`    : endpoint CŨ, giữ nguyên hình dạng phản hồi.
- `GET /api/dashboard/overview` : endpoint MỚI cho giao diện mới — có bộ lọc
  khu vực/cửa hàng/khoảng thời gian, chuỗi theo ngày và thống kê theo hành vi.

"Hôm nay" ở endpoint mới tính từ 00:00 theo múi giờ Việt Nam. Endpoint cũ vẫn
để nguyên kiểu 24 giờ trượt để không đổi nghĩa trường đang có người dùng.
"""
import time
from datetime import datetime, timedelta
from typing import Optional
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import Integer, case, cast, desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from auth import require_permission
from config import BEHAVIOR_SCORES, SEVERITY_LABELS, config
from database import get_db
from models import Alert, Camera, Store, User
from services.serializers import alert_summary, derive_severity, store_status

router = APIRouter(prefix="/api/dashboard", tags=["dashboard"])

_SEVERITY = func.coalesce(
    Alert.severity,
    case((Alert.alert_level == "robbery", 2), else_=1),
)

RANGES = {"today": None, "7d": 7, "30d": 30}


def _range_bounds(range_key: str, tz_name: str) -> tuple[float, float, list[str]]:
    """
    Trả về (từ, đến, danh sách ngày) theo múi giờ yêu cầu.

    `today` = từ 00:00 hôm nay theo giờ địa phương, KHÔNG phải now - 86400.
    """
    try:
        tz = ZoneInfo(tz_name)
    except Exception:
        raise HTTPException(400, f"Múi giờ không hợp lệ: {tz_name}")

    now_local = datetime.now(tz)
    today_start = now_local.replace(hour=0, minute=0, second=0, microsecond=0)

    days = RANGES.get(range_key, "missing")
    if days == "missing":
        raise HTTPException(400, f"range phải là một trong {list(RANGES)}")

    if days is None:
        start_local = today_start
        day_count = 1
    else:
        start_local = today_start - timedelta(days=days - 1)
        day_count = days

    labels = [
        (start_local + timedelta(days=i)).strftime("%Y-%m-%d") for i in range(day_count)
    ]
    return start_local.timestamp(), now_local.timestamp(), labels


@router.get("/stats")
async def get_dashboard_stats(
    current_user: User = Depends(require_permission("view_dashboard")),
    db: AsyncSession = Depends(get_db),
):
    """Endpoint cũ — không đổi hình dạng, chỉ thêm tên camera vào recent_alerts."""
    now = time.time()
    day_ago, week_ago = now - 86400, now - 604800

    total_cameras = (await db.execute(select(func.count()).select_from(Camera))).scalar()
    online_cameras = (await db.execute(
        select(func.count()).select_from(Camera).where(Camera.is_online == True)  # noqa: E712
    )).scalar()

    counts = (await db.execute(
        select(
            func.count().label("total"),
            func.sum(case((Alert.timestamp >= day_ago, 1), else_=0)).label("today"),
            func.sum(case((Alert.timestamp >= week_ago, 1), else_=0)).label("week"),
            func.sum(case((Alert.is_acknowledged == False, 1), else_=0)).label("active"),  # noqa: E712
            func.sum(case(
                ((Alert.is_acknowledged == False) & (Alert.alert_level == "robbery"), 1),  # noqa: E712
                else_=0,
            )).label("active_robbery"),
            func.sum(case(
                ((Alert.is_acknowledged == False) & (Alert.alert_level == "attention"), 1),  # noqa: E712
                else_=0,
            )).label("active_attention"),
        ).select_from(Alert)
    )).one()

    rows = (await db.execute(
        select(Alert, Camera, Store)
        .join(Camera, Camera.id == Alert.camera_id)
        .outerjoin(Store, Store.id == Camera.store_id)
        .order_by(desc(Alert.timestamp)).limit(10)
    )).all()

    return {
        "cameras": {
            "total": total_cameras,
            "online": online_cameras,
            "offline": total_cameras - online_cameras,
        },
        "alerts": {
            "total": counts.total or 0,
            "today": int(counts.today or 0),
            "week": int(counts.week or 0),
            "active": int(counts.active or 0),
            "active_robbery": int(counts.active_robbery or 0),
            "active_attention": int(counts.active_attention or 0),
        },
        "recent_alerts": [
            {
                "id": a.id,
                "camera_id": a.camera_id,
                "camera_name": c.name if c else None,
                "store_name": s.name if s else None,
                "level": a.alert_level,
                "severity": derive_severity(a),
                "score": a.total_score,
                "timestamp": a.timestamp,
                "is_acknowledged": a.is_acknowledged,
            }
            for a, c, s in rows
        ],
    }


@router.get("/overview")
async def get_overview(
    area: Optional[str] = Query(None),
    store_id: Optional[str] = Query(None),
    range: str = Query(default="today", description="today | 7d | 30d"),
    tz: str = Query(default=None),
    live_limit: int = Query(default=4, le=24),
    recent_limit: int = Query(default=5, le=50),
    current_user: User = Depends(require_permission("view_dashboard")),
    db: AsyncSession = Depends(get_db),
):
    """GET /api/dashboard/overview: số liệu tổng quan (camera online, cảnh báo theo mức/ngày/giờ,
    cửa hàng có sự cố) trong khoảng thời gian today / 7d / 30d.
    """
    tz_name = tz or config.timezone
    ts_from, ts_to, day_labels = _range_bounds(range, tz_name)

    # ── Phạm vi: lọc theo khu vực / cửa hàng ──────────────────────────────────
    cam_scope = select(Camera.id).join(Store, Store.id == Camera.store_id, isouter=True)
    if store_id:
        cam_scope = cam_scope.where(Camera.store_id == store_id)
    if area:
        cam_scope = cam_scope.where(Store.area == area)
    scoped_ids = [r[0] for r in await db.execute(cam_scope)]
    in_scope = (store_id is not None) or (area is not None)

    def scope_alerts(stmt):
        """Giới hạn truy vấn cảnh báo trong các camera thuộc phạm vi người dùng."""
        return stmt.where(Alert.camera_id.in_(scoped_ids)) if in_scope else stmt

    def scope_cameras(stmt):
        """Giới hạn truy vấn camera trong phạm vi người dùng."""
        return stmt.where(Camera.id.in_(scoped_ids)) if in_scope else stmt

    # ── KPI ───────────────────────────────────────────────────────────────────
    cam_counts = (await db.execute(scope_cameras(
        select(
            func.count().label("total"),
            func.sum(cast(Camera.is_online, Integer)).label("online"),
        ).select_from(Camera)
    ))).one()

    open_counts = (await db.execute(scope_alerts(
        select(
            func.count().label("open_total"),
            func.sum(case((Alert.alert_level == "robbery", 1), else_=0)).label("robbery"),
            func.sum(case((Alert.alert_level == "attention", 1), else_=0)).label("attention"),
            func.max(_SEVERITY).label("max_severity"),
        )
        .select_from(Alert)
        .where(Alert.is_acknowledged == False)  # noqa: E712
    ))).one()

    alerts_in_range = (await db.execute(scope_alerts(
        select(func.count()).select_from(Alert)
        .where(Alert.timestamp >= ts_from, Alert.timestamp <= ts_to)
    ))).scalar()

    stores_q = select(func.count()).select_from(Store)
    if area:
        stores_q = stores_q.where(Store.area == area)
    if store_id:
        stores_q = stores_q.where(Store.id == store_id)
    stores_total = (await db.execute(stores_q)).scalar()

    # ── Banner: cảnh báo đang mở mới nhất ─────────────────────────────────────
    latest_row = (await db.execute(scope_alerts(
        select(Alert, Camera, Store)
        .join(Camera, Camera.id == Alert.camera_id)
        .outerjoin(Store, Store.id == Camera.store_id)
        .where(Alert.is_acknowledged == False)  # noqa: E712
        .order_by(desc(Alert.timestamp)).limit(1)
    ))).first()

    banner = {
        "open_count": int(open_counts.open_total or 0),
        "max_severity": int(open_counts.max_severity) if open_counts.max_severity else None,
        "latest": None,
    }
    if latest_row:
        a, c, s = latest_row
        sev = derive_severity(a)
        banner["latest"] = {
            "alert_id": a.id,
            "camera_id": a.camera_id,
            "camera_name": c.name if c else None,
            "store_id": c.store_id if c else None,
            "store_name": s.name if s else None,
            "level": a.alert_level,
            "severity": sev,
            "severity_label": SEVERITY_LABELS.get(sev),
            "timestamp": a.timestamp,
        }

    # ── Ô camera trực tiếp: ưu tiên camera đang có báo động ───────────────────
    open_per_cam = {
        row.camera_id: (row.cnt, int(row.max_sev) if row.max_sev else None)
        for row in await db.execute(
            select(
                Alert.camera_id,
                func.count().label("cnt"),
                func.max(_SEVERITY).label("max_sev"),
            )
            .where(Alert.is_acknowledged == False)  # noqa: E712
            .group_by(Alert.camera_id)
        )
    }
    cam_rows = (await db.execute(scope_cameras(
        select(Camera, Store).outerjoin(Store, Store.id == Camera.store_id)
    ))).all()
    live = [
        {
            "id": c.id,
            "name": c.name,
            "store_id": c.store_id,
            "store_name": s.name if s else None,
            "online": bool(c.is_online),
            "open_alerts": open_per_cam.get(c.id, (0, None))[0],
            "max_severity": open_per_cam.get(c.id, (0, None))[1],
            "thumbnail_url": f"/api/cameras/{c.id}/thumbnail",
            "has_worker": bool(c.rtsp_url and c.is_active),
        }
        for c, s in cam_rows
    ]
    live.sort(key=lambda x: (-x["open_alerts"], not x["online"], x["name"] or ""))

    # ── Cảnh báo mới nhất ─────────────────────────────────────────────────────
    recent_rows = (await db.execute(scope_alerts(
        select(Alert, Camera, Store)
        .join(Camera, Camera.id == Alert.camera_id)
        .outerjoin(Store, Store.id == Camera.store_id)
        .order_by(desc(Alert.timestamp)).limit(recent_limit)
    ))).all()

    # ── Bản đồ theo cửa hàng ──────────────────────────────────────────────────
    cam_agg = {
        row.store_id: (row.total, int(row.online or 0))
        for row in await db.execute(
            select(
                Camera.store_id,
                func.count().label("total"),
                func.sum(cast(Camera.is_online, Integer)).label("online"),
            ).group_by(Camera.store_id)
        )
    }
    store_open = {
        row.store_id: (row.cnt, int(row.max_sev) if row.max_sev else None)
        for row in await db.execute(
            select(
                Camera.store_id,
                func.count().label("cnt"),
                func.max(_SEVERITY).label("max_sev"),
            )
            .join(Camera, Camera.id == Alert.camera_id)
            .where(Alert.is_acknowledged == False)  # noqa: E712
            .group_by(Camera.store_id)
        )
    }
    store_q = select(Store)
    if area:
        store_q = store_q.where(Store.area == area)
    if store_id:
        store_q = store_q.where(Store.id == store_id)
    stores_map = []
    for st in (await db.execute(store_q.order_by(Store.name))).scalars().all():
        total, online = cam_agg.get(st.id, (0, 0))
        open_cnt, max_sev = store_open.get(st.id, (0, None))
        stores_map.append({
            "id": st.id,
            "name": st.name,
            "area": st.area,
            "lat": st.lat,
            "lon": st.lon,
            "status": store_status(total, online, open_cnt),
            "open_alerts": open_cnt,
            "max_severity": max_sev,
            "camera_total": total,
            "camera_online": online,
        })

    # ── Chuỗi theo ngày (điền 0 cho ngày trống) ───────────────────────────────
    day_rows = await db.execute(scope_alerts(
        select(Alert.timestamp)
        .where(Alert.timestamp >= ts_from, Alert.timestamp <= ts_to)
    ))
    tzinfo = ZoneInfo(tz_name)
    per_day = {label: 0 for label in day_labels}
    behavior_counts: dict[str, int] = {}
    # Lấy behaviors trong cùng khoảng để thống kê theo loại hành vi.
    behavior_rows = await db.execute(scope_alerts(
        select(Alert.behaviors)
        .where(Alert.timestamp >= ts_from, Alert.timestamp <= ts_to)
    ))
    for (ts,) in day_rows:
        label = datetime.fromtimestamp(ts, tzinfo).strftime("%Y-%m-%d")
        if label in per_day:
            per_day[label] += 1
    for (behaviors,) in behavior_rows:
        for b in behaviors or []:
            if not isinstance(b, dict):
                continue
            code = b.get("behavior")
            if not code:
                continue
            behavior_counts[code] = behavior_counts.get(code, 0) + 1

    return {
        "range": {"key": range, "from": ts_from, "to": ts_to, "tz": tz_name},
        "filters": {"area": area, "store_id": store_id},
        "kpi": {
            "open_robbery": int(open_counts.robbery or 0),
            "open_attention": int(open_counts.attention or 0),
            "open_total": int(open_counts.open_total or 0),
            "cameras_online": int(cam_counts.online or 0),
            "cameras_total": int(cam_counts.total or 0),
            "stores_total": stores_total or 0,
            "alerts_in_range": alerts_in_range or 0,
        },
        "banner": banner,
        "live_cameras": live[:live_limit],
        "recent_alerts": [alert_summary(a, c, s) for a, c, s in recent_rows],
        "stores_map": stores_map,
        "alerts_by_day": [{"date": d, "count": per_day[d]} for d in day_labels],
        "alerts_by_behavior": sorted(
            [
                {
                    "behavior": code,
                    "label": BEHAVIOR_SCORES.get(code, {}).get("label", code),
                    "count": cnt,
                }
                for code, cnt in behavior_counts.items()
            ],
            key=lambda x: -x["count"],
        ),
        "thresholds": {
            "attention": config.threshold_attention,
            "robbery": config.threshold_robbery,
        },
    }
