"""
Dựng dữ liệu cho chế độ phát lại demo (vision/demo_replay.py).

Với mỗi camera: chạy ĐÚNG pipeline suy luận của backend (ModelRegistry: YOLOX +
weapon detector, cả khung + tile 2×2 + bước xác minh) trên video GỐC theo nhịp
`--hz`, lưu kết quả thô từng bước (chưa lọc ngưỡng — ngưỡng/xác nhận/chấm điểm
áp lúc phát lại bằng chính CameraWorker._apply_detections), lưu khung gốc ở các
bước có phát hiện (làm ảnh bằng chứng), và mã hoá video hiển thị (đã vẽ bbox sẵn)
thành MP4 có keyframe mỗi 2 giây để HLS copy cắt segment gọn.

Usage (chạy trong thư mục backend, dùng venv của backend):
  python scripts/build_demo_replay.py --out demo \
     --track CAM-C01 <video gốc> <video hiển thị> [--track ...] \
     --weights C:/Denny/trainCV/model/addon01/best.pt --imgsz 960 --hz 5
"""
import argparse
import asyncio
import json
import subprocess
import sys
import time
from pathlib import Path

import cv2
import numpy as np

BACKEND_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND_DIR))

from config import Settings  # noqa: E402
from vision.model_registry import ModelRegistry  # noqa: E402


def jsonable(o):
    """Đổi tuple/numpy trong kết quả phát hiện thành kiểu JSON thường để ghi file."""
    if isinstance(o, dict):
        return {str(k): jsonable(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [jsonable(v) for v in o]
    if isinstance(o, (np.floating,)):
        return round(float(o), 4)
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, float):
        return round(o, 4)
    if isinstance(o, np.ndarray):
        return jsonable(o.tolist())
    return o


YOLOX_WEIGHTS = Path(r"C:/Denny/trainCV/SOS/backend/yolox_s.pth")  # file .pth không nằm trong git


async def build_models(weights: str, imgsz: int, device: str):
    """Nạp ModelRegistry của backend (YOLOX trên GPU + mô hình vũ khí chỉ định) để phân
    tích video giống hệt pipeline web.
    """
    yw = BACKEND_DIR / "yolox_s.pth"
    s = Settings(_env_file=None, yolox_weights=str(yw if yw.exists() else YOLOX_WEIGHTS), yolox_device=device, weapon_device=device, weapon_model_type="ultralytics",
                 weapon_weights=weights, weapon_input_size=[imgsz, imgsz],
                 # Lưu thô ở ngưỡng thấp; ngưỡng thật áp lúc phát lại.
                 detection_confidence_weapon=0.25, detection_confidence_normal=0.40)
    m = ModelRegistry(s)
    loop = asyncio.get_event_loop()
    await loop.run_in_executor(None, m._load_yolox)
    await m._init_weapon_detector(loop)
    return m


def encode_display(src: Path, dst: Path, max_w: int = 1280):
    """Mã hoá video hiển thị cho luồng HLS: ≤ 1280 px, H.264, keyframe mỗi 2 giây
    (khớp độ dài đoạn HLS), không âm thanh.
    """
    cap = cv2.VideoCapture(str(src))
    fps = cap.get(cv2.CAP_PROP_FPS) or 25
    cap.release()
    g = int(round(fps * 2))
    subprocess.run([
        "ffmpeg", "-y", "-loglevel", "error", "-i", str(src), "-an",
        "-vf", f"scale='min({max_w},iw)':-2", "-c:v", "libx264", "-preset", "medium", "-crf", "21",
        "-pix_fmt", "yuv420p", "-g", str(g), "-keyint_min", str(g), "-sc_threshold", "0",
        "-movflags", "+faststart", str(dst),
    ], check=True)


def scale_boxes(o, s: float):
    """Nhân toạ độ các khoá bbox/person_bbox (trong list/dict lồng nhau) với s."""
    if isinstance(o, dict):
        return {k: (tuple(v * s for v in o[k]) if k in ("bbox", "person_bbox") and o[k] is not None
                    else scale_boxes(o[k], s)) for k in o}
    if isinstance(o, list):
        return [scale_boxes(v, s) for v in o]
    return o


def preview_weapons(pm: dict, frame) -> list[dict]:
    """Phát hiện vũ khí giống hệt cách video preview được vẽ: cả khung, không chia
    tile, cùng imgsz/conf — để khung nào gây cảnh báo thì video hiển thị có box ở đó."""
    from vision.weapon_detector import is_weapon_class, weapon_label_vi
    r = pm["yolo"].predict(frame, imgsz=pm["imgsz"], conf=pm["conf"], half=True, verbose=False)[0]
    out = []
    for (x1, y1, x2, y2), c, k in zip(r.boxes.xyxy.tolist(), r.boxes.conf.tolist(), r.boxes.cls.tolist()):
        name = r.names[int(k)]
        if is_weapon_class(name):
            out.append({"behavior": "weapon", "label": f"{weapon_label_vi(name)} [WeaponModel]",
                        "confidence": round(float(c), 4), "bbox": (int(x1), int(y1), int(x2), int(y2))})
    return out


def analyse(m: ModelRegistry, cam: str, video: Path, display: Path, out: Path, hz: float,
            max_w: int = 1280, preview_model: dict | None = None) -> dict:
    """Phân tích một video gốc: cứ ~1/hz giây lấy một khung, chạy YOLOX + mô hình vũ khí,
    thu về ≤ 1280 px (thu cả toạ độ box), lưu khung của video hiển thị ở bước có vũ khí.
    Trả về dòng thời gian {duration, fps, frame_w, frame_h, steps: [...]}.
    """
    cap = cv2.VideoCapture(str(video))
    dcap = cv2.VideoCapture(str(display))  # video hiển thị (đã vẽ bbox), cùng số frame với video gốc
    fps = cap.get(cv2.CAP_PROP_FPS) or 25
    n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    w, h = int(cap.get(3)), int(cap.get(4))
    step = max(1, int(round(fps / hz)))
    s = min(1.0, max_w / w)
    sw, sh = int(round(w * s / 2)) * 2, int(round(h * s / 2)) * 2
    fdir = out / "frames" / cam
    fdir.mkdir(parents=True, exist_ok=True)
    steps, i, t0, n_w = [], 0, time.time(), 0
    while True:
        ok, frame = cap.read()
        if not ok:
            break
        dok, dframe = dcap.read()
        if i % step == 0:
            obj_dets, context = m.run_yolox(frame)
            if preview_model is not None:
                weapon_dets, phone_boxes = preview_weapons(preview_model, frame), []
            else:
                weapon_dets, phone_boxes = m.run_weapon(frame)
            rel = None
            if s != 1.0:  # khung bằng chứng ≤ 1280px: thu nhỏ ảnh và toạ độ cùng tỉ lệ
                frame = cv2.resize(frame, (sw, sh), interpolation=cv2.INTER_AREA)
                obj_dets, context, weapon_dets = scale_boxes(obj_dets, s), scale_boxes(context, s), scale_boxes(weapon_dets, s)
                phone_boxes = [tuple(v * s for v in b) for b in phone_boxes]
            if weapon_dets or obj_dets:
                rel = f"frames/{cam}/f{i:06d}.jpg"
                cv2.imwrite(str(out / rel), frame, [cv2.IMWRITE_JPEG_QUALITY, 88])
            drel = None
            if weapon_dets and dok:
                # Ảnh cảnh báo lấy từ CHÍNH video hiển thị ở cùng frame (bbox đã vẽ sẵn trong video).
                if dframe.shape[1] != sw:
                    dframe = cv2.resize(dframe, (sw, sh), interpolation=cv2.INTER_AREA)
                drel = f"frames/{cam}/d{i:06d}.jpg"
                cv2.imwrite(str(out / drel), dframe, [cv2.IMWRITE_JPEG_QUALITY, 90])
            n_w += bool(weapon_dets)
            steps.append(jsonable({"t": i / fps, "frame_idx": i, "frame": rel, "display_frame": drel,
                                   "obj_dets": obj_dets,
                                   "context": context, "weapon_dets": weapon_dets,
                                   "phone_boxes": phone_boxes}))
        i += 1
    cap.release()
    dcap.release()
    print(f"{cam}: {len(steps)} bước ({step} frame/bước), {n_w} bước có vũ khí, {time.time() - t0:.0f}s", flush=True)
    return {"duration": n / fps, "fps": fps, "frame_w": sw, "frame_h": sh, "source": video.name,
            "analysis_step_frames": step, "steps": steps}


def alert_clusters(pm: dict, cam: str, video: Path, display: Path, out: Path, tl: dict,
                   gap_s: float = 3.0, pad_s: float = 1.5, spacing_s: float = 0.5, want: int = 3,
                   pick_conf: float = 0.40) -> list[dict]:
    """Ảnh cảnh báo chọn sẵn: chia các bước có vũ khí thành đoạn (cách nhau ≤ gap_s),
    quét TỪNG khung trong mỗi đoạn (± pad_s), chọn `want` khung có vũ khí tin cậy cao
    nhất (cách nhau ≥ spacing_s) và lưu khung tương ứng của video hiển thị."""
    fps, sw, sh = tl["fps"], tl["frame_w"], tl["frame_h"]
    hits = [st["t"] for st in tl["steps"] if st["weapon_dets"]]
    groups = []
    for t in hits:
        if groups and t - groups[-1][1] <= gap_s:
            groups[-1][1] = t
        else:
            groups.append([t, t])
    cap, dcap = cv2.VideoCapture(str(video)), cv2.VideoCapture(str(display))
    clusters = []
    for t0, t1 in groups:
        f0, f1 = max(0, int((t0 - pad_s) * fps)), int((t1 + pad_s) * fps)
        cap.set(cv2.CAP_PROP_POS_FRAMES, f0)
        dcap.set(cv2.CAP_PROP_POS_FRAMES, f0)
        cand = []
        for i in range(f0, f1 + 1):
            ok, frame = cap.read()
            dok, dframe = dcap.read()
            if not (ok and dok):
                break
            # ngưỡng chọn ảnh = ngưỡng vẽ box vũ khí trong video hiển thị (render_demo_video --conf 0.40)
            dets = preview_weapons(dict(pm, conf=pick_conf), frame)
            if dets:
                cand.append((max(d["confidence"] for d in dets), i, dframe))
        cand.sort(key=lambda c: -c[0])
        picks = []
        for conf, i, dframe in cand:
            if all(abs(i - p[1]) >= spacing_s * fps for p in picks):
                picks.append((conf, i, dframe))
            if len(picks) >= want:
                break
        if not picks:
            continue
        picks = [picks[0]] + sorted(picks[1:], key=lambda p: p[1])
        frames = []
        for conf, i, dframe in picks:
            if dframe.shape[1] != sw:
                dframe = cv2.resize(dframe, (sw, sh), interpolation=cv2.INTER_AREA)
            rel = f"frames/{cam}/a{i:06d}.jpg"
            cv2.imwrite(str(out / rel), dframe, [cv2.IMWRITE_JPEG_QUALITY, 92])
            frames.append({"frame": rel, "t": i / fps, "confidence": round(conf, 3)})
        clusters.append({"t0": t0, "t1": t1, "frames": frames})
    cap.release()
    dcap.release()
    print(f"{cam}: {len(clusters)} đoạn có vũ khí, ảnh/đoạn = {[len(c['frames']) for c in clusters]}", flush=True)
    return clusters


async def main():
    """Đọc tham số, nạp model, phân tích từng camera (--track CAM VIDEO_GOC VIDEO_HIEN_THI),
    ghi demo/CAM.json + video + khung ảnh, cuối cùng ghi demo/replay.json.
    """
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="demo")
    ap.add_argument("--track", nargs=3, action="append", metavar=("CAM", "ORIGINAL", "DISPLAY"), required=True)
    ap.add_argument("--weights", required=True)
    ap.add_argument("--imgsz", type=int, default=960)
    ap.add_argument("--hz", type=float, default=5.0)
    ap.add_argument("--device", default="gpu")
    ap.add_argument("--weapon-source", choices=["pipeline", "preview"], default="preview",
                    help="preview: vũ khí lấy từ predict cả khung giống video preview (khớp box hiển thị)")
    ap.add_argument("--preview-conf", type=float, default=0.25)
    a = ap.parse_args()
    out = Path(a.out)
    if not out.is_absolute():
        out = BACKEND_DIR / out
    out.mkdir(parents=True, exist_ok=True)
    m = await build_models(a.weights, a.imgsz, a.device)
    pm = None
    if a.weapon_source == "preview":
        from ultralytics import YOLO
        pm = {"yolo": YOLO(a.weights), "imgsz": a.imgsz, "conf": a.preview_conf}
    cfg_path = out / "replay.json"
    cfg = json.loads(cfg_path.read_text(encoding="utf-8")) if cfg_path.exists() else {"tracks": {}}
    for cam, original, display in a.track:
        tl = analyse(m, cam, Path(original), Path(display), out, a.hz, preview_model=pm)
        if pm is not None:
            tl["alert_clusters"] = alert_clusters(pm, cam, Path(original), Path(display), out, tl)
        tl.update({"weights": Path(a.weights).name, "imgsz": a.imgsz, "display": Path(display).name,
                   "built": time.strftime("%Y-%m-%d %H:%M:%S")})
        (out / f"{cam}.json").write_text(json.dumps(tl, ensure_ascii=False), encoding="utf-8")
        encode_display(Path(display), out / f"{cam}.mp4")
        cfg["tracks"][cam] = {"video": f"{out.name}/{cam}.mp4", "timeline": f"{out.name}/{cam}.json"}
    cfg_path.write_text(json.dumps(cfg, ensure_ascii=False, indent=1), encoding="utf-8")
    print("ghi", cfg_path)


if __name__ == "__main__":
    asyncio.run(main())
