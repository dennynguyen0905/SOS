#!/usr/bin/env python3
"""Integrity check for weapon-det-aug: lists resolve, every image has a valid label.

Run from anywhere:  python verify_dataset.py [--root DIR]
Exit code 0 = OK, 1 = problems found.
"""
import argparse
import sys
from collections import Counter
from pathlib import Path

LISTS = {
    "train_oversample.txt": 120956,
    "train_oversample_base.txt": 70736,
    "train_oversample_aug.txt": 48980,
}
SPLITS = {"train": 80704, "val": 5939, "test": 5006}
NC = 3
NAMES = ["gun", "knife", "blunt_object"]
IMG_EXT = {".jpg", ".jpeg", ".png", ".bmp", ".webp"}


def check_label(p: Path, errs: list, cls_count: Counter) -> None:
    """Kiểm tra một file nhãn YOLO: mỗi dòng đủ 5 trường, lớp hợp lệ, toạ độ trong [0, 1]; đếm box theo lớp."""
    txt = p.read_text().strip()
    if not txt:
        return  # background image
    for ln, line in enumerate(txt.splitlines(), 1):
        parts = line.split()
        if len(parts) != 5:
            errs.append(f"{p}:{ln} expected 5 fields, got {len(parts)}")
            continue
        try:
            c = int(parts[0])
            xywh = [float(v) for v in parts[1:]]
        except ValueError:
            errs.append(f"{p}:{ln} non-numeric")
            continue
        if not 0 <= c < NC:
            errs.append(f"{p}:{ln} class {c} out of range")
        if any(v < 0 or v > 1 for v in xywh) or xywh[2] <= 0 or xywh[3] <= 0:
            errs.append(f"{p}:{ln} bad box {xywh}")
        cls_count[c] += 1


def main() -> int:
    """Kiểm tra bộ dữ liệu: số ảnh mỗi tập (train/val/test) đúng như dự kiến, ảnh nào cũng có nhãn,
    nhãn hợp lệ, các file danh sách .txt trỏ tới ảnh có thật.
    """
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=str(Path(__file__).resolve().parent),
                    help="dataset root (contains train/ val/ test/ and the .txt lists)")
    args = ap.parse_args()
    root = Path(args.root)
    errs: list = []

    for split, expect in SPLITS.items():
        imgs = sorted(p for p in (root / split / "images").iterdir() if p.suffix.lower() in IMG_EXT)
        lbls = {p.stem for p in (root / split / "labels").glob("*.txt")}
        missing = [p.name for p in imgs if p.stem not in lbls]
        orphan = lbls - {p.stem for p in imgs}
        cc: Counter = Counter()
        for p in imgs:
            lp = root / split / "labels" / (p.stem + ".txt")
            if lp.exists():
                check_label(lp, errs, cc)
        flag = "OK " if len(imgs) == expect else "!! "
        print(f"{flag}{split:5s} images={len(imgs)} (expect {expect}) missing_label={len(missing)} "
              f"orphan_label={len(orphan)} boxes={ {NAMES[k]: v for k, v in sorted(cc.items())} }")
        if len(imgs) != expect:
            errs.append(f"{split}: {len(imgs)} images, expected {expect}")
        errs += [f"{split}: no label for {m}" for m in missing[:20]]

    for fname, expect in LISTS.items():
        lines = [l.strip() for l in (root / fname).read_text().splitlines() if l.strip()]
        bad = []
        for l in lines:
            ip = root / l[2:] if l.startswith("./") else Path(l)
            if not ip.exists():
                bad.append(l)
        flag = "OK " if len(lines) == expect and not bad else "!! "
        print(f"{flag}{fname}: lines={len(lines)} (expect {expect}) unique={len(set(lines))} unresolved={len(bad)}")
        if len(lines) != expect:
            errs.append(f"{fname}: {len(lines)} lines, expected {expect}")
        errs += [f"{fname}: unresolved {b}" for b in bad[:20]]

    if errs:
        print(f"\n{len(errs)} problem(s), first 30:")
        print("\n".join(errs[:30]))
        return 1
    print("\nALL CHECKS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
