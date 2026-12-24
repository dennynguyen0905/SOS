"""
Nghiệp vụ cảnh báo — một chỗ duy nhất tạo và đổi trạng thái cảnh báo.

Đây là thứ thay thế vòng webhook HTTP cũ (SOS-Camera → HTTP → SOS-Monitor).
Camera nội bộ gọi `create_or_update_alert` trực tiếp trong cùng tiến trình;
endpoint webhook của camera ngoài cũng gọi đúng hàm này, nên hai đường đi
cho ra dữ liệu giống nhau.
"""
import logging
import time
import uuid
from typing import Callable, Optional

from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from config import (
    ACKNOWLEDGED_STATUSES, ALLOWED_TRANSITIONS, CRITICAL_BEHAVIORS,
    OPEN_STATUSES, STATUS_AUTO_CLOSED, STATUS_FALSE_ALARM, STATUS_NEW,
    STATUS_RESOLVED, config,
)
from models import Alert, AuditLog, Camera, Store
from services.serializers import alert_summary, derive_severity, effective_status
from services.ws_manager import ws_manager

logger = logging.getLogger(__name__)

# Supervisor gắn hàm reset điểm vào đây lúc khởi động. Dùng hook thay vì import
# trực tiếp để alert_service không phụ thuộc vào phần AI (và để test được).
# Chữ ký: (camera_id: str) -> None
score_reset_hook: Optional[Callable[[str], None]] = None


def set_score_reset_hook(fn: Optional[Callable[[str], None]]) -> None:
    """Đăng ký hàm reset điểm hành vi của camera (main.py gắn hàm của supervisor),
    để khi người trực xử lý xong cảnh báo thì camera bắt đầu phiên mới với điểm 0.
    """
    global score_reset_hook
    score_reset_hook = fn


def _reset_camera_score(camera_id: str) -> None:
    """Gọi hook reset điểm cho một camera (bỏ qua nếu chưa gắn hook hoặc camera không chạy ở tiến trình này)."""
    if score_reset_hook is None:
        logger.debug("Chưa gắn score_reset_hook — bỏ qua reset điểm %s", camera_id)
        return
    try:
        # Hook trả False khi camera không có luồng trong tiến trình này.
        if score_reset_hook(camera_id) is False:
            logger.debug(
                "Camera %s không có luồng trong tiến trình — không có điểm để reset",
                camera_id,
            )
            return
        logger.info("🔓 Đã reset điểm hành vi của camera %s", camera_id)
    except Exception as e:
        logger.warning("⚠️  Không reset được điểm camera %s: %s", camera_id, e)


def compute_severity(
    alert_level: str,
    total_score: int,
    behaviors: Optional[list],
    explicit: Optional[int] = None,
) -> int:
    """
    1 = chú ý, 2 = báo động, 3 = nguy cấp.

    `explicit` là giá trị do nguồn gửi lên (score_engine hoặc nút báo động vật
    lý) — tôn trọng nó trước, chỉ tự suy khi không có.
    """
    if explicit in (1, 2, 3):
        return int(explicit)
    for b in behaviors or []:
        if not isinstance(b, dict):
            continue
        if b.get("auto_robbery") or b.get("behavior") in CRITICAL_BEHAVIORS:
            return 3
    if alert_level == "robbery" or total_score >= config.threshold_robbery:
        return 2
    return 1


async def _store_of(db: AsyncSession, camera: Camera) -> Optional[Store]:
    """Cửa hàng (Store) mà camera thuộc về, None nếu camera chưa gán cửa hàng."""
    if not camera.store_id:
        return None
    return (
        await db.execute(select(Store).where(Store.id == camera.store_id))
    ).scalar_one_or_none()


async def audit(
    db: AsyncSession,
    *,
    user_id: Optional[str],
    action: str,
    resource_type: Optional[str] = None,
    resource_id: Optional[str] = None,
    details: Optional[dict] = None,
    ip_address: Optional[str] = None,
) -> None:
    """Ghi một dòng nhật ký thao tác (ai, làm gì, trên đối tượng nào) vào bảng audit_logs."""
    db.add(AuditLog(
        user_id=user_id,
        action=action,
        resource_type=resource_type,
        resource_id=resource_id,
        details=details,
        timestamp=time.time(),
        ip_address=ip_address,
    ))


async def find_mergeable_alert(
    db: AsyncSession, camera_id: str, now: Optional[float] = None
) -> Optional[Alert]:
    """
    Cảnh báo đang mở GẦN NHẤT của camera, trong cửa sổ gộp.

    Bản cũ dùng `.first()` không ORDER BY nên lấy cảnh báo mở bất kỳ, và không
    giới hạn thời gian — đó là lý do một camera treo nhiều báo động "đang hoạt
    động" cùng lúc (YEU-CAU-BACKEND §2.4).
    """
    now = now or time.time()
    cutoff = now - config.alert_merge_window_seconds
    result = await db.execute(
        select(Alert)
        .where(
            Alert.camera_id == camera_id,
            # Chỉ gộp vào cảnh báo CHƯA ai tiếp nhận (new). Đã xác nhận/nhận xử lý
            # thì sự việc mới của camera phải hiện thành cảnh báo mới.
            Alert.is_acknowledged == False,  # noqa: E712
            Alert.timestamp >= cutoff,
        )
        .order_by(desc(Alert.timestamp))
        .limit(1)
    )
    alert = result.scalar_one_or_none()
    if alert and effective_status(alert) not in OPEN_STATUSES:
        return None
    return alert


async def create_or_update_alert(
    db: AsyncSession,
    *,
    camera: Camera,
    alert_level: str,
    total_score: int,
    behaviors: Optional[list] = None,
    timestamp: Optional[float] = None,
    alert_id: Optional[str] = None,
    severity: Optional[int] = None,
    stream_url: Optional[str] = None,
    stream_token: Optional[str] = None,
    stream_expires_at: Optional[float] = None,
    snapshots: Optional[list] = None,
    raw_payload: Optional[dict] = None,
    source: str = "internal",
) -> tuple[Alert, bool]:
    """
    Tạo cảnh báo mới, hoặc cập nhật cảnh báo đang mở nếu còn trong cửa sổ gộp.

    Trả về `(alert, is_new)`. Phát `new_alert` khi tạo mới, `alert_updated` khi
    nâng cấp mức độ của cảnh báo đang mở.
    """
    now = timestamp or time.time()
    alert_id = alert_id or str(uuid.uuid4())
    behaviors = behaviors or []
    severity = compute_severity(alert_level, total_score, behaviors, severity)

    camera.is_online = True
    camera.last_heartbeat = time.time()

    existing = await find_mergeable_alert(db, camera.id, now)
    # Cùng một sự việc (trùng alert_id) thì luôn gộp, kể cả ngoài cửa sổ.
    if existing is None and alert_id:
        existing = (
            await db.execute(select(Alert).where(Alert.id == alert_id))
        ).scalar_one_or_none()

    if existing is not None:
        escalated = (
            severity > derive_severity(existing)
            or total_score > (existing.total_score or 0)
        )
        existing.total_score = max(existing.total_score or 0, total_score)
        existing.behaviors = behaviors or existing.behaviors
        existing.timestamp = now
        if severity > derive_severity(existing):
            existing.severity = severity
        if severity >= 2:
            existing.alert_level = "robbery"
        if stream_token:
            existing.stream_token = stream_token
        if stream_url:
            existing.stream_url = stream_url
        if stream_expires_at:
            existing.stream_expires_at = stream_expires_at
        if snapshots:
            existing.snapshots = snapshots
        await db.commit()

        if escalated:
            store = await _store_of(db, camera)
            await ws_manager.broadcast({
                "type": "alert_updated",
                "alert_id": existing.id,
                "status": effective_status(existing),
                "severity": derive_severity(existing),
                "camera_id": camera.id,
                "store_id": camera.store_id,
                "alert": alert_summary(existing, camera, store),
            })
        return existing, False

    alert = Alert(
        id=alert_id,
        camera_id=camera.id,
        alert_level=alert_level,
        severity=severity,
        total_score=total_score,
        behaviors=behaviors,
        timestamp=now,
        stream_url=stream_url,
        stream_token=stream_token,
        stream_expires_at=stream_expires_at,
        snapshots=snapshots or [],
        status=STATUS_NEW,
        is_acknowledged=False,
        raw_payload=raw_payload,
    )
    db.add(alert)
    await audit(
        db, user_id=None, action="alert_created", resource_type="alert",
        resource_id=alert.id,
        details={"camera_id": camera.id, "severity": severity, "source": source},
    )
    await db.commit()

    store = await _store_of(db, camera)
    payload = alert_summary(alert, camera, store)
    logger.info(
        "🚨 Cảnh báo %s | camera %s | mức %s | severity %s | điểm %s",
        alert.id, camera.id, alert_level, severity, total_score,
    )
    await ws_manager.broadcast({
        "type": "new_alert",
        # Giữ nguyên hình dạng cũ của sự kiện new_alert để frontend cũ không vỡ,
        # chỉ thêm trường mới (store_*, severity).
        "alert": {
            **payload,
            "camera_lat": camera.lat,
            "camera_lon": camera.lon,
            "camera_location": camera.location,
            "hls_url": stream_url,
            "snapshots": (snapshots or [])[:3],
            "has_active_robbery": False,
        },
    })
    return alert, True


async def change_status(
    db: AsyncSession,
    *,
    alert: Alert,
    new_status: str,
    user_id: Optional[str] = None,
    user_name: Optional[str] = None,
    notes: Optional[str] = None,
    resolution: Optional[str] = None,
    reset_score: bool = False,
) -> Alert:
    """
    Đổi trạng thái cảnh báo, kiểm tra chuyển trạng thái hợp lệ.

    Ném 409 nếu chuyển không hợp lệ (ví dụ đã resolved mà lại review).
    """
    from fastapi import HTTPException  # import tại chỗ: service không gắn web framework

    current = effective_status(alert)
    if new_status != current and new_status not in ALLOWED_TRANSITIONS.get(current, set()):
        raise HTTPException(
            status_code=409,
            detail=f"Không thể chuyển cảnh báo từ '{current}' sang '{new_status}'",
        )

    now = time.time()
    alert.status = new_status
    if resolution:
        alert.resolution = resolution
    if notes:
        alert.notes = notes
    if user_id:
        alert.reviewed_by = user_id
        alert.reviewed_at = now

    if new_status in ACKNOWLEDGED_STATUSES:
        alert.is_acknowledged = True
        alert.acknowledged_at = now
        # auto_closed không có người bấm → không ghi acknowledged_by.
        if user_id:
            alert.acknowledged_by = user_id
    else:
        alert.is_acknowledged = False

    await audit(
        db, user_id=user_id, action=f"alert_{new_status}", resource_type="alert",
        resource_id=alert.id,
        details={"camera_id": alert.camera_id, "notes": notes, "resolution": resolution},
    )
    await db.commit()

    if reset_score:
        _reset_camera_score(alert.camera_id)

    camera = (
        await db.execute(select(Camera).where(Camera.id == alert.camera_id))
    ).scalar_one_or_none()
    store = await _store_of(db, camera) if camera else None

    await ws_manager.broadcast({
        "type": "alert_updated",
        "alert_id": alert.id,
        "status": new_status,
        "severity": derive_severity(alert),
        "camera_id": alert.camera_id,
        "store_id": camera.store_id if camera else None,
        "by": user_name,
        "timestamp": now,
        "alert": alert_summary(alert, camera, store),
    })
    # Sự kiện cũ — giữ để frontend hiện tại không vỡ.
    if new_status in (STATUS_RESOLVED, STATUS_FALSE_ALARM, STATUS_AUTO_CLOSED):
        await ws_manager.broadcast({
            "type": "alert_acknowledged",
            "alert_id": alert.id,
            "camera_id": alert.camera_id,
            "acknowledged_by": user_name,
            "timestamp": now,
        })
    return alert
