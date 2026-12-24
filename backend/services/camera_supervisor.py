"""
Supervisor: dựng và dừng luồng phân tích theo bảng `cameras`.

Đây là thứ thay cho các singleton cấp module của SOS-Camera cũ (một tiến trình
= đúng một camera). Mỗi camera có `rtsp_url` và `is_active` sẽ được cấp một
`CameraWorker` riêng; thêm/sửa/xoá camera qua API thì worker được dựng hoặc
dừng ngay, không cần khởi động lại tiến trình.

Phần AI được nạp bằng lazy import: thiếu torch/yolox (hoặc tắt bằng
ENABLE_VISION=false) thì API vẫn chạy bình thường, chỉ không có luồng phân tích.
"""
import asyncio
import logging
from typing import Optional

from sqlalchemy import select

from config import config
from database import AsyncSessionLocal
from models import Camera

logger = logging.getLogger(__name__)


class CameraSupervisor:
    """Quản lý tất cả luồng camera trong MỘT tiến trình backend: nạp model một lần
    (ModelRegistry dùng chung), tạo/dừng một CameraWorker (tác vụ asyncio) cho
    mỗi camera có nguồn video, chia nhịp phân tích theo số camera.
    """
    def __init__(self):
        """Khởi tạo danh sách worker/tác vụ rỗng; model chưa được nạp."""
        self._workers: dict = {}
        self._tasks: dict[str, asyncio.Task] = {}
        self._models = None          # ModelRegistry, nạp một lần
        self._worker_cls = None      # lớp CameraWorker, nạp một lần
        self._lock = asyncio.Lock()
        self.vision_available = False
        self.vision_error: Optional[str] = None
        self._active_count = 0
        self._replay_tracks: Optional[dict] = None  # camera_id -> track (chế độ demo)

    # ── Nạp phần AI ───────────────────────────────────────────────────────────

    def _replay(self) -> dict:
        """Đọc (một lần) cấu hình chế độ phát lại demo: camera nào phát video demo nào."""
        if self._replay_tracks is None:
            from vision.demo_replay import load_replay_tracks
            self._replay_tracks = load_replay_tracks(config)
            if self._replay_tracks:
                logger.info("🎬 Chế độ phát lại demo: %s", ", ".join(sorted(self._replay_tracks)))
        return self._replay_tracks

    async def _load_vision(self) -> bool:
        """Nạp model dùng chung. Trả về False nếu không nạp được (API vẫn chạy)."""
        if self._worker_cls is not None:
            return True
        if config.demo_replay and self._replay():
            # Chế độ demo: không suy luận trực tiếp nên không nạp model;
            # camera không có trong file replay chỉ phát video (models=None).
            from vision.camera_worker import CameraWorker
            self._worker_cls = CameraWorker
            self.vision_available = True
            return True
        if not config.enable_vision:
            self.vision_error = "ENABLE_VISION=false"
            return False
        try:
            from vision.camera_worker import CameraWorker
            from vision.model_registry import ModelRegistry

            self._models = ModelRegistry(config)
            await self._models.initialize()
            self._worker_cls = CameraWorker
            self.vision_available = True
            logger.info("🤖 Đã nạp model dùng chung cho mọi camera")
            return True
        except Exception as e:
            self.vision_error = str(e)
            logger.warning(
                "⚠️  Không nạp được phần AI (%s). API vẫn chạy, nhưng không có "
                "luồng phân tích nào.", e,
            )
            return False

    # ── Thông tin ─────────────────────────────────────────────────────────────

    def get_worker(self, camera_id: str):
        """Worker của một camera (None nếu camera không chạy)."""
        return self._workers.get(camera_id)

    def describe(self, camera_id: str) -> dict:
        """Trạng thái một camera cho API: đang chạy không, AI có sẵn không, cộng trạng thái của worker."""
        worker = self._workers.get(camera_id)
        return {
            "running": worker is not None,
            "vision_available": self.vision_available,
            "vision_error": self.vision_error,
            **(worker.status() if worker else {}),
        }

    def effective_interval_ms(self) -> int:
        """
        Nhịp phân tích thực tế cho một camera khi camera đó không đặt riêng.

        CPU không chạy nổi 400ms × 4 camera, nên nhịp cơ sở được nhân với số
        camera đang hoạt động (xem KIEN-TRUC-GOP-MOT-APP.md §2.2).
        """
        n = max(1, self._active_count)
        return config.detection_interval_ms * n

    def running_ids(self) -> list[str]:
        """Danh sách mã các camera đang chạy."""
        return sorted(self._workers)

    # ── Dựng / dừng ───────────────────────────────────────────────────────────

    async def start_all(self) -> int:
        """Dựng worker cho mọi camera đủ điều kiện. Gọi một lần lúc khởi động."""
        async with AsyncSessionLocal() as db:
            cameras = (await db.execute(
                select(Camera).where(
                    Camera.is_active == True,  # noqa: E712
                    Camera.rtsp_url.isnot(None),
                )
            )).scalars().all()
            cameras = [c for c in cameras if (c.rtsp_url or "").strip()]

        self._active_count = len(cameras)
        if not cameras:
            logger.info("ℹ️  Không có camera nào cấu hình rtsp_url — chạy chế độ chỉ API")
            return 0
        if not await self._load_vision():
            return 0

        for cam in cameras:
            await self._start_worker(cam)
        logger.info("🎥 Đang chạy %d luồng camera: %s",
                    len(self._workers), ", ".join(self.running_ids()))
        return len(self._workers)

    async def _start_worker(self, camera: Camera) -> None:
        """Tạo worker cho một camera (ReplayCameraWorker nếu camera có trong demo,
        ngược lại CameraWorker thường), khởi động HLS rồi chạy vòng lặp phân tích
        thành tác vụ asyncio nền.
        """
        if camera.id in self._workers:
            return
        interval = camera.detection_interval_ms or self.effective_interval_ms()
        try:
            kwargs = dict(
                camera_id=camera.id,
                camera_name=camera.name,
                rtsp_url=camera.rtsp_url,
                models=self._models,
                cfg=config,
                detection_interval_ms=interval,
            )
            track = self._replay().get(camera.id) if config.demo_replay else None
            if track is not None:
                from vision.demo_replay import ReplayCameraWorker
                worker = ReplayCameraWorker(**kwargs, track=track)
            else:
                worker = self._worker_cls(**kwargs)
            await worker.start()
        except Exception as e:
            logger.error("❌ Không dựng được luồng camera %s: %s", camera.id, e)
            return

        self._workers[camera.id] = worker
        self._tasks[camera.id] = asyncio.create_task(
            worker.run(), name=f"detect:{camera.id}"
        )
        logger.info("▶️  Luồng camera %s chạy (nhịp %dms)", camera.id, interval)

    async def stop_camera(self, camera_id: str) -> None:
        """Dừng một camera: huỷ tác vụ phân tích và tắt worker (HLS, âm thanh)."""
        async with self._lock:
            task = self._tasks.pop(camera_id, None)
            worker = self._workers.pop(camera_id, None)
        if task:
            task.cancel()
            try:
                await task
            except (asyncio.CancelledError, Exception):
                pass
        if worker:
            try:
                await worker.stop()
            except Exception as e:
                logger.warning("Lỗi khi dừng luồng %s: %s", camera_id, e)
            logger.info("⏹️  Đã dừng luồng camera %s", camera_id)

    async def sync_camera(self, camera_id: str, restart: bool = False) -> None:
        """Dựng/dừng worker cho khớp với bản ghi DB hiện tại."""
        async with AsyncSessionLocal() as db:
            camera = (await db.execute(
                select(Camera).where(Camera.id == camera_id)
            )).scalar_one_or_none()

        should_run = bool(camera and camera.is_active and (camera.rtsp_url or "").strip())

        if not should_run:
            await self.stop_camera(camera_id)
            return
        if restart:
            await self.stop_camera(camera_id)
        if camera_id in self._workers:
            return
        if not await self._load_vision():
            return
        await self._start_worker(camera)

    async def stop_all(self) -> None:
        """Dừng mọi camera và giải phóng model (gọi khi tắt backend)."""
        for camera_id in list(self._workers):
            await self.stop_camera(camera_id)
        if self._models is not None:
            try:
                await self._models.close()
            except Exception:
                pass

    # ── Dùng cho alert_service ────────────────────────────────────────────────

    def reset_score(self, camera_id: str) -> bool:
        """
        Kết thúc phiên cảnh báo và xoá điểm hành vi của camera.

        Thay cho lệnh gọi HTTP ngược về SOS-Camera ở bản cũ. Trả về False khi
        camera không có luồng trong tiến trình này (camera ngoài, chưa cấu hình
        rtsp_url, hoặc AI đang tắt) để bên gọi đừng ghi log "đã reset" sai.
        """
        worker = self._workers.get(camera_id)
        if worker is None:
            return False
        worker.end_alert_session()
        return True


supervisor = CameraSupervisor()
