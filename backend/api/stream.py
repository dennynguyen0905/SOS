"""
Luồng xem camera — snapshot, token xem HLS ngắn hạn, và nút báo động vật lý.

So với SOS-Camera cũ (một tiến trình = một camera, không có camera_id trong
URL): mọi endpoint ở đây đi theo `{camera_id}` và đọc trực tiếp `CameraWorker`
của camera đó qua `supervisor.get_worker`.

Hai kiểu xác thực khác nhau, có chủ đích:
- `/stream`: JWT thường — client phải đăng nhập mới xin được URL xem.
- `/snapshot`, `/hls/*`: JWT HOẶC token ngắn hạn qua `?token=` — vì thẻ
  `<img>`/`<video>`/HLS.js không tự gắn header Authorization được. Token này
  do `/stream` phát ra, KHÔNG BAO GIỜ là `jwt_secret` thật (xem
  `auth.create_stream_token`), nên lộ một URL không kéo theo lộ JWT.
"""
import logging
import secrets
from typing import Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from fastapi.responses import FileResponse, Response
from sqlalchemy.ext.asyncio import AsyncSession

from auth import create_stream_token, decode_token_optional, require_permission, verify_stream_token
from config import config
from database import get_db
from models import Camera, User
from services.camera_supervisor import supervisor

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/cameras", tags=["stream"])


async def _get_camera(db: AsyncSession, camera_id: str) -> Camera:
    """Lấy camera theo mã; không có thì lỗi 404."""
    from sqlalchemy import select
    camera = (await db.execute(select(Camera).where(Camera.id == camera_id))).scalar_one_or_none()
    if not camera:
        raise HTTPException(404, "Camera không tồn tại")
    return camera


def _authorize_stream(camera_id: str, token: Optional[str], authorization: Optional[str]) -> None:
    """JWT hợp lệ, HOẶC token xem ngắn hạn đúng camera — ném 401 nếu không."""
    if authorization and authorization.lower().startswith("bearer "):
        if decode_token_optional(authorization[7:]) is not None:
            return
    if verify_stream_token(token, camera_id):
        return
    raise HTTPException(401, "Cần đăng nhập hoặc token xem hợp lệ")


@router.get("/{camera_id}/stream")
async def get_stream_urls(
    camera_id: str,
    current_user: User = Depends(require_permission("view_cameras")),
    db: AsyncSession = Depends(get_db),
):
    """
    Trả URL ảnh/HLS đã kèm token ngắn hạn — frontend KHÔNG bao giờ thấy
    `stream_token_secret`, chỉ thấy token một lần, hết hạn sau
    `stream_token_ttl_seconds` (xem `/api/cameras/{id}/config`).
    """
    await _get_camera(db, camera_id)
    token, expires_at = create_stream_token(camera_id)
    base = f"/api/cameras/{camera_id}"
    worker = supervisor.get_worker(camera_id)
    return {
        "camera_id": camera_id,
        "snapshot_url": f"{base}/snapshot?token={token}",
        "hls_url": f"{base}/hls/playlist.m3u8?token={token}",
        "hls_ready": bool(worker and worker.status().get("hls_ready")),
        "token": token,
        "expires_at": expires_at,
    }


@router.get("/{camera_id}/snapshot")
async def get_snapshot(
    camera_id: str,
    token: Optional[str] = Query(None),
    authorization: Optional[str] = Header(None),
    db: AsyncSession = Depends(get_db),
):
    """
    JPEG khung mới nhất (khung gốc, không bbox) của camera đang chạy.

    Dùng cho ảnh thumbnail làm mới định kỳ (dashboard, danh sách camera) và
    cho khung chờ trước khi HLS kịp sẵn sàng ở màn Camera.
    """
    await _get_camera(db, camera_id)
    _authorize_stream(camera_id, token, authorization)

    worker = supervisor.get_worker(camera_id)
    if worker is None:
        raise HTTPException(404, "Camera không có luồng phân tích đang chạy")

    # Frame riêng của worker — không có accessor public, nhưng vision/ coi đây
    # là ranh giới ổn định cho endpoint đọc (không gọi phương thức nào khác).
    # Xem trực tiếp: khung GỐC, không bbox (bbox chỉ nằm trong ảnh cảnh báo).
    frame = worker._last_raw_frame if worker._last_raw_frame is not None else worker._last_annotated_frame
    if frame is None:
        raise HTTPException(404, "Chưa có khung hình nào (camera mới kết nối hoặc đang ngoại tuyến)")

    import cv2
    ok, buffer = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 85])
    if not ok:
        raise HTTPException(500, "Không mã hoá được ảnh")
    return Response(content=buffer.tobytes(), media_type="image/jpeg",
                     headers={"Cache-Control": "no-store"})


_THUMB_TTL_SECONDS = 6.0          # cache ảnh xem trước trong bộ nhớ (5–10s)
_THUMB_MAX_WIDTH = 640
_THUMB_STALE_FRAME_SECONDS = 30.0  # khung cũ hơn mức này coi như camera không còn hình
_thumb_cache: dict[str, tuple[float, bytes]] = {}


def _encode_thumbnail(frame, max_width: int = _THUMB_MAX_WIDTH, quality: int = 70) -> Optional[bytes]:
    """Thu nhỏ khung hình (≤ max_width) và mã hoá JPEG để làm ảnh xem trước camera."""
    import cv2
    h, w = frame.shape[:2]
    if w > max_width:
        frame = cv2.resize(frame, (max_width, int(h * max_width / w)), interpolation=cv2.INTER_AREA)
    ok, buffer = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, quality])
    return buffer.tobytes() if ok else None


async def _latest_alert_snapshot(db: AsyncSession, camera_id: str):
    """Đường dẫn file ảnh bằng chứng gần nhất của camera (cảnh báo mới nhất có ảnh còn trên đĩa)."""
    from pathlib import Path

    from sqlalchemy import select

    from models import Alert
    from services.serializers import normalize_snapshots

    root = Path(config.snapshot_dir).resolve()
    alerts = (await db.execute(
        select(Alert).where(Alert.camera_id == camera_id).order_by(Alert.timestamp.desc()).limit(10)
    )).scalars().all()
    for alert in alerts:
        for url in normalize_snapshots(alert.snapshots):
            path = (root / url[len("/snapshots/"):]).resolve()
            # Chặn path traversal: file phải nằm trong thư mục snapshot.
            if root in path.parents and path.is_file():
                return path
    return None


@router.get("/{camera_id}/thumbnail")
async def get_thumbnail(
    camera_id: str,
    token: Optional[str] = Query(None),
    authorization: Optional[str] = Header(None),
    db: AsyncSession = Depends(get_db),
):
    """
    Ảnh xem trước nhẹ (JPEG ≤640px) cho lưới camera — frontend poll 5–10s/lần
    thay vì mở HLS. Cùng cách xác thực với `/snapshot` (JWT hoặc `?token=`).

    Thứ tự: khung live của worker (cache 6s) → ảnh bằng chứng gần nhất của
    cảnh báo thuộc camera (khi camera ngoại tuyến/không có khung) → 404 để
    frontend hiện khung mặc định. Header `X-Thumbnail-Source`: `live`|`alert`.
    """
    import asyncio
    import time

    await _get_camera(db, camera_id)
    _authorize_stream(camera_id, token, authorization)

    headers = {"Cache-Control": "no-store"}
    now = time.time()

    cached = _thumb_cache.get(camera_id)
    if cached and now - cached[0] < _THUMB_TTL_SECONDS:
        return Response(content=cached[1], media_type="image/jpeg",
                        headers={**headers, "X-Thumbnail-Source": "live"})

    worker = supervisor.get_worker(camera_id)
    if worker is not None and worker._last_frame_at and now - worker._last_frame_at < _THUMB_STALE_FRAME_SECONDS:
        frame = worker._last_raw_frame if worker._last_raw_frame is not None else worker._last_annotated_frame
        if frame is not None:
            data = await asyncio.get_running_loop().run_in_executor(None, _encode_thumbnail, frame.copy())
            if data:
                _thumb_cache[camera_id] = (now, data)
                return Response(content=data, media_type="image/jpeg",
                                headers={**headers, "X-Thumbnail-Source": "live"})

    _thumb_cache.pop(camera_id, None)
    path = await _latest_alert_snapshot(db, camera_id)
    if path is not None:
        return FileResponse(path, media_type="image/jpeg",
                            headers={**headers, "X-Thumbnail-Source": "alert"})
    raise HTTPException(404, "Chưa có ảnh xem trước cho camera này")


@router.get("/{camera_id}/evidence/{behavior}")
async def get_evidence(
    camera_id: str,
    behavior: str,
    size: str = Query("thumb", pattern="^(thumb|full)$"),
    token: Optional[str] = Query(None),
    authorization: Optional[str] = Header(None),
    db: AsyncSession = Depends(get_db),
):
    """
    Ảnh bằng chứng GỐC (không vẽ bbox) của một hành vi đang phát hiện, đã thu nhỏ:
    `size=thumb` 320px (danh sách), `size=full` 1280px (phóng to). Bbox đi riêng
    trong `status.active_behaviors[].evidence` để frontend vẽ overlay theo tỉ lệ.
    URL có `?v=<thời điểm>` nên trình duyệt cache được theo từng khung.
    """
    import asyncio

    await _get_camera(db, camera_id)
    _authorize_stream(camera_id, token, authorization)

    worker = supervisor.get_worker(camera_id)
    ev = worker._evidence.get(behavior) if worker is not None else None
    raw = ev.get("raw") if ev else None
    if raw is None:
        raise HTTPException(404, "Chưa có ảnh bằng chứng cho hành vi này")
    width, quality = (320, 72) if size == "thumb" else (1280, 85)
    data = await asyncio.get_running_loop().run_in_executor(None, _encode_thumbnail, raw.copy(), width, quality)
    if not data:
        raise HTTPException(500, "Không mã hoá được ảnh bằng chứng")
    return Response(content=data, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=300"})


@router.get("/{camera_id}/hls/playlist.m3u8")
async def get_hls_playlist(
    camera_id: str,
    token: Optional[str] = Query(None),
    authorization: Optional[str] = Header(None),
    db: AsyncSession = Depends(get_db),
):
    """GET .../hls/playlist.m3u8: trả playlist HLS của camera (cần token xem luồng) để hls.js phát video."""
    await _get_camera(db, camera_id)
    _authorize_stream(camera_id, token, authorization)

    worker = supervisor.get_worker(camera_id)
    hls = worker._hls if worker else None
    path = hls.playlist_path if hls else None
    if path is None:
        raise HTTPException(404, "HLS chưa sẵn sàng cho camera này")
    return FileResponse(path, media_type="application/vnd.apple.mpegurl",
                         headers={"Cache-Control": "no-store"})


@router.get("/{camera_id}/hls/{segment}")
async def get_hls_segment(
    camera_id: str,
    segment: str,
    token: Optional[str] = Query(None),
    authorization: Optional[str] = Header(None),
    db: AsyncSession = Depends(get_db),
):
    """GET .../hls/{segment}: trả một đoạn video .ts của luồng HLS (chặn tên file lạ để tránh đọc file ngoài thư mục)."""
    await _get_camera(db, camera_id)
    _authorize_stream(camera_id, token, authorization)

    if "/" in segment or "\\" in segment or ".." in segment or not segment.endswith(".ts"):
        raise HTTPException(400, "Tên segment không hợp lệ")

    worker = supervisor.get_worker(camera_id)
    hls = worker._hls if worker else None
    seg_dir = hls.segment_dir if hls else None
    if seg_dir is None:
        raise HTTPException(404, "HLS chưa sẵn sàng cho camera này")
    seg_path = seg_dir / segment
    if not seg_path.exists():
        raise HTTPException(404, "Segment không tồn tại (có thể đã bị xoay vòng)")
    return FileResponse(seg_path, media_type="video/mp2t", headers={"Cache-Control": "no-store"})


@router.post("/{camera_id}/panic")
async def trigger_panic_button(
    camera_id: str,
    x_button_token: Optional[str] = Header(None, alias="X-Button-Token"),
    db: AsyncSession = Depends(get_db),
):
    """
    Nút báo động vật lý — ported từ `SOS-Camera/backend/main.py:839` vốn
    dùng một `BUTTON_TOKEN` tĩnh cho mọi camera (một tiến trình = một
    camera). Giờ nhiều camera chung tiến trình nên khoá phải theo từng
    camera: tái dùng `camera.webhook_key` thay vì thêm cột mới, xác thực
    bằng header `X-Button-Token` (giữ tên header cũ theo
    KIEN-TRUC-GOP-MOT-APP.md §route-mapping) để không đổi cấu hình thiết bị.
    """
    camera = await _get_camera(db, camera_id)
    if not x_button_token or not camera.webhook_key or \
            not secrets.compare_digest(x_button_token, camera.webhook_key):
        raise HTTPException(401, "Button token không hợp lệ cho camera này")

    from services.alert_service import create_or_update_alert

    behaviors = [{
        "behavior": "physical_button", "label": "Kích hoạt từ nút bấm vật lý",
        "score": 100, "confidence": 1.0, "source": "system", "auto_robbery": True,
    }]
    alert, _is_new = await create_or_update_alert(
        db, camera=camera, alert_level="robbery", total_score=100,
        behaviors=behaviors, severity=3, source="internal",
    )
    worker = supervisor.get_worker(camera_id)
    if worker is not None:
        # Bỏ cooldown của worker để khung tiếp theo không ghi đè cảnh báo
        # "system" này bằng một cảnh báo cấp thấp hơn từ AI.
        worker._session_active = True
        worker._session_peak_level = "robbery"
        worker._last_alert_time = alert.timestamp

    return {
        "success": True, "alert_id": alert.id, "level": alert.alert_level,
        "note": "Kích hoạt từ nút bấm vật lý",
    }
