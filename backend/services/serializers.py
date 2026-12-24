"""
Chuyển bản ghi DB thành payload API.

Tập trung ở một chỗ để danh sách cảnh báo, chi tiết cảnh báo, dashboard và sự
kiện WebSocket luôn nói cùng một thứ tiếng — bản cũ mỗi nơi trả một hình dạng
khác nhau nên frontend phải đoán.
"""
import re
from typing import Optional

from config import ACKNOWLEDGED_STATUSES, OPEN_STATUSES, SEVERITY_LABELS, STATUS_NEW
from models import Alert, Camera, Store

# URL tuyệt đối kiểu "http://10.0.0.5:8002/snapshots/abc.jpg" do bản cũ ghi vào DB.
_ABS_SNAPSHOT = re.compile(r"^https?://[^/]+(/snapshots/.+)$", re.IGNORECASE)


def normalize_snapshot(url: Optional[str]) -> Optional[str]:
    """
    Đưa URL ảnh về đường dẫn tương đối để dùng được qua domain/HTTPS.

    Bản cũ ghi URL tuyệt đối kèm cổng 8002 — cổng đó không nằm trong ingress
    Cloudflare nên ảnh hỏng hoàn toàn khi xem qua sos.dtree.dev. Dữ liệu cũ
    còn có thể là data URL base64, giữ nguyên.
    """
    if not url:
        return None
    if url.startswith("data:"):
        return url
    m = _ABS_SNAPSHOT.match(url)
    if m:
        return m.group(1)
    if url.startswith("/"):
        return url
    return f"/snapshots/{url.lstrip('/')}"


def normalize_snapshots(snapshots) -> list:
    """Chuẩn hoá danh sách ảnh của cảnh báo (chuỗi hoặc list) về list URL hợp lệ."""
    if not snapshots:
        return []
    if isinstance(snapshots, str):
        snapshots = [snapshots]
    return [s for s in (normalize_snapshot(x) for x in snapshots) if s]


def effective_status(alert: Alert) -> str:
    """
    Trạng thái của cảnh báo, suy ra được cả với bản ghi cũ chưa có cột `status`.
    """
    if alert.status:
        return alert.status
    return "resolved" if alert.is_acknowledged else STATUS_NEW


def is_open(alert: Alert) -> bool:
    """Cảnh báo còn mở (chưa xử lý xong) không."""
    return effective_status(alert) in OPEN_STATUSES


def derive_severity(alert: Alert) -> int:
    """
    `severity` cho bản ghi cũ chưa có cột này:
      3 nếu trong behaviors có hành vi auto_robbery (vũ khí) hoặc tiếng súng,
      2 nếu alert_level = robbery, còn lại 1.
    """
    if alert.severity:
        return alert.severity
    for b in alert.behaviors or []:
        if not isinstance(b, dict):
            continue
        if b.get("auto_robbery") or b.get("behavior") == "gunshot":
            return 3
    return 2 if alert.alert_level == "robbery" else 1


def alert_summary(
    alert: Alert,
    camera: Optional[Camera] = None,
    store: Optional[Store] = None,
) -> dict:
    """Một dòng cảnh báo cho danh sách/dashboard — không kèm ảnh nặng."""
    snapshots = normalize_snapshots(alert.snapshots)
    status = effective_status(alert)
    severity = derive_severity(alert)
    return {
        "id": alert.id,
        "camera_id": alert.camera_id,
        "camera_name": camera.name if camera else None,
        "store_id": (store.id if store else (camera.store_id if camera else None)),
        "store_name": store.name if store else None,
        "area": store.area if store else None,
        "level": alert.alert_level,
        "severity": severity,
        "severity_label": SEVERITY_LABELS.get(severity),
        "score": alert.total_score,
        "behaviors": alert.behaviors,
        "timestamp": alert.timestamp,
        "status": status,
        "is_open": status in OPEN_STATUSES,
        "resolution": alert.resolution,
        "stream_url": alert.stream_url,
        "stream_token": alert.stream_token,
        "stream_expires_at": alert.stream_expires_at,
        "snapshot_count": len(snapshots),
        "first_snapshot_url": snapshots[0] if snapshots else None,
        # Giữ trường cũ: danh sách rỗng trong API danh sách (ảnh có thể rất nặng).
        "snapshots": [],
        "is_acknowledged": status in ACKNOWLEDGED_STATUSES or bool(alert.is_acknowledged),
        "acknowledged_at": alert.acknowledged_at,
        "reviewed_at": alert.reviewed_at,
    }


def alert_detail(
    alert: Alert,
    camera: Optional[Camera] = None,
    store: Optional[Store] = None,
) -> dict:
    """Chi tiết một cảnh báo — kèm đủ ảnh bằng chứng."""
    data = alert_summary(alert, camera, store)
    data["snapshots"] = normalize_snapshots(alert.snapshots)
    data["notes"] = alert.notes
    data["camera_lat"] = camera.lat if camera else None
    data["camera_lon"] = camera.lon if camera else None
    data["camera_location"] = camera.location if camera else None
    return data


def camera_entry(
    camera: Camera,
    store: Optional[Store] = None,
    open_alerts: int = 0,
    max_severity: Optional[int] = None,
    include_webhook: bool = False,
) -> dict:
    """Đổi một bản ghi Camera thành dict JSON cho API: thông tin camera, cửa hàng,
    số cảnh báo đang mở, mức nghiêm trọng cao nhất (và URL webhook nếu được phép xem).
    """
    entry = {
        "id": camera.id,
        "name": camera.name,
        "location": camera.location,
        "store_id": camera.store_id,
        "store_name": store.name if store else None,
        "area": store.area if store else None,
        "type": camera.type,
        "lat": camera.lat,
        "lon": camera.lon,
        "rtsp_url": camera.rtsp_url,
        "stream_api_url": camera.stream_api_url,
        "is_active": camera.is_active,
        "is_online": camera.is_online,
        "last_heartbeat": camera.last_heartbeat,
        "notes": camera.notes,
        "detection_interval_ms": camera.detection_interval_ms,
        # Trường cũ, giữ nguyên tên: số cảnh báo đang mở.
        "active_alerts": open_alerts,
        "open_alerts": open_alerts,
        "max_severity": max_severity,
        "thumbnail_url": f"/api/cameras/{camera.id}/thumbnail",
        # Camera có luồng chạy trong tiến trình này hay không (có rtsp_url).
        "has_worker": bool(camera.rtsp_url and camera.is_active),
    }
    if include_webhook:
        key = camera.webhook_key or ""
        entry["webhook_key_masked"] = (
            key[:8] + "****" + key[-4:] if len(key) > 12 else ("****" if key else None)
        )
        entry["has_webhook_key"] = bool(key)
    return entry


def store_status(camera_total: int, camera_online: int, open_alerts: int) -> str:
    """alarm nếu có cảnh báo mở; fault nếu có camera ngoại tuyến; còn lại ok."""
    if open_alerts > 0:
        return "alarm"
    if camera_total > 0 and camera_online < camera_total:
        return "fault"
    return "ok"
