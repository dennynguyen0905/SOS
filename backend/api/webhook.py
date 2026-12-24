"""
Webhook nhận cảnh báo từ camera/thiết bị NGOÀI hệ thống.

Camera nội bộ không đi qua đây nữa (gọi thẳng alert_service trong cùng tiến
trình), nhưng endpoint được giữ nguyên đường dẫn và hình dạng phản hồi để
thiết bị đang tích hợp không vỡ.

Khác bản cũ:
- Ảnh lưu thành ĐƯỜNG DẪN TƯƠNG ĐỐI `/snapshots/<file>`, không còn URL tuyệt
  đối kèm cổng 8002 (cổng đó không nằm trong ingress Cloudflare).
- Tự đăng ký camera lạ phải bật rõ ràng bằng `ALLOW_WEBHOOK_AUTOREGISTER`.
- Hạ mức log từ warning xuống debug (bản cũ log warning cho MỌI webhook hợp lệ).
"""
import base64
import logging
import os
import secrets
import time
import uuid
from typing import Optional

from fastapi import APIRouter, Body, Depends, Header, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from config import config
from database import get_db
from models import Camera
from services.alert_service import create_or_update_alert

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/webhook", tags=["webhook"])


def _save_snapshots(alert_id: str, raw_snapshots: list) -> list[str]:
    """Giải mã base64 và ghi ra file; trả về đường dẫn tương đối."""
    urls: list[str] = []
    os.makedirs(config.snapshot_dir, exist_ok=True)
    for idx, b64_str in enumerate(raw_snapshots or []):
        if not isinstance(b64_str, str):
            continue
        try:
            if b64_str.startswith("data:image") and "," in b64_str:
                _, b64_data = b64_str.split(",", 1)
            else:
                b64_data = b64_str
            filename = f"{alert_id}_{idx}.jpg"
            with open(os.path.join(config.snapshot_dir, filename), "wb") as f:
                f.write(base64.b64decode(b64_data))
            urls.append(f"/snapshots/{filename}")
        except Exception as e:
            logger.error("Không lưu được ảnh %d của cảnh báo %s: %s", idx, alert_id, e)
    return urls


@router.post("/alert")
async def receive_alert(
    payload: dict = Body(...),
    x_webhook_key: Optional[str] = Header(None, alias="X-Webhook-Key"),
    x_camera_id: Optional[str] = Header(None, alias="X-Camera-ID"),
    db: AsyncSession = Depends(get_db),
):
    """POST /api/webhook/alert: nhận cảnh báo từ thiết bị ngoài (camera AI khác, nút bấm khẩn cấp)
    có khoá X-Webhook-Key hợp lệ, rồi tạo cảnh báo như camera nội bộ.
    """
    camera_data = payload.get("camera", {}) or {}
    camera_id = camera_data.get("id") or x_camera_id
    if not camera_id:
        raise HTTPException(400, "Thiếu X-Camera-ID hoặc camera.id trong payload")
    if not x_webhook_key:
        raise HTTPException(401, "Thiếu header X-Webhook-Key")

    camera = (
        await db.execute(select(Camera).where(Camera.id == camera_id))
    ).scalar_one_or_none()

    master_key = config.webhook_api_key or ""
    key_is_master = bool(master_key) and secrets.compare_digest(x_webhook_key, master_key)

    if camera is None:
        if config.allow_webhook_autoregister and key_is_master:
            camera = Camera(
                id=camera_id,
                name=camera_data.get("name") or f"Camera {camera_id}",
                location=camera_data.get("location") or "Vị trí mặc định",
                lat=camera_data.get("lat", 10.7769),
                lon=camera_data.get("lon", 106.7009),
                stream_api_url=camera_data.get("stream_url"),
                webhook_key=x_webhook_key,
                is_active=True,
                is_online=True,
                created_at=time.time(),
            )
            db.add(camera)
            await db.flush()
            logger.info("✅ Tự đăng ký camera lạ '%s' bằng khoá chính", camera_id)
        else:
            logger.warning("⛔ Webhook từ camera chưa đăng ký '%s' — từ chối", camera_id)
            raise HTTPException(
                status.HTTP_401_UNAUTHORIZED,
                "Camera chưa được đăng ký. Tạo camera trong hệ thống trước.",
            )
    else:
        cam_key = camera.webhook_key or ""
        key_ok = bool(cam_key) and secrets.compare_digest(x_webhook_key, cam_key)
        if not key_ok and not key_is_master:
            if not cam_key:
                # Camera chưa có khoá: gắn khoá đang dùng (một lần).
                camera.webhook_key = x_webhook_key
                logger.info("🔑 Gắn webhook key cho camera '%s'", camera_id)
            else:
                logger.warning("⛔ Webhook key sai cho camera '%s'", camera_id)
                raise HTTPException(
                    status.HTTP_401_UNAUTHORIZED,
                    "Webhook key không hợp lệ cho camera này",
                )

    alert_data = payload.get("alert", {}) or {}
    stream_data = payload.get("stream", {}) or {}
    alert_id = payload.get("alert_id") or str(uuid.uuid4())

    logger.debug(
        "📨 Webhook: cảnh báo %s từ camera %s | mức %s",
        alert_id, camera_id, alert_data.get("level"),
    )

    snapshot_urls = _save_snapshots(alert_id, payload.get("snapshots", []))

    alert, is_new = await create_or_update_alert(
        db,
        camera=camera,
        alert_id=alert_id,
        alert_level=alert_data.get("level", "attention"),
        total_score=alert_data.get("total_score", 0),
        behaviors=alert_data.get("behaviors", []),
        timestamp=alert_data.get("timestamp"),
        severity=alert_data.get("severity"),
        stream_url=stream_data.get("hls_url") or stream_data.get("url"),
        stream_token=stream_data.get("token"),
        stream_expires_at=stream_data.get("expires_at"),
        snapshots=snapshot_urls,
        raw_payload=payload,
        source="webhook",
    )

    return {
        "success": True,
        "alert_id": alert.id,
        "is_new": is_new,
        "received_at": time.time(),
    }
