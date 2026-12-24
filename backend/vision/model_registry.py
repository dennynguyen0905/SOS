"""
ModelRegistry — model AI dùng chung cho mọi camera, nạp MỘT lần.

2-4 camera chạy trong CÙNG một tiến trình (KIEN-TRUC-GOP-MOT-APP.md §2.2), nên
model nặng (YOLOX, weapon model, audio tagger) chỉ load ở đây một lần duy
nhất; mỗi `CameraWorker` chỉ giữ trạng thái riêng của luồng (frame, điểm,
lịch sử vũ khí, phiên cảnh báo).

MediaPipe Pose NẰM ở đây (dùng chung), không phải mỗi camera một instance như
lúc đầu định làm: bản mediapipe cài trong venv (0.10.35) đã bỏ API
`solutions.pose` cũ, chỉ còn Tasks API (`PoseLandmarker`) — chạy ở
`running_mode=IMAGE` (giống `static_image_mode=True` cũ) thì không giữ state
giữa các lần `detect()`, nên an toàn để nhiều camera dùng chung một instance
qua `infer_lock`, giống YOLOX/weapon detector.

Mọi suy luận (forward pass) qua model dùng chung đi qua `infer_lock` — PyTorch
và ONNX Runtime không đảm bảo an toàn khi nhiều luồng gọi đồng thời vào cùng
một model/session, và trên CPU chạy đồng thời 2-4 lần forward cũng không có
lợi gì (tranh nhau core, chậm đều).
"""
import asyncio
import logging
import os
import urllib.request
from typing import Optional

import numpy as np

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
# Vũ khí cận chiến phát hiện được trực tiếp trong COCO-80 — chỉ dùng làm
# fallback khi WeaponDetector riêng không load được.
WEAPON_CLASSES = {"knife", "scissors", "baseball bat", "tennis racket"}
CARRY_CLASSES = {"backpack", "handbag", "suitcase"}
HANDHELD_CLASSES = {"cell phone", "remote", "bottle", "cup"}

# ─── PANNs audio label indices (fallback) ────────────────────────────────────
PANNS_GUNSHOT_IDS = {58, 59, 60, 61, 62, 63}
PANNS_GLASS_IDS = {261, 262}
PANNS_SCREAM_IDS = {12, 13, 14, 15}

YOLOX_WEIGHTS_URLS = {
    "yolox_nano.pth": "https://github.com/Megvii-BaseDetection/YOLOX/releases/download/0.1.1rc0/yolox_nano.pth",
    "yolox_tiny.pth": "https://github.com/Megvii-BaseDetection/YOLOX/releases/download/0.1.1rc0/yolox_tiny.pth",
    "yolox_s.pth": "https://github.com/Megvii-BaseDetection/YOLOX/releases/download/0.1.1rc0/yolox_s.pth",
    "yolox_m.pth": "https://github.com/Megvii-BaseDetection/YOLOX/releases/download/0.1.1rc0/yolox_m.pth",
}
YOLOX_NANO_URL = YOLOX_WEIGHTS_URLS["yolox_nano.pth"]


class ModelRegistry:
    """Model nặng, dùng chung cho mọi `CameraWorker`."""

    def __init__(self, config):
        """Chỉ khai báo các chỗ chứa model (chưa nạp gì). Model được nạp một lần trong
        load() khi backend khởi động, rồi dùng chung cho mọi camera.
        """
        self.config = config
        # Khoá suy luận — giữ trong lúc gọi model dùng chung (YOLOX, weapon,
        # audio). Mỗi CameraWorker tự chiếm khoá này trước khi infer.
        self.infer_lock = asyncio.Lock()

        # YOLOX
        self._yolox_model = None
        self._yolox_exp = None
        self._yolox_session = None
        self._yolox_device = "cpu"
        self._yolox_backend = getattr(config, "yolox_backend", "pt").lower()

        # Weapon detector riêng (None nếu tắt hoặc load lỗi)
        self.weapon_detector = None
        self.use_coco_weapons = True

        # MediaPipe Pose (Tasks API) — None nếu thiếu file .task hoặc load lỗi
        self.pose_landmarker = None

        # Audio: AST (ưu tiên) hoặc PANNs (fallback)
        self._audio_ast_model = None
        self._audio_ast_extractor = None
        self._audio_ast_device = "cpu"
        self._audio_tagger = None  # PANNs

    # =========================================================================
    # NẠP MODEL
    # =========================================================================

    async def initialize(self):
        """Nạp mọi model. Lỗi ở YOLOX là lỗi chí tử (raise) — không có model
        chính thì không còn gì để CameraWorker phân tích. Weapon/audio là
        tuỳ chọn, lỗi thì chỉ tắt tính năng đó."""
        loop = asyncio.get_event_loop()

        logger.info(
            "🔄 Đang nạp YOLOX (backend=%s)...",
            self._yolox_backend.upper(),
        )
        await loop.run_in_executor(None, self._load_yolox)
        logger.info(
            "✅ YOLOX nạp xong | input_size=%s | backend=%s",
            self._yolox_exp.input_size, self._yolox_backend.upper(),
        )

        await self._init_weapon_detector(loop)
        await self._init_pose_landmarker(loop)
        await self._init_audio_tagger(loop)

    def _load_yolox(self):
        """Đồng bộ: dựng model YOLOX và nạp weights."""
        from yolox.exp import get_exp

        cfg = self.config
        weights_path = getattr(cfg, "yolox_weights", "yolox_nano.pth")
        device = getattr(cfg, "yolox_device", "cpu").lower()
        self._yolox_exp = get_exp(None, getattr(cfg, "yolox_model_name", "yolox-nano"))

        if self._yolox_backend == "onnx":
            import onnxruntime as ort
            if not os.path.exists(weights_path):
                raise FileNotFoundError(f"ONNX model not found: {weights_path}")
            providers = ["CUDAExecutionProvider"] if device == "gpu" else ["CPUExecutionProvider"]
            self._yolox_session = ort.InferenceSession(weights_path, providers=providers)
            dummy = np.zeros((1, 3, *self._yolox_exp.input_size), dtype=np.float32)
            input_name = self._yolox_session.get_inputs()[0].name
            self._yolox_session.run(None, {input_name: dummy})
            return

        import torch

        if not os.path.exists(weights_path):
            dl_url = YOLOX_WEIGHTS_URLS.get(weights_path)
            if dl_url:
                logger.info("📥 Đang tải %s (%s)...", weights_path, dl_url)
                urllib.request.urlretrieve(dl_url, weights_path)
            else:
                fallback = "yolox_nano.pth"
                logger.warning(
                    "⚠️  Không tìm thấy '%s' và không có URL tải — dùng %s (nano)",
                    weights_path, fallback,
                )
                if not os.path.exists(fallback):
                    urllib.request.urlretrieve(YOLOX_NANO_URL, fallback)
                weights_path = fallback
                self._yolox_exp = get_exp(None, "yolox-nano")

        model = self._yolox_exp.get_model()
        model.eval()
        ckpt = torch.load(weights_path, map_location="cpu")
        model.load_state_dict(ckpt["model"])

        if device == "gpu" and torch.cuda.is_available():
            model.cuda()
            self._yolox_device = "cuda"
        else:
            self._yolox_device = "cpu"

        dummy = np.zeros((*self._yolox_exp.input_size, 3), dtype=np.float32)
        img_t = torch.from_numpy(dummy.transpose(2, 0, 1)).unsqueeze(0).float()
        if self._yolox_device == "cuda":
            img_t = img_t.cuda()
        with torch.no_grad():
            model(img_t)

        self._yolox_model = model

    async def _init_weapon_detector(self, loop):
        """Nạp mô hình phát hiện vũ khí riêng (súng/dao, Ultralytics YOLOv8 hoặc YOLOX).
        Nạp lỗi thì quay về dùng các lớp COCO của YOLOX (knife, baseball bat...) nếu
        weapon_coco_fallback bật.
        """
        from vision.weapon_detector import WeaponDetector

        if not getattr(self.config, "weapon_model_enabled", True):
            logger.info("ℹ️  Weapon model tắt (WEAPON_MODEL_ENABLED=false) → dùng class COCO")
            return

        logger.info("🔄 Đang nạp weapon detector riêng (súng/dao)...")
        detector = WeaponDetector(self.config)
        try:
            await loop.run_in_executor(None, detector.load)
            self.weapon_detector = detector
            self.use_coco_weapons = False
            logger.info("✅ Weapon detector nạp xong | %s", detector.describe())
        except Exception as e:
            self.weapon_detector = None
            self.use_coco_weapons = getattr(self.config, "weapon_coco_fallback", True)
            logger.warning(
                "⚠️  Weapon detector không nạp được: %s\n   %s",
                e,
                "Fallback → class COCO (knife/scissors/bat)" if self.use_coco_weapons
                else "Phát hiện vũ khí qua object detection bị TẮT",
            )

    async def _init_pose_landmarker(self, loop):
        """
        Nạp MediaPipe PoseLandmarker (Tasks API) từ file `.task` cục bộ.

        Không tự auto-download như `solutions.pose` cũ — thiếu file thì tắt
        hẳn pose heuristics (hands_up/fear_crouch/threat_fight/tư thế cầm vũ
        khí qua skeleton), giống cách weapon detector/AST tự tắt khi thiếu.
        """
        rel_path = getattr(self.config, "pose_task_model_path", "models/pose_landmarker_lite.task")
        path = rel_path
        if not os.path.isabs(path):
            path = os.path.join(os.path.dirname(os.path.dirname(__file__)), rel_path)

        if not os.path.exists(path):
            logger.warning(
                "⚠️  Không tìm thấy model pose '%s' — tắt pose heuristics "
                "(hands_up/fear_crouch/threat_fight qua skeleton). Tải file "
                ".task tại https://storage.googleapis.com/mediapipe-models/"
                "pose_landmarker/pose_landmarker_lite/float16/latest/"
                "pose_landmarker_lite.task và đặt vào %s", path, path,
            )
            return

        logger.info("🔄 Đang nạp MediaPipe PoseLandmarker (Tasks API) từ %s...", path)
        try:
            from mediapipe.tasks.python import BaseOptions
            from mediapipe.tasks.python import vision as mp_vision

            def _load():
                """Tạo PoseLandmarker chế độ IMAGE (không giữ trạng thái giữa các khung nên dùng chung được cho nhiều camera)."""
                options = mp_vision.PoseLandmarkerOptions(
                    base_options=BaseOptions(model_asset_path=path),
                    running_mode=mp_vision.RunningMode.IMAGE,
                    num_poses=1,
                    min_pose_detection_confidence=0.35,
                    min_tracking_confidence=0.35,
                )
                return mp_vision.PoseLandmarker.create_from_options(options)

            self.pose_landmarker = await loop.run_in_executor(None, _load)
            logger.info("✅ PoseLandmarker nạp xong")
        except Exception as e:
            self.pose_landmarker = None
            logger.warning("⚠️  PoseLandmarker không nạp được (%s) — tắt pose heuristics", e)

    async def _init_audio_tagger(self, loop):
        """Nạp AST nếu có sẵn trong audio_model_dir, fallback PANNs."""
        audio_dir = getattr(self.config, "audio_model_dir", "models/audio")
        if not os.path.isabs(audio_dir):
            audio_dir = os.path.join(os.path.dirname(os.path.dirname(__file__)), audio_dir)

        cfg_file = os.path.join(audio_dir, "config.json")
        st_file = os.path.join(audio_dir, "model.safetensors")
        bin_file = os.path.join(audio_dir, "pytorch_model.bin")

        if os.path.exists(cfg_file) and (os.path.exists(st_file) or os.path.exists(bin_file)):
            logger.info("🔄 Đang nạp AST audio classifier từ %s...", audio_dir)
            try:
                import torch
                from transformers import ASTForAudioClassification, AutoFeatureExtractor

                def _load_ast():
                    """Nạp mô hình âm thanh AST (Audio Spectrogram Transformer) và bộ trích đặc trưng từ thư mục cục bộ."""
                    model = ASTForAudioClassification.from_pretrained(audio_dir)
                    model.eval()
                    device = (
                        "cuda"
                        if getattr(self.config, "yolox_device", "cpu").lower() == "gpu"
                        and torch.cuda.is_available()
                        else "cpu"
                    )
                    model.to(device)
                    extractor = AutoFeatureExtractor.from_pretrained(audio_dir)
                    return model, extractor, device

                self._audio_ast_model, self._audio_ast_extractor, self._audio_ast_device = \
                    await loop.run_in_executor(None, _load_ast)
                logger.info("✅ AST audio classifier nạp xong (device=%s)", self._audio_ast_device)
                return
            except Exception as e:
                logger.warning("⚠️  Không nạp được AST (%s) — fallback PANNs...", e)

        logger.info("🔄 Đang nạp PANNs audio tagger (CNN14, 527 lớp)...")
        try:
            from panns_inference import AudioTagging
            import torch
            device = "cpu"
            if getattr(self.config, "yolox_device", "cpu").lower() == "gpu" and torch.cuda.is_available():
                device = "cuda"
            self._audio_tagger = await loop.run_in_executor(
                None, lambda: AudioTagging(checkpoint_path=None, device=device)
            )
            logger.info("✅ PANNs nạp xong (device=%s)", device)
        except Exception as e:
            logger.warning(
                "⚠️  PANNs không khả dụng (%s) — phân loại âm thanh dùng heuristic librosa.", e,
            )

    # =========================================================================
    # SUY LUẬN — gọi đồng bộ, bên gọi phải giữ `infer_lock` trước khi
    # chạy qua run_in_executor (xem camera_worker.py).
    # =========================================================================

    def run_yolox(self, frame: np.ndarray) -> tuple[list[dict], dict]:
        """
        Chạy YOLOX trên một frame.
        Trả về (detections, context); detections là list dict
        {"behavior","label","confidence","bbox"}.
        """
        import torch
        from yolox.data.data_augment import preproc as yolox_preproc
        from yolox.utils import postprocess

        cfg = self.config
        weapon_thr = getattr(cfg, "detection_confidence_weapon", 0.50)
        normal_thr = getattr(cfg, "detection_confidence_normal", 0.65)
        conf_thr = min(weapon_thr, normal_thr)

        if self._yolox_backend == "onnx":
            input_size = self._yolox_exp.input_size
        else:
            h_orig, w_orig = frame.shape[:2]
            max_side = getattr(cfg, "yolox_max_input_side", 1280)
            r = min(1.0, max_side / max(h_orig, w_orig))
            input_size = (max(32, int(h_orig * r) // 32 * 32), max(32, int(w_orig * r) // 32 * 32))

        img_chw, ratio = yolox_preproc(frame.copy(), input_size)
        ratio = float(ratio)

        if self._yolox_backend == "onnx":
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
            outputs_tensor, num_classes=80, conf_thre=conf_thr, nms_thre=0.45,
            class_agnostic=True,
        )

        detections: list[dict] = []
        context = {"person_count": 0, "has_backpack": False, "persons": [], "handheld_objects": []}

        result = detections_raw[0]
        if result is None:
            return detections, context

        h_orig, w_orig = frame.shape[:2]
        for det in result.cpu().numpy():
            x1, y1, x2, y2 = (float(det[i]) for i in range(4))
            obj_conf, cls_conf = float(det[4]), float(det[5])
            cls_id = int(det[6])
            conf = obj_conf * cls_conf
            cls_name = COCO_CLASSES[cls_id] if cls_id < len(COCO_CLASSES) else "unknown"

            ix1 = max(0, min(int(x1 / ratio), w_orig))
            iy1 = max(0, min(int(y1 / ratio), h_orig))
            ix2 = max(0, min(int(x2 / ratio), w_orig))
            iy2 = max(0, min(int(y2 / ratio), h_orig))
            bbox = (ix1, iy1, ix2, iy2)

            if cls_name == "person":
                context["person_count"] += 1
                context["persons"].append({"bbox": bbox, "conf": conf})
            elif cls_name in WEAPON_CLASSES:
                if not self.use_coco_weapons:
                    continue  # WeaponDetector riêng xử lý rồi
                label = (
                    f"Hung khí ({cls_name}) [YOLOX]" if cls_name in {"baseball bat", "tennis racket"}
                    else f"Vũ khí ({cls_name}) [YOLOX]"
                )
                detections.append({"behavior": "weapon", "label": label, "confidence": conf, "bbox": bbox})
            elif cls_name in CARRY_CLASSES:
                context["has_backpack"] = True
            elif cls_name in HANDHELD_CLASSES:
                context["handheld_objects"].append({"cls": cls_name, "bbox": bbox, "conf": conf})

        if context["has_backpack"] and context["person_count"] > 0:
            p = context["persons"][0]
            detections.append({
                "behavior": "mask_backpack", "label": "Đeo balo nghi vấn [YOLOX]",
                "confidence": min(0.72, 0.5 + 0.22 * context["person_count"]), "bbox": p["bbox"],
            })

        # Đám đông / xô xát — chỉ dùng evidence mạnh để tránh báo nhầm.
        persons = context["persons"]
        if len(persons) >= 5:
            xs1 = min(p["bbox"][0] for p in persons); ys1 = min(p["bbox"][1] for p in persons)
            xs2 = max(p["bbox"][2] for p in persons); ys2 = max(p["bbox"][3] for p in persons)
            detections.append({
                "behavior": "threat_fight", "label": f"Đám đông ({len(persons)} người) [YOLOX]",
                "confidence": min(0.75, 0.50 + 0.05 * len(persons)), "bbox": (xs1, ys1, xs2, ys2),
            })
        elif len(persons) == 2:
            bA, bB = persons[0]["bbox"], persons[1]["bbox"]
            inter_x1, inter_y1 = max(bA[0], bB[0]), max(bA[1], bB[1])
            inter_x2, inter_y2 = min(bA[2], bB[2]), min(bA[3], bB[3])
            inter_area = max(0, inter_x2 - inter_x1) * max(0, inter_y2 - inter_y1)
            area_a = max(1, (bA[2] - bA[0]) * (bA[3] - bA[1]))
            area_b = max(1, (bB[2] - bB[0]) * (bB[3] - bB[1]))
            iou = inter_area / (area_a + area_b - inter_area)
            if iou > 0.60:
                detections.append({
                    "behavior": "threat_fight", "label": "Xô xát/Âu đả [YOLOX]",
                    "confidence": min(0.78, 0.50 + iou * 0.80),
                    "bbox": (min(bA[0], bB[0]), min(bA[1], bB[1]), max(bA[2], bB[2]), max(bA[3], bB[3])),
                })

        return detections, context

    def run_weapon(self, frame: np.ndarray) -> tuple[list[dict], list[tuple]]:
        """
        Predict qua WeaponDetector riêng.
        Trả về (weapons: list[dict{behavior,label,confidence,bbox}], phone_boxes).
        """
        if self.weapon_detector is None:
            return [], []
        predictions = self.weapon_detector.predict(frame)
        weapons = [
            {
                "behavior": "weapon",
                "label": f"{r['label']} [WeaponModel]",
                "confidence": r["conf"],
                "bbox": r["bbox"],
            }
            for r in predictions if r.get("is_weapon", False)
        ]
        phones = [r["bbox"] for r in predictions if "phone" in r["cls"].lower()]
        return weapons, phones

    def run_pose(self, frame: np.ndarray) -> Optional[list]:
        """
        Chạy PoseLandmarker trên một frame BGR (OpenCV).
        Trả về list 33 `NormalizedLandmark` (mỗi cái có .x/.y/.z/.visibility)
        của người nổi bật nhất, hoặc None nếu không có pose/model.
        """
        if self.pose_landmarker is None:
            return None
        import mediapipe as mp
        rgb = frame[:, :, ::-1]  # BGR -> RGB, tránh phụ thuộc cv2 ở module này
        image = mp.Image(image_format=mp.ImageFormat.SRGB, data=np.ascontiguousarray(rgb))
        try:
            result = self.pose_landmarker.detect(image)
        except Exception as e:
            logger.debug("PoseLandmarker.detect lỗi: %s", e)
            return None
        if not result.pose_landmarks:
            return None
        return result.pose_landmarks[0]

    def classify_audio(self, audio: np.ndarray, sample_rate: int) -> list[dict]:
        """
        Phân loại một đoạn âm thanh mono float32.
        Trả về list dict {"behavior","label","confidence","db_level"}.
        """
        if self._audio_ast_model is not None:
            return self._classify_audio_ast(audio, sample_rate)
        if self._audio_tagger is not None:
            return self._classify_audio_panns(audio)
        return self._classify_audio_librosa(audio, sample_rate)

    def _classify_audio_ast(self, audio: np.ndarray, sr: int) -> list[dict]:
        """Phân loại 1 đoạn âm thanh bằng AST: đổi về 16 kHz, lấy xác suất các nhãn
        AudioSet (tiếng súng, tiếng nổ, la hét...), trả về các sự kiện vượt ngưỡng kèm mức dB.
        """
        import torch

        rms = float(np.sqrt(np.mean(audio ** 2)))
        db_level = float(20 * np.log10(max(rms, 1e-10)))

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

        # class_mapping.json: 8=explosion, 9=gunshot, 11=scream_shout
        gunshot_conf = float(probs[9]) if len(probs) > 9 else 0.0
        explosion_conf = float(probs[8]) if len(probs) > 8 else 0.0
        scream_conf = float(probs[11]) if len(probs) > 11 else 0.0

        detections = []
        if gunshot_conf > 0.20:
            detections.append({"behavior": "gunshot", "label": "Tiếng súng nổ (AST)",
                                "confidence": gunshot_conf, "db_level": db_level})
        elif explosion_conf > 0.25:
            detections.append({"behavior": "gunshot", "label": "Tiếng nổ lớn (AST)",
                                "confidence": explosion_conf, "db_level": db_level})
        if scream_conf > 0.20:
            detections.append({"behavior": "screaming", "label": "Tiếng la hét (AST)",
                                "confidence": scream_conf, "db_level": db_level})
        return detections

    def _classify_audio_panns(self, audio: np.ndarray) -> list[dict]:
        """Phân loại âm thanh bằng PANNs (dự phòng khi không có AST): lấy xác suất lớn
        nhất của nhóm nhãn tiếng súng / kính vỡ / la hét, giữ nhóm nào > 0,15.
        """
        rms = float(np.sqrt(np.mean(audio ** 2)))
        db_level = float(20 * np.log10(max(rms, 1e-10)))
        probs = self._audio_tagger.inference(audio[np.newaxis, :])[0][0]

        gunshot_conf = float(max(probs[i] for i in PANNS_GUNSHOT_IDS))
        glass_conf = float(max(probs[i] for i in PANNS_GLASS_IDS))
        scream_conf = float(max(probs[i] for i in PANNS_SCREAM_IDS))

        detections = []
        if gunshot_conf > 0.15:
            detections.append({"behavior": "gunshot", "label": "Tiếng súng nổ (PANNs)",
                                "confidence": gunshot_conf, "db_level": db_level})
        if glass_conf > 0.15:
            detections.append({"behavior": "glass_break", "label": "Tiếng kính vỡ (PANNs)",
                                "confidence": glass_conf, "db_level": db_level})
        if scream_conf > 0.15:
            detections.append({"behavior": "screaming", "label": "Tiếng la hét (PANNs)",
                                "confidence": scream_conf, "db_level": db_level})
        return detections

    @staticmethod
    def _classify_audio_librosa(audio: np.ndarray, sr: int) -> list[dict]:
        """Fallback cuối: heuristic đặc trưng âm thanh (không model)."""
        try:
            import librosa
        except ImportError:
            return []

        rms = float(np.sqrt(np.mean(audio ** 2)))
        db_level = float(20 * np.log10(max(rms, 1e-10)))
        zcr = float(np.mean(librosa.feature.zero_crossing_rate(audio)))
        centroid = float(np.mean(librosa.feature.spectral_centroid(y=audio, sr=sr)))

        detections = []
        if db_level > -25 and centroid < 4000:
            detections.append({"behavior": "screaming", "label": "Tiếng la hét (librosa)",
                                "confidence": min(0.70, (db_level + 40) / 40), "db_level": db_level})
        if zcr > 0.2 and db_level > -15:
            detections.append({"behavior": "gunshot", "label": "Tiếng súng nổ (librosa)",
                                "confidence": min(0.65, zcr * 2), "db_level": db_level})
        if centroid > 4000 and db_level > -30:
            detections.append({"behavior": "glass_break", "label": "Tiếng kính vỡ (librosa)",
                                "confidence": min(0.60, centroid / 8000), "db_level": db_level})
        return detections

    async def close(self):
        """PoseLandmarker giữ handle TFLite cần đóng rõ ràng; các model còn lại
        chỉ ở RAM/VRAM, tự thu hồi khi tiến trình dừng."""
        if self.pose_landmarker is not None:
            try:
                self.pose_landmarker.close()
            except Exception:
                pass
            self.pose_landmarker = None
