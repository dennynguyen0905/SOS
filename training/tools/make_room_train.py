"""Tạo room_train.txt cho E3: lặp mỗi ảnh trong room_reviewed.txt (79 ảnh phòng đã duyệt tay) N lần.

    python tools/make_room_train.py --data-root <weapon-det-aug> [--repeat 12]
"""
import argparse
from pathlib import Path

ap = argparse.ArgumentParser()
ap.add_argument("--data-root", required=True)
ap.add_argument("--repeat", type=int, default=12)
a = ap.parse_args()
root = Path(a.data_root)
imgs = [l.strip() for l in (root / "room_reviewed.txt").read_text(encoding="utf-8").splitlines() if l.strip()]
(root / "room_train.txt").write_text("\n".join(imgs * a.repeat) + "\n", encoding="utf-8")
print(f"room_train.txt: {len(imgs)} ảnh x {a.repeat} = {len(imgs) * a.repeat} dòng")
