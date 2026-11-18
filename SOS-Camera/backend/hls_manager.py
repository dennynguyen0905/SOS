"""
HLS Manager — RTSP → HLS via FFmpeg
Phát luồng RTSP với video H.264 + audio AAC qua HLS.
YOLOX detection overlay được vẽ bằng canvas trên frontend.
"""
import asyncio
import logging
import os
import shutil
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Optional

from stream_manager import is_file_source

logger = logging.getLogger(__name__)

_readrate_burst_supported: Optional[bool] = None


def _supports_readrate_burst() -> bool:
    """-readrate_initial_burst exists since FFmpeg 6.1; detect once."""
    global _readrate_burst_supported
    if _readrate_burst_supported is None:
        try:
            out = subprocess.run(
                ["ffmpeg", "-hide_banner", "-h", "full"],
                capture_output=True, text=True, timeout=10,
            ).stdout
            _readrate_burst_supported = "readrate_initial_burst" in out
        except Exception:
            _readrate_burst_supported = False
        logger.info(f"FFmpeg -readrate_initial_burst supported: {_readrate_burst_supported}")
    return _readrate_burst_supported

# HLS segment / playlist settings
HLS_TIME          = 2        # seconds per segment (RTSP: copy, cut at camera keyframes)
HLS_TIME_FILE     = 1        # video files: we encode, keyframe forced every segment → fast (re)start
READ_BURST_SEC    = 3        # video files: read this much instantly on (re)start, then real time
HLS_LIST_SIZE     = 5        # segments in playlist (10 s window)
HLS_START_NUMBER  = 1        # first segment index
TARGET_VIDEO_W    = 1280     # scale down if source > this
TARGET_VIDEO_H    = 720
VIDEO_BITRATE     = "1500k"  # H.264 target bitrate
AUDIO_BITRATE     = "128k"   # AAC bitrate


class HLSManager:
    """
    Spawns an FFmpeg child process that pulls from RTSP and produces
    HLS segments in a temp directory.

    Stream architecture:
        RTSP camera
            ↓ FFmpeg (libx264 + aac)
            ↓ HLS (.m3u8 + .ts segments)
            ↓ FastAPI file serve (auth: ?key or ?token)
            ↓ HLS.js in browser (smooth H.264 + audio)
            ↓ Canvas overlay (YOLOX bboxes from WebSocket)

    Methods:
        start()  — launch FFmpeg, create HLS output dir
        stop()   — kill FFmpeg, clean up temp dir
        playlist_path — path to stream.m3u8
        segment_dir   — directory where .ts files are written
        is_running    — True while FFmpeg is alive
    """

    def __init__(self, rtsp_url: str, output_dir: Optional[str] = None):
        self.rtsp_url    = rtsp_url
        self._output_dir = output_dir  # None → use temp dir
        self._proc: Optional[asyncio.subprocess.Process] = None
        self._monitor_task: Optional[asyncio.Task] = None
        self._running = False
        self._start_time: Optional[float] = None
        self._segment_dir: Optional[Path] = None
        self._start_offset = 0.0   # seconds into a video file (seek)
        self.playback_rate = 1.0   # video files: <1 = slow motion

    # =========================================================================
    # Public API
    # =========================================================================

    async def start(self):
        """Launch FFmpeg and start producing HLS segments."""
        if self._running:
            return

        # Create / reuse output directory
        if self._output_dir:
            self._segment_dir = Path(self._output_dir)
            self._segment_dir.mkdir(parents=True, exist_ok=True)
        else:
            self._segment_dir = Path(tempfile.mkdtemp(prefix="sos_hls_"))

        logger.info(f"🎬 HLS output dir: {self._segment_dir}")

        # Clean stale files
        for f in self._segment_dir.glob("*.ts"):
            f.unlink(missing_ok=True)
        playlist = self._segment_dir / "stream.m3u8"
        playlist.unlink(missing_ok=True)

        self._running = True
        self._start_time = time.time()

        try:
            await self._spawn_ffmpeg()
            self._monitor_task = asyncio.create_task(self._monitor_loop())
            logger.info("✅ HLS stream started (FFmpeg)")
        except Exception as e:
            logger.error(f"❌ HLS start failed: {e}")
            self._running = False
            raise

    async def stop(self, fast: bool = False):
        """Terminate FFmpeg and clean up. fast=True kills immediately (source switch / seek)."""
        self._running = False
        if self._monitor_task:
            self._monitor_task.cancel()
            self._monitor_task = None

        if self._proc and self._proc.returncode is None:
            try:
                if fast:
                    self._proc.kill()
                else:
                    self._proc.terminate()
                await asyncio.wait_for(self._proc.wait(), timeout=5)
            except Exception:
                try:
                    self._proc.kill()
                except Exception:
                    pass
            self._proc = None
            logger.info("🛑 HLS FFmpeg stopped")

        # Clean up temp dir (but not user-specified output_dir)
        if not self._output_dir and self._segment_dir and self._segment_dir.exists():
            try:
                shutil.rmtree(self._segment_dir)
            except Exception:
                pass

    async def set_source(self, url: str):
        """Restart FFmpeg on a new RTSP URL / video file."""
        await self.stop(fast=True)
        self.rtsp_url = url
        self._start_offset = 0.0
        await self.start()

    async def seek(self, seconds: float):
        """Restart FFmpeg from a position in the current video file."""
        await self.stop(fast=True)
        self._start_offset = max(0.0, seconds)
        await self.start()

    async def wait_ready(self, timeout: float = 10.0) -> bool:
        """Wait until the playlist lists its first segment (so players don't hit 503)."""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            p = self.playlist_path
            if p is not None and ".ts" in p.read_text(encoding="utf-8", errors="ignore"):
                return True
            await asyncio.sleep(0.15)
        return False

    @property
    def playlist_path(self) -> Optional[Path]:
        if self._segment_dir:
            p = self._segment_dir / "stream.m3u8"
            return p if p.exists() else None
        return None

    @property
    def segment_dir(self) -> Optional[Path]:
        return self._segment_dir

    @property
    def is_running(self) -> bool:
        return self._running and self._proc is not None and self._proc.returncode is None

    @property
    def uptime_seconds(self) -> float:
        return time.time() - self._start_time if self._start_time else 0

    def is_ready(self) -> bool:
        """True once the first HLS segment exists."""
        if not self._segment_dir:
            return False
        return any(self._segment_dir.glob("*.ts"))

    # =========================================================================
    # FFmpeg process
    # =========================================================================

    async def _spawn_ffmpeg(self):
        """Build FFmpeg command and launch subprocess."""
        playlist_file = str(self._segment_dir / "stream.m3u8")
        segment_pattern = str(self._segment_dir / "seg%05d.ts")

        cmd = self._build_ffmpeg_cmd(playlist_file, segment_pattern)
        logger.info("FFmpeg cmd: " + " ".join(cmd[:10]) + " ...")

        self._proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.PIPE,   # capture for logging
        )

    def _build_ffmpeg_cmd(self, playlist_file: str, segment_pattern: str) -> list[str]:
        """
        Build the FFmpeg command for RTSP → HLS.
        """
        cmd = [
            "ffmpeg",
            "-loglevel",    "warning"
        ]
        
        # Add RTSP specific flags only if it's an RTSP stream
        if self.rtsp_url.startswith("rtsp://"):
            cmd.extend([
                "-rtsp_transport", "tcp",
                "-fflags",      "nobuffer",
                "-flags",       "low_delay",
                "-analyzeduration", "1000000",
                "-probesize",   "1000000"
            ])
            
        # Local file: loop forever, read at native speed (like a live camera).
        # A short initial burst gets the first segments out right after (re)start.
        is_file = is_file_source(self.rtsp_url)
        slow = is_file and self.playback_rate != 1.0
        if is_file:
            cmd.extend(["-stream_loop", "-1"])
            if _supports_readrate_burst():
                cmd.extend(["-readrate", f"{self.playback_rate:g}", "-readrate_initial_burst", str(READ_BURST_SEC)])
            elif slow:
                cmd.extend(["-readrate", f"{self.playback_rate:g}"])
            else:
                cmd.append("-re")
            if self._start_offset:
                cmd.extend(["-ss", f"{self._start_offset:.2f}"])
        hls_time = HLS_TIME_FILE if is_file else HLS_TIME

        if is_file:
            # Keyframe every segment so HLS can cut on time; fast low-latency encode
            video_args = [
                "-c:v", "libx264", "-preset", "veryfast", "-tune", "zerolatency",
                "-force_key_frames", f"expr:gte(t,n_forced*{hls_time})",
                "-b:v", VIDEO_BITRATE, "-maxrate", VIDEO_BITRATE, "-bufsize", "3000k",
                "-pix_fmt", "yuv420p",
            ]
            if slow:
                # Stretch timestamps → slow motion; audio dropped (would be off-pitch/out of sync)
                video_args += ["-vf", f"setpts=PTS/{self.playback_rate:g}", "-an"]
        else:
            video_args = ["-c:v", "copy"]
            
        cmd.extend([
            "-i",           self.rtsp_url,
            *video_args,
            # Audio track (copy if AAC, else re-encode; add silence if missing)
            "-c:a",         "aac",
            "-b:a",         AUDIO_BITRATE,
            "-ac",          "2",
            "-ar",          "44100",
            # HLS muxer
            "-f",           "hls",
            "-hls_time",    str(hls_time),
            "-hls_list_size", str(HLS_LIST_SIZE),
            # program_date_time → #EXT-X-PROGRAM-DATE-TIME tags so the frontend can
            # sync WebSocket detections (wall-clock) with the delayed HLS video
            "-hls_flags",   "delete_segments+append_list+program_date_time",
            "-hls_segment_filename", segment_pattern,
            "-hls_start_number_source", "generic",
            "-start_number", str(HLS_START_NUMBER),
            # Output
            "-y",
            playlist_file,
        ])
        return cmd

    # =========================================================================
    # Monitor / auto-restart
    # =========================================================================

    async def _monitor_loop(self):
        """
        Watch FFmpeg stderr for errors and auto-restart on crash.
        Also reads stderr lines so the pipe doesn't block.
        """
        restart_delay = 3.0

        while self._running:
            if self._proc is None:
                await asyncio.sleep(1)
                continue

            # Drain stderr (non-blocking line reader)
            try:
                line = await asyncio.wait_for(
                    self._proc.stderr.readline(), timeout=2.0
                )
                if line:
                    text = line.decode("utf-8", errors="replace").strip()
                    if text:
                        logger.warning(f"[ffmpeg] {text}")
                    continue
            except asyncio.TimeoutError:
                pass
            except Exception:
                pass

            # Check if process died
            if self._proc.returncode is not None:
                rc = self._proc.returncode
                logger.warning(f"⚠️  FFmpeg exited (rc={rc}), restarting in {restart_delay}s …")
                self._proc = None
                await asyncio.sleep(restart_delay)
                if self._running:
                    try:
                        await self._spawn_ffmpeg()
                        logger.info("🔄 FFmpeg restarted")
                    except Exception as e:
                        logger.error(f"Restart failed: {e}")
                        restart_delay = min(restart_delay * 2, 30)
                else:
                    break
