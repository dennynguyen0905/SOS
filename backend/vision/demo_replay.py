"""
Chế độ phát lại demo: camera phát video ĐÃ VẼ SẴN kết quả nhận diện, còn sự kiện
(vũ khí, điểm, cảnh báo, ảnh bằng chứng) lấy từ dòng thời gian đã phân tích trước
bằng chính pipeline của backend (scripts/build_demo_replay.py) và đưa lại qua
đúng `CameraWorker._apply_detections` — cùng ngưỡng, cùng bước xác nhận vũ khí,
cùng chấm điểm và tạo cảnh báo như khi chạy trực tiếp. Hết video thì lặp lại.

Vì sao: máy chủ demo không cần GPU/model lúc chạy, và lần nào mở web cũng thấy
đúng kết quả của mô hình trên các đoạn video thử nghiệm.

File cấu hình (config.demo_replay_file, đường dẫn tương đối theo thư mục backend):
{
  "tracks": {
    "CAM-C01": {"video": "demo/CAM-C01.mp4", "timeline": "demo/CAM-C01.json"}
  }
}
timeline: {"duration": s, "fps": f, "frame_w": w, "frame_h": h,
           "steps": [{"t": s, "frame": "frames/xxx.jpg" | null, "obj_dets": [...],
                      "context": {...}, "weapon_dets": [...], "phone_boxes": [...]}]}
"""
import asyncio
import json
import logging
import os
import time
from pathlib import Path
from typing import Optional

import cv2
import numpy as np

from services.camera_state import mark_camera_alive
from vision.camera_worker import CameraWorker
from vision.hls_writer import HLSWriter

logger = logging.getLogger(__name__)

BACKEND_DIR = Path(__file__).resolve().parent.parent


def _resolve(p: str) -> Path:
    q = Path(p)
    return q if q.is_absolute() else BACKEND_DIR / q


def load_replay_tracks(cfg) -> dict[str, dict]:
    """camera_id -> {"video": Path, "timeline": Path}; rỗng nếu tắt hoặc thiếu file."""
    if not getattr(cfg, "demo_replay", False):
        return {}
    f = _resolve(getattr(cfg, "demo_replay_file", "demo/replay.json"))
    if not f.exists():
        logger.warning("DEMO_REPLAY bật nhưng không thấy %s", f)
        return {}
    data = json.loads(f.read_text(encoding="utf-8"))
    tracks = {}
    for cam_id, t in data.get("tracks", {}).items():
        video, timeline = _resolve(t["video"]), _resolve(t["timeline"])
        if video.exists() and timeline.exists():
            tracks[cam_id] = {"video": video, "timeline": timeline}
        else:
            logger.warning("Demo %s: thiếu %s hoặc %s", cam_id, video, timeline)
    return tracks


def _tuple_boxes(d: dict) -> dict:
    """JSON lưu bbox dạng list; code chấm điểm so sánh/hash bbox như tuple."""
    out = dict(d)
    for k in ("bbox", "person_bbox"):
        if out.get(k) is not None:
            out[k] = tuple(out[k])
    return out


class ReplayCameraWorker(CameraWorker):
    """CameraWorker không suy luận: phát video demo + đưa lại sự kiện theo thời gian video."""

    def __init__(self, *args, track: dict, **kwargs):
        super().__init__(*args, **kwargs)
        self._video_path = str(track["video"])
        tl = json.loads(Path(track["timeline"]).read_text(encoding="utf-8"))
        self._timeline_dir = Path(track["timeline"]).parent
        self._duration = float(tl["duration"])
        self._video_fps = float(tl.get("fps", 25))
        self._steps = sorted(tl["steps"], key=lambda s: s["t"])
        self._frame_cache: dict[str, np.ndarray] = {}
        self._t0: Optional[float] = None
        self._loop_idx = -1
        self._step_idx = 0
        self._last_session_at = -1e9
        self._blank: Optional[np.ndarray] = None
        logger.info("🎬 Camera %s: chế độ phát lại demo (%s, %.1fs, %d bước)",
                    self.camera_id, Path(self._video_path).name, self._duration, len(self._steps))

    # ── Vòng đời ──────────────────────────────────────────────────────────────

    async def start(self):
        hls_dir = os.path.join(self.cfg.hls_output_dir, self.camera_id)
        os.makedirs(hls_dir, exist_ok=True)
        os.makedirs(os.path.join(self.cfg.snapshot_dir, self.camera_id), exist_ok=True)
        # Video demo đã có bbox vẽ sẵn → HLS copy (không mã hoá lại), lặp vô hạn đúng tốc độ.
        self._hls = HLSWriter(self._video_path, output_dir=hls_dir)
        await self._hls.start()
        self._t0 = time.time()

    async def stop(self):
        if self._hls:
            await self._hls.stop()

    def status(self) -> dict:
        st = super().status()
        st["is_connected"] = bool(self._hls and self._hls.is_running)
        st["fps"] = round(self._video_fps, 1)
        st["demo_replay"] = True
        return st

    # ── Phát lại ──────────────────────────────────────────────────────────────

    def _frame(self, rel: Optional[str]) -> np.ndarray:
        if rel:
            if rel not in self._frame_cache:
                img = cv2.imread(str(self._timeline_dir / rel))
                if img is not None:
                    if len(self._frame_cache) > 64:
                        self._frame_cache.clear()
                    self._frame_cache[rel] = img
            if rel in self._frame_cache:
                return self._frame_cache[rel]
        if self._last_raw_frame is not None:
            return self._last_raw_frame
        if self._blank is None:
            self._blank = np.zeros((720, 1280, 3), np.uint8)
        return self._blank

    def _viewers(self) -> int:
        try:
            from services.ws_manager import ws_manager
            return ws_manager.count()
        except Exception:
            return 0

    def _new_loop(self, now: float):
        """Đầu mỗi vòng video: xoá trạng thái để sự kiện của vòng mới được ghi lại từ đầu."""
        self._step_idx = 0
        self._weapon_history.clear()
        self._active_behaviors.clear()
        self._evidence.clear()
        self._current_score, self._alert_level = 0, "normal"
        gap = getattr(self.cfg, "demo_alert_gap_s", 90.0)
        if self._session_active and now - self._last_session_at >= gap:
            self.end_alert_session()

    async def _tick(self):
        if self._t0 is None:
            await asyncio.sleep(0.5)
            return
        now = time.time()
        lag = getattr(self.cfg, "demo_hls_lag_s", 8.0)
        elapsed = now - self._t0 - lag
        if elapsed < 0:
            await asyncio.sleep(0.2)
            return
        loop_idx, t_video = divmod(elapsed, self._duration)
        if loop_idx != self._loop_idx:
            self._loop_idx = loop_idx
            self._new_loop(now)

        self._last_frame_at = now
        self._fps = self._video_fps
        if now - self._last_heartbeat_at >= 10:
            self._last_heartbeat_at = now
            try:
                await mark_camera_alive(self.camera_id)
            except Exception as e:
                logger.warning("Camera %s: không ghi được heartbeat (%s)", self.camera_id, e)

        while self._step_idx < len(self._steps) and self._steps[self._step_idx]["t"] <= t_video:
            step = self._steps[self._step_idx]
            self._step_idx += 1
            # Bỏ qua bước đã trễ quá 2 giây (vd. máy bận) thay vì dồn một loạt.
            if t_video - step["t"] > 2.0:
                continue
            await self._replay_step(step, now)
        await asyncio.sleep(0.1)

    async def _replay_step(self, step: dict, now: float):
        # Chỉ đưa lại phát hiện VŨ KHÍ (đúng thứ video hiển thị vẽ box); khung dùng làm
        # bằng chứng là khung của chính video hiển thị tại thời điểm đó.
        frame = self._frame(step.get("display_frame"))
        self._frame_count += 1
        self._last_raw_frame = frame
        self._current_step_idx = self._step_idx - 1
        weapon_dets = [_tuple_boxes(d) for d in step.get("weapon_dets", [])]
        phone_boxes = [tuple(b) for b in step.get("phone_boxes", [])]
        was_active = self._session_active
        await self._apply_detections(frame, [], {}, weapon_dets, phone_boxes, None, [], now)
        if self._session_active and not was_active:
            self._last_session_at = now

    # ── Ảnh: dùng nguyên khung video hiển thị, không vẽ thêm ─────────────────

    def _draw_annotations(self, frame, detections, context, scale: float = 1.0, copy: bool = True):
        return frame.copy() if copy else frame

    @staticmethod
    def _evidence_banner(ev: dict):
        return ev["frame"].copy()

    def evidence_info(self, behavior: str):
        info = super().evidence_info(behavior)
        if info:
            # Khung đã có box vẽ sẵn → frontend không vẽ đè thêm box.
            info["bbox"], info["actor_bbox"] = None, None
        return info

    async def _take_alert_snapshots(self, evidence: dict) -> list[str]:
        """Ảnh cảnh báo = khung bằng chứng + các khung có vũ khí kế tiếp của video
        hiển thị (cách nhau ≥ 0,8 s), đúng như người xem thấy trên luồng."""
        paths, used = [], set()
        for ev in evidence.values():
            url = await self._save_snapshot(ev["frame"], f"evidence_{ev['behavior']}")
            if url:
                paths.append(url)
        want = getattr(self.cfg, "snapshots_on_alert", 3)
        i0 = min(max(getattr(self, "_current_step_idx", 0), 0), len(self._steps) - 1)
        t_ev = t_last = self._steps[i0]["t"]
        used.add(self._steps[i0].get("display_frame"))
        for st in self._steps[i0 + 1:]:
            if len(paths) >= want or st["t"] - t_ev > 6.0:
                break
            rel = st.get("display_frame")
            if rel and rel not in used and st["t"] - t_last >= 0.8:
                url = await self._save_snapshot(self._frame(rel), "frame")
                if url:
                    paths.append(url)
                    used.add(rel)
                    t_last = st["t"]
        return paths

    async def _maybe_trigger_alert(self, alert_level, total_score, active_events, now):
        # Video ngắn lặp liên tục: giãn cảnh báo theo demo_alert_gap_s và chỉ ghi khi có người xem.
        if not self._session_active:
            if now - self._last_session_at < getattr(self.cfg, "demo_alert_gap_s", 90.0):
                return
            if getattr(self.cfg, "demo_require_viewer", True) and self._viewers() == 0:
                return
        await super()._maybe_trigger_alert(alert_level, total_score, active_events, now)
