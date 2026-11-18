"""
AI Engine — YOLOX Detection + MediaPipe Pose + PANNs Audio
Phân tích hành vi cướp ngân hàng từ hình ảnh và âm thanh

Models used:
  - YOLOX (nano/tiny/s): Object detection (COCO 80 classes) — persons, weapons, backpacks
                         Weights: auto-downloaded if missing
  - MediaPipe Pose     : 33-keypoint skeleton — hands_up, fear_crouch, threat_fight,
                         weapon_hold (extended arm + carried object heuristic)
                         Bundled inside mediapipe package (~22MB), no separate download
  - PANNs CNN14        : Audio tagging (527 classes) — gunshot, glass_break, screaming
                         Weights: ~312MB, auto-downloaded to ~/panns_data/

Weapon detection strategy:
  - Tier 0 (WeaponDetector): MODEL RIÊNG cho súng/dao/vũ khí (weapon_detector.py),
                             load riêng + predict riêng, chạy song song với YOLOX-COCO
  - Tier 1 (YOLOX COCO):     knife, scissors, baseball bat, tennis racket — CHỈ dùng làm
                             fallback khi model vũ khí riêng không load được
  - Tier 2 (Pose):    Extended-arm + carried object near hand → firearm pose
  - Tier 3 (Pose):    Pointing gesture (wrist far from body center, elbow extended)
"""
import asyncio
import logging
import os
import time
import unicodedata
import urllib.request
from collections import deque
from dataclasses import dataclass, field
from typing import Optional

import cv2
import numpy as np

from config import BEHAVIOR_SCORES
from stream_manager import is_file_source
from weapon_detector import WeaponDetector

logger = logging.getLogger(__name__)

# ─── COCO class names (80 classes) ──────────────────────────────────────────
COCO_CLASSES = (
    "person", "bicycle", "car", "motorcycle", "airplane", "bus", "train",
    "truck", "boat", "traffic light", "fire hydrant", "stop sign",
    "parking meter", "bench", "bird", "cat", "dog", "horse", "sheep", "cow",
    "elephant", "bear", "zebra", "giraffe", "backpack", "umbrella", "handbag",
    "tie", "suitcase", "frisbee", "skis", "snowboard", "sports ball", "kite",
    "baseball bat", "baseball glove", "skateboard", "surfboard",
    "tennis racket", "bottle", "wine glass", "cup", "fork", "knife", "spoon",
    "bowl", "banana", "apple", "sandwich", "orange", "broccoli", "carrot",
    "hot dog", "pizza", "donut", "cake", "chair", "couch", "potted plant",
    "bed", "dining table", "toilet", "tv", "laptop", "mouse", "remote",
    "keyboard", "cell phone", "microwave", "oven", "toaster", "sink",
    "refrigerator", "book", "clock", "vase", "scissors", "teddy bear",
    "hair drier", "toothbrush",
)
# Tier-1 weapon classes in COCO-80: melee weapons directly detectable
WEAPON_CLASSES  = {"knife", "scissors", "baseball bat", "tennis racket"}
# Objects that, when carried near the hand, hint at a hidden weapon
CARRY_CLASSES   = {"backpack", "handbag", "suitcase"}
# Objects that can indicate someone is concealing something
HANDHELD_CLASSES = {"cell phone", "remote", "bottle", "cup"}  # held in hand → check arm extension

# ─── PANNs audio label indices ────────────────────────────────────────────────
# Extended gunshot IDs: Gunshot (59), Explosion (60), Burst/pop (58),
# Machine gun (61), Artillery (62), Cap gun (63)
PANNS_GUNSHOT_IDS = {58, 59, 60, 61, 62, 63}
PANNS_GLASS_IDS   = {261, 262}     # Glass, Shatter
PANNS_SCREAM_IDS  = {12, 13, 14, 15}  # Screaming, Shout, Bellow, Whoop

# ─── MediaPipe Pose landmark indices (33-point full-body) ────────────────────
# Reference: https://ai.google.dev/edge/mediapipe/solutions/vision/pose_landmarker
MP_LEFT_SHOULDER  = 11
MP_RIGHT_SHOULDER = 12
MP_LEFT_WRIST     = 15
MP_RIGHT_WRIST    = 16
MP_LEFT_HIP       = 23
MP_RIGHT_HIP      = 24
MP_LEFT_KNEE      = 25
MP_RIGHT_KNEE     = 26

# ─── YOLOX weights URLs ──────────────────────────────────────────────────────
YOLOX_WEIGHTS_URLS = {
    "yolox_nano.pth":  "https://github.com/Megvii-BaseDetection/YOLOX/releases/download/0.1.1rc0/yolox_nano.pth",
    "yolox_tiny.pth":  "https://github.com/Megvii-BaseDetection/YOLOX/releases/download/0.1.1rc0/yolox_tiny.pth",
    "yolox_s.pth":     "https://github.com/Megvii-BaseDetection/YOLOX/releases/download/0.1.1rc0/yolox_s.pth",
    "yolox_m.pth":     "https://github.com/Megvii-BaseDetection/YOLOX/releases/download/0.1.1rc0/yolox_m.pth",
}
YOLOX_NANO_URL = YOLOX_WEIGHTS_URLS["yolox_nano.pth"]  # backward-compat


# ─────────────────────────────────────────────────────────────────────────────
# Data classes
# ─────────────────────────────────────────────────────────────────────────────

@dataclass
class Detection:
    """Single image/pose detection result"""
    behavior: str
    label: str
    confidence: float
    bbox: Optional[tuple] = None   # (x1, y1, x2, y2) pixel coords
    timestamp: float = field(default_factory=time.time)
    person_bbox: Optional[tuple] = None   # YOLOX person this behavior is attributed to


# Short ASCII tags for drawing with cv2 (putText cannot render Vietnamese diacritics)
BEHAVIOR_TAGS = {
    "weapon": "VU KHI",
    "mask_backpack": "BALO/BIT MAT",
    "hands_up": "GIO TAY",
    "fear_crouch": "SO HAI/CUI RAP",
    "threat_fight": "DE DOA/AU DA",
}


def to_ascii(text: str) -> str:
    """'Súng (handgun)' → 'Sung (handgun)' for cv2.putText."""
    text = text.replace("đ", "d").replace("Đ", "D")
    text = unicodedata.normalize("NFKD", text)
    return "".join(c for c in text if ord(c) < 128)


def behavior_score(behavior: str) -> int:
    return BEHAVIOR_SCORES.get(behavior, {}).get("score", 0)


@dataclass
class AudioDetection:
    """Audio event classification result"""
    behavior: str
    label: str
    confidence: float
    db_level: float
    timestamp: float = field(default_factory=time.time)


@dataclass
class FrameAnalysis:
    """Complete per-frame analysis result"""
    frame_id: int
    timestamp: float
    detections: list[Detection]
    audio_detections: list[AudioDetection]
    annotated_frame: Optional[np.ndarray] = None
    raw_yolox_results: Optional[list] = None
    # Person bboxes + frame dimensions for frontend canvas overlay
    persons: list[dict] = field(default_factory=list)   # [{bbox:[x1,y1,x2,y2], conf:float}]
    frame_width: int = 0
    frame_height: int = 0


# ─────────────────────────────────────────────────────────────────────────────
# AIEngine
# ─────────────────────────────────────────────────────────────────────────────

class AIEngine:
    """
    Three-model AI engine for robbery detection.

    Image pipeline (per frame):
      1. YOLOX-nano    → detect persons / weapons / backpacks (COCO 80 classes)
      2. MediaPipe Pose → 33-keypoint skeleton per person
                          → infer hands_up, fear_crouch, threat_fight

    Audio pipeline (every 2 s):
      3. PANNs CNN14   → 527-class audio event classifier
                          → gunshot (cls 59,60), glass_break (261,262),
                            screaming (12,13,14)

    simulation_mode is set True ONLY if YOLOX fails to import/load.
    """

    def __init__(self, config):
        self.config = config
        self._yolox_model = None     # YOLOX COCO object detector
        self._yolox_exp   = None     # YOLOX experiment config (input_size, etc.)
        self._yolox_preproc = None   # ValTransform for preprocessing
        self._mp_pose     = None     # MediaPipe Pose estimator
        self.audio_tagger = None     # PANNs AudioTagging
        self.simulation_mode = False
        self._frame_count = 0
        self._last_audio_check = 0.0
        self._yolox_session = None   # ONNX inference session
        self._yolox_device = "cpu"
        # Dedicated weapon model (gun / knife / ...) — loaded & predicted separately
        self._weapon_detector: Optional[WeaponDetector] = None
        # COCO tier-1 weapon classes are used only when the dedicated model is unavailable
        self._use_coco_weapons = True
        # (timestamp, [bbox...]) của các khung phân tích gần nhất — xác nhận vũ khí theo thời gian
        self._weapon_history: deque = deque(maxlen=max(1, getattr(config, "weapon_confirm_window", 5) - 1))
        # Audio AST model state
        self._audio_ast_model = None
        self._audio_ast_extractor = None
        self._audio_ast_device = "cpu"
        # Audio capture state
        self._audio_process = None
        self._audio_buffer = bytearray()
        self._audio_offset = 0.0   # seconds into a video file (seek)
        self.audio_rate = 1.0      # video files: read speed (slow motion)
        # Latest analysis + per-behavior evidence frame (annotated frame where it was last seen)
        self.last_analysis: Optional["FrameAnalysis"] = None
        self._evidence: dict[str, dict] = {}
        self._audio_lock = asyncio.Lock()
        # NOTE: No ValTransform stored — we use preproc() directly to get the
        #       real ratio scalar. ValTransform 0.3.0 discards ratio and returns
        #       np.zeros((1,5)) as the second value, causing scalar-conversion errors.

    # =========================================================================
    # INITIALIZATION
    # =========================================================================

    async def initialize(self):
        """Load all AI models. Each model is independent; failure in one does
        not prevent the others from working."""
        loop = asyncio.get_event_loop()

        # ── 1. YOLOX object detector ─────────────────────────────────────────
        logger.info(f"🔄 Loading YOLOX-nano object detector (Backend: {getattr(self.config, 'yolox_backend', 'pt').upper()})...")
        try:
            await loop.run_in_executor(None, self._load_yolox)
            logger.info(
                f"✅ YOLOX-nano loaded | "
                f"input_size={self._yolox_exp.input_size} | "
                f"backend={getattr(self.config, 'yolox_backend', 'pt').upper()}"
            )
        except Exception as e:
            logger.error(f"❌ YOLOX load failed: {e}", exc_info=True)
            self.simulation_mode = True

        # ── 2. MediaPipe Pose estimator ───────────────────────────────────────
        if not self.simulation_mode:
            logger.info("🔄 Loading MediaPipe Pose (33-keypoint skeleton)...")
            try:
                await loop.run_in_executor(None, self._load_mediapipe)
                logger.info("✅ MediaPipe Pose loaded (model_complexity=0, static_image_mode=True)")
            except Exception as e:
                logger.warning(
                    f"⚠️  MediaPipe Pose failed: {e}\n"
                    f"   Pose behaviors will use YOLOX bbox heuristics as fallback."
                )

        # ── 2b. Dedicated weapon detector (gun / knife / ...) ────────────────
        await self._init_weapon_detector(loop)

        # ── 3. Audio tagger (AST from models/audio if available, fallback to PANNs) ──────────────────
        await self._init_audio_tagger(loop)
            
        if not self.simulation_mode:
            asyncio.create_task(self._audio_capture_task())

    async def _audio_capture_task(self):
        """Continuously extract 32kHz mono audio from RTSP stream using ffmpeg"""
        while True:
            try:
                if self._audio_process is None:
                    source = getattr(self.config, "rtsp_url", "")
                    # Local file: loop + read at native speed, like the video pipeline
                    file_flags = (
                        ["-stream_loop", "-1", "-readrate", f"{self.audio_rate:g}"]
                        if is_file_source(source) else []
                    )
                    if file_flags and self._audio_offset:
                        file_flags += ["-ss", f"{self._audio_offset:.2f}"]
                    ffmpeg_cmd = [
                        "ffmpeg", "-y", "-nostdin",
                        *file_flags,
                        "-i", source,
                        "-vn",
                        "-f", "f32le",
                        "-ac", "1",
                        "-ar", "32000",
                        "pipe:1"
                    ]
                    self._audio_process = await asyncio.create_subprocess_exec(
                        *ffmpeg_cmd,
                        stdout=asyncio.subprocess.PIPE,
                        stderr=asyncio.subprocess.DEVNULL
                    )
                    logger.info("🎙️ Started RTSP audio extraction background task.")
                
                chunk = await self._audio_process.stdout.read(4096)
                if not chunk:
                    self._audio_process = None
                    await asyncio.sleep(1)
                    continue
                
                async with self._audio_lock:
                    self._audio_buffer.extend(chunk)
                    max_bytes = 256000 # Max 2 seconds of 32kHz float32
                    if len(self._audio_buffer) > max_bytes:
                        self._audio_buffer = self._audio_buffer[-max_bytes:]
                        
            except Exception as e:
                logger.error(f"RTSP Audio extraction error: {e}")
                self._audio_process = None
                await asyncio.sleep(1)


    def _load_yolox(self):
        """Synchronous: build YOLOX-nano model and load weights."""
        from yolox.exp import get_exp
        from yolox.data.data_augment import preproc as yolox_preproc  # noqa: F401
        from yolox.utils import postprocess  # noqa: F401

        weights_path = getattr(self.config, "yolox_weights", "yolox_nano.pth")
        backend = getattr(self.config, "yolox_backend", "pt").lower()
        device = getattr(self.config, "yolox_device", "cpu").lower()

        self._yolox_exp = get_exp(None, getattr(self.config, "yolox_model_name", "yolox-nano"))

        if backend == "onnx":
            import onnxruntime as ort
            if not os.path.exists(weights_path):
                raise FileNotFoundError(f"ONNX model not found: {weights_path}. Please provide the converted ONNX model.")
            
            providers = ['CUDAExecutionProvider'] if device == "gpu" else ['CPUExecutionProvider']
            logger.info(f"Initializing ONNX Runtime with providers: {providers}")
            self._yolox_session = ort.InferenceSession(weights_path, providers=providers)
            
            # Warm-up
            dummy = np.zeros((1, 3, *self._yolox_exp.input_size), dtype=np.float32)
            input_name = self._yolox_session.get_inputs()[0].name
            self._yolox_session.run(None, {input_name: dummy})
            
        else:
            import torch
            # Auto-download if weight file is missing and URL is known
            if not os.path.exists(weights_path):
                dl_url = YOLOX_WEIGHTS_URLS.get(weights_path)
                if dl_url:
                    logger.info(f"📥 Downloading {weights_path} weights ({dl_url})...")
                    urllib.request.urlretrieve(dl_url, weights_path)
                    logger.info(f"✅ Downloaded: {os.path.getsize(weights_path) // 1024} KB")
                else:
                    # Fallback: try nano which is always auto-downloadable
                    fallback = "yolox_nano.pth"
                    logger.warning(
                        f"⚠️  Weight file '{weights_path}' not found and no download URL known.\n"
                        f"   Falling back to {fallback} (auto-download)."
                    )
                    if not os.path.exists(fallback):
                        logger.info(f"📥 Downloading fallback YOLOX-nano...")
                        urllib.request.urlretrieve(YOLOX_NANO_URL, fallback)
                    weights_path = fallback
                    self.config.yolox_model_name = "yolox-nano"
                    self._yolox_exp = get_exp(None, "yolox-nano")

            model = self._yolox_exp.get_model()
            model.eval()

            ckpt = torch.load(weights_path, map_location="cpu")
            model.load_state_dict(ckpt["model"])
            
            if device == "gpu" and torch.cuda.is_available():
                logger.info("Moving YOLOX PyTorch model to GPU (CUDA)")
                model.cuda()
                self._yolox_device = "cuda"
            else:
                self._yolox_device = "cpu"

            # Warm-up
            dummy = np.zeros((*self._yolox_exp.input_size, 3), dtype=np.float32)
            img_t = torch.from_numpy(dummy.transpose(2, 0, 1)).unsqueeze(0).float()
            if self._yolox_device == "cuda":
                img_t = img_t.cuda()
            with torch.no_grad():
                model(img_t)

            self._yolox_model = model

    async def _init_weapon_detector(self, loop):
        """Load the dedicated weapon model. Failure → COCO tier-1 fallback (if enabled)."""
        if not getattr(self.config, "weapon_model_enabled", True):
            logger.info("ℹ️  Weapon model disabled (WEAPON_MODEL_ENABLED=false) → dùng COCO classes")
            self._use_coco_weapons = True
            return

        logger.info("🔄 Loading dedicated weapon detector (súng/dao/vũ khí)...")
        detector = WeaponDetector(self.config)
        try:
            await loop.run_in_executor(None, detector.load)
            self._weapon_detector = detector
            self._use_coco_weapons = False
            logger.info(f"✅ Weapon detector loaded | {detector.describe()}")
        except Exception as e:
            self._weapon_detector = None
            self._use_coco_weapons = getattr(self.config, "weapon_coco_fallback", True)
            logger.warning(
                f"⚠️  Weapon detector unavailable: {e}\n"
                f"   {'Fallback → YOLOX COCO (knife/scissors/bat)' if self._use_coco_weapons else 'Weapon object detection DISABLED'}"
            )

    async def restart_audio_capture(self, offset: float = 0.0):
        """Kill the audio ffmpeg so the capture task respawns it on the new source / position."""
        self._audio_offset = max(0.0, offset)
        proc = self._audio_process
        if proc and proc.returncode is None:
            try:
                proc.kill()
            except ProcessLookupError:
                pass
        async with self._audio_lock:
            self._audio_buffer.clear()
        self._weapon_history.clear()
        self._evidence.clear()

    async def set_weapon_model(self, weights: str, model_type: Optional[str] = None):
        """
        Hot-swap the dedicated weapon model. The old model keeps predicting
        until the new one has loaded; on failure the config is restored.
        """
        if model_type is None:
            ext = os.path.splitext(weights)[1].lower()
            model_type = {".pth": "yolox", ".pt": "ultralytics"}.get(ext, self.config.weapon_model_type)

        old = (self.config.weapon_weights, self.config.weapon_model_type)
        self.config.weapon_weights, self.config.weapon_model_type = weights, model_type
        detector = WeaponDetector(self.config)
        try:
            await asyncio.get_event_loop().run_in_executor(None, detector.load)
        except Exception:
            self.config.weapon_weights, self.config.weapon_model_type = old
            raise

        self._weapon_detector = detector
        self._use_coco_weapons = False
        self._weapon_history.clear()
        logger.info(f"🔀 Weapon model switched | {detector.describe()}")

    def _run_weapon(self, frame: np.ndarray) -> tuple[list[Detection], list[tuple]]:
        """
        Predict riêng bằng model vũ khí.
        Returns: (list Detection(behavior='weapon'), list bbox điện thoại do model vũ khí thấy)
        """
        if self._weapon_detector is None:
            return [], []
        predictions = self._weapon_detector.predict(frame)
        weapons = [
            Detection(
                behavior="weapon",
                label=f"{r['label']} [WeaponModel]",
                confidence=r["conf"],
                bbox=r["bbox"],
            )
            for r in predictions
            if r.get("is_weapon", False)
        ]
        phones = [r["bbox"] for r in predictions if "phone" in r["cls"].lower()]
        return weapons, phones

    def _suppress_phone_weapons(self, weapons: list[Detection], phone_boxes: list[tuple]) -> list[Detection]:
        """Bỏ box vũ khí nằm phần lớn trong box điện thoại (điện thoại hay bị nhầm thành súng)."""
        min_overlap = getattr(self.config, "weapon_phone_overlap", 0.4)
        if min_overlap <= 0 or not phone_boxes:
            return weapons

        def overlap(w, p):
            ix = max(0, min(w[2], p[2]) - max(w[0], p[0]))
            iy = max(0, min(w[3], p[3]) - max(w[1], p[1]))
            area = max(1, (w[2] - w[0]) * (w[3] - w[1]))
            return ix * iy / area

        kept = []
        for d in weapons:
            if d.bbox and any(overlap(d.bbox, p) >= min_overlap for p in phone_boxes):
                logger.debug(f"🚫 Weapon suppressed (overlaps phone): {d.label} conf={d.confidence:.2f}")
                continue
            kept.append(d)
        return kept

    def _confirm_weapons(self, weapons: list[Detection], timestamp: float) -> list[Detection]:
        """
        Chỉ giữ vũ khí xuất hiện ở gần cùng vị trí trong ≥ N khung phân tích gần nhất.
        Một khung nhầm lẻ tẻ sẽ không đủ để kích hoạt báo động cướp.
        """
        need = getattr(self.config, "weapon_confirm_frames", 3)
        max_age = getattr(self.config, "weapon_confirm_max_age_s", 10.0)
        history = self._weapon_history
        while history and timestamp - history[0][0] > max_age:
            history.popleft()

        def near(a, b):
            ca = ((a[0] + a[2]) / 2, (a[1] + a[3]) / 2)
            cb = ((b[0] + b[2]) / 2, (b[1] + b[3]) / 2)
            size = max(a[2] - a[0], a[3] - a[1], b[2] - b[0], b[3] - b[1])
            return abs(ca[0] - cb[0]) <= 1.5 * size and abs(ca[1] - cb[1]) <= 1.5 * size

        # A confident detection is accepted at once — with slow (CPU) analysis a weapon
        # may be on screen for only one or two analysed frames
        instant = getattr(self.config, "weapon_instant_conf", 0.5)
        confirmed = []
        for d in weapons:
            hits = 1 + sum(1 for _, boxes in history if any(near(d.bbox, b) for b in boxes))
            if hits >= need or d.confidence >= instant:
                confirmed.append(d)
        history.append((timestamp, [d.bbox for d in weapons if d.bbox]))
        return confirmed

    def _load_mediapipe(self):
        """Synchronous: create MediaPipe Pose estimator."""
        import mediapipe as mp
        mp_pose = mp.solutions.pose
        self._mp_pose = mp_pose.Pose(
            static_image_mode=True,
            model_complexity=1,          # 1 = balanced accuracy/speed (was 0)
            smooth_landmarks=False,
            min_detection_confidence=0.35,  # lower = more sensitive
            min_tracking_confidence=0.35,
        )

    # =========================================================================
    # MAIN FRAME ANALYSIS
    # =========================================================================

    async def analyze_frame(self, frame: np.ndarray) -> FrameAnalysis:
        """Analyze a video frame for robbery-related behaviors."""
        self._frame_count += 1
        timestamp = time.time()

        if self.simulation_mode:
            analysis = FrameAnalysis(
                frame_id=self._frame_count,
                timestamp=timestamp,
                detections=[],
                audio_detections=[],
                annotated_frame=frame.copy(),
            )
        else:
            analysis = await self._real_frame_analysis(frame, timestamp)

        self.last_analysis = analysis
        self._record_evidence(analysis)
        return analysis

    # =========================================================================
    # EVIDENCE — which frame / person caused each behavior
    # =========================================================================

    def _record_evidence(self, analysis: "FrameAnalysis"):
        """Keep the annotated frame where each behavior was most recently detected."""
        if analysis.annotated_frame is None:
            return
        for det in analysis.detections:
            prev = self._evidence.get(det.behavior)
            # Same analysis frame: keep the most confident detection
            if prev and prev["frame_id"] == analysis.frame_id and prev["confidence"] >= det.confidence:
                continue
            self._evidence[det.behavior] = {
                "frame_id": analysis.frame_id,
                "timestamp": analysis.timestamp,
                "behavior": det.behavior,
                "label": det.label,
                "confidence": det.confidence,
                "bbox": det.bbox,
                "person_bbox": det.person_bbox,
                "frame": analysis.annotated_frame,
            }

    def get_evidence(self, behaviors: list[str], max_age_s: float = 120.0) -> list[dict]:
        """Evidence frames for the given behaviors, highest score first."""
        now = time.time()
        found = [
            self._evidence[b] for b in dict.fromkeys(behaviors)
            if b in self._evidence and now - self._evidence[b]["timestamp"] <= max_age_s
        ]
        return sorted(found, key=lambda e: (-behavior_score(e["behavior"]), -e["timestamp"]))

    @staticmethod
    def _attribute_to_persons(detections: list[Detection], persons: list[dict]):
        """
        Link each behavior to the YOLOX person it overlaps most (the actor).
        Behaviors without a bbox (e.g. pose-only) take the largest person's box.
        """
        if not persons:
            return
        boxes = [tuple(p["bbox"]) for p in persons]
        largest = max(boxes, key=lambda b: (b[2] - b[0]) * (b[3] - b[1]))
        for det in detections:
            if det.bbox is None:
                det.bbox = largest
                det.person_bbox = largest
                continue
            x1, y1, x2, y2 = det.bbox
            area = max(1, (x2 - x1) * (y2 - y1))
            best, best_ov = None, 0.0
            for b in boxes:
                ix = max(0, min(x2, b[2]) - max(x1, b[0]))
                iy = max(0, min(y2, b[3]) - max(y1, b[1]))
                ov = ix * iy / area
                if ov > best_ov:
                    best, best_ov = b, ov
            # Group behaviors (crowd / fight) span several people → only attribute
            # when the box is essentially one person
            need = 0.9 if det.behavior == "threat_fight" else 0.3
            if best is not None and best_ov >= need:
                det.person_bbox = best

    @staticmethod
    def _landmark_bbox(lm, w: int, h: int, min_vis: float = 0.35) -> Optional[tuple]:
        """Bounding box of the visible MediaPipe landmarks (pixel coords)."""
        pts = [(p.x, p.y) for p in lm if p.visibility > min_vis]
        if not pts:
            return None
        xs, ys = zip(*pts)
        return (
            max(0, int(min(xs) * w)), max(0, int(min(ys) * h)),
            min(w, int(max(xs) * w)), min(h, int(max(ys) * h)),
        )

    async def _real_frame_analysis(
        self, frame: np.ndarray, timestamp: float
    ) -> FrameAnalysis:
        """Run YOLOX + WeaponModel + MediaPipe Pose + PANNs concurrently."""
        loop = asyncio.get_event_loop()

        try:
            # Run YOLOX, weapon model and MediaPipe in parallel (CPU/GPU-bound, use executor)
            yolox_fut  = loop.run_in_executor(None, lambda: self._run_yolox(frame))
            weapon_fut = loop.run_in_executor(None, lambda: self._run_weapon(frame))
            pose_fut   = loop.run_in_executor(None, lambda: self._run_mediapipe(frame))
            audio_fut  = self.analyze_audio_frame()

            yolox_out, weapon_out, pose_out, audio_dets = await asyncio.gather(
                yolox_fut, weapon_fut, pose_fut, audio_fut, return_exceptions=True
            )

            if isinstance(yolox_out, Exception):
                logger.error(f"YOLOX error: {yolox_out}")
                yolox_out = ([], {})
            if isinstance(weapon_out, Exception):
                logger.error(f"Weapon model error: {weapon_out}")
                weapon_out = ([], [])
            if isinstance(pose_out, Exception):
                logger.error(f"MediaPipe error: {pose_out}")
                pose_out = []
            if isinstance(audio_dets, Exception):
                audio_dets = []

            obj_detections, context = yolox_out
            weapon_detections, weapon_phone_boxes = weapon_out
            pose_detections = pose_out

            # Apply global confidence thresholds
            weapon_thr = getattr(self.config, "detection_confidence_weapon", 0.50)
            normal_thr = getattr(self.config, "detection_confidence_normal", 0.65)

            def filter_det(det):
                if det.behavior == "weapon":
                    return det.confidence >= weapon_thr
                return det.confidence >= normal_thr

            obj_detections = [d for d in obj_detections if filter_det(d)]
            weapon_detections = [d for d in weapon_detections if filter_det(d)]
            pose_detections = [d for d in pose_detections if filter_det(d)]

            # Chống báo nhầm vũ khí: bỏ box trùng điện thoại, rồi yêu cầu lặp lại qua nhiều khung
            phone_boxes = weapon_phone_boxes + [
                o["bbox"] for o in context.get("handheld_objects", []) if o["cls"] == "cell phone"
            ]
            weapon_detections = self._suppress_phone_weapons(weapon_detections, phone_boxes)
            weapon_detections = self._confirm_weapons(weapon_detections, timestamp)
            
            if not isinstance(audio_dets, Exception):
                audio_dets = [d for d in audio_dets if filter_det(d)]
            else:
                audio_dets = []

            all_detections = obj_detections + weapon_detections + pose_detections
            self._attribute_to_persons(all_detections, context.get("persons", []))

            # Annotate frame
            annotated = self._draw_annotations(
                frame, obj_detections + weapon_detections, pose_detections, context
            )

            h_frame, w_frame = frame.shape[:2]
            return FrameAnalysis(
                frame_id=self._frame_count,
                timestamp=timestamp,
                detections=all_detections,
                audio_detections=audio_dets if not isinstance(audio_dets, Exception) else [],
                annotated_frame=annotated,
                raw_yolox_results=context.get("raw_output"),
                persons=[
                    {
                        "bbox": list(p["bbox"]),
                        "conf": round(p["conf"], 3),
                        # Behaviors attributed to this person (empty = bystander)
                        "behaviors": sorted({
                            d.behavior for d in all_detections
                            if d.person_bbox is not None and tuple(d.person_bbox) == tuple(p["bbox"])
                        }),
                    }
                    for p in context.get("persons", [])
                ],
                frame_width=w_frame,
                frame_height=h_frame,
            )

        except Exception as e:
            logger.error(f"Frame analysis error: {e}", exc_info=True)
            return FrameAnalysis(
                frame_id=self._frame_count,
                timestamp=timestamp,
                detections=[],
                audio_detections=[],
                annotated_frame=frame.copy(),
            )

    # =========================================================================
    # YOLOX INFERENCE — Object Detection
    # =========================================================================

    def _run_yolox(self, frame: np.ndarray) -> tuple[list[Detection], dict]:
        """
        Run YOLOX-nano on a frame.
        Returns (detections_list, context_dict).

        YOLOX output columns per detection:
          [x1, y1, x2, y2, obj_conf, cls_conf, cls_id]
        Coordinates are in input_size space → divide by ratio to get original coords.

        NOTE: We use yolox.data.data_augment.preproc() directly instead of
        ValTransform because ValTransform 0.3.0 discards the actual ratio and
        returns np.zeros((1,5)) as the second element, causing
        "only length-1 arrays can be converted to Python scalars" errors.
        """
        import torch
        from yolox.utils import postprocess
        from yolox.data.data_augment import preproc as yolox_preproc

        weapon_thr = getattr(self.config, "detection_confidence_weapon", 0.50)
        normal_thr = getattr(self.config, "detection_confidence_normal", 0.65)
        # Use the minimum for YOLOX postprocess, then we filter precisely later
        conf_thr = min(weapon_thr, normal_thr)
        
        backend = getattr(self.config, "yolox_backend", "pt").lower()
        
        if backend == "onnx":
            # ONNX models usually have a fixed input size baked in
            input_size = self._yolox_exp.input_size
        else:
            # PyTorch: keep aspect ratio, long side capped (full 2880px on CPU takes seconds;
            # YOLOX here only needs persons/large objects — weapons use the weapon model)
            h_orig, w_orig = frame.shape[:2]
            max_side = getattr(self.config, "yolox_max_input_side", 1280)
            r = min(1.0, max_side / max(h_orig, w_orig))
            input_size = (max(32, int(h_orig * r) // 32 * 32), max(32, int(w_orig * r) // 32 * 32))

        # preproc returns (CHW float32 ndarray, ratio_scalar)
        img_chw, ratio = yolox_preproc(frame.copy(), input_size)
        ratio = float(ratio)   # guarantee Python float

        if backend == "onnx":
            input_name = self._yolox_session.get_inputs()[0].name
            img_np = np.expand_dims(img_chw, axis=0).astype(np.float32)
            outputs = self._yolox_session.run(None, {input_name: img_np})
            outputs_tensor = torch.from_numpy(outputs[0])
        else:
            img_tensor = torch.from_numpy(img_chw).unsqueeze(0).float()
            if self._yolox_device == "cuda":
                img_tensor = img_tensor.cuda()
            with torch.no_grad():
                outputs_tensor = self._yolox_model(img_tensor)

        detections_raw = postprocess(
            outputs_tensor,
            num_classes=80,
            conf_thre=conf_thr,
            nms_thre=0.45,
            class_agnostic=True,
        )

        detections: list[Detection] = []
        context = {
            "person_count": 0,
            "has_weapon": False,
            "has_backpack": False,
            "persons": [],
            "raw_output": detections_raw,
        }

        result = detections_raw[0]
        if result is None:
            return detections, context

        h_orig, w_orig = frame.shape[:2]

        for det in result.cpu().numpy():
            # det shape: (7,) — [x1, y1, x2, y2, obj_conf, cls_conf, cls_id]
            x1 = float(det[0]); y1 = float(det[1])
            x2 = float(det[2]); y2 = float(det[3])
            obj_conf = float(det[4]); cls_conf = float(det[5])
            cls_id   = int(det[6])
            conf     = obj_conf * cls_conf

            cls_name = COCO_CLASSES[cls_id] if cls_id < len(COCO_CLASSES) else "unknown"

            # Scale coordinates from input_size space back to original frame
            ix1 = max(0, min(int(x1 / ratio), w_orig))
            iy1 = max(0, min(int(y1 / ratio), h_orig))
            ix2 = max(0, min(int(x2 / ratio), w_orig))
            iy2 = max(0, min(int(y2 / ratio), h_orig))
            bbox = (ix1, iy1, ix2, iy2)

            if cls_name == "person":
                context["person_count"] += 1
                context["persons"].append({"bbox": bbox, "conf": conf})

            elif cls_name in WEAPON_CLASSES:
                # Weapons are handled by the dedicated WeaponDetector; COCO classes
                # are only a fallback when that model is unavailable.
                if not self._use_coco_weapons:
                    continue
                context["has_weapon"] = True
                # Map bat/racket to a melee label
                if cls_name in {"baseball bat", "tennis racket"}:
                    label = f"Hung khí ({cls_name}) [YOLOX]"
                else:
                    label = f"Vũ khí ({cls_name}) [YOLOX]"
                detections.append(Detection(
                    behavior="weapon",
                    label=label,
                    confidence=conf,
                    bbox=bbox,
                ))

            elif cls_name in CARRY_CLASSES:
                context["has_backpack"] = True

            elif cls_name in HANDHELD_CLASSES:
                # Track objects that might be held near hands
                context.setdefault("handheld_objects", []).append({"cls": cls_name, "bbox": bbox, "conf": conf})

        # Suspicious backpack combination
        if context["has_backpack"] and context["person_count"] > 0:
            p = context["persons"][0]
            detections.append(Detection(
                behavior="mask_backpack",
                label="Đeo balo nghi vấn [YOLOX]",
                confidence=min(0.72, 0.5 + 0.22 * context["person_count"]),
                bbox=p["bbox"],
            ))

        # ── Threat/fight: require STRONG evidence to avoid false positives ────
        # Rule: ≥3 persons detected (multiple intruders), OR
        #       ≥2 persons with heavy IoU (truly overlapping bodies = physical contact)
        persons = context["persons"]
        if len(persons) >= 5:
            # 5+ people at once in frame overlapping (mob)
            all_x1 = min(p["bbox"][0] for p in persons)
            all_y1 = min(p["bbox"][1] for p in persons)
            all_x2 = max(p["bbox"][2] for p in persons)
            all_y2 = max(p["bbox"][3] for p in persons)
            detections.append(Detection(
                behavior="threat_fight",
                label=f"Đám đông ({len(persons)} người) [YOLOX]",
                confidence=min(0.75, 0.50 + 0.05 * len(persons)),
                bbox=(all_x1, all_y1, all_x2, all_y2),
            ))
        elif len(persons) == 2:
            bA = persons[0]["bbox"]; bB = persons[1]["bbox"]
            # Compute Intersection over Union (IoU) — requires actual body contact
            inter_x1 = max(bA[0], bB[0]); inter_y1 = max(bA[1], bB[1])
            inter_x2 = min(bA[2], bB[2]); inter_y2 = min(bA[3], bB[3])
            inter_w = max(0, inter_x2 - inter_x1)
            inter_h = max(0, inter_y2 - inter_y1)
            inter_area = inter_w * inter_h
            area_A = max(1, (bA[2]-bA[0]) * (bA[3]-bA[1]))
            area_B = max(1, (bB[2]-bB[0]) * (bB[3]-bB[1]))
            iou = inter_area / (area_A + area_B - inter_area)
            # Only fire if bodies actually overlap significantly (IoU > 0.60)
            if iou > 0.60:
                detections.append(Detection(
                    behavior="threat_fight",
                    label="Xô xát/Âu đả [YOLOX]",
                    confidence=min(0.78, 0.50 + iou * 0.80),
                    bbox=(
                        min(bA[0], bB[0]), min(bA[1], bB[1]),
                        max(bA[2], bB[2]), max(bA[3], bB[3]),
                    ),
                ))

        return detections, context

    # =========================================================================
    # MEDIAPIPE POSE — Behavior Detection via 33-keypoint skeleton
    # =========================================================================

    def _run_mediapipe(self, frame: np.ndarray) -> list[Detection]:
        """
        Run MediaPipe Pose on the frame.
        Infers:
          - hands_up     : wrist y < shoulder y (raised hands)
          - fear_crouch  : hip-knee vertical distance small (crouching)
          - threat_fight : (handled by YOLOX person proximity — see below)

        MediaPipe returns NORMALIZED coordinates (0.0–1.0).
        Visibility score per landmark: 0.0–1.0.
        """
        if self._mp_pose is None:
            return []

        h, w = frame.shape[:2]
        rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)

        try:
            results = self._mp_pose.process(rgb)
        except Exception as e:
            logger.debug(f"MediaPipe process error: {e}")
            return []

        if not results.pose_landmarks:
            return []

        lm = results.pose_landmarks.landmark

        def lm_vis(idx, min_vis=0.35):
            return lm[idx].visibility > min_vis

        def lm_y(idx):
            """Normalized y coordinate (0=top, 1=bottom)."""
            return lm[idx].y

        def lm_x(idx):
            return lm[idx].x

        detections: list[Detection] = []

        MP_LEFT_ELBOW  = 13
        MP_RIGHT_ELBOW = 14
        MP_NOSE        = 0

        # ── hands_up: wrists above nose ─────────────────────────────────
        hands_score = 0.0
        if lm_vis(MP_LEFT_WRIST) and lm_vis(MP_NOSE):
            if lm_y(MP_LEFT_WRIST) < lm_y(MP_NOSE) - 0.05:
                hands_score += 0.5
        if lm_vis(MP_RIGHT_WRIST) and lm_vis(MP_NOSE):
            if lm_y(MP_RIGHT_WRIST) < lm_y(MP_NOSE) - 0.05:
                hands_score += 0.5

        if hands_score >= 1.0:
            min_x = min(lm_x(MP_LEFT_SHOULDER), lm_x(MP_RIGHT_SHOULDER),
                        lm_x(MP_LEFT_WRIST), lm_x(MP_RIGHT_WRIST))
            max_x = max(lm_x(MP_LEFT_SHOULDER), lm_x(MP_RIGHT_SHOULDER),
                        lm_x(MP_LEFT_WRIST), lm_x(MP_RIGHT_WRIST))
            min_y = min(lm_y(MP_LEFT_SHOULDER), lm_y(MP_RIGHT_SHOULDER),
                        lm_y(MP_LEFT_WRIST), lm_y(MP_RIGHT_WRIST))
            max_y = max(lm_y(MP_LEFT_SHOULDER), lm_y(MP_RIGHT_SHOULDER),
                        lm_y(MP_LEFT_WRIST), lm_y(MP_RIGHT_WRIST))
            bbox = (int(min_x * w), int(min_y * h), int(max_x * w), int(max_y * h))
            detections.append(Detection(
                behavior="hands_up",
                label="Giơ tay (MediaPipe)",
                confidence=min(0.93, 0.65 + hands_score * 0.28),
                bbox=bbox,
            ))

        # ── weapon_hold / firearm pose ─────────────────────────────────────────
        # Works for BOTH side-view (arm extending left/right) and
        # front-facing camera (arm extending downward toward target).
        #
        # Strategy: compute the actual arm vector angle for EACH arm.
        # A "weapon-pointing" arm has:
        #   1. Elbow + wrist reasonably visible
        #   2. The arm segment (shoulder→wrist) is LONG relative to torso
        #   3. The elbow is relatively straight (cross-product of SE and EW vectors is small)
        #   4. The wrist is NOT at rest (near hip level): it's at chest height or above
        #
        # This covers:
        #   - Side view:   wrist far to the left/right of body center
        #   - Front view:  arm extended forward, both arms at chest/head height
        def _arm_weapon_score(wrist_idx, elbow_idx, shoulder_idx):
            """Return (is_weapon_pose, confidence) for one arm."""
            if not (lm_vis(wrist_idx, 0.4) and lm_vis(elbow_idx, 0.4) and lm_vis(shoulder_idx, 0.4)):
                return False, 0.0

            # ── Arm length relative to torso height ──
            torso_h = abs(lm_y(MP_LEFT_HIP) - lm_y(MP_LEFT_SHOULDER)) + 1e-6
            arm_dx = lm_x(wrist_idx) - lm_x(shoulder_idx)
            arm_dy = lm_y(wrist_idx) - lm_y(shoulder_idx)
            arm_len_norm = (arm_dx**2 + arm_dy**2)**0.5 / torso_h
            # A fully extended arm is ~1.2× torso height; bent arm is <0.8×
            if arm_len_norm < 0.90:   # arm clearly bent, not pointing
                return False, 0.0

            # ── Elbow straightness (cross product SE × EW) ──
            se_x = lm_x(elbow_idx) - lm_x(shoulder_idx)
            se_y = lm_y(elbow_idx) - lm_y(shoulder_idx)
            ew_x = lm_x(wrist_idx) - lm_x(elbow_idx)
            ew_y = lm_y(wrist_idx) - lm_y(elbow_idx)
            cross = abs(se_x * ew_y - se_y * ew_x)
            se_len = (se_x**2 + se_y**2)**0.5 + 1e-6
            bend = cross / se_len   # 0 = perfectly straight
            if bend > 0.15:         # allow more bend (side vs front camera angle)
                return False, 0.0

            # ── Wrist position: NOT resting at hip/thigh level ──
            # Wrist must be at or above mid-torso (y < hip_y - 30% torso)
            hip_y = (lm_y(MP_LEFT_HIP) + lm_y(MP_RIGHT_HIP)) / 2
            mid_torso_y = hip_y - 0.3 * torso_h
            if lm_y(wrist_idx) > mid_torso_y + 0.05:  # wrist is below mid-torso → resting
                return False, 0.0

            # ── Confidence: higher for longer arms and straighter elbow ──
            conf = min(0.85, 0.40 + arm_len_norm * 0.25 + (0.20 - bend) * 0.50)
            return True, conf

        left_weapon,  left_wconf  = _arm_weapon_score(MP_LEFT_WRIST,  MP_LEFT_ELBOW,  MP_LEFT_SHOULDER)
        right_weapon, right_wconf = _arm_weapon_score(MP_RIGHT_WRIST, MP_RIGHT_ELBOW, MP_RIGHT_SHOULDER)

        # Must NOT be a hands_up situation (hands_up wrists are above shoulders)
        # to avoid double-labeling. Weapon pose: wrist at chest/chin level, not overhead.
        is_hands_up_active = hands_score >= 1.0
        if (left_weapon or right_weapon) and not is_hands_up_active:
            ext_conf = max(left_wconf, right_wconf)
            # Both arms: double-hand grip (rifle/shotgun pose) → higher confidence
            if left_weapon and right_weapon:
                ext_conf = min(0.85, ext_conf + 0.05)
                label = "Tư thế cầm vũ khí 2 tay [Pose]"
            else:
                label = "Tư thế cầm vũ khí [Pose]"
            ex_idx = (MP_LEFT_WRIST if left_weapon else MP_RIGHT_WRIST)
            es_idx = (MP_LEFT_SHOULDER if left_weapon else MP_RIGHT_SHOULDER)
            bx1 = int(min(lm_x(es_idx), lm_x(ex_idx)) * w)
            by1 = int(min(lm_y(es_idx), lm_y(ex_idx)) * h)
            bx2 = int(max(lm_x(es_idx), lm_x(ex_idx)) * w)
            by2 = int(max(lm_y(es_idx), lm_y(ex_idx)) * h)
            detections.append(Detection(
                behavior="weapon",
                label=label,
                confidence=ext_conf,
                bbox=(bx1, by1, bx2, by2),
            ))

        # ── fear_crouch: knees close to hips ─────────────────────────────────
        can_check_crouch = all(lm_vis(i, 0.30) for i in [
            MP_LEFT_HIP, MP_RIGHT_HIP, MP_LEFT_KNEE, MP_RIGHT_KNEE
        ])
        if can_check_crouch:
            body_h_proxy = abs(lm_y(MP_LEFT_SHOULDER) - lm_y(MP_LEFT_HIP))
            if body_h_proxy > 0.01:
                left_fold  = abs(lm_y(MP_LEFT_HIP)  - lm_y(MP_LEFT_KNEE))
                right_fold = abs(lm_y(MP_RIGHT_HIP) - lm_y(MP_RIGHT_KNEE))
                fold_ratio = (left_fold + right_fold) / (2 * body_h_proxy)
                if fold_ratio < 0.25 and lm_vis(MP_LEFT_HIP, 0.35):
                    crouch_conf = min(0.70, 0.50 + (0.25 - fold_ratio) * 0.80)
                    bbox_x1 = int(min(lm_x(MP_LEFT_HIP), lm_x(MP_RIGHT_HIP)) * w)
                    bbox_y1 = int(min(lm_y(MP_LEFT_SHOULDER), lm_y(MP_RIGHT_SHOULDER)) * h)
                    bbox_x2 = int(max(lm_x(MP_LEFT_HIP), lm_x(MP_RIGHT_HIP)) * w)
                    bbox_y2 = int(max(lm_y(MP_LEFT_KNEE), lm_y(MP_RIGHT_KNEE)) * h)
                    detections.append(Detection(
                        behavior="fear_crouch",
                        label="Sợ hãi/Cúi rạp (MediaPipe)",
                        confidence=crouch_conf,
                        bbox=(bbox_x1, bbox_y1, bbox_x2, bbox_y2),
                    ))

        # ── threat_fight: aggressive wide-arm stance ──────────────────────────
        # Heuristic: BOTH arms spread wide at or below shoulder height
        # (fighting stance = arms out wide, ready to grab/strike).
        # This is DIFFERENT from hands_up (arms raised) and weapon_hold (one arm forward).
        if not is_hands_up_active and not (left_weapon or right_weapon):
            if (lm_vis(MP_LEFT_WRIST, 0.4) and lm_vis(MP_RIGHT_WRIST, 0.4) and
                    lm_vis(MP_LEFT_SHOULDER, 0.4) and lm_vis(MP_RIGHT_SHOULDER, 0.4)):
                # Shoulder width
                shoulder_w = abs(lm_x(MP_LEFT_SHOULDER) - lm_x(MP_RIGHT_SHOULDER))
                # Wrist spread width
                wrist_w = abs(lm_x(MP_LEFT_WRIST) - lm_x(MP_RIGHT_WRIST))
                # Wrists must be wider than 2× shoulder width (arms spread aggressively)
                if shoulder_w > 0.01 and wrist_w / shoulder_w > 2.0:
                    # Both wrists must be at or below shoulder height (not hands_up)
                    both_below_shoulder = (
                        lm_y(MP_LEFT_WRIST)  >= lm_y(MP_LEFT_SHOULDER)  - 0.05 and
                        lm_y(MP_RIGHT_WRIST) >= lm_y(MP_RIGHT_SHOULDER) - 0.05
                    )
                    if both_below_shoulder:
                        spread_ratio = wrist_w / shoulder_w
                        detections.append(Detection(
                            behavior="threat_fight",
                            label="Tư thế đe dọa (MediaPipe)",
                            confidence=min(0.65, 0.40 + spread_ratio * 0.10),
                            bbox=self._landmark_bbox(lm, w, h),
                        ))

        return detections

    # =========================================================================
    # ANNOTATIONS
    # =========================================================================

    def _draw_annotations(
        self,
        frame: np.ndarray,
        obj_dets: list[Detection],
        pose_dets: list[Detection],
        context: dict,
    ) -> np.ndarray:
        """
        Draw person boxes, behavior boxes and the actor of each behavior.
        Persons with an attributed behavior are drawn thick red with the
        behavior tags + scores, so a snapshot shows who caused the alert.
        """
        annotated = frame.copy()
        all_dets = obj_dets + pose_dets
        font = cv2.FONT_HERSHEY_SIMPLEX

        def put_label(text, x, y, color, scale=0.5):
            (tw, th), _ = cv2.getTextSize(text, font, scale, 1)
            y = max(y, th + 6)
            cv2.rectangle(annotated, (x, y - th - 6), (x + tw + 6, y), color, -1)
            cv2.putText(annotated, text, (x + 3, y - 4), font, scale, (255, 255, 255), 1, cv2.LINE_AA)

        # Persons: bystanders thin green, actors thick red with their behaviors
        actors: dict[tuple, list[Detection]] = {}
        for det in all_dets:
            if det.person_bbox is not None:
                actors.setdefault(tuple(det.person_bbox), []).append(det)

        for p in context.get("persons", []):
            box = tuple(p["bbox"])
            x1, y1, x2, y2 = box
            dets = actors.get(box)
            if not dets:
                cv2.rectangle(annotated, (x1, y1), (x2, y2), (50, 200, 50), 1)
                continue
            cv2.rectangle(annotated, (x1, y1), (x2, y2), (0, 0, 230), 3)
            tags = sorted({d.behavior for d in dets}, key=lambda b: -behavior_score(b))
            text = "TAC NHAN: " + " | ".join(
                f"{BEHAVIOR_TAGS.get(b, b.upper())} +{behavior_score(b)}" for b in tags
            )
            put_label(text, x1, y1 - 2, (0, 0, 200), 0.55)

        # Behavior boxes
        for det in all_dets:
            if not det.bbox:
                continue
            color = (0, 0, 255) if det.behavior == "weapon" else (0, 140, 255)
            x1, y1, x2, y2 = det.bbox
            cv2.rectangle(annotated, (x1, y1), (x2, y2), color, 2)
            text = f"{to_ascii(det.label)} +{behavior_score(det.behavior)} {det.confidence:.0%}"
            put_label(text, x1, y2 + 18 if det.person_bbox == det.bbox else y1 - 2, color)

        # Side summary
        y_label = 30
        for det in all_dets:
            color = (0, 0, 255) if det.behavior == "weapon" else (0, 140, 255)
            cv2.putText(
                annotated,
                f"[{BEHAVIOR_TAGS.get(det.behavior, det.behavior)}] +{behavior_score(det.behavior)} {det.confidence:.0%}",
                (10, y_label), font, 0.55, color, 2, cv2.LINE_AA,
            )
            y_label += 26

        # Watermark
        watermark = "YOLOX + WeaponModel + MediaPipe" if self._weapon_detector else "YOLOX + MediaPipe"
        cv2.putText(
            annotated, watermark, (10, annotated.shape[0] - 10),
            font, 0.45, (80, 200, 80), 1, cv2.LINE_AA,
        )

        return annotated

    # =========================================================================
    # AUDIO — PANNs CNN14 + librosa fallback
    # =========================================================================

    async def analyze_audio_frame(self) -> list[AudioDetection]:
        """Classify audio using PANNs CNN14 (527 classes) every 2 seconds."""
        now = time.time()
        if now - self._last_audio_check < 2.0:
            return []
        self._last_audio_check = now

        if self.simulation_mode:
            return self._simulate_audio()

        try:
            sample_rate = 32000
            loop = asyncio.get_event_loop()
            
            async with self._audio_lock:
                # Require at least 1 second of audio (32000 * 4 = 128000 bytes)
                if len(self._audio_buffer) < 128000:
                    return []
                audio_bytes = bytes(self._audio_buffer)
                self._audio_buffer.clear()
            
            audio = np.frombuffer(audio_bytes, dtype=np.float32)

            if self._audio_ast_model is not None:
                return await loop.run_in_executor(
                    None, lambda: self._classify_audio_ast(audio, sample_rate)
                )
            elif self.audio_tagger is not None:
                return await loop.run_in_executor(
                    None, lambda: self._classify_audio_panns(audio, sample_rate)
                )
            else:
                return self._classify_audio_librosa(audio, sample_rate)

        except Exception as e:
            logger.debug(f"Audio processing error: {e}")
            return []

    async def _init_audio_tagger(self, loop):
        """Load Audio AST model if present in models/audio, otherwise fallback to PANNs."""
        audio_dir = getattr(self.config, "audio_model_dir", "models/audio")
        if not os.path.isabs(audio_dir):
            audio_dir = os.path.join(os.path.dirname(__file__), audio_dir)

        cfg_file = os.path.join(audio_dir, "config.json")
        st_file = os.path.join(audio_dir, "model.safetensors")
        bin_file = os.path.join(audio_dir, "pytorch_model.bin")

        if os.path.exists(cfg_file) and (os.path.exists(st_file) or os.path.exists(bin_file)):
            logger.info(f"🔄 Loading AST Audio Classifier from {audio_dir}...")
            try:
                import torch
                from transformers import ASTForAudioClassification, AutoFeatureExtractor

                def _load_ast():
                    model = ASTForAudioClassification.from_pretrained(audio_dir)
                    model.eval()
                    device = "cuda" if getattr(self.config, "yolox_device", "cpu").lower() == "gpu" and torch.cuda.is_available() else "cpu"
                    model.to(device)
                    extractor = AutoFeatureExtractor.from_pretrained(audio_dir)
                    return model, extractor, device

                self._audio_ast_model, self._audio_ast_extractor, self._audio_ast_device = await loop.run_in_executor(None, _load_ast)
                logger.info(f"✅ AST Audio Classifier loaded (device={self._audio_ast_device})")
                return
            except Exception as e:
                logger.warning(f"⚠️  Could not load AST audio model: {e}. Falling back to PANNs...")

        # ── Fallback: PANNs CNN14 ─────────────────────────────────────────────
        logger.info("🔄 Loading PANNs audio tagger (CNN14, 527 classes)...")
        try:
            from panns_inference import AudioTagging
            import torch
            audio_device = "cpu"
            if getattr(self.config, "yolox_device", "cpu").lower() == "gpu" and torch.cuda.is_available():
                audio_device = "cuda"
            self.audio_tagger = await loop.run_in_executor(
                None, lambda: AudioTagging(checkpoint_path=None, device=audio_device)
            )
            logger.info(f"✅ PANNs CNN14 audio tagger loaded (device={audio_device})")
        except Exception as e:
            logger.warning(
                f"⚠️  PANNs unavailable: {e}\n"
                f"   Audio detection falls back to librosa heuristics.\n"
                f"   Install: pip install panns-inference"
            )

    def _classify_audio_ast(self, audio: np.ndarray, sr: int) -> list[AudioDetection]:
        """Classify audio using AST Transformer model (gunshot, explosion, screaming, alarm)."""
        import torch
        detections: list[AudioDetection] = []
        rms = float(np.sqrt(np.mean(audio ** 2)))
        db_level = float(20 * np.log10(max(rms, 1e-10)))

        # Resample to 16000 Hz if needed (AST expects 16kHz)
        if sr != 16000:
            if sr == 32000:
                audio_16k = audio[::2]
            else:
                try:
                    import librosa
                    audio_16k = librosa.resample(audio, orig_sr=sr, target_sr=16000)
                except Exception:
                    audio_16k = audio
        else:
            audio_16k = audio

        inputs = self._audio_ast_extractor(audio_16k, sampling_rate=16000, return_tensors="pt")
        inputs = {k: v.to(self._audio_ast_device) for k, v in inputs.items()}

        with torch.no_grad():
            outputs = self._audio_ast_model(**inputs)
            probs = torch.softmax(outputs.logits, dim=-1)[0].cpu().numpy()

        # Class IDs from class_mapping.json:
        # 8: explosion, 9: gunshot, 11: scream_shout, 1: alarm, 12: siren
        gunshot_conf = float(probs[9]) if len(probs) > 9 else 0.0
        explosion_conf = float(probs[8]) if len(probs) > 8 else 0.0
        scream_conf = float(probs[11]) if len(probs) > 11 else 0.0

        if gunshot_conf > 0.20:
            detections.append(AudioDetection(
                behavior="gunshot", label="Tiếng súng nổ (AST)",
                confidence=gunshot_conf, db_level=db_level,
            ))
        elif explosion_conf > 0.25:
            detections.append(AudioDetection(
                behavior="gunshot", label="Tiếng nổ lớn (AST)",
                confidence=explosion_conf, db_level=db_level,
            ))

        if scream_conf > 0.20:
            detections.append(AudioDetection(
                behavior="screaming", label="Tiếng la hét (AST)",
                confidence=scream_conf, db_level=db_level,
            ))

        return detections

    def _classify_audio_panns(self, audio: np.ndarray, sr: int) -> list[AudioDetection]:
        """PANNs CNN14 classification → gunshot / glass_break / screaming."""
        detections: list[AudioDetection] = []
        rms = float(np.sqrt(np.mean(audio ** 2)))
        db_level = float(20 * np.log10(max(rms, 1e-10)))

        probs = self.audio_tagger.inference(audio[np.newaxis, :])[0][0]  # shape (527,)

        gunshot_conf = float(max(probs[i] for i in PANNS_GUNSHOT_IDS))
        glass_conf   = float(max(probs[i] for i in PANNS_GLASS_IDS))
        scream_conf  = float(max(probs[i] for i in PANNS_SCREAM_IDS))

        if gunshot_conf > 0.15:
            detections.append(AudioDetection(
                behavior="gunshot", label="Tiếng súng nổ (PANNs)",
                confidence=gunshot_conf, db_level=db_level,
            ))
        if glass_conf > 0.15:
            detections.append(AudioDetection(
                behavior="glass_break", label="Tiếng kính vỡ (PANNs)",
                confidence=glass_conf, db_level=db_level,
            ))
        if scream_conf > 0.15:
            detections.append(AudioDetection(
                behavior="screaming", label="Tiếng la hét (PANNs)",
                confidence=scream_conf, db_level=db_level,
            ))

        if detections:
            logger.info(
                "🔊 Audio: " + ", ".join(
                    f"{d.behavior}({d.confidence:.0%})" for d in detections
                )
            )
        return detections

    def _classify_audio_librosa(self, audio: np.ndarray, sr: int) -> list[AudioDetection]:
        """Fallback: librosa feature-based heuristics (no model)."""
        try:
            import librosa
        except ImportError:
            return []

        detections: list[AudioDetection] = []
        rms = float(np.sqrt(np.mean(audio ** 2)))
        db_level = float(20 * np.log10(max(rms, 1e-10)))
        zcr = float(np.mean(librosa.feature.zero_crossing_rate(audio)))
        centroid = float(np.mean(librosa.feature.spectral_centroid(y=audio, sr=sr)))

        if db_level > -25 and centroid < 4000:
            detections.append(AudioDetection(
                behavior="screaming", label="Tiếng la hét (librosa)",
                confidence=min(0.70, (db_level + 40) / 40), db_level=db_level,
            ))
        if zcr > 0.2 and db_level > -15:
            detections.append(AudioDetection(
                behavior="gunshot", label="Tiếng súng nổ (librosa)",
                confidence=min(0.65, zcr * 2), db_level=db_level,
            ))
        if centroid > 4000 and db_level > -30:
            detections.append(AudioDetection(
                behavior="glass_break", label="Tiếng kính vỡ (librosa)",
                confidence=min(0.60, centroid / 8000), db_level=db_level,
            ))
        return detections

    # =========================================================================
    # SIMULATION (for explicit /api/test/* endpoints only)
    # =========================================================================

    async def simulate_frame(self, frame: np.ndarray) -> FrameAnalysis:
        """Generate simulated detections for test/demo endpoints."""
        self._frame_count += 1
        dets  = self._simulate_detections()
        audio = self._simulate_audio()
        return FrameAnalysis(
            frame_id=self._frame_count,
            timestamp=time.time(),
            detections=dets,
            audio_detections=audio,
            annotated_frame=self._simulate_annotations(frame, dets),
        )

    def _simulate_detections(self) -> list[Detection]:
        import random
        cycle = self._frame_count % 300
        dets: list[Detection] = []
        if cycle < 240:
            dets.append(Detection(
                behavior="person", label="Phát hiện người",
                confidence=min(0.99, max(0.5, 0.85 + random.gauss(0, 0.05))),
                bbox=(80, 50, 350, 480),
            ))
        if 30 < cycle < 120:
            dets.append(Detection(
                behavior="hands_up", label="Giơ tay",
                confidence=0.72 + random.gauss(0, 0.05),
                bbox=(100, 30, 280, 200),
            ))
        if 80 < cycle < 160:
            dets.append(Detection(
                behavior="fear_crouch", label="Sợ hãi/Cúi rạp",
                confidence=0.65 + random.gauss(0, 0.05),
                bbox=(300, 220, 520, 380),
            ))
        if 120 < cycle < 200:
            dets.append(Detection(
                behavior="mask_backpack", label="Đeo balo nghi vấn",
                confidence=0.78 + random.gauss(0, 0.05),
                bbox=(50, 40, 300, 450),
            ))
        return dets

    def _simulate_audio(self) -> list[AudioDetection]:
        cycle = self._frame_count % 300
        if 150 < cycle < 180:
            return [AudioDetection(
                behavior="screaming", label="Tiếng la hét",
                confidence=0.75, db_level=-18.5,
            )]
        if 200 < cycle < 210:
            return [AudioDetection(
                behavior="glass_break", label="Tiếng kính vỡ",
                confidence=0.82, db_level=-12.3,
            )]
        return []

    def _simulate_annotations(
        self, frame: np.ndarray, detections: list[Detection]
    ) -> np.ndarray:
        annotated = frame.copy()
        for det in detections:
            if det.bbox:
                x1, y1, x2, y2 = det.bbox
                color = (0, 0, 255) if det.behavior == "weapon" else (0, 165, 255)
                cv2.rectangle(annotated, (x1, y1), (x2, y2), color, 2)
                cv2.putText(
                    annotated,
                    f"{det.label} {det.confidence:.0%}",
                    (x1, max(y1 - 8, 15)),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.55, color, 2, cv2.LINE_AA,
                )
        cv2.putText(
            annotated, "SIM MODE", (10, 25),
            cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 255, 100), 2, cv2.LINE_AA,
        )
        return annotated
