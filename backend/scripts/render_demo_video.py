"""
Vẽ video hiển thị cho chế độ demo: box NGƯỜI (YOLOX), SÚNG / DAO / VẬT CÙN (mô hình
vũ khí, cả khung) và khung xương POSE (MediaPipe PoseLandmarker trên từng người).

    python scripts/render_demo_video.py --weights <best.pt> --out <file.mp4> <video_goc>

Video ra ≤ 1280px, cùng fps và số frame với video gốc (để build_demo_replay.py lấy
đúng khung tương ứng làm ảnh cảnh báo).
"""
from __future__ import annotations

import argparse
import asyncio
import os
import subprocess
import sys
import time
from pathlib import Path

import cv2
import numpy as np

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))
os.chdir(BACKEND)

COL = {  # BGR
    "person": (80, 200, 60),
    "gun": (0, 0, 255),
    "knife": (0, 165, 255),
    "blunt_object": (255, 0, 255),
}
SKEL = (255, 255, 0)
JOINT = (0, 255, 255)
# Nối các điểm MediaPipe Pose (bỏ chi tiết mặt cho gọn, giữ mũi-vai)
POSE_EDGES = [
    (11, 12), (11, 13), (13, 15), (12, 14), (14, 16),      # vai, tay
    (11, 23), (12, 24), (23, 24),                            # thân
    (23, 25), (25, 27), (24, 26), (26, 28),                  # chân
    (27, 29), (29, 31), (27, 31), (28, 30), (30, 32), (28, 32),  # bàn chân
    (15, 17), (15, 19), (17, 19), (16, 18), (16, 20), (18, 20),  # bàn tay
    (0, 11), (0, 12),
]
POSE_POINTS = sorted({i for e in POSE_EDGES for i in e})


def label(img, text, x1, y1, color, scale):
    """Vẽ nhãn chữ trắng trên nền màu ngay trên (hoặc dưới, nếu sát mép) góc box."""
    th = max(1, int(round(scale * 2)))
    (tw, tht), base = cv2.getTextSize(text, cv2.FONT_HERSHEY_SIMPLEX, scale, th)
    y = y1 - 4 if y1 - tht - 8 > 0 else y1 + tht + 6
    cv2.rectangle(img, (x1, y - tht - 4), (x1 + tw + 6, y + base - 2), color, -1)
    cv2.putText(img, text, (x1 + 3, y - 2), cv2.FONT_HERSHEY_SIMPLEX, scale, (255, 255, 255), th, cv2.LINE_AA)


def box(img, b, color, text, thick, scale):
    """Vẽ một box kèm nhãn."""
    x1, y1, x2, y2 = map(int, b)
    cv2.rectangle(img, (x1, y1), (x2, y2), color, thick, cv2.LINE_AA)
    label(img, text, x1, y1, color, scale)


async def build_yolox(device: str):
    """Nạp YOLOX-s của backend (phát hiện người) trên GPU."""
    from config import Settings
    from vision.model_registry import ModelRegistry
    yolox = BACKEND / "yolox_s.pth"
    if not yolox.exists():
        yolox = Path(r"C:/Denny/trainCV/SOS/backend/yolox_s.pth")
    s = Settings(_env_file=None, yolox_weights=str(yolox), yolox_device=device,
                 detection_confidence_normal=0.40, enable_weapon=False)
    m = ModelRegistry(s)
    m._load_yolox()
    return m


def build_pose():
    """Tạo MediaPipe PoseLandmarker (33 điểm khớp) chế độ ảnh tĩnh."""
    from mediapipe.tasks.python import BaseOptions
    from mediapipe.tasks.python import vision as mp_vision
    opts = mp_vision.PoseLandmarkerOptions(
        base_options=BaseOptions(model_asset_path=str(next(
            p for p in (BACKEND / "models" / "pose_landmarker_lite.task",
                        Path(r"C:/Denny/trainCV/SOS/backend/models/pose_landmarker_lite.task")) if p.exists()))),
        running_mode=mp_vision.RunningMode.IMAGE, num_poses=1,
        min_pose_detection_confidence=0.35, min_tracking_confidence=0.35)
    return mp_vision.PoseLandmarker.create_from_options(opts)


def draw_pose(img, pose, pb, scale):
    """Chạy pose trên vùng cắt quanh một người (nới 15% để không cụt tay chân) rồi vẽ
    khung xương: nối các điểm khớp đủ rõ (visibility > 0,4) theo POSE_EDGES.
    """
    import mediapipe as mp
    H, W = img.shape[:2]
    x1, y1, x2, y2 = pb
    bw, bh = x2 - x1, y2 - y1
    if bh < 70:
        return
    # mở rộng crop 15% để tay/chân không bị cắt
    cx1, cy1 = int(max(0, x1 - 0.15 * bw)), int(max(0, y1 - 0.08 * bh))
    cx2, cy2 = int(min(W, x2 + 0.15 * bw)), int(min(H, y2 + 0.08 * bh))
    crop = np.ascontiguousarray(img[cy1:cy2, cx1:cx2, ::-1])
    if crop.size == 0:
        return
    res = pose.detect(mp.Image(image_format=mp.ImageFormat.SRGB, data=crop))
    if not res.pose_landmarks:
        return
    lm = res.pose_landmarks[0]
    cw, ch = cx2 - cx1, cy2 - cy1
    pts = {i: (int(cx1 + lm[i].x * cw), int(cy1 + lm[i].y * ch)) for i in POSE_POINTS
           if (lm[i].visibility or 0) > 0.4 and 0 <= lm[i].x <= 1 and 0 <= lm[i].y <= 1}
    th = max(2, int(round(scale * 3)))
    for a, b in POSE_EDGES:
        if a in pts and b in pts:
            cv2.line(img, pts[a], pts[b], SKEL, th, cv2.LINE_AA)
    for p in pts.values():
        cv2.circle(img, p, th + 1, JOINT, -1, cv2.LINE_AA)


async def main():
    """Đọc từng khung video gốc: YOLOX tìm người, mô hình vũ khí tìm súng/dao/vật cùn,
    Pose vẽ khung xương cho từng người; ghi khung đã vẽ sang FFmpeg (H.264).
    """
    ap = argparse.ArgumentParser()
    ap.add_argument("video")
    ap.add_argument("--out", required=True)
    ap.add_argument("--weights", required=True)
    ap.add_argument("--imgsz", type=int, default=960)
    ap.add_argument("--conf", type=float, default=0.40, help="ngưỡng vẽ vũ khí")
    ap.add_argument("--max-w", type=int, default=1280)
    ap.add_argument("--device", default="gpu")
    ap.add_argument("--start", type=int, default=0, help="(thử) bắt đầu từ frame")
    ap.add_argument("--frames", type=int, default=0, help="(thử) chỉ vẽ N frame")
    a = ap.parse_args()

    from ultralytics import YOLO
    m = await build_yolox(a.device)
    wm = YOLO(a.weights)
    pose = build_pose()

    cap = cv2.VideoCapture(a.video)
    fps = cap.get(cv2.CAP_PROP_FPS) or 25
    n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    if a.start:
        cap.set(cv2.CAP_PROP_POS_FRAMES, a.start)
    w, h = int(cap.get(3)), int(cap.get(4))
    s = min(1.0, a.max_w / w)
    sw, sh = int(round(w * s / 2)) * 2, int(round(h * s / 2)) * 2
    scale = sw / 1280 * 0.6
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    ff = subprocess.Popen(
        ["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{sw}x{sh}",
         "-r", f"{fps}", "-i", "-", "-c:v", "libx264", "-preset", "medium", "-crf", "20",
         "-pix_fmt", "yuv420p", "-g", str(int(round(fps * 2))), "-keyint_min", str(int(round(fps * 2))),
         "-sc_threshold", "0", "-movflags", "+faststart", str(out)],
        stdin=subprocess.PIPE)
    t0, i = time.time(), 0
    while True:
        ok, frame = cap.read()
        if not ok or (a.frames and i >= a.frames):
            break
        # Suy luận trên khung gốc (giống web), vẽ trên khung đã thu về ≤ 1280px
        _, ctx = m.run_yolox(frame)
        r = wm.predict(frame, imgsz=a.imgsz, conf=a.conf, half=True, verbose=False)[0]
        img = cv2.resize(frame, (sw, sh), interpolation=cv2.INTER_AREA) if s != 1.0 else frame.copy()
        persons = [[v * s for v in p["bbox"]] for p in ctx.get("persons", [])]
        for pb in persons:
            draw_pose(img, pose, pb, scale / 0.6)
        for p, pb in zip(ctx.get("persons", []), persons):
            box(img, pb, COL["person"], f"person {p['conf']:.2f}", max(2, int(round(scale * 3))), scale)
        for (x1, y1, x2, y2), c, k in zip(r.boxes.xyxy.tolist(), r.boxes.conf.tolist(), r.boxes.cls.tolist()):
            name = r.names[int(k)]
            box(img, [x1 * s, y1 * s, x2 * s, y2 * s], COL.get(name, (0, 0, 255)), f"{name} {c:.2f}",
                max(3, int(round(scale * 4))), scale * 1.15)
        ff.stdin.write(img.tobytes())
        i += 1
        if i % 300 == 0:
            print(f"  {i}/{n} ({time.time() - t0:.0f}s)", flush=True)
    cap.release()
    ff.stdin.close()
    ff.wait()
    print(f"{out.name}: {i} frame, {sw}x{sh}, {fps:.2f} fps, {time.time() - t0:.0f}s", flush=True)


if __name__ == "__main__":
    asyncio.run(main())
