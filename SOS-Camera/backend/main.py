"""
SOS-Camera Main FastAPI Application
Edge camera service with AI detection and stream proxy
"""
import asyncio
import base64
import json
import logging
import os
import re
import time
from contextlib import asynccontextmanager
from typing import Optional

import cv2
import numpy as np
import uvicorn
from fastapi import FastAPI, HTTPException, Query, WebSocket, WebSocketDisconnect, Depends, File, UploadFile, Header, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse, FileResponse, Response as FastResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from config import config, BEHAVIOR_SCORES
from ai_engine import AIEngine, FrameAnalysis
from score_engine import ScoreEngine, AlertLevel, ScoreSnapshot
from alert_manager import AlertManager
from stream_manager import StreamManager
from hls_manager import HLSManager

# ── Logging ──────────────────────────────────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s"
)
logger = logging.getLogger(__name__)

# ── Global Services ───────────────────────────────────────────────────────────
stream_manager = StreamManager(config)
ai_engine      = AIEngine(config)
score_engine   = ScoreEngine(config)
alert_manager  = AlertManager(stream_manager, score_engine, config, ai_engine=ai_engine)
hls_manager    = HLSManager(
    rtsp_url=config.rtsp_url,
    output_dir="./hls_output",   # fixed dir so segments survive hot-reload
)

# Current analysis state (shared across WebSocket clients)
current_analysis: Optional[FrameAnalysis] = None
current_score: Optional[ScoreSnapshot] = None
ws_clients: set[WebSocket] = set()

# Source configured at startup (RTSP_URL in .env) — always offered in the source picker
DEFAULT_SOURCE = config.rtsp_url
VIDEO_EXTS = (".mp4", ".avi", ".mkv", ".mov", ".webm", ".ts")
MODEL_EXTS = (".pt", ".pth", ".onnx")
_switch_lock = asyncio.Lock()

# ── Detection Loop ────────────────────────────────────────────────────────────
async def detection_loop():
    """Main AI detection loop"""
    global current_analysis, current_score
    logger.info("🤖 AI Detection loop started")
    frame_counter = 0

    while True:
        try:
            frame = await stream_manager.get_current_frame()

            if frame is None:
                await asyncio.sleep(0.1)
                continue

            frame_counter += 1
            # Process every N frames to reduce CPU load
            if frame_counter % config.frame_skip != 0:
                await asyncio.sleep(0.02)
                continue

            # Run AI analysis
            analysis = await ai_engine.analyze_frame(frame)
            current_analysis = analysis

            # Compute score
            score = score_engine.process_detections(
                analysis.detections,
                analysis.audio_detections
            )
            current_score = score

            # Check for alert
            alert = await alert_manager.process_score(score)

            # Broadcast to all WebSocket clients
            if ws_clients:
                message = build_ws_message(analysis, score, alert)
                dead_clients = set()
                for ws in ws_clients.copy():
                    try:
                        await ws.send_text(json.dumps(message))
                    except Exception:
                        dead_clients.add(ws)
                ws_clients.difference_update(dead_clients)

            await asyncio.sleep(config.detection_interval_ms / 1000)

        except Exception as e:
            logger.error(f"Detection loop error: {e}")
            await asyncio.sleep(0.5)


def build_ws_message(analysis: FrameAnalysis, score: ScoreSnapshot, alert=None) -> dict:
    """Build WebSocket message for frontend"""
    return {
        "type": "analysis",
        "timestamp": time.time(),
        # Wall-clock time the analysed frame was grabbed — matched against
        # HLS #EXT-X-PROGRAM-DATE-TIME on the frontend to sync bbox overlay.
        "frame_timestamp": analysis.timestamp,
        "score": {
            "total": score.total_score,
            "image": score.image_score,
            "audio": score.audio_score,
            "level": score.alert_level,
        },
        "detections": [
            {
                "behavior": d.behavior,
                "label": d.label,
                "confidence": round(d.confidence, 3),
                "bbox": list(d.bbox) if d.bbox else None,
                "person_bbox": list(d.person_bbox) if d.person_bbox else None,
                "score": BEHAVIOR_SCORES.get(d.behavior, {}).get("score", 0),
                "source": "image",
            }
            for d in analysis.detections
        ],
        "audio_detections": [
            {
                "behavior": a.behavior,
                "label": a.label,
                "confidence": round(a.confidence, 3),
                "db_level": round(a.db_level, 1),
                "source": "audio",
            }
            for a in analysis.audio_detections
        ],
        "persons": analysis.persons,
        "frame_width": analysis.frame_width,
        "frame_height": analysis.frame_height,
        "behaviors_breakdown": score_engine.get_behavior_breakdown(),
        "alert": {
            "id": alert.alert_id,
            "level": alert.alert_level,
            "score": alert.total_score,
        } if alert else None,
        "stream": {
            "connected": stream_manager.is_connected,
            "fps": round(stream_manager.fps, 1),
        },
        "camera": {
            "id": config.camera_id,
            "name": config.camera_name,
            "location": config.camera_location,
        }
    }


# ── Lifespan ──────────────────────────────────────────────────────────────────
@asynccontextmanager
async def lifespan(app: FastAPI):
    """Startup and shutdown"""
    logger.info("🚀 SOS-Camera starting...")
    os.makedirs(config.snapshot_dir, exist_ok=True)
    os.makedirs(config.video_dir, exist_ok=True)
    os.makedirs("./hls_output", exist_ok=True)
    # Clear Redis on startup to reset state
    try:
        score_engine.redis.flushdb()
        logger.info("🧹 Cleared Redis database on startup")
    except Exception as e:
        logger.warning(f"⚠️ Failed to clear Redis: {e}")

    # Initialize AI engine
    await ai_engine.initialize()

    # Start RTSP stream (MJPEG frame buffer)
    await stream_manager.start()

    # Start HLS streaming
    await hls_manager.start()

    # Start detection loop
    detection_task = asyncio.create_task(detection_loop())

    logger.info(f"✅ SOS-Camera running on http://{config.host}:{config.port}")
    logger.info(f"📡 RTSP source: {config.rtsp_url}")
    logger.info(f"🤖 AI mode: {'simulation' if ai_engine.simulation_mode else 'YOLOX + MediaPipe'}")
    logger.info(
        f"🔫 Weapon model: "
        f"{ai_engine._weapon_detector.describe() if ai_engine._weapon_detector else 'OFF (COCO fallback)'}"
    )

    yield

    # Shutdown
    await hls_manager.stop()
    detection_task.cancel()
    await stream_manager.stop()
    logger.info("🛑 SOS-Camera stopped")


# ── App Init ──────────────────────────────────────────────────────────────────
app = FastAPI(
    title="SOS-Camera API",
    description="Edge camera AI detection service for bank robbery prevention",
    version="1.0.0",
    lifespan=lifespan,
)

# CORS — allow_credentials=True is incompatible with allow_origins=["*"].
# We enumerate known origins explicitly; catch-all via regex for local dev.
_cors_origins = list(set(config.cors_origins + [
    "http://localhost:5173",   # SOS-Camera frontend
    "http://localhost:5174",   # SOS-Monitor frontend
    "http://127.0.0.1:5173",
    "http://127.0.0.1:5174",
    f"http://{config.server_host}:5173",
    f"http://{config.server_host}:5174",
]))

app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins,
    allow_origin_regex=rf"https?://(localhost|127\.0\.0\.1|{re.escape(config.server_host)}|192\.168\.\d+\.\d+|10\.\d+\.\d+\.\d+|172\.(1[6-9]|2\d|3[01])\.\d+\.\d+)(:\d+)?",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["Content-Type", "Content-Length"],
)

# Serve snapshots as static files
if not os.path.exists(config.snapshot_dir):
    os.makedirs(config.snapshot_dir, exist_ok=True)
app.mount("/snapshots", StaticFiles(directory=config.snapshot_dir), name="snapshots")


# ── API Routes ────────────────────────────────────────────────────────────────

@app.get("/api/health")
async def health():
    return {
        "status": "ok",
        "camera_id": config.camera_id,
        "camera_name": config.camera_name,
        "ai_mode": "simulation" if ai_engine.simulation_mode else "yolov8",
        "stream_connected": stream_manager.is_connected,
        "stream_fps": round(stream_manager.fps, 1),
        "timestamp": time.time(),
    }


@app.get("/api/config")
async def get_config():
    """Get current camera configuration"""
    return {
        "camera": {
            "id": config.camera_id,
            "name": config.camera_name,
            "lat": config.camera_lat,
            "lon": config.camera_lon,
            "location": config.camera_location,
            "rtsp_url": config.rtsp_url,
        },
        "thresholds": {
            "attention": config.threshold_attention,
            "robbery": config.threshold_robbery,
        },
        "stream_token_ttl": config.stream_token_ttl_seconds,
        "behavior_scores": BEHAVIOR_SCORES,
    }


@app.get("/api/status")
async def get_status():
    """Get current detection status"""
    score = score_engine.get_last_snapshot()
    return {
        "score": {
            "total": score.total_score if score else 0,
            "image": score.image_score if score else 0,
            "audio": score.audio_score if score else 0,
            "level": score.alert_level if score else AlertLevel.NORMAL,
        },
        "behaviors": score_engine.get_behavior_breakdown(),
        "active_alerts": len(alert_manager.get_active_alerts()),
        "stream": {
            "connected": stream_manager.is_connected,
            "fps": round(stream_manager.fps, 1),
        },
    }


# ─────────────────────────────────────────────────────────────────────────────
# Test setup — choose weapon model & video source
# ─────────────────────────────────────────────────────────────────────────────

class ModelSelect(BaseModel):
    path: str
    model_type: Optional[str] = None   # None → inferred from extension


class TilingSelect(BaseModel):
    enabled: bool


class SourceSelect(BaseModel):
    source: str


class SeekRequest(BaseModel):
    position: float   # seconds


class SpeedRequest(BaseModel):
    rate: float       # 1 = normal, 0.5 / 0.25 = slow motion


def _list_files(dirs: list[str], exts: tuple) -> list[dict]:
    """Recursively scan each dir for files with a matching extension.
    `name` is the path relative to its scanned root (not just the basename) so
    files with the same filename under different subfolders stay distinguishable."""
    files, seen = [], set()
    for d in dirs:
        if not os.path.isdir(d):
            continue
        for root, _subdirs, filenames in os.walk(d):
            for fname in sorted(filenames):
                path = os.path.abspath(os.path.join(root, fname))
                if fname.lower().endswith(exts) and path not in seen:
                    seen.add(path)
                    rel_name = os.path.relpath(path, d).replace(os.sep, "/")
                    files.append({
                        "path": path,
                        "name": rel_name,
                        "size_mb": round(os.path.getsize(path) / 1024 / 1024, 1),
                    })
    return files


def _list_videos() -> list[dict]:
    return _list_files([config.video_dir, config.snapshot_dir], VIDEO_EXTS)


def _list_models() -> list[dict]:
    return _list_files([config.weapon_model_dir], MODEL_EXTS)


async def _broadcast(message: dict):
    dead = set()
    for ws in ws_clients.copy():
        try:
            await ws.send_text(json.dumps(message))
        except Exception:
            dead.add(ws)
    ws_clients.difference_update(dead)


@app.get("/api/models")
async def list_models():
    """Weapon models available in weapon_model_dir + the one currently loaded."""
    det = ai_engine._weapon_detector
    return {
        "models": _list_models(),
        "current": os.path.abspath(config.weapon_weights) if det else None,
        "current_info": det.describe() if det else "OFF (COCO fallback)",
        "tiling": list(config.weapon_tile_grid) != [1, 1],
    }


@app.post("/api/models/select")
async def select_model(body: ModelSelect):
    """Hot-swap the weapon model (only files listed by /api/models)."""
    path = os.path.abspath(body.path)
    if path not in {m["path"] for m in _list_models()}:
        raise HTTPException(status_code=404, detail=f"Model không tồn tại: {body.path}")
    async with _switch_lock:
        try:
            await ai_engine.set_weapon_model(path, body.model_type)
        except Exception as e:
            logger.error(f"❌ Weapon model switch failed: {e}")
            raise HTTPException(status_code=400, detail=f"Không load được model: {e}")
    score_engine.reset()
    return {"success": True, "current": path, "current_info": ai_engine._weapon_detector.describe()}


@app.post("/api/models/tiling")
async def set_tiling(body: TilingSelect):
    """Bật/tắt chia tile khi predict vũ khí (áp dụng ngay, không cần load lại model)."""
    grid = [2, 2] if body.enabled else [1, 1]
    config.weapon_tile_grid = grid
    det = ai_engine._weapon_detector
    if det:
        det.tile_grid = tuple(grid)
    return {"success": True, "tiling": body.enabled, "current_info": det.describe() if det else None}


@app.get("/api/sources")
async def list_sources():
    """Default source from .env, test videos, and the source currently playing."""
    return {
        "default": DEFAULT_SOURCE,
        "videos": _list_videos(),
        "current": config.rtsp_url,
    }


@app.post("/api/sources/select")
async def select_source(body: SourceSelect):
    """
    Switch the camera input to a listed test video, the default source,
    or any rtsp:// / http(s):// URL. Restarts frame capture, HLS and audio.
    """
    global current_analysis, current_score
    src = body.source.strip()
    if src == DEFAULT_SOURCE or re.match(r"^(rtsp|rtsps|http|https)://", src):
        pass
    else:
        src = os.path.abspath(src)
        if src not in {v["path"] for v in _list_videos()}:
            raise HTTPException(status_code=404, detail=f"Video không tồn tại: {body.source}")

    async with _switch_lock:
        await stream_manager.set_source(src)
        await ai_engine.restart_audio_capture()
        await hls_manager.set_source(src)
        current_analysis = None
        current_score = None
        score_engine.reset()

    # Tell players to reload only once the first segment exists (avoids 503 + retry backoff)
    await hls_manager.wait_ready()
    await _broadcast({"type": "source_changed", "source": src, "timestamp": time.time()})
    return {"success": True, "current": src}


@app.get("/api/sources/playback")
async def playback_status():
    """Playback position of the current source (seekable only for video files)."""
    return {
        "seekable": stream_manager.is_seekable,
        "position": round(stream_manager.position, 2),
        "duration": round(stream_manager.duration, 2),
        "rate": stream_manager.playback_rate,
    }


@app.post("/api/sources/seek")
async def seek_source(body: SeekRequest):
    """Jump the current test video (frames, HLS and audio) to `position` seconds."""
    if not stream_manager.is_seekable:
        raise HTTPException(status_code=400, detail="Nguồn hiện tại không phải file video — không tua được")
    pos = await _restart_file_at(body.position)
    return {"success": True, "position": pos}


@app.post("/api/sources/speed")
async def set_speed(body: SpeedRequest):
    """Slow-motion playback of the test video (frames, HLS and audio), from the current position."""
    if not stream_manager.is_seekable:
        raise HTTPException(status_code=400, detail="Chỉ đổi tốc độ được với file video")
    rate = min(1.0, max(0.1, body.rate))
    stream_manager.playback_rate = rate
    hls_manager.playback_rate = rate
    ai_engine.audio_rate = rate
    pos = await _restart_file_at(stream_manager.position)
    return {"success": True, "rate": rate, "position": pos}


async def _restart_file_at(position: float) -> float:
    """Restart frames, audio and HLS of the current video file at `position` seconds."""
    global current_analysis, current_score
    pos = max(0.0, position)
    if stream_manager.duration:
        pos = min(pos, max(0.0, stream_manager.duration - 1))

    async with _switch_lock:
        stream_manager.seek(pos)
        await ai_engine.restart_audio_capture(pos)
        await hls_manager.seek(pos)
        current_analysis = None
        current_score = None
        score_engine.reset()

    await hls_manager.wait_ready()
    await _broadcast({"type": "source_changed", "source": config.rtsp_url, "seek": pos, "timestamp": time.time()})
    return pos


@app.post("/api/sources/upload")
async def upload_video(file: UploadFile = File(...)):
    """Upload a test video into video_dir."""
    name = os.path.basename(file.filename or "")
    name = re.sub(r"[^\w.\-]+", "_", name)
    if not name.lower().endswith(VIDEO_EXTS):
        raise HTTPException(status_code=400, detail=f"Chỉ hỗ trợ: {', '.join(VIDEO_EXTS)}")

    os.makedirs(config.video_dir, exist_ok=True)
    path = os.path.abspath(os.path.join(config.video_dir, name))
    with open(path, "wb") as f:
        while chunk := await file.read(1024 * 1024):
            f.write(chunk)
    logger.info(f"📤 Test video uploaded: {path}")
    return {"success": True, "path": path, "name": name}


# ─────────────────────────────────────────────────────────────────────────────
# Stream helpers
# ─────────────────────────────────────────────────────────────────────────────

def _annotated_frame(raw: "np.ndarray") -> "np.ndarray":
    """Return current YOLOX-annotated frame, or raw if not yet analysed."""
    if current_analysis and current_analysis.annotated_frame is not None:
        return current_analysis.annotated_frame
    return raw


def _auth_stream(token: Optional[str], key: Optional[str]) -> str:
    """
    Dual-mode stream authentication.
    Returns the auth 'mode' string or raises 401.

    Mode A — ?token=<id>   : time-limited token created at alert time.
              Used by SOS-Monitor to watch the live feed during an incident.
              Token expires after stream_token_ttl_seconds (default 5 min).

    Mode B — ?key=<fixed>  : fixed key from config.stream_view_key.
              Used by SOS-Camera frontend for continuous monitoring.
              Never expires; rotate by changing STREAM_VIEW_KEY in .env.

    At least one must be provided and valid.
    """
    if token is not None:
        validated = stream_manager.validate_token(token)
        if validated:
            return "token"
        raise HTTPException(
            status_code=401,
            detail="Token stream không hợp lệ hoặc đã hết hạn"
        )
    if key is not None:
        if stream_manager.validate_view_key(key):
            return "key"
        raise HTTPException(
            status_code=401,
            detail="View key không hợp lệ — kiểm tra STREAM_VIEW_KEY trong .env"
        )
    raise HTTPException(
        status_code=401,
        detail="Yêu cầu xác thực: ?token=<alert-token> hoặc ?key=<view-key>"
    )


# ─────────────────────────────────────────────────────────────────────────────
# GET /api/stream/snapshot
# ─────────────────────────────────────────────────────────────────────────────

@app.get("/api/stream/snapshot")
async def get_snapshot(
    token: Optional[str] = Query(None, description="Alert stream token"),
    key:   Optional[str] = Query(None, description="Fixed view key"),
):
    """
    Single JPEG snapshot of the current RTSP frame with YOLOX detection overlay.

    Auth (either one):
      ?token=<alert-token>  — time-limited token generated at alert time
      ?key=<view-key>       — fixed key (STREAM_VIEW_KEY) for the SOS-Camera frontend
    """
    _auth_stream(token, key)

    frame = await stream_manager.get_current_frame()
    if frame is None:
        raise HTTPException(status_code=503, detail="Không có frame nào từ RTSP")

    annotated = _annotated_frame(frame)
    _, buffer = cv2.imencode('.jpg', annotated, [cv2.IMWRITE_JPEG_QUALITY, 85])
    return StreamingResponse(
        iter([buffer.tobytes()]),
        media_type="image/jpeg",
        headers={"Cache-Control": "no-cache, no-store, must-revalidate"},
    )



# ─────────────────────────────────────────────────────────────────────────────
# GET /api/stream/info  — stream URL for frontend (uses fixed key)
# ─────────────────────────────────────────────────────────────────────────────

@app.get("/api/stream/info")
async def stream_info(request: Request):
    """Returns HLS playlist URL pre-authenticated with the fixed view key."""
    host = request.headers.get("x-forwarded-host") or request.headers.get("host")
    if host:
        proto = request.headers.get("x-forwarded-proto", "http")
        http_base = f"{proto}://{host}"
    else:
        http_base = f"http://{config.server_host}:{config.port}"
    key  = config.stream_view_key
    return {
        "hls_url":      f"{http_base}/api/stream/hls/playlist.m3u8?key={key}",
        "hls_ready":    hls_manager.is_ready(),
        "snapshot_url": f"{http_base}/api/stream/snapshot?key={key}",
        "connected":    stream_manager.is_connected,
        "fps":          round(stream_manager.fps, 1),
        "hls_uptime":   hls_manager.uptime_seconds,
    }


# ─────────────────────────────────────────────────────────────────────────────
# HLS endpoints — serve .m3u8 playlist + .ts segments with auth
# ─────────────────────────────────────────────────────────────────────────────

@app.get("/api/stream/hls/playlist.m3u8")
async def hls_playlist(
    token: Optional[str] = Query(None),
    key:   Optional[str] = Query(None),
):
    """
    Serve the HLS master playlist (.m3u8) with auth params injected into segment URIs.
    Auth: ?key=<view_key> (Camera frontend) or ?token=<alert_token> (Monitor).
    """
    # Auth — raises 401 if invalid
    try:
        mode = _auth_stream(token, key)
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Auth error: {e}")

    # Readiness check — safe wrapper around FFmpeg state
    try:
        ready = hls_manager.is_ready()
        running = hls_manager.is_running
    except Exception as e:
        raise HTTPException(status_code=503, detail=f"HLS manager unavailable: {e}")

    if not ready:
        raise HTTPException(
            status_code=503,
            detail="HLS đang khởi động, thử lại sau 3–5 giây" if running
                   else "HLS chưa chạy — kiểm tra RTSP và FFmpeg",
        )

    # Read + rewrite playlist
    try:
        path = hls_manager.playlist_path
        if path is None or not path.exists():
            raise HTTPException(status_code=503, detail="Playlist file chưa tồn tại")
        raw = path.read_text(encoding="utf-8")
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=503, detail=f"Playlist read error: {e}")

    # Build auth suffix for segment URIs
    auth_suffix = f"?key={key}" if (mode == "key" and key) else \
                  f"?token={token}" if (mode == "token" and token) else ""

    lines = []
    for line in raw.splitlines():
        stripped = line.strip()
        if stripped and not stripped.startswith("#") and stripped.endswith(".ts"):
            seg_name = stripped.split('/')[-1]
            lines.append(f"/api/stream/hls/{seg_name}{auth_suffix}")
        else:
            lines.append(line)

    return FastResponse(
        content="\n".join(lines) + "\n",
        media_type="application/vnd.apple.mpegurl",
        headers={"Cache-Control": "no-cache, no-store, must-revalidate"},
    )


@app.get("/api/stream/hls/{segment}")
async def hls_segment(
    segment: str,
    token: Optional[str] = Query(None),
    key:   Optional[str] = Query(None),
):
    """
    Serve individual HLS transport stream segments (.ts files).
    Auth: same dual-mode (?key= or ?token=).
    Auth param is injected by the rewritten playlist above.
    """
    _auth_stream(token, key)

    # Security: only allow seg*.ts filenames (alphanumeric + dot + underscore)
    if not re.fullmatch(r"[a-zA-Z0-9_-]+\.ts", segment):
        raise HTTPException(status_code=400, detail="Invalid segment name")

    seg_dir = hls_manager.segment_dir
    if seg_dir is None:
        raise HTTPException(status_code=503, detail="HLS not started")

    seg_path = seg_dir / segment
    if not seg_path.exists():
        raise HTTPException(status_code=404, detail=f"Segment {segment} not found")

    return FileResponse(
        path=str(seg_path),
        media_type="video/mp2t",
        headers={
            "Cache-Control": "max-age=30",
            "Access-Control-Allow-Origin": "*",
        },
    )


# ─────────────────────────────────────────────────────────────────────────────
# GET /api/stream/token  — create alert-scoped stream token
# ─────────────────────────────────────────────────────────────────────────────

@app.get("/api/stream/token")
async def create_stream_token(alert_id: str = Query(default="manual")):
    """
    Create a time-limited stream token tied to an alert.
    Called automatically by alert_manager when an alert is fired.
    The token and stream URL are included in the webhook payload to SOS-Monitor.
    """
    token = stream_manager.create_stream_token(alert_id)
    stream_url = stream_manager.get_stream_url_with_token(token.token_id)
    return {
        "token": token.to_dict(),
        "stream_url": stream_url,
        "expires_in_seconds": config.stream_token_ttl_seconds,
    }


@app.get("/api/alerts")
async def get_alerts():
    """Get current active alerts"""
    alerts = alert_manager.get_active_alerts()
    return {
        "active": [
            {
                "alert_id": a.alert_id,
                "level": a.alert_level,
                "score": a.total_score,
                "behaviors": a.behaviors,
                "timestamp": a.timestamp,
                "camera_id": a.camera_id,
                "stream_url": a.stream_url,
                "stream_expires_at": a.stream_expires_at,
                "sent_to_monitor": a.sent_to_monitor,
            }
            for a in alerts
        ],
        "count": len(alerts)
    }


@app.get("/api/alerts/history")
async def get_alert_history(limit: int = Query(default=20, le=100)):
    """Get alert history"""
    history = alert_manager.get_alert_history(limit)
    return {
        "history": [
            {
                "alert_id": a.alert_id,
                "level": a.alert_level,
                "score": a.total_score,
                "timestamp": a.timestamp,
                "acknowledged": a.acknowledged,
                "sent_to_monitor": a.sent_to_monitor,
                "snapshot_count": len(a.snapshot_paths),
            }
            for a in history
        ],
        "total": len(history)
    }


@app.post("/api/alerts/{alert_id}/acknowledge")
async def acknowledge_alert(alert_id: str):
    """
    Acknowledge and fully resolve the alert.
    Ends the scoring session and resets ALL behavior scores to zero.
    Called when the operator presses 'Đã xử lý' on the SOS-Camera frontend,
    OR when SOS-Monitor calls back here after operator acknowledges in Monitor.
    """
    success = alert_manager.acknowledge_alert(alert_id)

    # Broadcast session_cleared to all connected WS clients so the Camera
    # frontend immediately resets scores/behaviors/active-alerts in its UI.
    await _broadcast({
        "type": "session_cleared",
        "alert_id": alert_id,
        "timestamp": time.time(),
        "message": "Phiên cảnh báo đã được xử lý. Điểm hành vi đã reset về 0.",
    })

    return {
        "success": True,
        "alert_id": alert_id,
        "action": "acknowledged_and_resolved",
        "message": "Alert session ended. All behavior scores cleared.",
    }



@app.post("/api/alerts/{alert_id}/resolve")
async def resolve_alert(alert_id: str):
    """
    Fully resolve an alert and end the scoring session.

    Called by SOS-Monitor when the operator confirms the situation has been
    handled. This will:
    - Remove the alert from active_alerts
    - Revoke the live-stream token
    - End score engine session (reset score to 0)
    - Reset alert cooldown so camera is ready for next real alert immediately
    """
    success = alert_manager.resolve_alert(alert_id)
    if not success:
        raise HTTPException(
            status_code=404,
            detail="Alert not found. It may have already been resolved."
        )
    return {
        "success": True,
        "alert_id": alert_id,
        "action": "resolved",
        "message": "Alert session ended. Score reset to zero.",
    }


@app.post("/api/physical-button/trigger")
async def trigger_physical_button(x_button_token: Optional[str] = Header(None, alias="X-Button-Token")):
    """
    Trigger a robbery alert via physical panic button.
    Requires X-Button-Token header for authentication.
    """
    expected_token = os.getenv("BUTTON_TOKEN", "sos-button-secret-2024")
    if not x_button_token or x_button_token != expected_token:
        raise HTTPException(status_code=401, detail="Invalid or missing button token")

    from score_engine import BehaviorEvent

    # Build a simulated behavior for the physical button press
    button_behavior = [
        BehaviorEvent(
            behavior="physical_button", 
            label="Kích hoạt từ nút bấm vật lý", 
            score=100,
            confidence=1.0, 
            source="system",
            auto_robbery=True
        )
    ]

    snapshot = ScoreSnapshot(
        total_score=100,
        alert_level=AlertLevel.ROBBERY,
        active_behaviors=button_behavior,
    )
    # Bypass cooldown & confirmation window for manual trigger
    alert_manager.redis.delete(alert_manager.key_last_alert)
    alert_manager.redis.delete(alert_manager.key_pending_since)
    
    alert = await alert_manager._trigger_alert(snapshot)
    
    return {
        "success": True,
        "alert_id": alert.alert_id,
        "level": alert.alert_level,
        "stream_url": alert.stream_url,
        "note": "Triggered by physical button",
    }


# ── WebSocket ─────────────────────────────────────────────────────────────────




@app.websocket("/ws/detection")
async def detection_websocket(websocket: WebSocket):
    """
    WebSocket endpoint for real-time detection data.
    Clients receive detection updates, scores, and alerts.
    """
    await websocket.accept()
    ws_clients.add(websocket)
    logger.info(f"📡 WebSocket client connected. Total: {len(ws_clients)}")

    try:
        # Send initial state
        await websocket.send_text(json.dumps({
            "type": "connected",
            "camera": {
                "id": config.camera_id,
                "name": config.camera_name,
                "location": config.camera_location,
                "rtsp_url": config.rtsp_url,
            },
            "config": {
                "threshold_attention": config.threshold_attention,
                "threshold_robbery": config.threshold_robbery,
                "behavior_scores": {k: v["score"] for k, v in BEHAVIOR_SCORES.items()},
            }
        }))

        while True:
            # Keep alive - receive pings from client
            data = await websocket.receive_text()
            if data == "ping":
                await websocket.send_text(json.dumps({"type": "pong", "timestamp": time.time()}))

    except WebSocketDisconnect:
        logger.info(f"📡 WebSocket client disconnected")
    except Exception as e:
        logger.debug(f"WebSocket error: {e}")
    finally:
        ws_clients.discard(websocket)


# ── Main ──────────────────────────────────────────────────────────────────────
if __name__ == "__main__":
    uvicorn.run(
        "main:app",
        host=config.host,
        port=config.port,
        reload=config.debug,
        reload_excludes=["hls", "hls/*", "snapshots", "snapshots/*", "*.sqlite3", "*.db"],
        log_level="info",
    )
