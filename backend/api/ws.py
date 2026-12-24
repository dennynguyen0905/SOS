"""
WebSocket.

- `/ws/alerts`        : kênh trung tâm. Giữ nguyên đường dẫn và tên sự kiện cũ
                        (`connected`, `pong`, `new_alert`, `alert_acknowledged`),
                        thêm `alert_updated` và `camera_status`.
- `/ws/cameras/{id}`  : luồng phân tích của một camera, thay `/ws/detection`
                        của SOS-Camera (vốn không có camera_id).

Xác thực: token JWT qua query `?token=`. Bản cũ nhận MỌI kết nối không kiểm
tra gì — ai biết địa chỉ là xem được toàn bộ cảnh báo thời gian thực.
"""
import json
import logging
import time
from typing import Optional

from fastapi import APIRouter, Query, WebSocket, WebSocketDisconnect

from auth import decode_token_optional
from config import config
from services.camera_supervisor import supervisor
from services.ws_manager import CHANNEL_ALERTS, camera_channel, ws_manager

logger = logging.getLogger(__name__)
router = APIRouter(tags=["websocket"])

# 1008 = policy violation
WS_UNAUTHORIZED = 1008


async def _authorize(ws: WebSocket, token: Optional[str]) -> Optional[dict]:
    """Kiểm tra JWT gửi qua query ?token= của kết nối WebSocket; sai thì đóng kết nối."""
    payload = decode_token_optional(token)
    if payload is None:
        # Giai đoạn chuyển tiếp: cho qua nếu tắt bắt buộc xác thực, để frontend
        # cũ (chưa gửi token) không chết ngay khi đổi backend.
        if not config.ws_require_auth:
            logger.debug("WS không có token — cho qua vì WS_REQUIRE_AUTH=false")
            return {}
        await ws.close(code=WS_UNAUTHORIZED, reason="Token không hợp lệ")
        return None
    return payload


@router.websocket("/ws/alerts")
async def alerts_websocket(websocket: WebSocket, token: Optional[str] = Query(None)):
    """WebSocket /ws/alerts: đẩy cảnh báo mới và trạng thái camera tới mọi trang web đang mở."""
    user = await _authorize(websocket, token)
    if user is None:
        return

    await ws_manager.connect(websocket, CHANNEL_ALERTS)
    try:
        await websocket.send_text(json.dumps({
            "type": "connected",
            "message": "Connected to SOSAlert alert stream",
            "timestamp": time.time(),
        }))
        while True:
            data = await websocket.receive_text()
            if data == "ping":
                await websocket.send_text(
                    json.dumps({"type": "pong", "timestamp": time.time()})
                )
    except WebSocketDisconnect:
        pass
    finally:
        await ws_manager.disconnect(websocket, CHANNEL_ALERTS)


@router.websocket("/ws/cameras/{camera_id}")
async def camera_websocket(
    websocket: WebSocket, camera_id: str, token: Optional[str] = Query(None)
):
    """WebSocket /ws/cameras/{id}: đẩy điểm và hành vi phát hiện trực tiếp của một camera."""
    user = await _authorize(websocket, token)
    if user is None:
        return

    channel = camera_channel(camera_id)
    await ws_manager.connect(websocket, channel)
    try:
        worker = supervisor.get_worker(camera_id)
        await websocket.send_text(json.dumps({
            "type": "connected",
            "camera_id": camera_id,
            "has_worker": worker is not None,
            "timestamp": time.time(),
        }, default=str))
        while True:
            data = await websocket.receive_text()
            if data == "ping":
                await websocket.send_text(
                    json.dumps({"type": "pong", "timestamp": time.time()})
                )
    except WebSocketDisconnect:
        pass
    finally:
        await ws_manager.disconnect(websocket, channel)
