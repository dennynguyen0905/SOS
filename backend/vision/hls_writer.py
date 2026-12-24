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

from vision.sources import file_input_args, is_local_file, probe_target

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
        """rtsp_url: nguồn camera (RTSP/HTTP hoặc file video); output_dir: thư mục ghi stream.m3u8 + các đoạn .ts."""
        self.rtsp_url = rtsp_url
        self._output_dir = output_dir
        self._proc: Optional[asyncio.subprocess.Process] = None
        self._monitor_task: Optional[asyncio.Task] = None
        self._running = False
        self._start_time: Optional[float] = None
        self._segment_dir: Optional[Path] = None

    async def start(self):
        """Xoá đoạn HLS cũ, chạy FFmpeg và một tác vụ theo dõi để tự khởi động lại FFmpeg nếu nó chết."""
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
        """Dừng tác vụ theo dõi và tắt FFmpeg (terminate, quá 5 giây thì kill)."""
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
        """Đường dẫn stream.m3u8 nếu đã được tạo (frontend dùng hls.js đọc file này)."""
        if self._segment_dir:
            p = self._segment_dir / "stream.m3u8"
            return p if p.exists() else None
        return None

    @property
    def segment_dir(self) -> Optional[Path]:
        """Thư mục chứa playlist và các đoạn .ts."""
        return self._segment_dir

    @property
    def is_running(self) -> bool:
        """FFmpeg còn đang chạy không."""
        return self._running and self._proc is not None and self._proc.returncode is None

    @property
    def uptime_seconds(self) -> float:
        """Số giây từ lúc bắt đầu ghi HLS."""
        return time.time() - self._start_time if self._start_time else 0

    def is_ready(self) -> bool:
        """Đã có ít nhất một đoạn .ts (frontend có thể bắt đầu phát)."""
        if not self._segment_dir:
            return False
        return any(self._segment_dir.glob("*.ts"))

    async def _spawn_ffmpeg(self):
        """Chạy tiến trình FFmpeg ghi HLS với lệnh do _build_ffmpeg_cmd dựng."""
        playlist_file = str(self._segment_dir / "stream.m3u8")
        segment_pattern = str(self._segment_dir / "seg%05d.ts")
        cmd = self._build_ffmpeg_cmd(playlist_file, segment_pattern)
        self._proc = await asyncio.create_subprocess_exec(
            *cmd, stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE,
        )

    def _build_ffmpeg_cmd(self, playlist_file: str, segment_pattern: str) -> list[str]:
        """Dựng lệnh FFmpeg chế độ copy (không mã hoá lại video, rất nhẹ CPU): đọc RTSP
        qua TCP hoặc file cục bộ (-re, lặp vô hạn), cắt đoạn HLS 2 giây, giữ vài đoạn gần nhất.
        """
        cmd = ["ffmpeg", "-loglevel", "warning"]
        if is_local_file(self.rtsp_url):
            # Nguồn là file video cục bộ (demo/test): phát đúng tốc độ thật (-re),
            # nhiều file thì nối tiếp, lặp vô hạn để hết file không làm luồng HLS dừng.
            cmd.extend(file_input_args(self.rtsp_url))
        else:
            if self.rtsp_url.startswith("rtsp://"):
                cmd.extend([
                    "-rtsp_transport", "tcp",
                    "-fflags", "nobuffer",
                    "-flags", "low_delay",
                    "-analyzeduration", "1000000",
                    "-probesize", "1000000",
                ])
            cmd.extend(["-i", self.rtsp_url])
        cmd.extend([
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

    def _input_args(self) -> list[str]:
        """Cờ + `-i` theo loại nguồn (file: lặp vô hạn đúng tốc độ, nhiều file nối tiếp; RTSP)."""
        if is_local_file(self.rtsp_url):
            return file_input_args(self.rtsp_url)
        flags: list[str] = []
        if self.rtsp_url.startswith("rtsp://"):
            flags += [
                "-rtsp_transport", "tcp", "-fflags", "nobuffer", "-flags", "low_delay",
                "-analyzeduration", "1000000", "-probesize", "1000000",
            ]
        return flags + ["-i", self.rtsp_url]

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


ANNOTATED_FPS = 15
ANNOTATED_MAX_WIDTH = 1280


class AnnotatedHLSWriter(HLSWriter):
    """
    Như HLSWriter nhưng VẼ BBOX LÊN HÌNH rồi mã hoá lại (libx264) thay vì copy.

    Đường ống: ffmpeg#1 giải mã nguồn → khung BGR thô qua pipe → `frame_filter`
    (hàm của worker, vẽ bbox mới nhất của AI) → ffmpeg#2 mã hoá HLS, ghép âm
    thanh lấy từ chính nguồn. Tốn CPU hơn chế độ copy (giải mã + mã hoá mỗi
    camera), nên giới hạn 15fps và rộng tối đa 1280px.

    `frame_filter(frame_bgr, out_width) -> frame_bgr` chạy trên event loop nên
    phải nhẹ (chỉ vẽ). Lỗi trong filter được nuốt để luồng không bị đứt.
    """

    def __init__(self, rtsp_url: str, output_dir: str, frame_filter=None):
        """frame_filter(frame, out_w) -> frame: hàm vẽ bbox lên từng khung trước khi mã hoá (CameraWorker._overlay_live)."""
        super().__init__(rtsp_url, output_dir)
        self._frame_filter = frame_filter
        self._proc_in: Optional[asyncio.subprocess.Process] = None
        self._pump_task: Optional[asyncio.Task] = None

    async def _probe_size(self) -> tuple[int, int]:
        """Dùng ffprobe đọc kích thước video nguồn (để tính kích thước khung đầu ra)."""
        try:
            p = await asyncio.create_subprocess_exec(
                "ffprobe", "-v", "error", "-select_streams", "v:0",
                "-show_entries", "stream=width,height", "-of", "csv=p=0", probe_target(self.rtsp_url),
                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
            )
            out, _ = await asyncio.wait_for(p.communicate(), timeout=15)
            w, h = (int(x) for x in out.decode().strip().split(",")[:2])
            return w, h
        except Exception as e:
            logger.warning("ffprobe không đọc được kích thước (%s) — dùng 1280x720", e)
            return 1280, 720

    async def _spawn_ffmpeg(self):
        """Dựng đường ống 2 FFmpeg: FFmpeg #1 giải mã nguồn ra khung thô (rawvideo) ->
        Python vẽ bbox lên từng khung -> FFmpeg #2 mã hoá H.264 và ghi HLS.
        Video được thu về tối đa ANNOTATED_MAX_WIDTH để giảm tải CPU.
        """
        await self._kill_pipeline()
        src_w, src_h = await self._probe_size()
        out_w = min(src_w, ANNOTATED_MAX_WIDTH) // 2 * 2
        out_h = int(round(src_h * out_w / src_w / 2)) * 2
        playlist_file = str(self._segment_dir / "stream.m3u8")
        segment_pattern = str(self._segment_dir / "seg%05d.ts")
        src = self._input_args()

        cmd_in = [
            "ffmpeg", "-loglevel", "error", *src, "-an",
            "-vf", f"fps={ANNOTATED_FPS},scale={out_w}:{out_h}",
            "-f", "rawvideo", "-pix_fmt", "bgr24", "pipe:1",
        ]
        cmd_out = [
            "ffmpeg", "-loglevel", "warning",
            "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{out_w}x{out_h}",
            "-framerate", str(ANNOTATED_FPS), "-i", "pipe:0",
            *src,
            "-map", "0:v", "-map", "1:a?",
            "-c:v", "libx264", "-preset", "ultrafast", "-tune", "zerolatency",
            "-crf", "28", "-pix_fmt", "yuv420p",
            "-g", str(ANNOTATED_FPS * HLS_TIME), "-keyint_min", str(ANNOTATED_FPS * HLS_TIME), "-sc_threshold", "0",
            "-c:a", "aac", "-b:a", AUDIO_BITRATE, "-ac", "2", "-ar", "44100",
            "-f", "hls", "-hls_time", str(HLS_TIME), "-hls_list_size", str(HLS_LIST_SIZE),
            "-hls_flags", "delete_segments+append_list+program_date_time",
            "-hls_segment_filename", segment_pattern,
            "-hls_start_number_source", "generic", "-start_number", str(HLS_START_NUMBER),
            "-y", playlist_file,
        ]
        self._proc_in = await asyncio.create_subprocess_exec(
            *cmd_in, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
        )
        self._proc = await asyncio.create_subprocess_exec(
            *cmd_out, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.PIPE,
        )
        self._pump_task = asyncio.create_task(self._pump(out_w, out_h))
        logger.info("🎞️  HLS có bbox: %dx%d @%dfps (mã hoá lại libx264)", out_w, out_h, ANNOTATED_FPS)

    async def _pump(self, w: int, h: int):
        """Đọc khung thô → vẽ bbox → ghi sang ffmpeg mã hoá."""
        import numpy as np

        size = w * h * 3
        proc_in, proc_out = self._proc_in, self._proc
        try:
            while True:
                buf = await proc_in.stdout.readexactly(size)
                frame = np.frombuffer(buf, np.uint8).reshape(h, w, 3).copy()
                if self._frame_filter is not None:
                    try:
                        frame = self._frame_filter(frame, w)
                    except Exception as e:
                        logger.debug("frame_filter lỗi: %s", e)
                proc_out.stdin.write(frame.tobytes())
                await proc_out.stdin.drain()
        except asyncio.CancelledError:
            raise
        except (asyncio.IncompleteReadError, ConnectionError, BrokenPipeError):
            pass  # nguồn hết/ngắt hoặc ffmpeg mã hoá đã thoát — monitor sẽ dựng lại
        finally:
            for p in (proc_in, proc_out):
                if p is not None and p.returncode is None:
                    try:
                        p.kill()
                    except ProcessLookupError:
                        pass

    async def _kill_pipeline(self):
        """Dừng tác vụ bơm khung và cả hai tiến trình FFmpeg của đường ống."""
        if self._pump_task:
            self._pump_task.cancel()
            try:
                await self._pump_task
            except (asyncio.CancelledError, Exception):
                pass
            self._pump_task = None
        for p in (self._proc_in, self._proc):
            if p is not None and p.returncode is None:
                try:
                    p.kill()
                except ProcessLookupError:
                    pass
        self._proc_in = None

    async def stop(self):
        """Dừng đường ống vẽ bbox rồi dừng phần chung của HLSWriter."""
        self._running = False
        await self._kill_pipeline()
        await super().stop()
