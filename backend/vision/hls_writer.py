"""
HLSWriter — RTSP → HLS qua FFmpeg, một tiến trình con riêng cho mỗi camera.

Rút gọn từ `HLSManager` của SOS-Camera cũ: bỏ các nhánh phát lại file video
test (seek/slow-motion/set_source) vì ở đây mỗi camera có `rtsp_url` cố định
— đổi URL đi qua việc tạo `CameraWorker` mới (camera_supervisor.sync_camera),
không phải đổi nguồn của một HLSWriter đang chạy.
"""
import asyncio
import logging
import shutil
import tempfile
import time
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)

HLS_TIME = 2              # giây mỗi segment (copy, cắt tại keyframe của camera)
HLS_LIST_SIZE = 5          # số segment giữ trong playlist (~10s)
HLS_START_NUMBER = 1
AUDIO_BITRATE = "128k"


class HLSWriter:
    """
    Dựng tiến trình FFmpeg kéo RTSP → sinh segment HLS trong một thư mục riêng.

    Methods: start() / stop() / is_ready() / playlist_path / segment_dir /
    is_running / uptime_seconds — giữ nguyên hình dạng để bước sau (endpoint
    phát luồng) dùng được không cần sửa.
    """

    def __init__(self, rtsp_url: str, output_dir: str):
        self.rtsp_url = rtsp_url
        self._output_dir = output_dir
        self._proc: Optional[asyncio.subprocess.Process] = None
        self._monitor_task: Optional[asyncio.Task] = None
        self._running = False
        self._start_time: Optional[float] = None
        self._segment_dir: Optional[Path] = None

    async def start(self):
        if self._running:
            return
        self._segment_dir = Path(self._output_dir)
        self._segment_dir.mkdir(parents=True, exist_ok=True)
        for f in self._segment_dir.glob("*.ts"):
            f.unlink(missing_ok=True)
        (self._segment_dir / "stream.m3u8").unlink(missing_ok=True)

        self._running = True
        self._start_time = time.time()
        try:
            await self._spawn_ffmpeg()
            self._monitor_task = asyncio.create_task(self._monitor_loop())
            logger.info("✅ HLS bắt đầu (FFmpeg) | dir=%s", self._segment_dir)
        except Exception as e:
            self._running = False
            logger.error("❌ HLS không khởi động được: %s", e)
            raise

    async def stop(self):
        self._running = False
        if self._monitor_task:
            self._monitor_task.cancel()
            self._monitor_task = None
        if self._proc and self._proc.returncode is None:
            try:
                self._proc.terminate()
                await asyncio.wait_for(self._proc.wait(), timeout=5)
            except Exception:
                try:
                    self._proc.kill()
                except Exception:
                    pass
            self._proc = None
        if self._segment_dir and self._segment_dir.exists():
            try:
                shutil.rmtree(self._segment_dir)
            except Exception:
                pass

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
        if not self._segment_dir:
            return False
        return any(self._segment_dir.glob("*.ts"))

    async def _spawn_ffmpeg(self):
        playlist_file = str(self._segment_dir / "stream.m3u8")
        segment_pattern = str(self._segment_dir / "seg%05d.ts")
        cmd = self._build_ffmpeg_cmd(playlist_file, segment_pattern)
        self._proc = await asyncio.create_subprocess_exec(
            *cmd, stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE,
        )

    def _build_ffmpeg_cmd(self, playlist_file: str, segment_pattern: str) -> list[str]:
        cmd = ["ffmpeg", "-loglevel", "warning"]
        if "://" not in self.rtsp_url:
            # Nguồn là file video cục bộ (demo/test): phát đúng tốc độ thật (-re)
            # và lặp vô hạn, để file hết không làm luồng HLS dừng.
            cmd.extend(["-re", "-stream_loop", "-1"])
        if self.rtsp_url.startswith("rtsp://"):
            cmd.extend([
                "-rtsp_transport", "tcp",
                "-fflags", "nobuffer",
                "-flags", "low_delay",
                "-analyzeduration", "1000000",
                "-probesize", "1000000",
            ])
        cmd.extend([
            "-i", self.rtsp_url,
            "-c:v", "copy",
            "-c:a", "aac",
            "-b:a", AUDIO_BITRATE,
            "-ac", "2",
            "-ar", "44100",
            "-f", "hls",
            "-hls_time", str(HLS_TIME),
            "-hls_list_size", str(HLS_LIST_SIZE),
            "-hls_flags", "delete_segments+append_list+program_date_time",
            "-hls_segment_filename", segment_pattern,
            "-hls_start_number_source", "generic",
            "-start_number", str(HLS_START_NUMBER),
            "-y", playlist_file,
        ])
        return cmd

    async def _monitor_loop(self):
        """Đọc stderr FFmpeg (để pipe không treo) và tự khởi động lại khi crash."""
        restart_delay = 3.0
        while self._running:
            if self._proc is None:
                await asyncio.sleep(1)
                continue
            try:
                line = await asyncio.wait_for(self._proc.stderr.readline(), timeout=2.0)
                if line:
                    text = line.decode("utf-8", errors="replace").strip()
                    if text:
                        logger.warning("[ffmpeg] %s", text)
                    continue
            except asyncio.TimeoutError:
                pass
            except Exception:
                pass

            if self._proc.returncode is not None:
                logger.warning("⚠️  FFmpeg thoát (rc=%s), khởi động lại sau %ss", self._proc.returncode, restart_delay)
                self._proc = None
                await asyncio.sleep(restart_delay)
                if self._running:
                    try:
                        await self._spawn_ffmpeg()
                    except Exception as e:
                        logger.error("Khởi động lại FFmpeg lỗi: %s", e)
                        restart_delay = min(restart_delay * 2, 30)
                else:
                    break
