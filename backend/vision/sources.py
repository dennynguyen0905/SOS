"""
Nguồn video của camera: một URL (rtsp/http...) hoặc một hay nhiều file cục bộ.

`rtsp_url` của camera có thể liệt kê nhiều file, cách nhau bằng `|`:

    C:/.../corner-01a.mp4|C:/.../corner-01b.mp4

Các file phát lần lượt (hết file này sang file kia) rồi lặp lại từ đầu. Ghép bằng
concat demuxer của ffmpeg nên các file nên cùng codec/độ phân giải/fps (copy HLS
không mã hoá lại). OpenCV (worker suy luận) không đọc được concat, nên worker tự
chuyển file khi gặp hết file (xem `split_sources`).
"""
import hashlib
import tempfile
from pathlib import Path

SEPARATOR = "|"


def split_sources(url: str) -> list[str]:
    """Tách chuỗi nguồn camera thành danh sách (một camera có thể phát lần lượt nhiều file video, ngăn bởi SEPARATOR)."""
    return [p.strip() for p in (url or "").split(SEPARATOR) if p.strip()]


def is_local_file(url: str) -> bool:
    """Nguồn là file trên máy (không có '://', tức không phải rtsp/http)."""
    parts = split_sources(url)
    return bool(parts) and "://" not in parts[0]


def _concat_list(parts: list[str]) -> str:
    """Ghi danh sách concat (cache theo nội dung) và trả đường dẫn file."""
    lines = ["ffconcat version 1.0"]
    for p in parts:
        # Dấu nháy đơn trong tên file phải escape theo cú pháp ffconcat.
        lines.append("file '{}'".format(Path(p).as_posix().replace("'", "'\\''")))
    body = "\n".join(lines) + "\n"
    d = Path(tempfile.gettempdir()) / "sosalert_concat"
    d.mkdir(parents=True, exist_ok=True)
    f = d / (hashlib.sha1(body.encode("utf-8")).hexdigest()[:16] + ".txt")
    f.write_text(body, encoding="utf-8")
    return str(f)


def file_input_args(url: str) -> list[str]:
    """Cờ + `-i` cho nguồn FILE: phát đúng tốc độ (-re), lặp vô hạn.
    Một file → `-i file`; nhiều file → `-f concat -safe 0 -i list.txt`."""
    parts = split_sources(url)
    args = ["-re", "-stream_loop", "-1"]
    if len(parts) > 1:
        return args + ["-f", "concat", "-safe", "0", "-i", _concat_list(parts)]
    return args + ["-i", parts[0]]


def probe_target(url: str) -> str:
    """Đường dẫn cho ffprobe (file đầu tiên nếu có nhiều file)."""
    parts = split_sources(url)
    return parts[0] if parts else url
