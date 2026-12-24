"""
SOSAlert — cấu hình hệ thống (bản gộp SOS-Camera + SOS-Monitor).

Khác biệt quan trọng so với hai file config cũ: ở đây KHÔNG còn danh tính camera
(camera_id, camera_name, rtsp_url, lat/lon, location). Danh tính camera nằm trong
bảng `cameras` của DB, để một tiến trình phục vụ được 2-4 camera.
"""
import os

from pydantic import Field
from pydantic_settings import BaseSettings

# IP/hostname của máy chủ, trình duyệt trong LAN gọi được.
_SERVER_HOST = os.getenv("SERVER_HOST", "localhost")


class Settings(BaseSettings):
    # ── Máy chủ ───────────────────────────────────────────────────────────────
    """Toàn bộ cấu hình backend (pydantic-settings). Giá trị mặc định ghi ở đây;
    ghi đè bằng biến môi trường hoặc file backend/.env (vd. DEMO_REPLAY=true,
    DETECTION_CONFIDENCE_WEAPON=0.5).
    """
    server_host: str = Field(default=_SERVER_HOST)
    host: str = Field(default="0.0.0.0")
    port: int = Field(default=8000)
    debug: bool = Field(default=True)

    # Tên miền công khai (qua Cloudflare Tunnel)
    public_domain: str = Field(default="sos.dtree.dev")

    # ── Cơ sở dữ liệu ─────────────────────────────────────────────────────────
    database_url: str = Field(
        default="postgresql+asyncpg://postgres:postgres@localhost:5432/sosalert"
    )

    # ── Redis (trạng thái điểm hành vi theo camera) ───────────────────────────
    redis_host: str = Field(default="localhost")
    redis_port: int = Field(default=6379)

    # ── JWT ───────────────────────────────────────────────────────────────────
    jwt_secret: str = Field(default="sos-monitor-jwt-secret-2024-super-secure")
    jwt_algorithm: str = Field(default="HS256")
    jwt_expire_minutes: int = Field(default=480)  # 8 giờ

    # ── Webhook (chỉ còn cho camera/thiết bị NGOÀI hệ thống) ──────────────────
    # Camera nội bộ không đi qua webhook nữa: alert_service gọi trực tiếp.
    webhook_api_key: str = Field(default="")  # rỗng = tắt tự đăng ký camera lạ
    allow_webhook_autoregister: bool = Field(default=False)

    # Bắt buộc token JWT cho WebSocket. Đặt false trong lúc chuyển tiếp để
    # frontend cũ (chưa gửi token) còn kết nối được.
    ws_require_auth: bool = Field(default=False)

    # ── CORS ──────────────────────────────────────────────────────────────────
    cors_origins: list = Field(
        default=[
            "http://localhost:5173",
            "http://localhost:5174",
            "http://127.0.0.1:5173",
            "http://127.0.0.1:5174",
        ]
    )

    # ── Vòng đời cảnh báo và trạng thái camera (đã chốt 18/11/2026) ───────────
    camera_offline_after_seconds: int = Field(default=60)
    background_scan_interval_seconds: int = Field(default=15)
    alert_auto_close_minutes: int = Field(default=30)
    alert_merge_window_seconds: int = Field(default=300)
    alert_retention_days: int = Field(default=30)
    timezone: str = Field(default="Asia/Ho_Chi_Minh")

    # ── Ngưỡng điểm (giá trị thật đang chạy, KHÔNG phải 15) ───────────────────
    threshold_attention: int = Field(default=8)
    threshold_robbery: int = Field(default=10)

    # ── Luồng video ───────────────────────────────────────────────────────────
    stream_token_ttl_seconds: int = Field(default=300)
    stream_token_secret: str = Field(default="sos-camera-secret-key-2024")
    # Khoá xem cố định — DÙNG NỘI BỘ, không bao giờ trả xuống trình duyệt.
    stream_view_key: str = Field(default="sos-cam-view-2024")

    snapshot_dir: str = Field(default="./snapshots")
    hls_output_dir: str = Field(default="./hls_output")
    video_dir: str = Field(default="./videos")
    snapshots_on_alert: int = Field(default=3)
    # Vẽ bbox lên luồng HLS xem trực tiếp (mã hoá lại, tốn CPU). Mặc định TẮT:
    # luồng trực tiếp chỉ copy video gốc, bbox chỉ xuất hiện trong ảnh cảnh báo.
    hls_annotate: bool = Field(default=False)

    # ── AI (dùng chung cho mọi camera; model load MỘT lần) ────────────────────
    # Tắt để chạy chỉ phần API/DB (phát triển giao diện, máy không có model).
    enable_vision: bool = Field(default=True)
    yolox_model_name: str = Field(default="yolox-s")
    yolox_weights: str = Field(default="yolox_s.pth")
    yolox_backend: str = Field(default="pt")
    yolox_max_input_side: int = Field(default=1280)
    yolox_device: str = Field(default="cpu")
    detection_confidence_weapon: float = Field(default=0.20)
    detection_confidence_normal: float = Field(default=0.40)
    # Nhịp phân tích CƠ SỞ cho MỘT camera. Camera nào không đặt riêng trong DB
    # thì supervisor nhân giá trị này với số camera đang hoạt động (xem
    # KIEN-TRUC-GOP-MOT-APP.md §2.2 — CPU không giữ nổi 400ms × 4 camera).
    detection_interval_ms: int = Field(default=400)
    frame_skip: int = Field(default=3)

    weapon_model_enabled: bool = Field(default=True)
    weapon_model_type: str = Field(default="ultralytics")
    weapon_model_name: str = Field(default="yolox-s")
    weapon_weights: str = Field(default="models/weapon/best_Detector.pt")
    weapon_model_dir: str = Field(default="models/weapon")
    weapon_class_names: list[str] = Field(
        default=["person", "backpack", "knife", "handgun", "long_gun", "phone"]
    )
    weapon_input_size: list[int] = Field(default=[640, 640])
    weapon_device: str = Field(default="")
    weapon_conf_threshold: float = Field(default=0.25)
    weapon_nms_threshold: float = Field(default=0.45)
    weapon_onnx_decode: bool = Field(default=True)
    weapon_tile_grid: list[int] = Field(default=[2, 2])
    weapon_tile_overlap: float = Field(default=0.2)
    weapon_tile_min_side: int = Field(default=1280)
    weapon_verify_conf: float = Field(default=0.5)
    weapon_confirm_frames: int = Field(default=2)
    weapon_instant_conf: float = Field(default=0.5)
    weapon_coco_fallback: bool = Field(default=True)

    audio_model_dir: str = Field(default="models/audio")
    # `pose_model_weights` không được vision/ dùng ở đâu cả — leftover, ngoài
    # phạm vi sửa ở đây. Model pose thật dùng field dưới.
    pose_model_weights: str = Field(default="models/pose/best_coco_AP_epoch_66.pth")
    pose_task_model_path: str = Field(default="models/pose_landmarker_lite.task")

    # ── Công cụ thử nghiệm (chọn model, upload video, seek) ───────────────────
    # Các endpoint này trước đây KHÔNG xác thực và cho upload file tuỳ ý.
    # Giờ phải bật cờ này VÀ có JWT mới dùng được.
    debug_tools: bool = Field(default=False)

    # ── Chế độ phát lại demo (vision/demo_replay.py) ──────────────────────────
    # Bật: camera có trong file replay KHÔNG suy luận trực tiếp; phát video đã vẽ
    # sẵn kết quả và đưa lại các sự kiện đã phân tích trước (scripts/build_demo_replay.py)
    # qua đúng đường chấm điểm/cảnh báo, lặp theo video.
    demo_replay: bool = Field(default=False)
    demo_replay_file: str = Field(default="demo/replay.json")
    # Độ trễ ước tính từ lúc ffmpeg ghi HLS tới lúc trình duyệt hiện khung (giây),
    # để sự kiện hiện cùng lúc với hình.
    demo_hls_lag_s: float = Field(default=8.0)
    # Khoảng cách tối thiểu giữa 2 cảnh báo của một camera (video ngắn lặp liên tục).
    demo_alert_gap_s: float = Field(default=90.0)
    # Chỉ tạo cảnh báo khi có người đang mở web (WebSocket kênh cảnh báo), tránh dồn DB.
    demo_require_viewer: bool = Field(default=True)

    class Config:
        """Đọc thêm từ file .env (UTF-8), bỏ qua biến lạ."""
        env_file = ".env"
        env_file_encoding = "utf-8"
        extra = "ignore"


config = Settings()

# Tài khoản quản trị mặc định — buộc đổi mật khẩu lần đăng nhập đầu.
DEFAULT_ADMIN = {
    "username": "admin",
    "password": "Admin@SOS2024!",
    "full_name": "System Administrator",
    "role": "super_admin",
}

# ── Phân quyền ────────────────────────────────────────────────────────────────
# So với bản cũ: thêm view_stores / manage_stores / review_alerts, và cấp
# view_cameras cho admin (bản cũ thiếu, nên nếu gắn quyền này vào endpoint
# camera thì admin sẽ mất quyền xem — xem YEU-CAU-BACKEND §2.8).
ROLES = {
    "super_admin": {
        "label": "Quản trị viên cao cấp",
        "permissions": ["*"],
    },
    "admin": {
        "label": "Quản trị viên",
        "permissions": [
            "view_dashboard", "view_map",
            "view_cameras", "manage_cameras",
            "view_stores", "manage_stores",
            "view_alerts", "manage_alerts", "acknowledge_alerts", "review_alerts",
            "manage_users",
        ],
    },
    "operator": {
        "label": "Vận hành viên",
        "permissions": [
            "view_dashboard", "view_map",
            "view_cameras", "view_stores",
            "view_alerts", "acknowledge_alerts", "review_alerts",
        ],
    },
    "viewer": {
        "label": "Người xem",
        "permissions": ["view_dashboard", "view_map", "view_stores", "view_cameras", "view_alerts"],
    },
}

# ── Bảng điểm hành vi ─────────────────────────────────────────────────────────
# Giữ nguyên 8 mã của SOS-Camera. KHÔNG tự thêm mã mới ở đây mà không sửa
# ai_engine: mã nào không có trong bảng này thì score_engine bỏ qua.
BEHAVIOR_SCORES = {
    # Hình ảnh
    "weapon":        {"label": "Vũ khí (súng/dao)",   "score": 10, "type": "image", "auto_robbery": True},
    "mask_backpack": {"label": "Đeo balo + bịt mặt",  "score": 2,  "type": "image", "auto_robbery": False},
    "hands_up":      {"label": "Giơ tay",             "score": 3,  "type": "image", "auto_robbery": False},
    "fear_crouch":   {"label": "Sợ hãi/Cúi rạp",      "score": 2,  "type": "image", "auto_robbery": False},
    "threat_fight":  {"label": "Đe dọa/Ẩu đả",        "score": 3,  "type": "image", "auto_robbery": False},
    # Âm thanh
    "gunshot":       {"label": "Tiếng súng nổ",       "score": 3,  "type": "audio", "auto_robbery": False},
    "glass_break":   {"label": "Tiếng kính vỡ",       "score": 1,  "type": "audio", "auto_robbery": False},
    "screaming":     {"label": "Tiếng la hét",        "score": 1,  "type": "audio", "auto_robbery": False},
    # Nút báo động vật lý. Bản SOS-Camera cũ tạo hành vi này TRỰC TIẾP trong
    # endpoint /api/physical-button/trigger, không qua bảng này, nên nó không
    # có ở đây và mọi thống kê theo hành vi đều thiếu nhãn cho nó.
    "physical_button": {"label": "Kích hoạt từ nút bấm vật lý", "score": 100,
                        "type": "system", "auto_robbery": True},
}

# Hành vi khiến sự việc thành "nguy cấp" (severity 3) ngay, không cần đủ điểm.
CRITICAL_BEHAVIORS = {"weapon", "gunshot", "physical_button"}

# ── Vòng đời cảnh báo ─────────────────────────────────────────────────────────
STATUS_NEW = "new"
STATUS_REVIEWING = "reviewing"
STATUS_CONFIRMED = "confirmed"
STATUS_RESOLVED = "resolved"
STATUS_FALSE_ALARM = "false_alarm"
STATUS_CLOSED = "closed"
STATUS_AUTO_CLOSED = "auto_closed"

# Trạng thái "đang mở" — vào banner đỏ và các số đếm open_*
OPEN_STATUSES = (STATUS_NEW, STATUS_REVIEWING, STATUS_CONFIRMED)
# Trạng thái "đã có người tiếp nhận" — is_acknowledged dẫn xuất = True, và KHÔNG
# còn tính vào số "chưa xử lý" (banner, KPI, trạng thái cửa hàng/camera).
# Nhận xử lý (reviewing) và Xác nhận (confirmed) đã là thao tác của operator nên
# số đếm giảm ngay; cảnh báo vẫn "mở" (OPEN_STATUSES) để còn bấm "Đã xử lý" và
# để phát hiện mới của camera gộp vào đúng cảnh báo đó thay vì tạo cảnh báo mới.
ACKNOWLEDGED_STATUSES = (
    STATUS_REVIEWING, STATUS_CONFIRMED,
    STATUS_RESOLVED, STATUS_FALSE_ALARM, STATUS_CLOSED, STATUS_AUTO_CLOSED,
)

# Chuyển trạng thái hợp lệ. Mọi chuyển khác → 409.
ALLOWED_TRANSITIONS = {
    STATUS_NEW:        {STATUS_REVIEWING, STATUS_CONFIRMED, STATUS_FALSE_ALARM, STATUS_RESOLVED, STATUS_AUTO_CLOSED},
    STATUS_REVIEWING:  {STATUS_CONFIRMED, STATUS_FALSE_ALARM, STATUS_RESOLVED, STATUS_AUTO_CLOSED},
    STATUS_CONFIRMED:  {STATUS_RESOLVED, STATUS_AUTO_CLOSED},
    STATUS_RESOLVED:   {STATUS_CLOSED},
    STATUS_FALSE_ALARM: {STATUS_CLOSED},
    STATUS_AUTO_CLOSED: {STATUS_CLOSED},
    STATUS_CLOSED:     set(),
}

SEVERITY_LABELS = {1: "Chú ý", 2: "Báo động", 3: "Nguy cấp"}
