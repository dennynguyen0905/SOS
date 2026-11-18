"""
Stream Manager - Quản lý RTSP stream và token xác thực
"""
import asyncio
import base64
import hashlib
import hmac
import json
import logging
import re
import time
import uuid
from dataclasses import dataclass, field
from typing import Optional

import cv2
import numpy as np

from config import config

logger = logging.getLogger(__name__)


def is_file_source(url: str) -> bool:
    """True for a local video file (no scheme like rtsp:// or http://)."""
    return not re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*://", url or "")


@dataclass
class StreamToken:
    """JWT-like stream access token"""
    token_id: str
    camera_id: str
    created_at: float
    expires_at: float
    alert_id: str

    def is_valid(self) -> bool:
        return time.time() < self.expires_at

    def to_dict(self) -> dict:
        return {
            "token_id": self.token_id,
            "camera_id": self.camera_id,
            "created_at": self.created_at,
            "expires_at": self.expires_at,
            "alert_id": self.alert_id,
            "ttl_remaining": max(0, int(self.expires_at - time.time()))
        }


class StreamManager:
    """
    Manages RTSP stream reading and token-based access control.
    The RTSP stream is shared (not duplicated) - frontend connects via the backend proxy.
    """

    def __init__(self, cfg=None):
        self.cfg = cfg or config
        self._tokens: dict[str, StreamToken] = {}
        self._cap: Optional[cv2.VideoCapture] = None
        self._frame_buffer: Optional[np.ndarray] = None
        self._frame_lock = asyncio.Lock()
        self._running = False
        self._frame_count = 0
        self._fps = 0
        self._last_fps_time = time.time()
        self._frame_callbacks = []
        self._source_changed = False
        # Local video files are read at their native FPS (0 = live source, no pacing)
        self._frame_interval = 0.0
        self._next_frame_time = 0.0
        self._seek_to: Optional[float] = None   # pending seek (seconds), file sources only
        self.playback_rate = 1.0                # video files: <1 = slow motion (more frames analysed)
        self._position = 0.0
        self._duration = 0.0

    # =========================================================================
    # Stream capture
    # =========================================================================

    async def start(self):
        """Start reading from RTSP stream"""
        self._running = True
        asyncio.create_task(self._capture_loop())
        logger.info(f"🎥 Stream manager started for: {self.cfg.rtsp_url}")

    async def stop(self):
        """Stop stream reading"""
        self._running = False
        if self._cap and self._cap.isOpened():
            self._cap.release()

    async def set_source(self, url: str):
        """Switch to another RTSP URL / video file; the capture loop reconnects."""
        self.cfg.rtsp_url = url
        self._source_changed = True
        self._seek_to = None
        self._position = self._duration = 0.0
        async with self._frame_lock:
            self._frame_buffer = None
        logger.info(f"🔀 Stream source changed: {url}")

    def seek(self, seconds: float):
        """Jump to a position in the current video file (applied by the capture loop)."""
        self._seek_to = max(0.0, seconds)
        self._position = self._seek_to

    async def _capture_loop(self):
        """Continuously read frames from RTSP camera"""
        while self._running:
            try:
                if self._source_changed:
                    self._source_changed = False
                    if self._cap:
                        self._cap.release()
                    self._cap = None

                if self._cap is None or not self._cap.isOpened():
                    await self._reconnect()
                    if self._cap is None:
                        await asyncio.sleep(2)
                        continue

                loop = asyncio.get_event_loop()
                if self._seek_to is not None and self._frame_interval:
                    ms = self._seek_to * 1000
                    self._seek_to = None
                    await loop.run_in_executor(None, self._cap.set, cv2.CAP_PROP_POS_MSEC, ms)
                    self._next_frame_time = time.monotonic()

                ret, frame = await loop.run_in_executor(None, self._cap.read)

                if ret and frame is not None:
                    if self._frame_interval:
                        self._position = self._cap.get(cv2.CAP_PROP_POS_MSEC) / 1000
                        await self._pace_file_playback()
                    async with self._frame_lock:
                        self._frame_buffer = frame
                    self._frame_count += 1
                    self._compute_fps()

                    # Notify callbacks
                    for cb in self._frame_callbacks:
                        try:
                            await cb(frame, self._frame_count)
                        except Exception as e:
                            logger.debug(f"Frame callback error: {e}")
                else:
                    logger.warning("Failed to read frame, reconnecting...")
                    self._cap = None
                    await asyncio.sleep(0.5)

            except Exception as e:
                logger.error(f"Capture loop error: {e}")
                self._cap = None
                await asyncio.sleep(1)

    async def _reconnect(self):
        """Reconnect to RTSP stream"""
        if self._cap:
            self._cap.release()
            self._cap = None

        logger.info(f"🔄 Connecting to: {self.cfg.rtsp_url}")
        try:
            loop = asyncio.get_event_loop()
            cap = await loop.run_in_executor(
                None,
                lambda: cv2.VideoCapture(
                    self.cfg.rtsp_url,
                    cv2.CAP_FFMPEG
                )
            )

            if cap.isOpened():
                if is_file_source(self.cfg.rtsp_url):
                    fps = cap.get(cv2.CAP_PROP_FPS) or 25
                    self._frame_interval = 1.0 / fps if 1 <= fps <= 120 else 1.0 / 25
                    self._next_frame_time = time.monotonic()
                    self._duration = cap.get(cv2.CAP_PROP_FRAME_COUNT) * self._frame_interval
                else:
                    # Configure for low latency
                    cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
                    cap.set(cv2.CAP_PROP_FPS, 25)
                    self._frame_interval = 0.0
                self._cap = cap
                logger.info("✅ RTSP stream connected")
            else:
                logger.warning("❌ Failed to connect to RTSP stream")
                cap.release()
        except Exception as e:
            logger.error(f"Reconnect error: {e}")

    async def _pace_file_playback(self):
        """Sleep so a video file plays in real time (in sync with HLS/audio)."""
        now = time.monotonic()
        if self._next_frame_time - now > 0:
            await asyncio.sleep(self._next_frame_time - now)
        elif now - self._next_frame_time > 1.0:
            self._next_frame_time = now  # fell behind too far → resync
        self._next_frame_time += self._frame_interval / self.playback_rate

    def _compute_fps(self):
        """Compute actual FPS"""
        now = time.time()
        elapsed = now - self._last_fps_time
        if elapsed >= 2.0:
            self._fps = self._frame_count / elapsed
            self._frame_count = 0
            self._last_fps_time = now

    async def get_current_frame(self) -> Optional[np.ndarray]:
        """Get the latest frame"""
        async with self._frame_lock:
            return self._frame_buffer.copy() if self._frame_buffer is not None else None

    def add_frame_callback(self, callback):
        """Add a callback to be called for each new frame"""
        self._frame_callbacks.append(callback)

    def remove_frame_callback(self, callback):
        """Remove a frame callback"""
        if callback in self._frame_callbacks:
            self._frame_callbacks.remove(callback)

    @property
    def fps(self) -> float:
        return self._fps

    @property
    def is_seekable(self) -> bool:
        return is_file_source(self.cfg.rtsp_url)

    @property
    def position(self) -> float:
        return self._position

    @property
    def duration(self) -> float:
        return self._duration

    @property
    def is_connected(self) -> bool:
        return self._cap is not None and self._cap.isOpened()

    # =========================================================================
    # Token Management
    # =========================================================================

    def create_stream_token(self, alert_id: str) -> StreamToken:
        """Create a time-limited stream access token"""
        now = time.time()
        token = StreamToken(
            token_id=self._generate_token_id(alert_id),
            camera_id=self.cfg.camera_id,
            created_at=now,
            expires_at=now + self.cfg.stream_token_ttl_seconds,
            alert_id=alert_id
        )
        self._tokens[token.token_id] = token
        logger.info(f"🔑 Stream token created: {token.token_id[:16]}... (expires in {self.cfg.stream_token_ttl_seconds}s)")
        self._cleanup_expired_tokens()
        return token

    def validate_token(self, token_id: str) -> Optional[StreamToken]:
        """Validate a time-limited alert stream token, returns token if valid."""
        token = self._tokens.get(token_id)
        if token and token.is_valid():
            return token
        return None

    def validate_view_key(self, key: str) -> bool:
        """
        Validate the fixed frontend view key (constant, no expiry).
        Used by the SOS-Camera frontend to always access the annotated stream.
        Configure via STREAM_VIEW_KEY in .env.
        """
        import hmac as _hmac
        # Constant-time comparison to prevent timing attacks
        return _hmac.compare_digest(key, self.cfg.stream_view_key)

    def revoke_token(self, token_id: str):
        """Revoke a stream token"""
        if token_id in self._tokens:
            del self._tokens[token_id]
            logger.info(f"🔑 Token revoked: {token_id[:16]}...")

    def _generate_token_id(self, alert_id: str) -> str:
        """Generate a secure token ID"""
        payload = f"{alert_id}:{time.time()}:{uuid.uuid4().hex}"
        h = hmac.new(
            self.cfg.stream_token_secret.encode(),
            payload.encode(),
            hashlib.sha256
        )
        return f"{uuid.uuid4().hex[:8]}.{h.hexdigest()[:32]}"

    def _cleanup_expired_tokens(self):
        """Remove expired tokens"""
        expired = [tid for tid, tok in self._tokens.items() if not tok.is_valid()]
        for tid in expired:
            del self._tokens[tid]

    def get_stream_url_with_token(self, token_id: str) -> str:
        """Get the live stream URL with authentication token"""
        base_url = f"http://{self.cfg.server_host}:{self.cfg.port}"
        return f"{base_url}/api/stream/hls/playlist.m3u8?token={token_id}"

    # =========================================================================
    # Snapshot
    # =========================================================================

    async def save_snapshot(self, frame: np.ndarray, tag: str = "") -> str:
        """Encode a frame as JPEG into snapshot_dir; returns the file path."""
        import os
        from datetime import datetime
        import aiofiles

        os.makedirs(self.cfg.snapshot_dir, exist_ok=True)
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
        filepath = os.path.join(self.cfg.snapshot_dir, f"snapshot_{timestamp}{'_' + tag if tag else ''}.jpg")
        _, buffer = cv2.imencode('.jpg', frame, [cv2.IMWRITE_JPEG_QUALITY, 90])
        async with aiofiles.open(filepath, 'wb') as f:
            await f.write(buffer.tobytes())
        logger.info(f"📸 Snapshot saved: {filepath}")
        return filepath

    async def take_snapshots(self, count: int = 3, delay_ms: int = 500, frame_getter=None) -> list[str]:
        """
        Take multiple snapshots and save to disk. Returns list of file paths.
        frame_getter: optional async () -> frame (e.g. the AI-annotated frame);
        defaults to the raw current frame.
        """
        get_frame = frame_getter or self.get_current_frame
        paths = []
        for i in range(count):
            frame = await get_frame()
            if frame is not None:
                paths.append(await self.save_snapshot(frame, str(i)))
            if i < count - 1:
                await asyncio.sleep(delay_ms / 1000)
        return paths
