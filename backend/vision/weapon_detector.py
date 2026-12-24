"""
Weapon Detector — Model riêng cho phát hiện súng / dao / vũ khí

Tách khỏi pipeline YOLOX-COCO chính: model được load riêng (ModelRegistry nạp
một lần, dùng chung cho mọi camera), predict riêng theo từng frame.

Hỗ trợ 2 loại model (chọn qua config `weapon_model_type`):
  - "yolox"       : YOLOX tự train trên dataset vũ khí
                    • .pth (PyTorch) — cần `weapon_model_name` (yolox-nano/tiny/s/m...)
                    • .onnx          — export bằng tools/export_onnx.py của YOLOX
  - "ultralytics" : YOLOv5u/v8/v11 (.pt / .onnx) — phổ biến với các
                    dataset vũ khí công khai (Roboflow, Kaggle...).
                    Cần: pip install ultralytics

Tất cả kết quả trả về đều có is_weapon=True cho vũ khí để ModelRegistry/
CameraWorker giữ nguyên logic chấm điểm.
"""
import logging
import os
from typing import Optional

import numpy as np

logger = logging.getLogger(__name__)

# Từ khoá → nhãn tiếng Việt (so khớp theo chuỗi con, không phân biệt hoa thường)
_GUN_KEYWORDS = ("gun", "pistol", "rifle", "handgun", "long_gun", "firearm", "revolver", "shotgun", "weapon")
_KNIFE_KEYWORDS = ("knife", "dao", "blade", "machete", "dagger", "sword")


def is_weapon_class(cls_name: str) -> bool:
    """Kiểm tra class có phải là vũ khí (súng/dao) hay không."""
    n = cls_name.lower()
    return any(k in n for k in _GUN_KEYWORDS) or any(k in n for k in _KNIFE_KEYWORDS)


def weapon_label_vi(cls_name: str) -> str:
    """Map tên class của model sang nhãn hiển thị tiếng Việt."""
    n = cls_name.lower()
    if n == "weapon":
        return "Vũ khí (weapon)"
    if any(k in n for k in _GUN_KEYWORDS):
        return f"Súng ({cls_name})"
    if any(k in n for k in _KNIFE_KEYWORDS):
        return f"Dao ({cls_name})"
    if "phone" in n:
        return "Điện thoại (phone)"
    if "backpack" in n:
        return "Ba lô (backpack)"
    if "person" in n:
        return "Người (person)"
    return f"Vật thể ({cls_name})"


class WeaponDetector:
    """Detector vũ khí độc lập (model + predict riêng)."""

    def __init__(self, config):
        """Đọc cấu hình mô hình vũ khí: loại (ultralytics/yolox), file trọng số, tên lớp,
        ngưỡng conf/NMS, kích thước đầu vào, thiết bị (GPU/CPU), cách chia mảnh (tile)
        và ngưỡng bước xác minh lại (verify).
        """
        self.config = config
        self.model_type: str = getattr(config, "weapon_model_type", "yolox").lower()
        self.weights: str = getattr(config, "weapon_weights", "weapon_yolox_s.pth")
        self.class_names: list[str] = list(getattr(config, "weapon_class_names", ["gun", "knife"]))
        self.conf_thr: float = float(getattr(config, "weapon_conf_threshold", 0.25))
        self.nms_thr: float = float(getattr(config, "weapon_nms_threshold", 0.45))
        self.input_size: tuple = tuple(getattr(config, "weapon_input_size", [640, 640]))
        dev = getattr(config, "weapon_device", "") or getattr(config, "yolox_device", "cpu")
        self.device_pref: str = dev.lower()
        # Tiled inference: high-res camera frames (e.g. 2880x1620) shrunk to 640 make
        # guns/knives only a few pixels wide → also run on overlapping tiles.
        self.tile_grid: tuple = tuple(getattr(config, "weapon_tile_grid", [2, 2]))
        self.tile_overlap: float = float(getattr(config, "weapon_tile_overlap", 0.2))
        self.tile_min_side: int = int(getattr(config, "weapon_tile_min_side", 1280))
        # Second pass: re-run the model on an enlarged crop around each weapon candidate.
        # Removes background false positives (chair/table legs, OSD text...). 0 = off.
        self.verify_conf: float = float(getattr(config, "weapon_verify_conf", 0.5))

        self.loaded = False
        # YOLOX state
        self._exp = None
        self._model = None
        self._session = None
        self._backend = "pt"
        self._device = "cpu"
        # Ultralytics state
        self._ul_model = None

    # =========================================================================
    # LOAD
    # =========================================================================

    def load(self):
        """Synchronous load (gọi qua run_in_executor)."""
        if not os.path.exists(self.weights):
            alt_path = os.path.join(os.path.dirname(__file__), self.weights)
            if os.path.exists(alt_path):
                self.weights = alt_path
            else:
                raise FileNotFoundError(
                    f"Weapon model not found: '{self.weights}' (also tried '{alt_path}'). "
                    f"Đặt file model vào đường dẫn này hoặc cấu hình WEAPON_WEIGHTS trong .env"
                )

        if self.model_type == "ultralytics":
            self._load_ultralytics()
        elif self.model_type == "yolox":
            self._load_yolox()
        else:
            raise ValueError(f"Unknown weapon_model_type: {self.model_type} (use 'yolox' or 'ultralytics')")

        self.loaded = True

    def _load_yolox(self):
        """Nạp mô hình vũ khí dạng YOLOX: file .onnx (onnxruntime, GPU nếu có) hoặc .pth
        (PyTorch, dựng mạng từ exp của YOLOX rồi nạp trọng số).
        """
        import torch
        from yolox.exp import get_exp

        if not self.class_names:
            raise ValueError("weapon_class_names must be set for YOLOX weapon model")

        self._backend = "onnx" if self.weights.lower().endswith(".onnx") else "pt"

        if self._backend == "onnx":
            import onnxruntime as ort
            providers = (
                ["CUDAExecutionProvider", "CPUExecutionProvider"]
                if self.device_pref == "gpu" else ["CPUExecutionProvider"]
            )
            self._session = ort.InferenceSession(self.weights, providers=providers)
            # Lấy input size cố định từ model ONNX nếu có
            shape = self._session.get_inputs()[0].shape  # [1, 3, H, W]
            if len(shape) == 4 and isinstance(shape[2], int) and isinstance(shape[3], int):
                self.input_size = (shape[2], shape[3])
            dummy = np.zeros((1, 3, *self.input_size), dtype=np.float32)
            self._session.run(None, {self._session.get_inputs()[0].name: dummy})
            return

        model_name = getattr(self.config, "weapon_model_name", "yolox-s")
        self._exp = get_exp(None, model_name)
        self._exp.num_classes = len(self.class_names)
        self._exp.test_size = self.input_size

        model = self._exp.get_model()
        model.eval()
        ckpt = torch.load(self.weights, map_location="cpu")
        model.load_state_dict(ckpt["model"] if "model" in ckpt else ckpt)

        if self.device_pref == "gpu" and torch.cuda.is_available():
            model.cuda()
            self._device = "cuda"
        else:
            self._device = "cpu"

        dummy = torch.zeros((1, 3, *self.input_size), dtype=torch.float32)
        if self._device == "cuda":
            dummy = dummy.cuda()
        with torch.no_grad():
            model(dummy)
        self._model = model

    def _load_ultralytics(self):
        """Nạp mô hình Ultralytics YOLO (.pt), lấy tên lớp từ chính model và chạy thử
        một ảnh đen (warm-up) để lần suy luận đầu không bị chậm.
        """
        try:
            from ultralytics import YOLO
        except ImportError as e:
            raise ImportError("weapon_model_type='ultralytics' requires: pip install ultralytics") from e

        self._ul_model = YOLO(self.weights)
        names = getattr(self._ul_model, "names", None)
        if names:
            # Ưu tiên tên class trong model
            self.class_names = [names[i] for i in sorted(names)] if isinstance(names, dict) else list(names)
        self._device = "cuda:0" if self.device_pref == "gpu" else "cpu"
        # Warm-up
        self._ul_model.predict(
            np.zeros((*self.input_size, 3), dtype=np.uint8),
            imgsz=list(self.input_size), device=self._device, verbose=False,
        )

    # =========================================================================
    # PREDICT
    # =========================================================================

    def predict(self, frame: np.ndarray) -> list[dict]:
        """
        Phát hiện vũ khí trên 1 khung BGR, gồm 3 bước:
          1. Chia mảnh (tiled inference): chạy trên cả khung + các mảnh 2×2 chồng nhau 20%
             (camera 2880×1620 thu về 960 px thì súng/dao chỉ còn vài pixel, mảnh giúp vật nhỏ rõ hơn).
          2. Đổi toạ độ từng mảnh về khung gốc rồi gộp bằng NMS theo lớp (_merge).
          3. Xác minh lại (verify): cắt vùng quanh mỗi box vũ khí, chạy model lần nữa, chỉ giữ
             box mà ảnh phóng to vẫn thấy vũ khí -> giảm báo nhầm chân ghế, chữ OSD...
        Trả về: [{"cls", "label", "conf", "bbox": (x1,y1,x2,y2), "is_weapon"}]
        """
        if not self.loaded:
            return []
        crops = self._make_crops(frame)
        if self.model_type == "ultralytics":
            per_crop = self._predict_ultralytics_batch([c for c, _, _ in crops])
        else:
            per_crop = [self._predict_yolox(c) for c, _, _ in crops]

        results = []
        for (_, x0, y0), dets in zip(crops, per_crop):
            for r in dets:
                x1, y1, x2, y2 = r["bbox"]
                results.append({**r, "bbox": (x1 + x0, y1 + y0, x2 + x0, y2 + y0)})
        if len(crops) > 1:
            results = self._merge(results)
        if self.verify_conf > 0 and self.model_type == "ultralytics":
            results = self._verify_weapons(frame, results)
        return results

    def _verify_weapons(self, frame: np.ndarray, results: list[dict]) -> list[dict]:
        """
        Bước xác minh: cắt vùng gấp ~3 lần box (tối thiểu 256 px) từ khung gốc độ phân giải cao,
        chạy model lần nữa; chỉ giữ vũ khí nếu ảnh cận cảnh vẫn thấy vũ khí chồng lên box cũ
        (IoU-theo-box ≥ 0,3, conf ≥ verify_conf). Độ tin cậy mới thay cho độ tin cậy lần đầu.
        """
        weapons = [r for r in results if r["is_weapon"]]
        if not weapons:
            return results
        H, W = frame.shape[:2]
        crops, offsets = [], []
        for r in weapons:
            x1, y1, x2, y2 = r["bbox"]
            cx, cy = (x1 + x2) / 2, (y1 + y2) / 2
            side = max(256, 3 * max(x2 - x1, y2 - y1))
            a, b = int(max(0, cx - side / 2)), int(max(0, cy - side / 2))
            c, d = int(min(W, cx + side / 2)), int(min(H, cy + side / 2))
            crops.append(frame[b:d, a:c])
            offsets.append((a, b))

        kept = [r for r in results if not r["is_weapon"]]
        for r, (a, b), dets in zip(weapons, offsets, self._predict_ultralytics_batch(crops)):
            x1, y1, x2, y2 = r["bbox"]
            area = max(1, (x2 - x1) * (y2 - y1))
            best = 0.0
            for v in dets:
                if not v["is_weapon"]:
                    continue
                p1, q1, p2, q2 = v["bbox"]
                ix = max(0, min(p2 + a, x2) - max(p1 + a, x1))
                iy = max(0, min(q2 + b, y2) - max(q1 + b, y1))
                if ix * iy / area >= 0.3:
                    best = max(best, v["conf"])
            if best >= self.verify_conf:
                kept.append({**r, "conf": best})
        return kept

    def _make_crops(self, frame: np.ndarray) -> list[tuple]:
        """Tạo danh sách ảnh để suy luận: cả khung + các mảnh lưới (mặc định 2×2) chồng nhau
        tile_overlap; mỗi phần tử là (ảnh, x_offset, y_offset). Khung nhỏ hơn tile_min_side thì không chia."""
        crops = [(frame, 0, 0)]
        h, w = frame.shape[:2]
        cols, rows = self.tile_grid
        if max(h, w) < self.tile_min_side or cols * rows <= 1:
            return crops
        tw = int(w / (cols - (cols - 1) * self.tile_overlap)) if cols > 1 else w
        th = int(h / (rows - (rows - 1) * self.tile_overlap)) if rows > 1 else h
        xs = [round(i * (w - tw) / (cols - 1)) for i in range(cols)] if cols > 1 else [0]
        ys = [round(j * (h - th) / (rows - 1)) for j in range(rows)] if rows > 1 else [0]
        for y0 in ys:
            for x0 in xs:
                crops.append((frame[y0:y0 + th, x0:x0 + tw], x0, y0))
        return crops

    def _merge(self, results: list[dict]) -> list[dict]:
        """Gộp box của cả khung và các mảnh (các mảnh chồng nhau nên một vật có thể bị phát hiện
        nhiều lần) bằng NMS theo từng lớp (torchvision batched_nms)."""
        if not results:
            return results
        import torch
        from torchvision.ops import batched_nms

        names = sorted({r["cls"] for r in results})
        boxes = torch.tensor([r["bbox"] for r in results], dtype=torch.float32)
        scores = torch.tensor([r["conf"] for r in results], dtype=torch.float32)
        idxs = torch.tensor([names.index(r["cls"]) for r in results])
        keep = batched_nms(boxes, scores, idxs, self.nms_thr).tolist()
        return [results[i] for i in keep]

    def _predict_yolox(self, frame: np.ndarray) -> list[dict]:
        """Suy luận YOLOX trên một ảnh: tiền xử lý (resize giữ tỉ lệ + pad), chạy model,
        giải mã lưới (ONNX), NMS, đổi toạ độ về khung gốc, gắn nhãn tiếng Việt.
        """
        import torch
        from yolox.data.data_augment import preproc as yolox_preproc
        from yolox.utils import postprocess, demo_postprocess

        h_orig, w_orig = frame.shape[:2]
        img_chw, ratio = yolox_preproc(frame, self.input_size)
        ratio = float(ratio)

        if self._backend == "onnx":
            inp = np.expand_dims(img_chw, 0).astype(np.float32)
            out = self._session.run(None, {self._session.get_inputs()[0].name: inp})[0]
            # Export mặc định của YOLOX (không --decode_in_inference) → cần decode grid
            if getattr(self.config, "weapon_onnx_decode", True):
                out = demo_postprocess(out, self.input_size)
            outputs = torch.from_numpy(out)
        else:
            t = torch.from_numpy(img_chw).unsqueeze(0).float()
            if self._device == "cuda":
                t = t.cuda()
            with torch.no_grad():
                outputs = self._model(t)

        res = postprocess(
            outputs,
            num_classes=len(self.class_names),
            conf_thre=self.conf_thr,
            nms_thre=self.nms_thr,
            class_agnostic=True,
        )[0]
        if res is None:
            return []

        results = []
        for det in res.cpu().numpy():
            cls_id = int(det[6])
            conf = float(det[4]) * float(det[5])
            cls_name = self.class_names[cls_id] if cls_id < len(self.class_names) else f"cls{cls_id}"
            bbox = (
                max(0, min(int(det[0] / ratio), w_orig)),
                max(0, min(int(det[1] / ratio), h_orig)),
                max(0, min(int(det[2] / ratio), w_orig)),
                max(0, min(int(det[3] / ratio), h_orig)),
            )
            results.append({
                "cls": cls_name,
                "label": weapon_label_vi(cls_name),
                "conf": conf,
                "bbox": bbox,
                "is_weapon": is_weapon_class(cls_name),
            })
        return results

    def _predict_ultralytics_batch(self, images: list[np.ndarray]) -> list[list[dict]]:
        """Chạy Ultralytics một lần cho cả lô ảnh (cả khung + các mảnh) để tận dụng GPU, trả về box theo từng ảnh."""
        batch = self._ul_model.predict(
            images,
            conf=self.conf_thr,
            iou=self.nms_thr,
            imgsz=list(self.input_size),
            device=self._device,
            verbose=False,
        )
        out = []
        for r in batch:
            results = []
            if r.boxes is not None:
                xyxy = r.boxes.xyxy.cpu().numpy()
                confs = r.boxes.conf.cpu().numpy()
                clss = r.boxes.cls.cpu().numpy().astype(int)
                for (x1, y1, x2, y2), conf, cls_id in zip(xyxy, confs, clss):
                    cls_name = self.class_names[cls_id] if cls_id < len(self.class_names) else f"cls{cls_id}"
                    results.append({
                        "cls": cls_name,
                        "label": weapon_label_vi(cls_name),
                        "conf": float(conf),
                        "bbox": (int(x1), int(y1), int(x2), int(y2)),
                        "is_weapon": is_weapon_class(cls_name),
                    })
            out.append(results)
        return out

    def describe(self) -> str:
        """Mô tả ngắn cấu hình mô hình đang dùng (in ra log khi khởi động)."""
        tiles = f"tiles={self.tile_grid[0]}x{self.tile_grid[1]}+full" if self.tile_grid[0] * self.tile_grid[1] > 1 else "full-frame"
        if self.verify_conf > 0 and self.model_type == "ultralytics":
            tiles += f" | verify>={self.verify_conf:g}"
        if self.model_type == "ultralytics":
            return f"ultralytics | {os.path.basename(self.weights)} | {tiles} | classes={self.class_names}"
        return (
            f"yolox-{self._backend} | {os.path.basename(self.weights)} | "
            f"input={self.input_size} | classes={self.class_names}"
        )
