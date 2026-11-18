"""
Tác vụ nền: phát hiện camera ngoại tuyến và tự đóng cảnh báo treo.

Bản SOS-Monitor cũ KHÔNG có tác vụ nền nào, nên `is_online` không bao giờ về
False và cảnh báo không ai bấm thì mở mãi. Đây là phần làm mới hoàn toàn.
"""
import asyncio
import logging
import time

from sqlalchemy import select

from config import OPEN_STATUSES, STATUS_AUTO_CLOSED, STATUS_NEW, config
from database import AsyncSessionLocal
from models import Alert, Camera
from services.alert_service import change_status
from services.ws_manager import ws_manager

logger = logging.getLogger(__name__)


async def _scan_offline_cameras() -> int:
    """Camera không có tín hiệu quá `camera_offline_after_seconds` → ngoại tuyến."""
    now = time.time()
    cutoff = now - config.camera_offline_after_seconds
    changed = 0

    async with AsyncSessionLocal() as db:
        result = await db.execute(select(Camera).where(Camera.is_online == True))  # noqa: E712
        for cam in result.scalars().all():
            # Chưa bao giờ có tín hiệu: chỉ hạ xuống offline nếu bản ghi đã cũ
            # hơn ngưỡng, tránh đánh dấu sai camera vừa được thêm vào.
            last = cam.last_heartbeat or cam.created_at or 0
            if last > cutoff:
                continue
            cam.is_online = False
            changed += 1
            await db.commit()
            logger.info("📴 Camera %s ngoại tuyến (tín hiệu cuối %.0fs trước)",
                        cam.id, now - last if last else -1)
            await ws_manager.broadcast({
                "type": "camera_status",
                "camera_id": cam.id,
                "store_id": cam.store_id,
                "is_online": False,
                "last_heartbeat": cam.last_heartbeat,
            })
    return changed


async def _auto_close_stale_alerts() -> int:
    """
    Cảnh báo đang mở mà không có tín hiệu mới quá `alert_auto_close_minutes`
    → `auto_closed`.

    "Tín hiệu mới" là `alerts.timestamp`: mỗi webhook/phát hiện mới của camera
    đó đều đẩy mốc này lên (xem alert_service.create_or_update_alert). Không
    dùng `last_heartbeat` vì camera vẫn sống trong khi sự việc đã qua từ lâu.
    """
    now = time.time()
    cutoff = now - config.alert_auto_close_minutes * 60
    closed = 0

    async with AsyncSessionLocal() as db:
        result = await db.execute(
            select(Alert).where(
                Alert.is_acknowledged == False,  # noqa: E712
                Alert.timestamp < cutoff,
            )
        )
        for alert in result.scalars().all():
            status = alert.status or STATUS_NEW
            if status not in OPEN_STATUSES:
                continue
            await change_status(
                db,
                alert=alert,
                new_status=STATUS_AUTO_CLOSED,
                user_id=None,
                user_name="Hệ thống",
                notes=(
                    f"Tự đóng: không có tín hiệu mới trong "
                    f"{config.alert_auto_close_minutes} phút."
                ),
                reset_score=True,
            )
            closed += 1
            logger.info("⏱️  Tự đóng cảnh báo %s (camera %s)", alert.id, alert.camera_id)
    return closed


async def background_loop():
    """Vòng quét định kỳ. Lỗi ở một vòng không được làm chết tác vụ."""
    interval = config.background_scan_interval_seconds
    logger.info(
        "🔄 Tác vụ nền: quét mỗi %ds | offline > %ds | tự đóng > %d phút",
        interval, config.camera_offline_after_seconds, config.alert_auto_close_minutes,
    )
    while True:
        try:
            await _scan_offline_cameras()
            await _auto_close_stale_alerts()
        except asyncio.CancelledError:
            raise
        except Exception as e:
            logger.error("Lỗi tác vụ nền: %s", e, exc_info=True)
        await asyncio.sleep(interval)
