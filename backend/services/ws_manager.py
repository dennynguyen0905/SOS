"""
Quản lý kết nối WebSocket.

Hai kênh:
- `alerts`  : kênh chung của trung tâm (/ws/alerts) — new_alert, alert_acknowledged,
              alert_updated, camera_status. Giữ nguyên tên các sự kiện cũ.
- `camera:<id>` : luồng phân tích của một camera (/ws/cameras/{id}) — thay cho
              /ws/detection của SOS-Camera, nay có địa chỉ theo camera.
"""
import asyncio
import json
import logging
from collections import defaultdict

from fastapi import WebSocket

logger = logging.getLogger(__name__)

CHANNEL_ALERTS = "alerts"


def camera_channel(camera_id: str) -> str:
    return f"camera:{camera_id}"


class ConnectionManager:
    def __init__(self):
        self._channels: dict[str, set[WebSocket]] = defaultdict(set)
        self._lock = asyncio.Lock()

    async def connect(self, ws: WebSocket, channel: str = CHANNEL_ALERTS):
        await ws.accept()
        async with self._lock:
            self._channels[channel].add(ws)
        logger.info("📡 WS vào kênh %s (tổng %d)", channel, len(self._channels[channel]))

    async def disconnect(self, ws: WebSocket, channel: str = CHANNEL_ALERTS):
        async with self._lock:
            self._channels[channel].discard(ws)

    async def broadcast(self, message: dict, channel: str = CHANNEL_ALERTS):
        """Gửi cho mọi client của kênh; bỏ các kết nối đã chết."""
        targets = list(self._channels.get(channel, ()))
        if not targets:
            return
        data = json.dumps(message, ensure_ascii=False, default=str)
        dead = []
        for ws in targets:
            try:
                await ws.send_text(data)
            except Exception:
                dead.append(ws)
        if dead:
            async with self._lock:
                for ws in dead:
                    self._channels[channel].discard(ws)

    def count(self, channel: str = CHANNEL_ALERTS) -> int:
        return len(self._channels.get(channel, ()))


ws_manager = ConnectionManager()
