"""Đánh giá lại nhiều trọng số YOLO trên CÙNG các tập test, cùng một cách tính.

- Dự đoán với conf=0.001, iou=0.7, max_det=300 (giống mặc định `val` của Ultralytics).
- Tên lớp của từng mô hình được gộp về 3 lớp chung: gun / knife / blunt_object.
  (gun, handgun, riffle, rifle, pistol -> gun; knife -> knife; blunt_object -> blunt_object;
  các lớp khác như hat, mask, phone, 'weapon' chung chung -> bỏ). Sau khi gộp, NMS lại theo lớp.
- Mô hình OBB: dùng hộp bao thẳng (xyxy) của hộp xoay.
- Ghép dự đoán với nhãn như `match_predictions` của Ultralytics, AP tính bằng
  `ultralytics.utils.metrics.ap_per_class` (nội suy 101 điểm, IoU 0.50:0.95).

Chạy:  python eval_same_test.py <thư_mục_kết_quả>          (cả khung, 2 tập test)
       python eval_same_test.py <thư_mục_kết_quả> tiled    (test web, cả khung + 4 tile 2x2
                                                           chồng 20%, NMS 0.45 — giống web SOS)
"""
import json
import sys
import time
from pathlib import Path

import numpy as np
import torch
import torchvision
from ultralytics import YOLO
from ultralytics.utils.metrics import ap_per_class


TESTS = {
    "public_test": Path(r"C:\Denny\trainCV\weapon-det-aug\test"),
    "web_test": Path(r"C:\Denny\trainCV\web-split\test"),
}
MODELS = [  # (mã, mô tả, đường dẫn, imgsz lúc train)
    ("EXT_threat_v8n", "Tham chiếu ngoài: YOLOv8n Kaggle threat-detection (Gun/knife/grenade/explosion)",
     r"C:\Denny\trainCV\SOS\backend\models\weapon\threat_v8n.pt", 640),
    ("R00_bestDetector", "YOLOv8n 640, fullTrainCrime 6 lớp (best_Detector.pt, web hiện tại)",
     r"C:\Denny\trainCV\SOS\backend\models\weapon\best_Detector.pt", 640),
    ("R0a_v8n640_582", "YOLOv8n 640, train-weapon-00, 5 lớp",
     r"G:\My Drive\weapon-tempo\dataset\vukhi\model\weapon\a_n640\weights\best.pt", 640),
    ("R0b_v8n1280_582", "YOLOv8n 1280, train-weapon-00, 5 lớp",
     r"G:\My Drive\weapon-tempo\dataset\vukhi\model\weapon\b_n1280\weights\best.pt", 1280),
    ("R0c_v8nobb640_tongobb", "YOLOv8n-OBB 640, tong-obb, 10 lớp",
     r"C:\Denny\result-weapon\24-10-2026\a_n640\weights\best.pt", 640),
    ("R1_yolo26s960_50k", "YOLO26s 960, weapon-det-aug ~50k (26/10)",
     r"C:\Denny\result-weapon\50k\runs\E1_20261026_101147\weights\best.pt", 960),
    ("E1_v8m960_80k", "YOLOv8m 960, 80k (E1)",
     r"C:\Denny\result-weapon\80k\E1_yolov8m_960\weights\best.pt", 960),
    ("E2_v8m960_room", "YOLOv8m 960, E1 + fine-tune room (E2 = addon01)",
     r"C:\Denny\trainCV\model\addon01\best.pt", 960),
    ("E3_v8m960_ftroom", "YOLOv8m 960, E1 + fine-tune 79 ảnh phòng đã duyệt x12 (E3, best.pt epoch 9 kéo về 24/12 06:30)",
     r"C:\Denny\trainCV\model\E3_ft_room\weights\best.pt", 960),
]
NAMES = {0: "gun", 1: "knife", 2: "blunt_object"}
GROUP = {"gun": 0, "handgun": 0, "riffle": 0, "rifle": 0, "pistol": 0, "long_gun": 0,
         "knife": 1, "blunt_object": 2}
IOUV = np.linspace(0.5, 0.95, 10)
IMG_EXT = {".jpg", ".jpeg", ".png", ".bmp", ".webp"}


def load_gt(root):
    """Đọc nhãn thật của một tập test định dạng YOLO: mỗi ảnh -> mảng [cls, cx, cy, w, h] (chuẩn hoá 0..1).
    Nhãn OBB (8 toạ độ góc) được đổi thành hộp thẳng bao quanh.
    """
    items = []
    for img in sorted((root / "images").iterdir()):
        if img.suffix.lower() not in IMG_EXT:
            continue
        lab = root / "labels" / (img.stem + ".txt")
        rows = []
        if lab.exists():
            for line in lab.read_text().split("\n"):
                p = line.split()
                if len(p) == 5:
                    rows.append([float(x) for x in p])
                elif len(p) == 9:  # OBB 8 toạ độ -> hộp thẳng
                    xs, ys = [float(x) for x in p[1::2]], [float(y) for y in p[2::2]]
                    rows.append([float(p[0]), (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2,
                                 max(xs) - min(xs), max(ys) - min(ys)])
        items.append((img, np.array(rows, dtype=np.float64).reshape(-1, 5)))
    return items


def box_iou(a, b):
    """Ma trận IoU giữa hai tập box (a: N×4, b: M×4) dạng x1,y1,x2,y2."""
    if len(a) == 0 or len(b) == 0:
        return np.zeros((len(a), len(b)))
    tl = np.maximum(a[:, None, :2], b[None, :, :2])
    br = np.minimum(a[:, None, 2:], b[None, :, 2:])
    inter = np.clip(br - tl, 0, None).prod(2)
    area_a = (a[:, 2:] - a[:, :2]).prod(1)
    area_b = (b[:, 2:] - b[:, :2]).prod(1)
    return inter / (area_a[:, None] + area_b[None, :] - inter + 1e-9)


def match(pred_cls, true_cls, iou):
    """Giống ultralytics BaseValidator.match_predictions (iou: [n_true, n_pred])."""
    correct = np.zeros((len(pred_cls), len(IOUV)), dtype=bool)
    iou = iou * (true_cls[:, None] == pred_cls[None, :])
    for i, t in enumerate(IOUV):
        m = np.array(np.nonzero(iou >= t)).T
        if m.shape[0]:
            if m.shape[0] > 1:
                m = m[iou[m[:, 0], m[:, 1]].argsort()[::-1]]
                m = m[np.unique(m[:, 1], return_index=True)[1]]
                m = m[np.unique(m[:, 0], return_index=True)[1]]
            correct[m[:, 1].astype(int), i] = True
    return correct


def metrics(stats):
    """Tính P, R, AP50, AP50-95 từng lớp bằng ap_per_class của Ultralytics (nội suy 101 điểm),
    rồi mAP50, mAP50-95 (3 lớp) và mAP50 gun+knife.
    """
    tp = np.concatenate(stats["tp"]) if stats["tp"] else np.zeros((0, 10), bool)
    conf = np.concatenate(stats["conf"]) if stats["conf"] else np.zeros(0)
    pcls = np.concatenate(stats["pcls"]) if stats["pcls"] else np.zeros(0)
    tcls = np.concatenate(stats["tcls"]) if stats["tcls"] else np.zeros(0)
    res = {"n_images": stats["n_img"], "n_boxes": {NAMES[c]: int((tcls == c).sum()) for c in NAMES}}
    if len(tcls) == 0:
        return res
    out = ap_per_class(tp, conf, pcls, tcls)
    p, r, ap, ucls = out[2], out[3], out[5], out[6]
    per = {}
    for j, c in enumerate(ucls):
        per[NAMES[int(c)]] = {"P": float(p[j]), "R": float(r[j]),
                              "AP50": float(ap[j, 0]), "AP50_95": float(ap[j].mean())}
    res["per_class"] = per
    res["mAP50"] = float(ap[:, 0].mean())
    res["mAP50_95"] = float(ap.mean())
    res["P"] = float(p.mean())
    res["R"] = float(r.mean())
    gk = [j for j, c in enumerate(ucls) if int(c) in (0, 1)]
    res["mAP50_gun_knife"] = float(ap[gk, 0].mean())
    res["mAP50_95_gun_knife"] = float(ap[gk].mean())
    return res


def make_crops(frame, grid=(2, 2), overlap=0.2, min_side=1280):
    """Giống SOS weapon_detector._make_crops: khung đầy đủ + lưới tile chồng nhau."""
    crops = [(frame, 0, 0)]
    h, w = frame.shape[:2]
    cols, rows = grid
    if max(h, w) < min_side:
        return crops
    tw = int(w / (cols - (cols - 1) * overlap))
    th = int(h / (rows - (rows - 1) * overlap))
    xs = [round(i * (w - tw) / (cols - 1)) for i in range(cols)]
    ys = [round(j * (h - th) / (rows - 1)) for j in range(rows)]
    for y0 in ys:
        for x0 in xs:
            crops.append((frame[y0:y0 + th, x0:x0 + tw], x0, y0))
    return crops


def get_det(r):
    """Lấy box, độ tin cậy, lớp từ kết quả Ultralytics (hỗ trợ cả mô hình OBB: dùng box bao)."""
    det = r.obb if r.obb is not None else r.boxes
    if det is not None and len(det):
        return (det.xyxy.cpu().numpy().astype(np.float64), det.conf.cpu().numpy().astype(np.float64),
                det.cls.cpu().numpy().astype(int))
    return np.zeros((0, 4)), np.zeros(0), np.zeros(0, int)


def predict_tiled(model, src, imgsz, nms_iou=0.45):
    """Dự đoán kiểu hệ thống web: cả khung + 4 mảnh 2×2 chồng nhau 20%, đổi toạ độ về khung gốc,
    gộp bằng NMS IoU 0,45 theo lớp.
    """
    import cv2
    frame = cv2.imread(src)
    crops = make_crops(frame)
    res = model.predict([c[0] for c in crops], imgsz=imgsz, conf=0.001, iou=0.7, max_det=300,
                        half=True, verbose=False, batch=len(crops))
    B, C, L = [], [], []
    for (_, x0, y0), r in zip(crops, res):
        b, c, l = get_det(r)
        B.append(b + [x0, y0, x0, y0]); C.append(c); L.append(l)
    b, c, l = np.concatenate(B), np.concatenate(C), np.concatenate(L)
    if len(l):
        k = torchvision.ops.batched_nms(torch.from_numpy(b), torch.from_numpy(c),
                                        torch.from_numpy(l), nms_iou).numpy()
        b, c, l = b[k], c[k], l[k]
    return frame.shape[:2], b, c, l


def run_model(code, path, imgsz, gt_items, tiled=False):
    """Chạy một mô hình trên cả tập test (conf 0,001, IoU 0,7, FP16), gộp tên lớp của mô hình về
    gun/knife/blunt_object, ghép với nhãn thật theo 10 ngưỡng IoU 0,50..0,95 rồi tính chỉ số.
    """
    model = YOLO(path)
    names = model.names
    mapping = {i: GROUP[n.lower()] for i, n in names.items() if n.lower() in GROUP}
    stats = {"tp": [], "conf": [], "pcls": [], "tcls": [], "n_img": 0}
    paths = [str(p) for p, _ in gt_items]
    gts = {str(p): g for p, g in gt_items}
    for k in range(0, len(paths), 32):
        chunk = paths[k:k + 32]
        if tiled:
            outs = [predict_tiled(model, s, imgsz) for s in chunk]
        else:
            preds = model.predict(chunk, imgsz=imgsz, conf=0.001, iou=0.7, max_det=300,
                                  half=True, verbose=False, batch=16, stream=True)
            outs = ((r.orig_shape, *get_det(r)) for r in preds)
        for src, (shape, xyxy, cf, cl) in zip(chunk, outs):  # đúng thứ tự ảnh đưa vào
            h, w = shape
            keep = np.array([c in mapping for c in cl], dtype=bool)
            xyxy, cf = xyxy[keep], cf[keep]
            cl = np.array([mapping[c] for c in cl[keep]], dtype=int)
            if len(cl):  # NMS lại sau khi gộp lớp (vd gun + handgun trên cùng một vật)
                ki = torchvision.ops.batched_nms(torch.from_numpy(xyxy), torch.from_numpy(cf),
                                                 torch.from_numpy(cl), 0.7).numpy()
                ki = ki[:300]
                xyxy, cf, cl = xyxy[ki], cf[ki], cl[ki]
            g = gts[src]
            tcls = g[:, 0].astype(int)
            tb = np.zeros((len(g), 4))
            if len(g):
                cx, cy, bw, bh = g[:, 1] * w, g[:, 2] * h, g[:, 3] * w, g[:, 4] * h
                tb = np.stack([cx - bw / 2, cy - bh / 2, cx + bw / 2, cy + bh / 2], 1)
            stats["tp"].append(match(cl, tcls, box_iou(tb, xyxy)) if len(cl) else np.zeros((0, 10), bool))
            stats["conf"].append(cf)
            stats["pcls"].append(cl.astype(float))
            stats["tcls"].append(tcls.astype(float))
            stats["n_img"] += 1
    return metrics(stats), {int(i): n for i, n in names.items()}, mapping


def main():
    """Đánh giá mọi mô hình trong MODELS trên các tập TESTS (thêm tham số 'tiled' để chạy chế độ chia mảnh),
    ghi kết quả vào <OUT>/results.json và bảng tóm tắt.
    """
    OUT = Path(sys.argv[1] if len(sys.argv) > 1 else "eval_same_test")
    OUT.mkdir(parents=True, exist_ok=True)
    tiled = len(sys.argv) > 2 and sys.argv[2] == "tiled"
    tests = {"web_test_tiled": TESTS["web_test"]} if tiled else TESTS
    gt = {k: load_gt(v) for k, v in tests.items()}
    all_res = {}
    res_file = OUT / "results.json"
    if res_file.exists():
        all_res = json.loads(res_file.read_text(encoding="utf-8"))
    for code, desc, path, imgsz in MODELS:
        for tname, items in gt.items():
            key = f"{code}|{tname}"
            if key in all_res:
                all_res[key]["desc"] = desc  # cập nhật mô tả nếu đã sửa
                continue
            t0 = time.time()
            m, names, mapping = run_model(code, path, imgsz, items, tiled=tiled)
            m.update({"model": code, "desc": desc, "weights": path, "imgsz": imgsz, "test": tname,
                      "model_names": names, "class_map": {names[k]: NAMES[v] for k, v in mapping.items()},
                      "seconds": round(time.time() - t0, 1)})
            all_res[key] = m
            res_file.write_text(json.dumps(all_res, indent=1, ensure_ascii=False), encoding="utf-8")
            print(f"{key}: mAP50={m.get('mAP50', float('nan')):.3f} mAP50-95={m.get('mAP50_95', float('nan')):.3f} "
                  f"gun+knife mAP50={m.get('mAP50_gun_knife', float('nan')):.3f} ({m['seconds']} s)", flush=True)
    res_file.write_text(json.dumps(all_res, indent=1, ensure_ascii=False), encoding="utf-8")
    print("ALL_DONE", flush=True)


if __name__ == "__main__":
    main()
