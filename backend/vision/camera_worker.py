"""
CameraWorker — trạng thái và vòng lặp phân tích RIÊNG của một camera.

Đây là phần "stream state" tách ra khỏi AIEngine/ScoreEngine/AlertManager cũ
của SOS-Camera (vốn là singleton cấp module, đúng một camera mỗi tiến trình).
Model nặng (YOLOX, weapon detector, audio tagger) nằm ở `ModelRegistry` dùng
chung; ở đây chỉ giữ: kết nối RTSP, ghi HLS, tách âm thanh, điểm hành vi và
lịch sử xác nhận vũ khí — MỖI CAMERA MỘT BẢN RIÊNG.

Khác biệt có chủ đích so với bản cũ:
- Không còn Redis cho điểm hành vi/phiên cảnh báo — một tiến trình giữ cả
  2-4 camera trong RAM nên không cần state ngoài tiến trình nữa.
- Không còn webhook HTTP tới SOS-Monitor — cảnh báo gọi trực tiếp
  `services.alert_service.create_or_update_alert` trong cùng tiến trình.
- Không có tính năng đổi nguồn/phát lại video test (seek, slow-motion,
  chọn model) — đó là công cụ debug của SOS-Camera cũ, chưa cần ở đây.
"""
import asyncio
import logging
import os
import time
from collections import deque
from datetime import datetime
from typing import Optional

import cv2
import numpy as np
from sqlalchemy import select

from config import BEHAVIOR_SCORES
from database import AsyncSessionLocal
from models import Camera
from services.camera_state import mark_camera_alive
import unicodedata

from vision.hls_writer import AnnotatedHLSWriter, HLSWriter
from vision.sources import file_input_args, is_local_file, split_sources

logger = logging.getLogger(__name__)

# ─── MediaPipe Pose landmark indices (33-point full-body) ───────────────────
MP_LEFT_SHOULDER, MP_RIGHT_SHOULDER = 11, 12
MP_LEFT_ELBOW, MP_RIGHT_ELBOW = 13, 14
MP_LEFT_WRIST, MP_RIGHT_WRIST = 15, 16
MP_LEFT_HIP, MP_RIGHT_HIP = 23, 24
MP_LEFT_KNEE, MP_RIGHT_KNEE = 25, 26
MP_NOSE = 0

# Nhãn ASCII để vẽ bằng cv2.putText (không render được dấu tiếng Việt)
BEHAVIOR_TAGS = {
    "weapon": "VU KHI",
    "mask_backpack": "BALO/BIT MAT",
    "hands_up": "GIO TAY",
    "fear_crouch": "SO HAI/CUI RAP",
    "threat_fight": "DE DOA/AU DA",
}


def _behavior_score(behavior: str) -> int:
    """Điểm của một hành vi theo bảng BEHAVIOR_SCORES trong config (vd. weapon = 10); hành vi lạ = 0."""
    return BEHAVIOR_SCORES.get(behavior, {}).get("score", 0)


class CameraWorker:
    """Vòng lặp capture + phân tích + chấm điểm + báo động cho MỘT camera."""

    def __init__(self, camera_id, camera_name, rtsp_url, models, cfg, detection_interval_ms):
        """Khởi tạo trạng thái riêng của một camera.

        models: ModelRegistry dùng chung (YOLOX, mô hình vũ khí, pose, âm thanh);
        detection_interval_ms: thời gian nghỉ giữa hai lần đọc khung (supervisor chia
        theo số camera để tổng tải GPU/CPU không đổi).
        """
        self.camera_id = camera_id
        self.camera_name = camera_name
        self.rtsp_url = rtsp_url
        self.models = models          # ModelRegistry dùng chung
        self.cfg = cfg
        self.detection_interval_ms = detection_interval_ms

        # Capture RTSP
        self._cap: Optional[cv2.VideoCapture] = None
        self._source_idx = 0  # nhiều file video: file đang đọc
        self._frame_count = 0
        self._analysis_counter = 0
        self._fps = 0.0
        self._fps_frame_count = 0
        self._last_fps_time = time.time()
        self._last_frame_at: Optional[float] = None
        self._last_heartbeat_at = 0.0
        self._last_raw_frame: Optional[np.ndarray] = None
        self._last_annotated_frame: Optional[np.ndarray] = None
        # Kết quả phân tích gần nhất, để vẽ bbox lên luồng HLS trực tiếp
        self._overlay: Optional[dict] = None

        # HLS
        self._hls: Optional[HLSWriter] = None

        # Âm thanh
        self._audio_task: Optional[asyncio.Task] = None
        self._audio_process: Optional[asyncio.subprocess.Process] = None
        self._audio_buffer = bytearray()
        self._audio_lock = asyncio.Lock()
        self._last_audio_check = 0.0

        # Xác nhận vũ khí qua nhiều khung (tránh báo nhầm một khung lẻ)
        window = max(1, getattr(cfg, "weapon_confirm_window", 5) - 1)
        self._weapon_history: deque = deque(maxlen=window)

        # Bằng chứng: behavior -> khung đã vẽ gần nhất phát hiện hành vi đó
        self._evidence: dict[str, dict] = {}

        # Điểm hành vi — thay cho Redis của ScoreEngine cũ (xem module docstring)
        self._active_behaviors: dict[str, dict] = {}
        self._window_seconds = 15 * 60
        self._current_score = 0
        self._alert_level = "normal"

        # Phiên cảnh báo — thay cho AlertManager cũ
        self._session_active = False
        self._session_peak_level: Optional[str] = None
        self._last_alert_time = 0.0
        self._pending_level: Optional[str] = None
        self._pending_since = 0.0
        self._alert_cooldown_seconds = 30
        self._confirmation_window = 2
        self._last_alert_id: Optional[str] = None

    # =========================================================================
    # VÒNG ĐỜI
    # =========================================================================

    async def start(self):
        """Bắt đầu camera: tạo thư mục HLS/snapshot, bật FFmpeg ghi luồng HLS cho
        frontend xem (có/không vẽ bbox) và tác vụ nền đọc âm thanh.
        """
        hls_dir = os.path.join(self.cfg.hls_output_dir, self.camera_id)
        os.makedirs(hls_dir, exist_ok=True)
        os.makedirs(os.path.join(self.cfg.snapshot_dir, self.camera_id), exist_ok=True)

        if getattr(self.cfg, "hls_annotate", True):
            # Mã hoá lại + vẽ bbox lên luồng xem trực tiếp (tốn CPU hơn chế độ copy).
            self._hls = AnnotatedHLSWriter(self.rtsp_url, output_dir=hls_dir, frame_filter=self._overlay_live)
        else:
            self._hls = HLSWriter(self.rtsp_url, output_dir=hls_dir)
        await self._hls.start()

        self._audio_task = asyncio.create_task(self._audio_capture_loop())

    async def run(self):
        """Vòng lặp chính của camera: gọi _tick() liên tục; lỗi một lượt thì ghi log
        rồi chạy tiếp (một khung lỗi không được làm chết cả camera).
        """
        try:
            while True:
                try:
                    await self._tick()
                except asyncio.CancelledError:
                    raise
                except Exception as e:
                    logger.error("Camera %s: lỗi vòng lặp phân tích (%s)", self.camera_id, e)
                    await asyncio.sleep(0.5)
        except asyncio.CancelledError:
            logger.info("Camera %s: worker bị huỷ", self.camera_id)
            raise

    async def stop(self):
        """Dừng camera: đóng VideoCapture, huỷ tác vụ âm thanh, tắt FFmpeg HLS."""
        self._release_capture()
        if self._audio_task:
            self._audio_task.cancel()
            try:
                await self._audio_task
            except (asyncio.CancelledError, Exception):
                pass
            self._audio_task = None
        proc = self._audio_process
        if proc and proc.returncode is None:
            try:
                proc.kill()
            except ProcessLookupError:
                pass
        if self._hls:
            await self._hls.stop()

    def status(self) -> dict:
        """Trạng thái hiện tại để API/WebSocket trả về frontend: kết nối, FPS, điểm,
        mức cảnh báo, danh sách hành vi đang hoạt động (kèm bbox + ảnh bằng chứng).
        """
        return {
            "is_connected": self._cap is not None and self._cap.isOpened(),
            "fps": round(self._fps, 1),
            "current_score": self._current_score,
            "alert_level": self._alert_level,
            "active_behaviors": [
                {
                    "behavior": e["behavior"], "label": e["label"], "score": e["score"], "source": e["source"],
                    "confidence": round(float(e["confidence"]), 3),
                    "evidence": self.evidence_info(e["behavior"]) if e["source"] == "image" else None,
                }
                for e in list(self._active_behaviors.values())
            ],
            "session_active": self._session_active,
            "last_frame_at": self._last_frame_at,
            "hls_ready": self._hls.is_ready() if self._hls else False,
            "last_alert_id": self._last_alert_id,
        }

    @staticmethod
    def _box(b) -> Optional[list]:
        """Đổi bbox về list số nguyên (để trả JSON); None nếu không có bbox."""
        return [int(v) for v in b] if b else None

    def evidence_info(self, behavior: str) -> Optional[dict]:
        """Bbox + ảnh bằng chứng của một hành vi (toạ độ pixel x1,y1,x2,y2 trên khung
        `frame_w`×`frame_h`); None nếu chưa có khung gốc. Ảnh lấy qua
        GET /api/cameras/{id}/evidence/{behavior}?v=<time>."""
        ev = self._evidence.get(behavior)
        if not ev or ev.get("raw") is None:
            return None
        h, w = ev["raw"].shape[:2]
        return {
            "bbox": self._box(ev.get("bbox")),
            "actor_bbox": self._box(ev.get("person_bbox")),
            "confidence": round(float(ev["confidence"]), 3),
            "time": ev["timestamp"],
            "frame_w": int(w), "frame_h": int(h),
            "url": f"/api/cameras/{self.camera_id}/evidence/{behavior}?v={int(ev['timestamp'] * 1000)}",
        }

    def end_alert_session(self):
        """Gọi từ `score_reset_hook` (đồng bộ) khi operator xử lý xong cảnh báo."""
        self._session_active = False
        self._session_peak_level = None
        self._active_behaviors.clear()
        self._last_alert_time = 0.0
        self._pending_level = None
        self._pending_since = 0.0
        logger.info("🔓 Camera %s: phiên cảnh báo kết thúc, điểm reset về 0", self.camera_id)

    # =========================================================================
    # CAPTURE RTSP
    # =========================================================================

    async def _tick(self):
        """Một lượt của vòng lặp: (1) đảm bảo đã kết nối nguồn, (2) đọc một khung
        (trong thread executor để không chặn event loop), (3) báo camera còn sống,
        (4) cứ frame_skip khung thì phân tích một khung, (5) nghỉ detection_interval_ms.
        """
        if self._cap is None or not self._cap.isOpened():
            await self._reconnect()
            if self._cap is None:
                await asyncio.sleep(2)
                return

        loop = asyncio.get_event_loop()
        ret, frame = await loop.run_in_executor(None, self._cap.read)
        if not ret or frame is None:
            if len(split_sources(self.rtsp_url)) > 1:
                # Hết file → sang file kế tiếp (vòng lại file đầu sau file cuối).
                self._source_idx += 1
                logger.info("Camera %s: chuyển sang video %d/%d", self.camera_id,
                            self._source_idx % len(split_sources(self.rtsp_url)) + 1,
                            len(split_sources(self.rtsp_url)))
            else:
                logger.warning("Camera %s: mất frame RTSP, thử kết nối lại", self.camera_id)
            self._release_capture()
            await asyncio.sleep(0.5)
            return

        self._frame_count += 1
        self._last_raw_frame = frame
        self._last_frame_at = time.time()
        self._compute_fps()

        # Nhịp sống: có khung hình mới thì báo camera còn online (tránh tác vụ
        # nền hạ camera nội bộ xuống ngoại tuyến dù luồng vẫn chạy).
        if self._last_frame_at - self._last_heartbeat_at >= 10:
            self._last_heartbeat_at = self._last_frame_at
            try:
                await mark_camera_alive(self.camera_id)
            except Exception as e:
                logger.warning("Camera %s: không ghi được heartbeat (%s)", self.camera_id, e)

        self._analysis_counter += 1
        if self.models is not None and self._analysis_counter % max(1, self.cfg.frame_skip) == 0:
            await self._analyze_and_score(frame)

        await asyncio.sleep(self.detection_interval_ms / 1000)

    async def _reconnect(self):
        """Mở (lại) nguồn video bằng OpenCV + FFmpeg: RTSP của camera thật hoặc file
        video; nếu nguồn là danh sách nhiều file thì mở file theo _source_idx.
        """
        loop = asyncio.get_event_loop()
        try:
            # Nhiều file: mở file hiện tại trong danh sách (hết file thì _tick tăng chỉ số).
            sources = split_sources(self.rtsp_url) or [self.rtsp_url]
            source = sources[self._source_idx % len(sources)]
            cap = await loop.run_in_executor(
                None, lambda: cv2.VideoCapture(source, cv2.CAP_FFMPEG)
            )
            if cap.isOpened():
                cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
                cap.set(cv2.CAP_PROP_FPS, 25)
                self._cap = cap
                logger.info("✅ Camera %s: RTSP đã kết nối", self.camera_id)
            else:
                cap.release()
                self._cap = None
        except Exception as e:
            logger.error("Camera %s: lỗi kết nối RTSP (%s)", self.camera_id, e)
            self._cap = None

    def _release_capture(self):
        """Giải phóng VideoCapture hiện tại (nếu có)."""
        if self._cap is not None:
            try:
                self._cap.release()
            except Exception:
                pass
        self._cap = None

    def _compute_fps(self):
        """Tính FPS đọc khung thực tế, cập nhật mỗi 2 giây."""
        self._fps_frame_count += 1
        now = time.time()
        elapsed = now - self._last_fps_time
        if elapsed >= 2.0:
            self._fps = self._fps_frame_count / elapsed
            self._fps_frame_count = 0
            self._last_fps_time = now

    # =========================================================================
    # PHÂN TÍCH MỘT KHUNG
    # =========================================================================

    async def _analyze_and_score(self, frame: np.ndarray):
        """Phân tích một khung: chạy 3 mô hình (YOLOX: người/đồ vật, mô hình vũ khí,
        MediaPipe Pose) dưới infer_lock (các camera dùng chung GPU lần lượt), lấy kết
        quả âm thanh mới nhất, rồi chuyển sang _apply_detections để chấm điểm/cảnh báo.
        """
        loop = asyncio.get_event_loop()
        timestamp = time.time()

        try:
            async with self.models.infer_lock:
                obj_dets, context = await loop.run_in_executor(None, self.models.run_yolox, frame)
                weapon_dets, phone_boxes = await loop.run_in_executor(None, self.models.run_weapon, frame)
                landmarks = await loop.run_in_executor(None, self.models.run_pose, frame)
        except Exception as e:
            logger.error("Camera %s: lỗi YOLOX/weapon/pose (%s)", self.camera_id, e)
            obj_dets, context, weapon_dets, phone_boxes, landmarks = [], {}, [], [], None

        audio_dets = await self._poll_audio()
        await self._apply_detections(frame, obj_dets, context, weapon_dets, phone_boxes, landmarks,
                                     audio_dets, timestamp)

    async def _apply_detections(self, frame: np.ndarray, obj_dets: list[dict], context: dict,
                                weapon_dets: list[dict], phone_boxes: list, landmarks, audio_dets: list[dict],
                                timestamp: float):
        """Phần sau suy luận: lọc ngưỡng, xác nhận vũ khí, chấm điểm, bằng chứng, cảnh báo.
        Tách riêng để chế độ phát lại demo (vision/demo_replay.py) dùng lại đúng logic này."""
        # B1. Pose: từ 33 điểm khớp suy ra hành vi (giơ tay, cầm vũ khí, cúi rạp, đe doạ)
        pose_dets = self._run_pose(frame, landmarks) if landmarks is not None else []

        # B2. Lọc theo ngưỡng tin cậy (vũ khí và hành vi khác có ngưỡng riêng, đặt trong config/.env)
        weapon_thr = getattr(self.cfg, "detection_confidence_weapon", 0.50)
        normal_thr = getattr(self.cfg, "detection_confidence_normal", 0.65)

        def keep(d):
            """Giữ phát hiện có độ tin cậy ≥ ngưỡng: ngưỡng vũ khí cho 'weapon', ngưỡng thường cho hành vi khác."""
            return d["confidence"] >= (weapon_thr if d["behavior"] == "weapon" else normal_thr)

        obj_dets = [d for d in obj_dets if keep(d)]
        weapon_dets = [d for d in weapon_dets if keep(d)]
        pose_dets = [d for d in pose_dets if keep(d)]
        audio_dets = [d for d in audio_dets if d["confidence"] >= normal_thr]

        # B3. Giảm báo nhầm súng: bỏ box vũ khí trùng box điện thoại, rồi chỉ giữ
        #     vũ khí lặp lại ở cùng vị trí qua nhiều khung (hoặc rất chắc chắn ≥ weapon_instant_conf)
        phone_boxes = list(phone_boxes) + [
            o["bbox"] for o in context.get("handheld_objects", []) if o["cls"] == "cell phone"
        ]
        weapon_dets = self._suppress_phone_weapons(weapon_dets, phone_boxes)
        weapon_dets = self._confirm_weapons(weapon_dets, timestamp)

        # B4. Gắn mỗi hành vi với người thực hiện (box người YOLOX chồng lấn nhiều nhất)
        all_dets = obj_dets + weapon_dets + pose_dets
        self._attribute_to_persons(all_dets, context.get("persons", []))

        # B5. Vẽ bbox, lưu overlay cho luồng HLS trực tiếp và khung bằng chứng cho từng hành vi
        annotated = self._draw_annotations(frame, all_dets, context)
        self._last_annotated_frame = annotated
        self._overlay = {"dets": all_dets, "context": context, "ts": time.time(), "w": frame.shape[1]}
        self._record_evidence(all_dets, annotated, timestamp, raw_frame=frame)

        # B6. Chấm điểm hành vi trong cửa sổ 15 phút -> mức normal / attention / robbery
        total_score, alert_level, active_events = self._process_detections(all_dets, audio_dets, timestamp)
        self._current_score = total_score
        self._alert_level = alert_level

        # B7. Tạo cảnh báo nếu đủ điều kiện, và đẩy trạng thái mới lên frontend qua WebSocket
        await self._maybe_trigger_alert(alert_level, total_score, active_events, timestamp)
        await self._push_status()

    async def _push_status(self):
        """Đẩy trạng thái (điểm + hành vi kèm ảnh bằng chứng/bbox) lên kênh WebSocket
        của camera ngay khi tập hành vi/điểm đổi, hoặc làm tươi ảnh mỗi ~3 giây
        — để panel "Hành vi phát hiện" không phải chờ polling."""
        sig = (self._current_score, self._alert_level, tuple(sorted(self._active_behaviors)))
        now = time.time()
        if sig == getattr(self, "_status_sig", None) and now - getattr(self, "_status_pushed_at", 0.0) < 3.0:
            return
        self._status_sig, self._status_pushed_at = sig, now
        try:
            from services.ws_manager import camera_channel, ws_manager
            await ws_manager.broadcast(
                {"type": "status", "camera_id": self.camera_id, **self.status()},
                camera_channel(self.camera_id),
            )
        except Exception as e:
            logger.debug("Camera %s: không đẩy được status qua WS (%s)", self.camera_id, e)

    def _suppress_phone_weapons(self, weapons: list[dict], phone_boxes: list[tuple]) -> list[dict]:
        """Bỏ box vũ khí nằm phần lớn trong box điện thoại (hay bị nhầm thành súng)."""
        min_overlap = getattr(self.cfg, "weapon_phone_overlap", 0.4)
        if min_overlap <= 0 or not phone_boxes:
            return weapons

        def overlap(w, p):
            """Tỉ lệ diện tích box vũ khí w nằm trong box điện thoại p (0..1)."""
            ix = max(0, min(w[2], p[2]) - max(w[0], p[0]))
            iy = max(0, min(w[3], p[3]) - max(w[1], p[1]))
            area = max(1, (w[2] - w[0]) * (w[3] - w[1]))
            return ix * iy / area

        return [
            d for d in weapons
            if not (d.get("bbox") and any(overlap(d["bbox"], p) >= min_overlap for p in phone_boxes))
        ]

    def _confirm_weapons(self, weapons: list[dict], timestamp: float) -> list[dict]:
        """Chỉ giữ vũ khí xuất hiện ở gần cùng vị trí trong ≥ N khung gần nhất
        (riêng theo camera này) — một khung nhầm lẻ tẻ không đủ để báo cướp."""
        need = getattr(self.cfg, "weapon_confirm_frames", 3)
        max_age = getattr(self.cfg, "weapon_confirm_max_age_s", 10.0)
        history = self._weapon_history
        while history and timestamp - history[0][0] > max_age:
            history.popleft()

        def near(a, b):
            """Hai box được coi là cùng một vật nếu tâm lệch nhau không quá 1,5 lần kích thước box."""
            ca = ((a[0] + a[2]) / 2, (a[1] + a[3]) / 2)
            cb = ((b[0] + b[2]) / 2, (b[1] + b[3]) / 2)
            size = max(a[2] - a[0], a[3] - a[1], b[2] - b[0], b[3] - b[1])
            return abs(ca[0] - cb[0]) <= 1.5 * size and abs(ca[1] - cb[1]) <= 1.5 * size

        instant = getattr(self.cfg, "weapon_instant_conf", 0.5)
        confirmed = []
        for d in weapons:
            bbox = d.get("bbox")
            hits = 1 + sum(1 for _, boxes in history if bbox and any(near(bbox, b) for b in boxes))
            if hits >= need or d["confidence"] >= instant:
                confirmed.append(d)
        history.append((timestamp, [d["bbox"] for d in weapons if d.get("bbox")]))
        return confirmed

    @staticmethod
    def _attribute_to_persons(detections: list[dict], persons: list[dict]):
        """Gắn mỗi hành vi với người (box YOLOX) nó chồng lấn nhiều nhất."""
        if not persons:
            return
        boxes = [tuple(p["bbox"]) for p in persons]
        largest = max(boxes, key=lambda b: (b[2] - b[0]) * (b[3] - b[1]))
        for det in detections:
            bbox = det.get("bbox")
            if bbox is None:
                det["bbox"] = largest
                det["person_bbox"] = largest
                continue
            x1, y1, x2, y2 = bbox
            area = max(1, (x2 - x1) * (y2 - y1))
            best, best_ov = None, 0.0
            for b in boxes:
                ix = max(0, min(x2, b[2]) - max(x1, b[0]))
                iy = max(0, min(y2, b[3]) - max(y1, b[1]))
                ov = ix * iy / area
                if ov > best_ov:
                    best, best_ov = b, ov
            need = 0.9 if det["behavior"] == "threat_fight" else 0.3
            if best is not None and best_ov >= need:
                det["person_bbox"] = best

    def _record_evidence(self, detections: list[dict], annotated_frame, timestamp: float, raw_frame=None):
        """Giữ khung gần nhất mà mỗi hành vi được phát hiện: khung đã vẽ (cho ảnh
        cảnh báo) và khung GỐC (để frontend vẽ bbox đè lên, không bị méo khi co giãn)."""
        if annotated_frame is None:
            return
        for det in detections:
            prev = self._evidence.get(det["behavior"])
            if prev and prev["frame_id"] == self._frame_count and prev["confidence"] >= det["confidence"]:
                continue
            self._evidence[det["behavior"]] = {
                "frame_id": self._frame_count,
                "timestamp": timestamp,
                "behavior": det["behavior"],
                "label": det["label"],
                "confidence": det["confidence"],
                "bbox": det.get("bbox"),
                "person_bbox": det.get("person_bbox"),
                "frame": annotated_frame,
                "raw": raw_frame,
            }

    def _get_evidence(self, behaviors: list[str], max_age_s: float = 120.0) -> list[dict]:
        """Lấy khung bằng chứng (≤ max_age_s giây) của các hành vi cho trước, sắp xếp
        hành vi điểm cao nhất trước (vũ khí đứng đầu) — dùng làm ảnh cảnh báo.
        """
        now = time.time()
        found = [
            self._evidence[b] for b in dict.fromkeys(behaviors)
            if b in self._evidence and now - self._evidence[b]["timestamp"] <= max_age_s
        ]
        return sorted(found, key=lambda e: (-_behavior_score(e["behavior"]), -e["timestamp"]))

    # =========================================================================
    # MEDIAPIPE POSE
    # =========================================================================

    def _run_pose(self, frame: np.ndarray, landmarks: list) -> list[dict]:
        """hands_up / tư thế cầm vũ khí / fear_crouch / threat_fight qua skeleton.

        `landmarks` là 33 `NormalizedLandmark` (.x/.y/.z/.visibility) từ
        `ModelRegistry.run_pose()` (MediaPipe Tasks API, dùng chung mọi
        camera) — hàm này chỉ còn áp heuristic hình học, không tự gọi
        MediaPipe nữa."""
        h, w = frame.shape[:2]
        lm = landmarks

        def vis(idx, min_vis=0.35):
            """Điểm khớp idx có đủ rõ (visibility > min_vis) để dùng không."""
            return lm[idx].visibility > min_vis

        def ly(idx):
            """Toạ độ y chuẩn hoá (0..1, gốc ở trên) của điểm khớp idx."""
            return lm[idx].y

        def lx(idx):
            """Toạ độ x chuẩn hoá (0..1) của điểm khớp idx."""
            return lm[idx].x

        detections: list[dict] = []

        # ── hands_up: cổ tay cao hơn mũi ──────────────────────────────────
        hands_score = 0.0
        if vis(MP_LEFT_WRIST) and vis(MP_NOSE) and ly(MP_LEFT_WRIST) < ly(MP_NOSE) - 0.05:
            hands_score += 0.5
        if vis(MP_RIGHT_WRIST) and vis(MP_NOSE) and ly(MP_RIGHT_WRIST) < ly(MP_NOSE) - 0.05:
            hands_score += 0.5
        is_hands_up = hands_score >= 1.0
        if is_hands_up:
            xs = [lx(MP_LEFT_SHOULDER), lx(MP_RIGHT_SHOULDER), lx(MP_LEFT_WRIST), lx(MP_RIGHT_WRIST)]
            ys = [ly(MP_LEFT_SHOULDER), ly(MP_RIGHT_SHOULDER), ly(MP_LEFT_WRIST), ly(MP_RIGHT_WRIST)]
            bbox = (int(min(xs) * w), int(min(ys) * h), int(max(xs) * w), int(max(ys) * h))
            detections.append({
                "behavior": "hands_up", "label": "Giơ tay (MediaPipe)",
                "confidence": min(0.93, 0.65 + hands_score * 0.28), "bbox": bbox,
            })

        # ── tư thế cầm vũ khí: tay thẳng, dài, cổ tay không ở vị trí nghỉ ──
        def arm_weapon_score(wrist, elbow, shoulder):
            """Một cánh tay có dáng 'chĩa vũ khí' không: tay duỗi dài (≥ 0,9 lần chiều
            cao thân), gần thẳng (khuỷu ít gập) và cổ tay nâng cao hơn giữa thân.
            Trả về (có/không, độ tin cậy).
            """
            if not (vis(wrist, 0.4) and vis(elbow, 0.4) and vis(shoulder, 0.4)):
                return False, 0.0
            torso_h = abs(ly(MP_LEFT_HIP) - ly(MP_LEFT_SHOULDER)) + 1e-6
            arm_dx, arm_dy = lx(wrist) - lx(shoulder), ly(wrist) - ly(shoulder)
            arm_len = (arm_dx ** 2 + arm_dy ** 2) ** 0.5 / torso_h
            if arm_len < 0.90:
                return False, 0.0
            se_x, se_y = lx(elbow) - lx(shoulder), ly(elbow) - ly(shoulder)
            ew_x, ew_y = lx(wrist) - lx(elbow), ly(wrist) - ly(elbow)
            cross = abs(se_x * ew_y - se_y * ew_x)
            se_len = (se_x ** 2 + se_y ** 2) ** 0.5 + 1e-6
            bend = cross / se_len
            if bend > 0.15:
                return False, 0.0
            hip_y = (ly(MP_LEFT_HIP) + ly(MP_RIGHT_HIP)) / 2
            mid_torso_y = hip_y - 0.3 * torso_h
            if ly(wrist) > mid_torso_y + 0.05:
                return False, 0.0
            conf = min(0.85, 0.40 + arm_len * 0.25 + (0.20 - bend) * 0.50)
            return True, conf

        left_w, left_c = arm_weapon_score(MP_LEFT_WRIST, MP_LEFT_ELBOW, MP_LEFT_SHOULDER)
        right_w, right_c = arm_weapon_score(MP_RIGHT_WRIST, MP_RIGHT_ELBOW, MP_RIGHT_SHOULDER)
        if (left_w or right_w) and not is_hands_up:
            conf = max(left_c, right_c)
            if left_w and right_w:
                conf = min(0.85, conf + 0.05)
                label = "Tư thế cầm vũ khí 2 tay [Pose]"
            else:
                label = "Tư thế cầm vũ khí [Pose]"
            ex_idx = MP_LEFT_WRIST if left_w else MP_RIGHT_WRIST
            es_idx = MP_LEFT_SHOULDER if left_w else MP_RIGHT_SHOULDER
            bbox = (
                int(min(lx(es_idx), lx(ex_idx)) * w), int(min(ly(es_idx), ly(ex_idx)) * h),
                int(max(lx(es_idx), lx(ex_idx)) * w), int(max(ly(es_idx), ly(ex_idx)) * h),
            )
            detections.append({"behavior": "weapon", "label": label, "confidence": conf, "bbox": bbox})

        # ── fear_crouch: đầu gối gần hông ──────────────────────────────────
        if all(vis(i, 0.30) for i in (MP_LEFT_HIP, MP_RIGHT_HIP, MP_LEFT_KNEE, MP_RIGHT_KNEE)):
            body_h = abs(ly(MP_LEFT_SHOULDER) - ly(MP_LEFT_HIP))
            if body_h > 0.01:
                fold = (abs(ly(MP_LEFT_HIP) - ly(MP_LEFT_KNEE)) + abs(ly(MP_RIGHT_HIP) - ly(MP_RIGHT_KNEE))) / (2 * body_h)
                if fold < 0.25 and vis(MP_LEFT_HIP, 0.35):
                    bbox = (
                        int(min(lx(MP_LEFT_HIP), lx(MP_RIGHT_HIP)) * w),
                        int(min(ly(MP_LEFT_SHOULDER), ly(MP_RIGHT_SHOULDER)) * h),
                        int(max(lx(MP_LEFT_HIP), lx(MP_RIGHT_HIP)) * w),
                        int(max(ly(MP_LEFT_KNEE), ly(MP_RIGHT_KNEE)) * h),
                    )
                    detections.append({
                        "behavior": "fear_crouch", "label": "Sợ hãi/Cúi rạp (MediaPipe)",
                        "confidence": min(0.70, 0.50 + (0.25 - fold) * 0.80), "bbox": bbox,
                    })

        # ── threat_fight: hai tay xoè rộng, không giơ cao, không cầm vũ khí ──
        if not is_hands_up and not (left_w or right_w):
            if vis(MP_LEFT_WRIST, 0.4) and vis(MP_RIGHT_WRIST, 0.4) and \
               vis(MP_LEFT_SHOULDER, 0.4) and vis(MP_RIGHT_SHOULDER, 0.4):
                shoulder_w = abs(lx(MP_LEFT_SHOULDER) - lx(MP_RIGHT_SHOULDER))
                wrist_w = abs(lx(MP_LEFT_WRIST) - lx(MP_RIGHT_WRIST))
                if shoulder_w > 0.01 and wrist_w / shoulder_w > 2.0:
                    both_below = (
                        ly(MP_LEFT_WRIST) >= ly(MP_LEFT_SHOULDER) - 0.05 and
                        ly(MP_RIGHT_WRIST) >= ly(MP_RIGHT_SHOULDER) - 0.05
                    )
                    if both_below:
                        pts = [(p.x, p.y) for p in lm if p.visibility > 0.35]
                        bbox = None
                        if pts:
                            xs, ys = zip(*pts)
                            bbox = (int(min(xs) * w), int(min(ys) * h), int(max(xs) * w), int(max(ys) * h))
                        detections.append({
                            "behavior": "threat_fight", "label": "Tư thế đe dọa (MediaPipe)",
                            "confidence": min(0.65, 0.40 + (wrist_w / shoulder_w) * 0.10), "bbox": bbox,
                        })

        return detections

    # =========================================================================
    # VẼ ANNOTATION
    # =========================================================================

    def _overlay_live(self, frame: np.ndarray, out_w: int) -> np.ndarray:
        """Vẽ bbox của lần phân tích gần nhất lên khung của luồng HLS (đã thu nhỏ
        về `out_w`). Kết quả cũ hơn 3 giây thì bỏ — tránh hộp đứng yên sai chỗ."""
        ov = self._overlay
        if not ov or time.time() - ov["ts"] > 3.0 or not ov["w"]:
            return frame
        return self._draw_annotations(frame, ov["dets"], ov["context"], scale=out_w / ov["w"], copy=False)

    def _draw_annotations(self, frame: np.ndarray, detections: list[dict], context: dict,
                          scale: float = 1.0, copy: bool = True) -> np.ndarray:
        """Vẽ bbox/nhãn. `scale`: tỉ lệ từ toạ độ khung phân tích sang khung vẽ;
        `copy=False` vẽ thẳng lên `frame` (dùng cho luồng trực tiếp)."""
        annotated = frame.copy() if copy else frame
        font = cv2.FONT_HERSHEY_SIMPLEX

        def sc(box):
            """Đổi toạ độ box từ khung phân tích sang khung đang vẽ (nhân scale)."""
            return tuple(int(v * scale) for v in box)

        def ascii_text(text: str) -> str:
            # cv2.putText không vẽ được dấu tiếng Việt (ra "????") → bỏ dấu.
            """Bỏ dấu tiếng Việt vì cv2.putText chỉ vẽ được ký tự ASCII."""
            text = text.replace("đ", "d").replace("Đ", "D")
            return unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()

        def put_label(text, x, y, color, scale=0.5):
            """Vẽ nhãn chữ trắng trên nền màu tại (x, y)."""
            text = ascii_text(text)
            (tw, th), _ = cv2.getTextSize(text, font, scale, 1)
            y = max(y, th + 6)
            cv2.rectangle(annotated, (x, y - th - 6), (x + tw + 6, y), color, -1)
            cv2.putText(annotated, text, (x + 3, y - 4), font, scale, (255, 255, 255), 1, cv2.LINE_AA)

        actors: dict[tuple, list[dict]] = {}
        for det in detections:
            if det.get("person_bbox") is not None:
                actors.setdefault(tuple(det["person_bbox"]), []).append(det)

        for p in context.get("persons", []):
            box = tuple(p["bbox"])
            x1, y1, x2, y2 = sc(box)
            dets = actors.get(box)
            if not dets:
                cv2.rectangle(annotated, (x1, y1), (x2, y2), (50, 200, 50), 1)
                continue
            cv2.rectangle(annotated, (x1, y1), (x2, y2), (0, 0, 230), 3)
            tags = sorted({d["behavior"] for d in dets}, key=lambda b: -_behavior_score(b))
            text = "TAC NHAN: " + " | ".join(
                f"{BEHAVIOR_TAGS.get(b, b.upper())} +{_behavior_score(b)}" for b in tags
            )
            put_label(text, x1, y1 - 2, (0, 0, 200), 0.55)

        for det in detections:
            bbox = det.get("bbox")
            if not bbox:
                continue
            color = (0, 0, 255) if det["behavior"] == "weapon" else (0, 140, 255)
            x1, y1, x2, y2 = sc(bbox)
            cv2.rectangle(annotated, (x1, y1), (x2, y2), color, 2)
            text = f"{det['label']} +{_behavior_score(det['behavior'])} {det['confidence']:.0%}"
            put_label(text, x1, y2 + 18 if det.get("person_bbox") == bbox else y1 - 2, color)

        cv2.putText(
            annotated, f"{self.camera_name} | {self.camera_id}", (10, annotated.shape[0] - 10),
            font, 0.45, (80, 200, 80), 1, cv2.LINE_AA,
        )
        return annotated

    # =========================================================================
    # ĐIỂM HÀNH VI (thay ScoreEngine + Redis cũ)
    # =========================================================================

    def _process_detections(self, image_dets: list[dict], audio_dets: list[dict], now: float):
        """CHẤM ĐIỂM HÀNH VI của camera.

        - Mỗi hành vi (theo nguồn ảnh/âm thanh) được giữ trong cửa sổ 15 phút; gặp lại
          thì làm mới thời gian và giữ độ tin cậy cao nhất.
        - Tổng điểm = tổng điểm các hành vi đang hoạt động (bảng BEHAVIOR_SCORES).
          Hành vi auto_robbery (vũ khí) đẩy thẳng điểm lên ngưỡng cướp.
        - Mức: robbery (≥ threshold_robbery), attention (≥ threshold_attention), normal.
        Trả về (tổng điểm, mức cảnh báo, danh sách hành vi đang hoạt động).
        """
        if not self._session_active:
            cutoff = now - self._window_seconds
            expired = [k for k, v in self._active_behaviors.items() if v.get("timestamp", 0) < cutoff]
            for k in expired:
                del self._active_behaviors[k]

        def update(dets, source):
            """Thêm/làm mới các phát hiện của một nguồn ('image' hoặc 'audio') vào _active_behaviors."""
            for det in dets:
                behavior = det["behavior"]
                info = BEHAVIOR_SCORES.get(behavior)
                if info is None:
                    continue
                key = f"{behavior}_{source}"
                if key not in self._active_behaviors:
                    self._active_behaviors[key] = {
                        "behavior": behavior, "label": info["label"], "score": info["score"],
                        "confidence": det["confidence"], "source": source, "timestamp": now,
                        "auto_robbery": info.get("auto_robbery", False),
                    }
                else:
                    ev = self._active_behaviors[key]
                    ev["timestamp"] = now
                    if det["confidence"] > ev["confidence"]:
                        ev["confidence"] = det["confidence"]

        update(image_dets, "image")
        update(audio_dets, "audio")

        active_events = list(self._active_behaviors.values())
        has_auto_robbery = any(e["auto_robbery"] for e in active_events)
        image_score = sum(e["score"] for e in active_events if e["source"] == "image")
        audio_score = sum(e["score"] for e in active_events if e["source"] == "audio")
        total_score = image_score + audio_score
        if has_auto_robbery:
            total_score = max(total_score, self.cfg.threshold_robbery)

        if total_score >= self.cfg.threshold_robbery:
            alert_level = "robbery"
        elif total_score >= self.cfg.threshold_attention:
            alert_level = "attention"
        else:
            alert_level = "normal"

        return total_score, alert_level, active_events

    # =========================================================================
    # KÍCH HOẠT CẢNH BÁO (thay AlertManager + webhook cũ)
    # =========================================================================

    async def _maybe_trigger_alert(self, alert_level, total_score, active_events, now):
        """Quyết định có tạo cảnh báo không (chống báo động giả, chống spam):
        - Đang có phiên cảnh báo: chỉ báo thêm một lần khi leo thang lên robbery.
        - Chưa có phiên: bỏ qua trong thời gian cooldown; mức không phải normal phải
          giữ nguyên ít nhất _confirmation_window giây mới mở phiên và báo.
        """
        if self._session_active:
            # Đã có cảnh báo mở cho camera này — chỉ báo tiếp khi leo thang
            # lên robbery lần đầu (tránh gọi create_or_update_alert mỗi khung).
            if alert_level != "robbery" or self._session_peak_level == "robbery":
                return
            self._session_peak_level = "robbery"
        else:
            if now - self._last_alert_time < self._alert_cooldown_seconds:
                return
            if alert_level == "normal":
                self._pending_level = None
                return
            if self._pending_level != alert_level:
                self._pending_level = alert_level
                self._pending_since = now
                return
            if now - self._pending_since < self._confirmation_window:
                return
            self._session_active = True
            self._session_peak_level = alert_level

        self._last_alert_time = now
        self._pending_level = None
        await self._trigger_alert(alert_level, total_score, active_events, now)

    async def _trigger_alert(self, alert_level, total_score, active_events, now):
        """Tạo cảnh báo: chọn ảnh bằng chứng, lưu snapshot, dựng danh sách hành vi
        (kèm bbox, thời điểm), tính mức nghiêm trọng rồi ghi DB và đẩy WebSocket qua
        alert_service.create_or_update_alert.
        """
        from services.alert_service import compute_severity, create_or_update_alert

        logger.warning("🚨 Camera %s: CẢNH BÁO %s | điểm %s", self.camera_id, alert_level, total_score)

        image_behaviors = [e["behavior"] for e in active_events if e["source"] == "image"]
        evidence = {ev["behavior"]: ev for ev in self._get_evidence(image_behaviors)}
        snapshot_paths = await self._take_alert_snapshots(evidence)

        behaviors_payload = [
            {
                "behavior": e["behavior"], "label": e["label"], "score": e["score"],
                "confidence": round(e["confidence"], 3), "source": e["source"],
                "auto_robbery": e["auto_robbery"],
                **({
                    "bbox": list(evidence[e["behavior"]]["bbox"]) if evidence[e["behavior"]].get("bbox") else None,
                    "actor_bbox": list(evidence[e["behavior"]]["person_bbox"]) if evidence[e["behavior"]].get("person_bbox") else None,
                    "evidence_time": evidence[e["behavior"]]["timestamp"],
                } if e["source"] == "image" and e["behavior"] in evidence else {}),
            }
            for e in active_events
        ]
        severity = compute_severity(alert_level, total_score, behaviors_payload)

        try:
            async with AsyncSessionLocal() as db:
                camera = (
                    await db.execute(select(Camera).where(Camera.id == self.camera_id))
                ).scalar_one_or_none()
                if camera is None:
                    logger.warning("Camera %s: không còn trong DB, bỏ qua cảnh báo", self.camera_id)
                    return
                alert, _is_new = await create_or_update_alert(
                    db, camera=camera, alert_level=alert_level, total_score=total_score,
                    behaviors=behaviors_payload, timestamp=now, severity=severity,
                    snapshots=snapshot_paths, source="internal",
                )
                self._last_alert_id = alert.id
        except Exception as e:
            logger.error("Camera %s: không tạo được cảnh báo trong DB (%s)", self.camera_id, e)

    @staticmethod
    def _evidence_banner(ev: dict):
        """Ảnh bằng chứng có thanh chữ đỏ phía trên: tên hành vi, điểm cộng và độ tin cậy."""
        frame = ev["frame"].copy()
        tag = BEHAVIOR_TAGS.get(ev["behavior"], ev["behavior"].upper())
        score = _behavior_score(ev["behavior"])
        text = f"BANG CHUNG: {tag} +{score} | {ev['confidence']:.0%}"
        bar_h = 34
        cv2.rectangle(frame, (0, 0), (frame.shape[1], bar_h), (0, 0, 170), -1)
        cv2.putText(frame, text, (10, bar_h - 10), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (255, 255, 255), 2, cv2.LINE_AA)
        return frame

    async def _take_alert_snapshots(self, evidence: dict[str, dict]) -> list[str]:
        """Ảnh bằng chứng (khung đã có hành vi) trước, rồi vài khung live."""
        paths = []
        for ev in evidence.values():
            url = await self._save_snapshot(self._evidence_banner(ev), f"evidence_{ev['behavior']}")
            if url:
                paths.append(url)

        remaining = max(0, getattr(self.cfg, "snapshots_on_alert", 3) - len(paths))
        for i in range(remaining):
            frame = self._last_annotated_frame if self._last_annotated_frame is not None else self._last_raw_frame
            if frame is not None:
                url = await self._save_snapshot(frame, f"live_{i}")
                if url:
                    paths.append(url)
            if i < remaining - 1:
                await asyncio.sleep(0.8)
        return paths

    async def _save_snapshot(self, frame: np.ndarray, tag: str = "") -> Optional[str]:
        """Ghi JPEG vào snapshot_dir/<camera_id>/ và trả về URL tương đối
        "/snapshots/<camera_id>/<file>" (khớp StaticFiles mount trong main.py)."""
        import aiofiles

        ok, buffer = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 90])
        if not ok:
            return None
        directory = os.path.join(self.cfg.snapshot_dir, self.camera_id)
        os.makedirs(directory, exist_ok=True)
        ts = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
        filename = f"snapshot_{ts}{'_' + tag if tag else ''}.jpg"
        async with aiofiles.open(os.path.join(directory, filename), "wb") as f:
            await f.write(buffer.tobytes())
        return f"/snapshots/{self.camera_id}/{filename}"

    # =========================================================================
    # ÂM THANH
    # =========================================================================

    async def _audio_capture_loop(self):
        """Tách âm thanh mono 32kHz từ RTSP bằng ffmpeg, chạy liên tục."""
        while True:
            try:
                if self._audio_process is None:
                    cmd = ["ffmpeg", "-y", "-nostdin"]
                    if is_local_file(self.rtsp_url):
                        # File video cục bộ (demo): đúng tốc độ thật, nhiều file nối tiếp, lặp vô hạn.
                        cmd += file_input_args(self.rtsp_url)
                    else:
                        if self.rtsp_url.startswith("rtsp://"):
                            cmd += ["-rtsp_transport", "tcp"]
                        cmd += ["-i", self.rtsp_url]
                    cmd += ["-vn", "-f", "f32le", "-ac", "1", "-ar", "32000", "pipe:1"]
                    self._audio_process = await asyncio.create_subprocess_exec(
                        *cmd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
                    )
                    logger.info("🎙️ Camera %s: bắt đầu tách âm thanh RTSP", self.camera_id)

                chunk = await self._audio_process.stdout.read(4096)
                if not chunk:
                    self._audio_process = None
                    await asyncio.sleep(1)
                    continue

                async with self._audio_lock:
                    self._audio_buffer.extend(chunk)
                    max_bytes = 256000  # tối đa 2 giây @ 32kHz float32
                    if len(self._audio_buffer) > max_bytes:
                        self._audio_buffer = self._audio_buffer[-max_bytes:]
            except asyncio.CancelledError:
                raise
            except Exception as e:
                logger.error("Camera %s: lỗi tách âm thanh RTSP (%s)", self.camera_id, e)
                self._audio_process = None
                await asyncio.sleep(1)

    async def _poll_audio(self) -> list[dict]:
        """Phân loại âm thanh mỗi 2 giây (đủ dữ liệu + đến hạn kiểm tra)."""
        now = time.time()
        if now - self._last_audio_check < 2.0:
            return []
        self._last_audio_check = now

        async with self._audio_lock:
            if len(self._audio_buffer) < 128000:  # cần tối thiểu 1 giây
                return []
            audio_bytes = bytes(self._audio_buffer)
            self._audio_buffer.clear()

        audio = np.frombuffer(audio_bytes, dtype=np.float32)
        loop = asyncio.get_event_loop()
        try:
            async with self.models.infer_lock:
                return await loop.run_in_executor(None, self.models.classify_audio, audio, 32000)
        except Exception as e:
            logger.error("Camera %s: lỗi phân loại âm thanh (%s)", self.camera_id, e)
            return []
