#!/usr/bin/env python3
"""Huấn luyện lại một lần train của dự án SOSAlert từ file cấu hình trong configs/.

Mỗi file configs/*.yaml được sinh từ args.yaml thật của lần train đó (bản gốc nằm trong
configs/original_args/), chỉ thay đường dẫn server bằng đường dẫn tương đối.

Ví dụ:
  python train.py configs/R4_E1_yolov8m_960.yaml --data-root D:/weapon-det-aug
  python train.py configs/R6_E3_ft_room.yaml --data-root D:/weapon-det-aug --model D:/E1_best.pt
  python train.py configs/R4_E1_yolov8m_960.yaml --data-root D:/weapon-det-aug --device 0 --batch 16
  python train.py configs/R3_yolo26s_960.yaml --data-root D:/weapon-det-aug --smoke   # 1 epoch, 1% dữ liệu
  python train.py configs/R5_E2_room_ft.yaml --data-root D:/weapon-det-aug --dry-run  # chỉ in cấu hình
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
for _s in (sys.stdout, sys.stderr):  # console Windows (cp1252) không in được tiếng Việt
    if hasattr(_s, "reconfigure"):
        _s.reconfigure(encoding="utf-8", errors="replace")


def load_config(path: Path) -> dict:
    """Đọc file cấu hình một lần train (configs/*.yaml) và kiểm tra đủ các khoá name/model/data/train."""
    cfg = yaml.safe_load(path.read_text(encoding="utf-8"))
    for k in ("name", "model", "data", "train"):
        if k not in cfg:
            sys.exit(f"{path}: thiếu khoá '{k}'")
    return cfg


def runtime_data_yaml(data_tpl: Path, data_root: Path, out_dir: Path) -> Path:
    """Ghi bản data yaml có 'path' tuyệt đối để Ultralytics không tìm dataset ở datasets_dir mặc định."""
    d = yaml.safe_load(data_tpl.read_text(encoding="utf-8"))
    d["path"] = str(data_root.resolve())
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / data_tpl.name
    out.write_text(yaml.safe_dump(d, sort_keys=False, allow_unicode=True), encoding="utf-8")
    return out


def check_data(d: dict, root: Path):
    """Báo các đường dẫn train/val trong data yaml chưa có trong --data-root (chỉ cảnh báo, không dừng)."""
    missing = []
    for split in ("train", "val"):
        items = d.get(split)
        for it in items if isinstance(items, list) else [items]:
            if it and not (root / it).exists():
                missing.append(str(root / it))
    if missing:
        print("CẢNH BÁO: chưa thấy các đường dẫn dữ liệu sau:\n  " + "\n  ".join(missing))
    return not missing


def main():
    """Đọc tham số dòng lệnh, ghép cấu hình gốc với các tham số ghi đè (GPU, batch, epoch...),
    in cấu hình sẽ dùng, rồi gọi YOLO(model).train(**tham_số) của Ultralytics.
    """
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("config", help="configs/<lần train>.yaml")
    ap.add_argument("--data-root", required=True, help="thư mục dataset (chứa train/ val/ test/ và các file .txt)")
    ap.add_argument("--model", help="ghi đè trọng số khởi tạo (vd. đường dẫn best.pt của E1 cho R5/R6)")
    ap.add_argument("--device", help="ghi đè GPU: '0', '0,1,2', 'cpu'")
    ap.add_argument("--batch", type=int, help="ghi đè batch (khi GPU ít VRAM hơn máy gốc)")
    ap.add_argument("--workers", type=int)
    ap.add_argument("--epochs", type=int)
    ap.add_argument("--project", default=str(HERE / "runs"))
    ap.add_argument("--smoke", action="store_true", help="1 epoch trên 1%% dữ liệu để kiểm tra pipeline")
    ap.add_argument("--resume", action="store_true", help="chạy tiếp từ runs/<name>/weights/last.pt")
    ap.add_argument("--dry-run", action="store_true", help="chỉ in cấu hình sẽ dùng, không train")
    a = ap.parse_args()

    cfg_path = Path(a.config)
    if not cfg_path.is_absolute():
        cfg_path = (Path.cwd() / cfg_path) if (Path.cwd() / cfg_path).exists() else HERE / cfg_path
    cfg = load_config(cfg_path)
    data_root = Path(a.data_root)
    project = Path(a.project)
    name = cfg["name"] + ("_smoke" if a.smoke else "")

    data_tpl = HERE / cfg["data"]
    data_yaml = runtime_data_yaml(data_tpl, data_root, project / "_yaml")
    check_data(yaml.safe_load(data_yaml.read_text(encoding="utf-8")), data_root)

    model = a.model or cfg["model"]
    if not Path(model).exists() and (HERE / model).exists():
        model = str(HERE / model)
    # yolov8n.pt / yolov8m.pt / yolo26s.pt (tên trần) được Ultralytics tự tải; đường dẫn thì phải có thật
    if ("/" in model or "\\" in model) and not Path(model).exists() and not a.dry_run:
        sys.exit(f"không thấy trọng số khởi tạo: {model}  (R5/R6 cần best.pt của E1: truyền --model <đường dẫn>)")

    # khoá null trong args.yaml gốc (vd. max_det/iou của E3) = dùng mặc định của Ultralytics
    tr = {k: v for k, v in cfg["train"].items() if v is not None or k == "freeze"}
    for k in ("device", "batch", "workers", "epochs"):
        v = getattr(a, k)
        if v is not None:
            tr[k] = v
    if a.smoke:
        tr.update(epochs=1, fraction=0.01, plots=False)
    tr.update(data=str(data_yaml), project=str(project), name=name, exist_ok=a.smoke)

    print(f"Cấu hình : {cfg_path.name}  (Ultralytics lúc train gốc: {cfg.get('ultralytics_goc')})")
    print(f"Model    : {model}")
    print(f"Dữ liệu  : {data_yaml}  (root {data_root})")
    print("Tham số  :", json.dumps(tr, ensure_ascii=False))
    if a.dry_run:
        return

    os.environ.setdefault("PYTORCH_CUDA_ALLOC_CONF", "expandable_segments:True")
    import torch
    import ultralytics
    from ultralytics import YOLO

    print(f"torch {torch.__version__} | ultralytics {ultralytics.__version__} | GPU {torch.cuda.device_count()}")
    if a.resume:
        last = project / name / "weights" / "last.pt"
        if not last.exists():
            sys.exit(f"không có gì để chạy tiếp: {last}")
        YOLO(str(last)).train(resume=True)
        return

    t0 = time.time()
    YOLO(model).train(**tr)
    print(f"Xong sau {(time.time() - t0) / 3600:.2f} giờ -> {project / name}")


if __name__ == "__main__":
    main()
