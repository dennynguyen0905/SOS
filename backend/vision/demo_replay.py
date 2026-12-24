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
    """Đường dẫn tương đối trong replay.json được tính từ thư mục backend."""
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
        """Nạp dòng thời gian đã phân tích trước của camera (demo/CAM-xx.json):
        các bước phát hiện theo giây trong video, và các đoạn có vũ khí kèm ảnh cảnh báo chọn sẵn.
        """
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
        self._clusters = [
            {"t0": c["t0"], "t1": c["t1"], "frames": [f["frame"] for f in c["frames"]]}
            for c in tl.get("alert_clusters", [])
        ] or self._build_clusters()
        logger.info("🎬 Camera %s: chế độ phát lại demo (%s, %.1fs, %d bước, %d đoạn có vũ khí)",
                    self.camera_id, Path(self._video_path).name, self._duration, len(self._steps),
                    len(self._clusters))

    def _build_clusters(self, gap_s: float = 3.0, spacing_s: float = 0.6) -> list[dict]:
        """Chia các bước có vũ khí thành từng đoạn (cách nhau ≤ gap_s) và chọn sẵn
        các khung phát hiện tốt nhất của mỗi đoạn làm ảnh cảnh báo: khung có độ tin
        cậy cao nhất trước, rồi các khung tốt kế tiếp (cách nhau ≥ spacing_s)."""
        want = int(getattr(self.cfg, "snapshots_on_alert", 3))
        hits = [st for st in self._steps if st.get("display_frame") and st.get("weapon_dets")]
        groups: list[list[dict]] = []
        for st in hits:
            if groups and st["t"] - groups[-1][-1]["t"] <= gap_s:
                groups[-1].append(st)
            else:
                groups.append([st])
        clusters = []
        for g in groups:
            ranked = sorted(g, key=lambda st: -max(d["confidence"] for d in st["weapon_dets"]))
            picks: list[dict] = []
            for st in ranked:
                if all(abs(st["t"] - p["t"]) >= spacing_s for p in picks):
                    picks.append(st)
                if len(picks) >= want:
                    break
            best, rest = picks[0], sorted(picks[1:], key=lambda st: st["t"])
            clusters.append({"t0": g[0]["t"], "t1": g[-1]["t"],
                             "frames": [best["display_frame"]] + [st["display_frame"] for st in rest]})
        return clusters

    # ── Vòng đời ──────────────────────────────────────────────────────────────

    async def start(self):
        """Phát video demo thành luồng HLS (lặp vô hạn) và ghi mốc thời gian bắt đầu
        để đồng bộ sự kiện với video người xem đang thấy.
        """
        hls_dir = os.path.join(self.cfg.hls_output_dir, self.camera_id)
        os.makedirs(hls_dir, exist_ok=True)
        os.makedirs(os.path.join(self.cfg.snapshot_dir, self.camera_id), exist_ok=True)
        # Video demo đã có bbox vẽ sẵn → HLS copy (không mã hoá lại), lặp vô hạn đúng tốc độ.
        self._hls = HLSWriter(self._video_path, output_dir=hls_dir)
        await self._hls.start()
        self._t0 = time.time()

    async def stop(self):
        """Tắt FFmpeg phát video demo."""
        if self._hls:
            await self._hls.stop()

    def status(self) -> dict:
        """Trạng thái như camera thật, thêm cờ demo_replay=True để frontend biết đây là phát lại."""
        st = super().status()
        st["is_connected"] = bool(self._hls and self._hls.is_running)
        st["fps"] = round(self._video_fps, 1)
        st["demo_replay"] = True
        return st

    # ── Phát lại ──────────────────────────────────────────────────────────────

    def _frame(self, rel: Optional[str]) -> np.ndarray:
        """Đọc ảnh khung đã lưu sẵn (có bộ nhớ đệm); không có thì dùng khung gần nhất hoặc ảnh đen."""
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
        """Số kết nối WebSocket đang mở (số người đang mở web)."""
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
        """Thay cho việc đọc camera thật: tính thời điểm hiện tại trong video
        (trừ độ trễ HLS ~8 s), sang vòng mới thì xoá trạng thái, rồi đưa lại mọi
        bước phát hiện có thời điểm ≤ thời điểm hiện tại.
        """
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
        """Đưa lại một bước phát hiện đã tính trước vào đúng pipeline của camera thật
        (_apply_detections: ngưỡng, xác nhận vũ khí, chấm điểm, cảnh báo).
        """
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
        """Khung lấy từ video đã vẽ sẵn bbox nên không vẽ thêm."""
        return frame.copy() if copy else frame

    @staticmethod
    def _evidence_banner(ev: dict):
        """Ảnh bằng chứng giữ nguyên khung video, không thêm thanh chữ."""
        return ev["frame"].copy()

    def evidence_info(self, behavior: str):
        """Như camera thật nhưng bỏ bbox để frontend không vẽ đè lên box đã có trong ảnh."""
        info = super().evidence_info(behavior)
        if info:
            # Khung đã có box vẽ sẵn → frontend không vẽ đè thêm box.
            info["bbox"], info["actor_bbox"] = None, None
        return info

    async def _take_alert_snapshots(self, evidence: dict) -> list[str]:
        """Ảnh cảnh báo = các khung phát hiện vũ khí tốt nhất (chọn sẵn) của đoạn video
        đang phát, lấy nguyên từ video hiển thị (box đã vẽ sẵn)."""
        i0 = min(max(getattr(self, "_current_step_idx", 0), 0), len(self._steps) - 1)
        t = self._steps[i0]["t"]
        cl = next((c for c in self._clusters if c["t0"] - 0.01 <= t <= c["t1"] + 0.01), None)
        if cl is None and self._clusters:
            cl = min(self._clusters, key=lambda c: min(abs(c["t0"] - t), abs(c["t1"] - t)))
        paths = []
        for k, rel in enumerate(cl["frames"] if cl else []):
            url = await self._save_snapshot(self._frame(rel), "evidence_weapon" if k == 0 else f"frame_{k}")
            if url:
                paths.append(url)
        if not paths:  # dự phòng: khung bằng chứng hiện có
            for ev in evidence.values():
                url = await self._save_snapshot(ev["frame"], f"evidence_{ev['behavior']}")
                if url:
                    paths.append(url)
        return paths

    async def _maybe_trigger_alert(self, alert_level, total_score, active_events, now):
        # Video ngắn lặp liên tục: giãn cảnh báo theo demo_alert_gap_s và chỉ ghi khi có người xem.
        """Video ngắn lặp liên tục nên giãn cảnh báo: mỗi camera cách nhau ít nhất
        demo_alert_gap_s giây và chỉ ghi cảnh báo khi có người đang mở web.
        """
        if not self._session_active:
            if now - self._last_session_at < getattr(self.cfg, "demo_alert_gap_s", 90.0):
                return
            if getattr(self.cfg, "demo_require_viewer", True) and self._viewers() == 0:
                return
        await super()._maybe_trigger_alert(alert_level, total_score, active_events, now)
