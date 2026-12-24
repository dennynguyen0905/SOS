"""
Cửa hàng / chi nhánh — khái niệm mới, giao diện mới xoay quanh nó.

Mọi số tổng hợp (số camera, số camera trực tuyến, số cảnh báo đang mở) tính
bằng GROUP BY ở DB, không lặp truy vấn theo từng cửa hàng.
"""
import time
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import Integer, case, cast, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from auth import require_permission
from database import get_db
from models import Alert, Camera, Store, User
from services.alert_service import audit
from services.serializers import camera_entry, store_status

router = APIRouter(prefix="/api/stores", tags=["stores"])


class StoreCreate(BaseModel):
    """Dữ liệu tạo cửa hàng (mã, tên, khu vực, địa chỉ, toạ độ bản đồ...)."""
    id: str
    name: str
    area: Optional[str] = None
    address: Optional[str] = None
    phone: Optional[str] = None
    lat: Optional[float] = None
    lon: Optional[float] = None
    notes: Optional[str] = None


class StoreUpdate(BaseModel):
    """Dữ liệu sửa cửa hàng."""
    name: Optional[str] = None
    area: Optional[str] = None
    address: Optional[str] = None
    phone: Optional[str] = None
    lat: Optional[float] = None
    lon: Optional[float] = None
    is_active: Optional[bool] = None
    notes: Optional[str] = None


# severity cho bản ghi cũ chưa có cột: robbery → 2, còn lại → 1.
_SEVERITY = func.coalesce(
    Alert.severity,
    case((Alert.alert_level == "robbery", 2), else_=1),
)


async def camera_aggregates(db: AsyncSession) -> dict[str, dict]:
    """{store_id: {camera_total, camera_online}} — một truy vấn."""
    result = await db.execute(
        select(
            Camera.store_id,
            func.count().label("total"),
            func.sum(cast(Camera.is_online, Integer)).label("online"),
        ).group_by(Camera.store_id)
    )
    return {
        row.store_id: {"camera_total": row.total, "camera_online": int(row.online or 0)}
        for row in result
    }


async def alert_aggregates(db: AsyncSession) -> dict[str, dict]:
    """
    {store_id: {open_alerts, open_robbery, open_attention, max_severity,
                last_alert_at}} — một truy vấn.

    "Đang mở" dùng `is_acknowledged == False` để bao được cả bản ghi cũ chưa
    có cột `status`.
    """
    result = await db.execute(
        select(
            Camera.store_id,
            func.count().label("open_alerts"),
            func.sum(case((Alert.alert_level == "robbery", 1), else_=0)).label("robbery"),
            func.sum(case((Alert.alert_level == "attention", 1), else_=0)).label("attention"),
            func.max(_SEVERITY).label("max_severity"),
            func.max(Alert.timestamp).label("last_alert_at"),
        )
        .join(Camera, Camera.id == Alert.camera_id)
        .where(Alert.is_acknowledged == False)  # noqa: E712
        .group_by(Camera.store_id)
    )
    return {
        row.store_id: {
            "open_alerts": row.open_alerts,
            "open_robbery": int(row.robbery or 0),
            "open_attention": int(row.attention or 0),
            "max_severity": int(row.max_severity) if row.max_severity else None,
            "last_alert_at": row.last_alert_at,
        }
        for row in result
    }


def _store_payload(store: Store, cams: dict, alerts: dict) -> dict:
    """Dict JSON của cửa hàng kèm thống kê camera (tổng/online) và cảnh báo đang mở -> trạng thái alarm/fault/ok."""
    camera_total = cams.get("camera_total", 0)
    camera_online = cams.get("camera_online", 0)
    open_alerts = alerts.get("open_alerts", 0)
    return {
        "id": store.id,
        "name": store.name,
        "area": store.area,
        "address": store.address,
        "phone": store.phone,
        "lat": store.lat,
        "lon": store.lon,
        "is_active": store.is_active,
        "camera_total": camera_total,
        "camera_online": camera_online,
        "open_alerts": open_alerts,
        "open_robbery": alerts.get("open_robbery", 0),
        "open_attention": alerts.get("open_attention", 0),
        "max_severity": alerts.get("max_severity"),
        "last_alert_at": alerts.get("last_alert_at"),
        "status": store_status(camera_total, camera_online, open_alerts),
    }


@router.get("")
async def list_stores(
    area: Optional[str] = Query(None),
    status: Optional[str] = Query(None, description="alarm | fault | ok"),
    q: Optional[str] = Query(None, description="tìm theo tên, không phân biệt hoa thường"),
    limit: int = Query(default=50, le=200),
    offset: int = Query(default=0),
    current_user: User = Depends(require_permission("view_stores")),
    db: AsyncSession = Depends(get_db),
):
    """GET /api/stores: danh sách cửa hàng (lọc khu vực, trạng thái, tìm theo tên) cho bản đồ và danh sách."""
    query = select(Store)
    if area:
        query = query.where(Store.area == area)
    if q:
        query = query.where(Store.name.ilike(f"%{q}%"))

    stores = (await db.execute(query.order_by(Store.name))).scalars().all()
    cams = await camera_aggregates(db)
    alerts = await alert_aggregates(db)

    items = [
        _store_payload(s, cams.get(s.id, {}), alerts.get(s.id, {})) for s in stores
    ]
    # Lọc theo `status` phải làm sau khi tổng hợp (status là giá trị dẫn xuất).
    # Số cửa hàng ở quy mô này nhỏ nên lọc và phân trang trong Python là đủ.
    if status:
        items = [i for i in items if i["status"] == status]

    total = len(items)
    page = items[offset: offset + limit]

    # Số cửa hàng theo khu vực — dùng cho chip lọc ở giao diện.
    areas: dict[str, int] = {}
    for s in stores:
        if s.area:
            areas[s.area] = areas.get(s.area, 0) + 1

    return {
        "stores": page,
        "total": total,
        "limit": limit,
        "offset": offset,
        "areas": [{"area": a, "count": c} for a, c in sorted(areas.items())],
    }


@router.get("/{store_id}")
async def get_store(
    store_id: str,
    current_user: User = Depends(require_permission("view_stores")),
    db: AsyncSession = Depends(get_db),
):
    """GET /api/stores/{id}: chi tiết cửa hàng và danh sách camera, mỗi camera kèm số cảnh báo đang mở và mức nghiêm trọng cao nhất."""
    store = (await db.execute(select(Store).where(Store.id == store_id))).scalar_one_or_none()
    if not store:
        raise HTTPException(404, "Cửa hàng không tồn tại")

    cams = await camera_aggregates(db)
    alerts = await alert_aggregates(db)
    payload = _store_payload(store, cams.get(store.id, {}), alerts.get(store.id, {}))

    cameras = (
        await db.execute(select(Camera).where(Camera.store_id == store_id).order_by(Camera.name))
    ).scalars().all()

    # Số cảnh báo mở theo từng camera — một truy vấn GROUP BY.
    per_cam = {
        row.camera_id: (row.open_alerts, int(row.max_severity) if row.max_severity else None)
        for row in await db.execute(
            select(
                Alert.camera_id,
                func.count().label("open_alerts"),
                func.max(_SEVERITY).label("max_severity"),
            )
            .where(Alert.is_acknowledged == False)  # noqa: E712
            .group_by(Alert.camera_id)
        )
    }

    payload["cameras"] = [
        camera_entry(
            c, store,
            open_alerts=per_cam.get(c.id, (0, None))[0],
            max_severity=per_cam.get(c.id, (0, None))[1],
        )
        for c in cameras
    ]
    return payload


@router.post("")
async def create_store(
    body: StoreCreate,
    current_user: User = Depends(require_permission("manage_stores")),
    db: AsyncSession = Depends(get_db),
):
    """POST /api/stores: thêm cửa hàng."""
    existing = (await db.execute(select(Store).where(Store.id == body.id))).scalar_one_or_none()
    if existing:
        raise HTTPException(400, f"Cửa hàng '{body.id}' đã tồn tại")

    store = Store(**body.model_dump(), created_at=time.time())
    db.add(store)
    await audit(
        db, user_id=current_user.id, action="store_created",
        resource_type="store", resource_id=store.id,
    )
    await db.commit()
    return {"success": True, "store_id": store.id}


@router.put("/{store_id}")
async def update_store(
    store_id: str,
    body: StoreUpdate,
    current_user: User = Depends(require_permission("manage_stores")),
    db: AsyncSession = Depends(get_db),
):
    """PUT /api/stores/{id}: sửa cửa hàng."""
    store = (await db.execute(select(Store).where(Store.id == store_id))).scalar_one_or_none()
    if not store:
        raise HTTPException(404, "Cửa hàng không tồn tại")

    for field, value in body.model_dump(exclude_unset=True).items():
        setattr(store, field, value)
    await audit(
        db, user_id=current_user.id, action="store_updated",
        resource_type="store", resource_id=store.id,
    )
    await db.commit()
    return {"success": True}


@router.delete("/{store_id}")
async def delete_store(
    store_id: str,
    current_user: User = Depends(require_permission("manage_stores")),
    db: AsyncSession = Depends(get_db),
):
    """DELETE /api/stores/{id}: xoá cửa hàng; từ chối (400) nếu cửa hàng còn camera. Ghi nhật ký thao tác."""
    store = (await db.execute(select(Store).where(Store.id == store_id))).scalar_one_or_none()
    if not store:
        raise HTTPException(404, "Cửa hàng không tồn tại")

    count = (await db.execute(
        select(func.count()).select_from(Camera).where(Camera.store_id == store_id)
    )).scalar()
    if count:
        raise HTTPException(
            400,
            f"Cửa hàng còn {count} camera. Chuyển camera sang cửa hàng khác trước khi xoá.",
        )

    await db.delete(store)
    await audit(
        db, user_id=current_user.id, action="store_deleted",
        resource_type="store", resource_id=store_id,
    )
    await db.commit()
    return {"success": True}
