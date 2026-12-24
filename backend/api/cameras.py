"""
Camera — quản lý bản ghi và các endpoint theo camera.

Điểm khác bản cũ:
- Có bộ lọc `store_id`, `online`, `q`; mỗi dòng kèm tên cửa hàng và khu vực.
- Số cảnh báo đang mở tính bằng MỘT truy vấn GROUP BY (bản cũ chạy một truy
  vấn cho mỗi camera — N+1).
- Các endpoint trạng thái/luồng trước đây nằm ở SOS-Camera cổng 8001 và không
  có camera_id, giờ chuyển về đây theo từng camera.
"""
import secrets
import time
from typing import Optional

from fastapi import APIRouter, Body, Depends, Header, HTTPException, Query, Request
from pydantic import BaseModel
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from auth import get_current_user, require_permission
from config import BEHAVIOR_SCORES, OPEN_STATUSES, SEVERITY_LABELS, STATUS_RESOLVED, config
from database import get_db
from models import Alert, Camera, Store, User
from services.alert_service import audit, change_status
from services.camera_supervisor import supervisor
from services.serializers import camera_entry

router = APIRouter(prefix="/api/cameras", tags=["cameras"])


class CameraCreate(BaseModel):
    """Dữ liệu tạo camera mới (mã, tên, vị trí, cửa hàng, nguồn RTSP/file...)."""
    id: str
    name: str
    location: str
    store_id: Optional[str] = None
    type: Optional[str] = "ngan_hang"
    lat: float
    lon: float
    rtsp_url: Optional[str] = None
    stream_api_url: Optional[str] = None
    detection_interval_ms: Optional[int] = None
    notes: Optional[str] = None


class CameraUpdate(BaseModel):
    """Dữ liệu sửa camera (chỉ các trường được gửi mới đổi)."""
    name: Optional[str] = None
    location: Optional[str] = None
    store_id: Optional[str] = None
    type: Optional[str] = None
    lat: Optional[float] = None
    lon: Optional[float] = None
    rtsp_url: Optional[str] = None
    stream_api_url: Optional[str] = None
    detection_interval_ms: Optional[int] = None
    is_active: Optional[bool] = None
    notes: Optional[str] = None


def generate_webhook_key() -> str:
    """Khoá webhook 40 ký tự, sinh bằng nguồn ngẫu nhiên an toàn."""
    return "whk_" + secrets.token_hex(18)


async def _open_alert_counts(db: AsyncSession) -> dict[str, tuple[int, Optional[int]]]:
    """{camera_id: (số cảnh báo mở, severity cao nhất)} — một truy vấn."""
    from sqlalchemy import case
    severity = func.coalesce(
        Alert.severity, case((Alert.alert_level == "robbery", 2), else_=1)
    )
    rows = await db.execute(
        select(
            Alert.camera_id,
            func.count().label("cnt"),
            func.max(severity).label("max_sev"),
        )
        .where(Alert.is_acknowledged == False)  # noqa: E712
        .group_by(Alert.camera_id)
    )
    return {
        r.camera_id: (r.cnt, int(r.max_sev) if r.max_sev else None) for r in rows
    }


async def _get_camera(db: AsyncSession, camera_id: str) -> Camera:
    """Lấy camera theo mã; không có thì lỗi 404."""
    camera = (
        await db.execute(select(Camera).where(Camera.id == camera_id))
    ).scalar_one_or_none()
    if not camera:
        raise HTTPException(404, "Camera không tồn tại")
    return camera


@router.get("")
async def list_cameras(
    store_id: Optional[str] = Query(None),
    area: Optional[str] = Query(None),
    online: Optional[bool] = Query(None),
    q: Optional[str] = Query(None),
    limit: int = Query(default=50, le=200),
    offset: int = Query(default=0),
    current_user: User = Depends(require_permission("view_cameras")),
    db: AsyncSession = Depends(get_db),
):
    """GET /api/cameras: danh sách camera (lọc cửa hàng, khu vực, online) kèm số cảnh báo đang mở và mức nghiêm trọng cao nhất."""
    query = select(Camera, Store).outerjoin(Store, Store.id == Camera.store_id)
    if store_id:
        query = query.where(Camera.store_id == store_id)
    if area:
        query = query.where(Store.area == area)
    if online is not None:
        query = query.where(Camera.is_online == online)
    if q:
        query = query.where(Camera.name.ilike(f"%{q}%"))

    total = (await db.execute(
        select(func.count()).select_from(query.subquery())
    )).scalar()

    rows = (await db.execute(
        query.order_by(Camera.name).limit(limit).offset(offset)
    )).all()

    from auth import has_permission
    can_manage = has_permission(current_user, "manage_cameras")
    counts = await _open_alert_counts(db)

    return {
        "cameras": [
            camera_entry(
                c, s,
                open_alerts=counts.get(c.id, (0, None))[0],
                max_severity=counts.get(c.id, (0, None))[1],
                include_webhook=can_manage,
            )
            for c, s in rows
        ],
        "total": total,
        "limit": limit,
        "offset": offset,
    }


@router.get("/{camera_id}")
async def get_camera(
    camera_id: str,
    current_user: User = Depends(require_permission("view_cameras")),
    db: AsyncSession = Depends(get_db),
):
    """GET /api/cameras/{id}: chi tiết một camera và trạng thái phân tích trực tiếp (điểm, hành vi)."""
    camera = await _get_camera(db, camera_id)
    store = (
        await db.execute(select(Store).where(Store.id == camera.store_id))
    ).scalar_one_or_none() if camera.store_id else None
    counts = await _open_alert_counts(db)

    from auth import has_permission
    entry = camera_entry(
        camera, store,
        open_alerts=counts.get(camera.id, (0, None))[0],
        max_severity=counts.get(camera.id, (0, None))[1],
        include_webhook=has_permission(current_user, "manage_cameras"),
    )
    entry["worker"] = supervisor.describe(camera_id)
    return entry


@router.post("")
async def create_camera(
    body: CameraCreate,
    current_user: User = Depends(require_permission("manage_cameras")),
    db: AsyncSession = Depends(get_db),
):
    """POST /api/cameras: thêm camera, sinh khoá webhook (chỉ trả về một lần); có nguồn video thì khởi động luồng phân tích ngay."""
    existing = (
        await db.execute(select(Camera).where(Camera.id == body.id))
    ).scalar_one_or_none()
    if existing:
        raise HTTPException(400, f"Camera ID '{body.id}' đã tồn tại")

    if body.store_id:
        store = (
            await db.execute(select(Store).where(Store.id == body.store_id))
        ).scalar_one_or_none()
        if not store:
            raise HTTPException(400, f"Cửa hàng '{body.store_id}' không tồn tại")

    webhook_key = generate_webhook_key()
    camera = Camera(**body.model_dump(), webhook_key=webhook_key, created_at=time.time())
    db.add(camera)
    await audit(
        db, user_id=current_user.id, action="camera_created",
        resource_type="camera", resource_id=camera.id,
    )
    await db.commit()

    # Có rtsp_url thì dựng worker ngay, không cần khởi động lại tiến trình.
    await supervisor.sync_camera(camera.id)

    # Khoá đầy đủ chỉ trả về MỘT lần, lúc tạo.
    return {"success": True, "camera_id": camera.id, "webhook_key": webhook_key}


@router.put("/{camera_id}")
async def update_camera(
    camera_id: str,
    body: CameraUpdate,
    current_user: User = Depends(require_permission("manage_cameras")),
    db: AsyncSession = Depends(get_db),
):
    """PUT /api/cameras/{id}: sửa camera; đổi nguồn video, bật/tắt hoặc đổi nhịp phân tích thì khởi động lại luồng phân tích."""
    camera = await _get_camera(db, camera_id)
    changes = body.model_dump(exclude_unset=True)
    for field, value in changes.items():
        setattr(camera, field, value)
    await audit(
        db, user_id=current_user.id, action="camera_updated",
        resource_type="camera", resource_id=camera.id,
        details={"fields": list(changes)},
    )
    await db.commit()

    # Đổi rtsp_url / is_active / nhịp phân tích → dựng lại worker.
    if {"rtsp_url", "is_active", "detection_interval_ms"} & set(changes):
        await supervisor.sync_camera(camera_id, restart=True)
    return {"success": True}


@router.delete("/{camera_id}")
async def delete_camera(
    camera_id: str,
    current_user: User = Depends(require_permission("manage_cameras")),
    db: AsyncSession = Depends(get_db),
):
    """DELETE /api/cameras/{id}: dừng luồng phân tích và xoá camera."""
    camera = await _get_camera(db, camera_id)
    await supervisor.stop_camera(camera_id)
    await db.delete(camera)
    await audit(
        db, user_id=current_user.id, action="camera_deleted",
        resource_type="camera", resource_id=camera_id,
    )
    await db.commit()
    return {"success": True}


@router.post("/{camera_id}/regenerate-key")
async def regenerate_webhook_key(
    camera_id: str,
    current_user: User = Depends(require_permission("manage_cameras")),
    db: AsyncSession = Depends(get_db),
):
    """POST /api/cameras/{id}/regenerate-key: tạo khoá webhook mới cho thiết bị bên ngoài gửi cảnh báo."""
    camera = await _get_camera(db, camera_id)
    new_key = generate_webhook_key()
    camera.webhook_key = new_key
    await audit(
        db, user_id=current_user.id, action="camera_key_regenerated",
        resource_type="camera", resource_id=camera_id,
    )
    await db.commit()
    return {
        "success": True,
        "camera_id": camera_id,
        "webhook_key": new_key,
        "message": "Key mới đã được tạo. Cập nhật vào cấu hình thiết bị gửi webhook.",
    }


@router.post("/{camera_id}/heartbeat")
async def camera_heartbeat(
    camera_id: str,
    x_webhook_key: Optional[str] = Header(None, alias="X-Webhook-Key"),
    db: AsyncSession = Depends(get_db),
):
    """
    Nhịp sống cho camera NGOÀI hệ thống (xác thực bằng X-Webhook-Key như webhook).

    Camera nội bộ không dùng endpoint này: worker tự gọi
    `services.camera_state.mark_camera_alive` định kỳ khi đọc được khung hình.
    """
    camera = await _get_camera(db, camera_id)
    if not x_webhook_key or not camera.webhook_key or \
            not secrets.compare_digest(x_webhook_key, camera.webhook_key):
        raise HTTPException(401, "Webhook key không hợp lệ cho camera này")

    was_offline = not camera.is_online
    camera.is_online = True
    camera.last_heartbeat = time.time()
    await db.commit()

    if was_offline:
        from services.camera_state import broadcast_camera_status
        await broadcast_camera_status(camera.id, camera.store_id, True, camera.last_heartbeat)
    return {"success": True, "camera_id": camera_id, "last_heartbeat": camera.last_heartbeat}


@router.post("/{camera_id}/alerts/acknowledge-all")
async def acknowledge_all(
    camera_id: str,
    body: dict = Body(default={}),
    current_user: User = Depends(require_permission("acknowledge_alerts")),
    db: AsyncSession = Depends(get_db),
):
    """Xử lý hàng loạt mọi cảnh báo đang mở của một camera."""
    await _get_camera(db, camera_id)
    rows = (await db.execute(
        select(Alert).where(
            Alert.camera_id == camera_id,
            # Gồm cả reviewing/confirmed: đã tiếp nhận nhưng chưa "Đã xử lý".
            or_(
                Alert.is_acknowledged == False,  # noqa: E712
                Alert.status.in_(OPEN_STATUSES),
            ),
        )
    )).scalars().all()

    notes = body.get("notes") if isinstance(body, dict) else None
    handled = []
    for alert in rows:
        await change_status(
            db, alert=alert, new_status=STATUS_RESOLVED,
            user_id=current_user.id, user_name=current_user.full_name,
            notes=notes, reset_score=False,
        )
        handled.append(alert.id)

    # Reset điểm một lần cho cả lô.
    if handled:
        from services.alert_service import _reset_camera_score
        _reset_camera_score(camera_id)

    return {"success": True, "camera_id": camera_id, "count": len(handled), "alert_ids": handled}


# ── Trạng thái và cấu hình nhận dạng (trước ở SOS-Camera :8001) ───────────────

@router.get("/{camera_id}/config")
async def camera_detection_config(
    camera_id: str,
    current_user: User = Depends(require_permission("view_cameras")),
    db: AsyncSession = Depends(get_db),
):
    """
    Ngưỡng điểm và bảng điểm hành vi — giao diện PHẢI lấy từ đây, không hardcode.
    Ngưỡng thật là 8/10, không phải 15 như bản thiết kế HTML đang vẽ.
    """
    camera = await _get_camera(db, camera_id)
    return {
        "camera": {
            "id": camera.id,
            "name": camera.name,
            "rtsp_url": camera.rtsp_url,
            "detection_interval_ms": camera.detection_interval_ms
                                     or supervisor.effective_interval_ms(),
        },
        "thresholds": {
            "attention": config.threshold_attention,
            "robbery": config.threshold_robbery,
        },
        "severity_labels": SEVERITY_LABELS,
        "behavior_scores": BEHAVIOR_SCORES,
        "stream_token_ttl": config.stream_token_ttl_seconds,
    }


@router.get("/{camera_id}/status")
async def camera_status(
    camera_id: str,
    current_user: User = Depends(require_permission("view_cameras")),
    db: AsyncSession = Depends(get_db),
):
    """Điểm hiện tại, hành vi đang cộng điểm, trạng thái RTSP của một camera."""
    camera = await _get_camera(db, camera_id)
    worker = supervisor.get_worker(camera_id)
    if worker is None:
        return {
            "camera_id": camera_id,
            "has_worker": False,
            "is_online": camera.is_online,
            "last_heartbeat": camera.last_heartbeat,
            "message": "Camera này không có luồng phân tích trong tiến trình "
                       "(chưa cấu hình rtsp_url, đã tắt, hoặc là camera ngoài).",
        }
    return {"camera_id": camera_id, "has_worker": True, **worker.status()}
