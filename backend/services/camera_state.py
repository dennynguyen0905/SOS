"""
Trạng thái online/offline của camera và sự kiện WebSocket `camera_status`.

Một nơi duy nhất phát `camera_status` — cả lên kênh chung `alerts` (dashboard,
danh sách) lẫn kênh riêng `camera:<id>` (màn Camera đang xem), để giao diện
đổi trạng thái không cần tải lại trang.
"""
import logging
import time
from typing import Optional

from sqlalchemy import select

from database import AsyncSessionLocal
from models import Camera
from services.ws_manager import camera_channel, ws_manager

logger = logging.getLogger(__name__)


async def broadcast_camera_status(
    camera_id: str, store_id: Optional[str], is_online: bool, last_heartbeat: Optional[float],
) -> None:
    """Đẩy sự kiện camera online/offline qua WebSocket để bản đồ và danh sách camera trên web đổi trạng thái ngay."""
    message = {
        "type": "camera_status",
        "camera_id": camera_id,
        "store_id": store_id,
        "is_online": is_online,
        "last_heartbeat": last_heartbeat,
    }
    await ws_manager.broadcast(message)
    await ws_manager.broadcast(message, camera_channel(camera_id))


async def mark_camera_alive(camera_id: str) -> None:
    """
    Ghi nhận camera còn sống: cập nhật `last_heartbeat`, đặt `is_online=True`
    và phát `camera_status` nếu trước đó đang ngoại tuyến.

    Worker nội bộ gọi hàm này định kỳ khi đọc được khung hình; ngưng gọi thì
    tác vụ nền (`background._scan_offline_cameras`) sẽ hạ camera xuống ngoại
    tuyến sau `camera_offline_after_seconds`.
    """
    async with AsyncSessionLocal() as db:
        camera = (await db.execute(select(Camera).where(Camera.id == camera_id))).scalar_one_or_none()
        if camera is None:
            return
        was_offline = not camera.is_online
        camera.is_online = True
        camera.last_heartbeat = time.time()
        store_id, last_heartbeat = camera.store_id, camera.last_heartbeat
        await db.commit()
    if was_offline:
        logger.info("📶 Camera %s trực tuyến", camera_id)
        await broadcast_camera_status(camera_id, store_id, True, last_heartbeat)
