"""
Cảnh báo — danh sách giàu thông tin và vòng đời sự cố.

So với bản cũ: thêm bộ lọc theo cửa hàng/khu vực/thời gian/trạng thái/severity,
mỗi dòng có tên camera và tên cửa hàng (bản cũ chỉ có camera_id), và có đủ
Xác nhận / Báo nhầm / Đã xử lý thay vì một cờ đúng/sai.
"""
import time
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Body, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import desc, func, or_, select
from sqlalchemy.orm import defer
from sqlalchemy.ext.asyncio import AsyncSession

from auth import require_any_permission, require_permission
from config import (
    OPEN_STATUSES, STATUS_CONFIRMED, STATUS_FALSE_ALARM, STATUS_RESOLVED,
    STATUS_REVIEWING,
)
from database import get_db
from models import Alert, Camera, Store, User
from services.alert_service import change_status
from services.serializers import alert_detail, alert_summary, effective_status, is_open

router = APIRouter(prefix="/api/alerts", tags=["alerts"])


class AlertAction(BaseModel):
    """Dữ liệu gửi lên khi người trực xử lý cảnh báo (ghi chú, kết luận)."""
    notes: Optional[str] = None


def _parse_time(value: Optional[str], field: str) -> Optional[float]:
    """Nhận epoch (giây) hoặc ISO 8601."""
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        pass
    try:
        text = value.replace("Z", "+00:00")
        dt = datetime.fromisoformat(text)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.timestamp()
    except ValueError:
        raise HTTPException(400, f"Tham số '{field}' phải là epoch giây hoặc ISO 8601")


@router.get("")
async def list_alerts(
    camera_id: Optional[str] = Query(None),
    store_id: Optional[str] = Query(None),
    area: Optional[str] = Query(None),
    level: Optional[str] = Query(None, description="attention | robbery"),
    severity: Optional[int] = Query(None, ge=1, le=3),
    status: Optional[str] = Query(None, description="new|reviewing|confirmed|resolved|false_alarm|closed|auto_closed|open"),
    acknowledged: Optional[bool] = Query(None),
    from_: Optional[str] = Query(None, alias="from"),
    to: Optional[str] = Query(None),
    limit: int = Query(default=50, le=200),
    offset: int = Query(default=0),
    current_user: User = Depends(require_permission("view_alerts")),
    db: AsyncSession = Depends(get_db),
):
    # Join cửa hàng để lọc theo store/area và trả kèm tên trong một lượt.
    """GET /api/alerts: danh sách cảnh báo có lọc (camera, cửa hàng, khu vực, mức, độ nghiêm trọng,
    trạng thái, khoảng thời gian), mới nhất trước, có phân trang."""
    query = (
        select(Alert, Camera, Store)
        .join(Camera, Camera.id == Alert.camera_id)
        .outerjoin(Store, Store.id == Camera.store_id)
        .options(defer(Alert.raw_payload))
    )

    if camera_id:
        query = query.where(Alert.camera_id == camera_id)
    if store_id:
        query = query.where(Camera.store_id == store_id)
    if area:
        query = query.where(Store.area == area)
    if level:
        query = query.where(Alert.alert_level == level)
    if severity:
        query = query.where(Alert.severity == severity)
    if acknowledged is not None:
        query = query.where(Alert.is_acknowledged == acknowledged)

    if status == "open":
        query = query.where(Alert.is_acknowledged == False)  # noqa: E712
    elif status:
        if status in OPEN_STATUSES:
            # Bản ghi cũ chưa có cột status: coi chưa xử lý là "new".
            cond = Alert.status == status
            if status == "new":
                cond = or_(cond, Alert.status.is_(None))
            query = query.where(cond, Alert.is_acknowledged == False)  # noqa: E712
        else:
            query = query.where(Alert.status == status)

    ts_from = _parse_time(from_, "from")
    ts_to = _parse_time(to, "to")
    if ts_from is not None:
        query = query.where(Alert.timestamp >= ts_from)
    if ts_to is not None:
        query = query.where(Alert.timestamp <= ts_to)

    total = (await db.execute(
        select(func.count()).select_from(query.order_by(None).subquery())
    )).scalar()

    rows = (await db.execute(
        query.order_by(desc(Alert.timestamp)).limit(limit).offset(offset)
    )).all()

    return {
        "alerts": [alert_summary(a, c, s) for a, c, s in rows],
        "total": total,
        "limit": limit,
        "offset": offset,
    }


async def _load(db: AsyncSession, alert_id: str):
    """Lấy một cảnh báo kèm camera và cửa hàng; không có thì lỗi 404."""
    row = (await db.execute(
        select(Alert, Camera, Store)
        .join(Camera, Camera.id == Alert.camera_id)
        .outerjoin(Store, Store.id == Camera.store_id)
        .where(Alert.id == alert_id)
    )).first()
    if not row:
        raise HTTPException(404, "Cảnh báo không tồn tại")
    return row


@router.get("/{alert_id}")
async def get_alert(
    alert_id: str,
    current_user: User = Depends(require_permission("view_alerts")),
    db: AsyncSession = Depends(get_db),
):
    """GET /api/alerts/{id}: chi tiết một cảnh báo (camera, cửa hàng, hành vi, ảnh bằng chứng, ghi chú, trạng thái xử lý)."""
    alert, camera, store = await _load(db, alert_id)
    return alert_detail(alert, camera, store)


# ── Vòng đời sự cố ────────────────────────────────────────────────────────────
# new → reviewing → confirmed → resolved | (new|reviewing) → false_alarm → closed

@router.post("/{alert_id}/review")
async def review_alert(
    alert_id: str,
    current_user: User = Depends(require_any_permission("review_alerts", "acknowledge_alerts")),
    db: AsyncSession = Depends(get_db),
):
    """Điều hành viên nhận việc — "đang xem xét"."""
    alert, _, _ = await _load(db, alert_id)
    await change_status(
        db, alert=alert, new_status=STATUS_REVIEWING,
        user_id=current_user.id, user_name=current_user.full_name,
        reset_score=True,
    )
    return {"success": True, "alert_id": alert_id, "status": STATUS_REVIEWING}


@router.post("/{alert_id}/confirm")
async def confirm_alert(
    alert_id: str,
    body: AlertAction = Body(default=AlertAction()),
    current_user: User = Depends(require_any_permission("review_alerts", "acknowledge_alerts")),
    db: AsyncSession = Depends(get_db),
):
    """Xác nhận đây là sự cố thật — vẫn đang mở, chưa xử lý xong."""
    alert, _, _ = await _load(db, alert_id)
    await change_status(
        db, alert=alert, new_status=STATUS_CONFIRMED, resolution="confirmed",
        user_id=current_user.id, user_name=current_user.full_name, notes=body.notes,
        reset_score=True,  # operator đã tiếp nhận → camera sẵn sàng báo sự việc mới
    )
    return {"success": True, "alert_id": alert_id, "status": STATUS_CONFIRMED}


@router.post("/{alert_id}/false-alarm")
async def false_alarm(
    alert_id: str,
    body: AlertAction = Body(default=AlertAction()),
    current_user: User = Depends(require_any_permission("review_alerts", "acknowledge_alerts")),
    db: AsyncSession = Depends(get_db),
):
    """
    Báo nhầm — đóng sự việc và reset điểm.

    Nhãn này được giữ lại để hiệu chỉnh ngưỡng và đánh giá chất lượng mô hình,
    nên đừng xoá bản ghi.
    """
    alert, _, _ = await _load(db, alert_id)
    await change_status(
        db, alert=alert, new_status=STATUS_FALSE_ALARM, resolution="false_alarm",
        user_id=current_user.id, user_name=current_user.full_name,
        notes=body.notes, reset_score=True,
    )
    return {"success": True, "alert_id": alert_id, "status": STATUS_FALSE_ALARM}


@router.post("/{alert_id}/resolve")
async def resolve_alert(
    alert_id: str,
    body: AlertAction = Body(default=AlertAction()),
    current_user: User = Depends(require_permission("acknowledge_alerts")),
    db: AsyncSession = Depends(get_db),
):
    """Đã xử lý xong — đóng sự việc và reset điểm hành vi của camera."""
    alert, _, _ = await _load(db, alert_id)
    await change_status(
        db, alert=alert, new_status=STATUS_RESOLVED,
        user_id=current_user.id, user_name=current_user.full_name,
        notes=body.notes, reset_score=True,
    )
    return {"success": True, "alert_id": alert_id, "status": STATUS_RESOLVED}


@router.post("/{alert_id}/acknowledge")
async def acknowledge_alert(
    alert_id: str,
    body: AlertAction = Body(default=AlertAction()),
    current_user: User = Depends(require_permission("acknowledge_alerts")),
    db: AsyncSession = Depends(get_db),
):
    """
    Endpoint CŨ — giữ nguyên đường dẫn và hình dạng phản hồi để frontend hiện
    tại không vỡ. Hoạt động đúng như `resolve`.
    """
    alert, _, _ = await _load(db, alert_id)
    if not is_open(alert):
        raise HTTPException(400, "Cảnh báo đã được xử lý")
    await change_status(
        db, alert=alert, new_status=STATUS_RESOLVED,
        user_id=current_user.id, user_name=current_user.full_name,
        notes=body.notes, reset_score=True,
    )
    return {"success": True, "alert_id": alert_id, "score_reset": True}
