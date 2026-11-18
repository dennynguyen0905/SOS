"""
SOS-Camera Configuration
"""
from pydantic_settings import BaseSettings
from pydantic import Field
from typing import Optional
import json
import os

# IP/hostname of the server, reachable from browsers on the LAN.
# Exported by start.sh (SERVER_HOST=...); falls back to localhost.
_SERVER_HOST = os.getenv("SERVER_HOST", "localhost")


class CameraConfig(BaseSettings):
    """Camera Service Configuration"""

    # Public host used to build URLs returned to clients (HLS, snapshots...)
    server_host: str = Field(default=_SERVER_HOST, description="Public server IP/hostname")

    # === Camera Settings ===
    rtsp_url: str = Field(
        default=f"rtsp://{_SERVER_HOST}:8554/cam1",
        description="RTSP URL of the camera"
    )
    camera_id: str = Field(default="CAM-001", description="Camera unique ID")
    camera_name: str = Field(default="Camera Sảnh Chính", description="Camera display name")
    camera_lat: float = Field(default=10.7769, description="Camera latitude")
    camera_lon: float = Field(default=106.7009, description="Camera longitude")
    camera_location: str = Field(default="Ngân hàng Chi nhánh Quận 1", description="Camera location")

    # === AI Settings ===
    yolox_model_name: str = Field(default="yolox-s", description="YOLOX experiment name (yolox-nano / yolox-tiny / yolox-s)")
    yolox_weights: str = Field(default="yolox_s.pth", description="YOLOX pretrained weights file path (auto-downloaded if missing)")
    yolox_backend: str = Field(default="pt", description="Backend to use: 'pt' (PyTorch) or 'onnx'")
    yolox_max_input_side: int = Field(default=1280, description="Giới hạn cạnh dài ảnh đưa vào YOLOX (PyTorch). Full 2880px trên CPU rất chậm")
    yolox_device: str = Field(default="cpu", description="Device to use: 'cpu' or 'gpu'")
    detection_confidence_weapon: float = Field(default=0.20, description="Confidence threshold for weapons (low for max sensitivity)")
    detection_confidence_normal: float = Field(default=0.40, description="Confidence threshold for behaviors/objects")
    detection_interval_ms: int = Field(default=400, description="AI detection interval in ms (lower = more frequent)")
    frame_skip: int = Field(default=3, description="Process every N frames (lower = fewer skips)")

    # === Weapon Model (model riêng cho súng/dao/vũ khí) ===
    weapon_model_enabled: bool = Field(default=True, description="Bật model phát hiện vũ khí riêng")
    weapon_model_type: str = Field(default="ultralytics", description="'yolox' (custom-trained YOLOX .pth/.onnx) hoặc 'ultralytics' (YOLOv8/v11 .pt)")
    weapon_model_name: str = Field(default="yolox-s", description="YOLOX exp name của model vũ khí (chỉ dùng cho .pth)")
    weapon_weights: str = Field(default="models/weapon/best_Detector.pt", description="Đường dẫn file weights model vũ khí")
    weapon_model_dir: str = Field(default="models/weapon", description="Thư mục chứa các model vũ khí để chọn trên giao diện")
    weapon_class_names: list[str] = Field(default=["person", "backpack", "knife", "handgun", "long_gun", "phone"], description="Tên class theo thứ tự lúc train")
    weapon_input_size: list[int] = Field(default=[640, 640], description="Input size [H, W] cho model vũ khí")
    weapon_device: str = Field(default="", description="'cpu' / 'gpu'. Rỗng = dùng chung YOLOX_DEVICE")
    weapon_conf_threshold: float = Field(default=0.25, description="Ngưỡng confidence khi predict model vũ khí")
    weapon_nms_threshold: float = Field(default=0.45, description="Ngưỡng NMS model vũ khí")
    weapon_onnx_decode: bool = Field(default=True, description="Decode grid output cho YOLOX ONNX export mặc định (không --decode_in_inference)")
    weapon_tile_grid: list[int] = Field(default=[2, 2], description="Chia frame thành [cột, hàng] tile để predict vũ khí (vật nhỏ trên camera độ phân giải cao). [1,1] = tắt")
    weapon_tile_overlap: float = Field(default=0.2, description="Tỉ lệ chồng lấn giữa các tile")
    weapon_tile_min_side: int = Field(default=1280, description="Chỉ chia tile khi cạnh dài của frame ≥ giá trị này")
    weapon_verify_conf: float = Field(default=0.5, description="Xác minh lần 2 trên ảnh cắt phóng to quanh vũ khí: giữ nếu conf ≥ ngưỡng (0 = tắt). Loại chân bàn ghế, chữ OSD...")
    weapon_confirm_frames: int = Field(default=2, description="Số khung phân tích gần nhau phải thấy vũ khí mới tính điểm")
    weapon_instant_conf: float = Field(default=0.5, description="Confidence ≥ ngưỡng này → xác nhận vũ khí ngay, không cần chờ nhiều khung")
    weapon_coco_fallback: bool = Field(default=True, description="Dùng class COCO (knife/scissors/bat) từ YOLOX chính khi model vũ khí không load được")

    # === Audio & Pose Models ===
    audio_model_dir: str = Field(default="models/audio", description="Thư mục model âm thanh AST")
    pose_model_weights: str = Field(default="models/pose/best_coco_AP_epoch_66.pth", description="File weights model Pose YOLOX-Pose")

    # === Behavior Weights ===
    # Image behaviors
    score_weapon: int = Field(default=10, description="Score for weapon detection")
    score_mask_backpack: int = Field(default=2, description="Score for mask+backpack")
    score_hands_up: int = Field(default=3, description="Score for hands up")
    score_fear_crouch: int = Field(default=2, description="Score for fear/crouch behavior")
    score_threat_fight: int = Field(default=3, description="Score for threat/fight behavior")
    # Audio behaviors
    score_gunshot: int = Field(default=3, description="Score for gunshot sound")
    score_glass_break: int = Field(default=1, description="Score for glass breaking")
    score_screaming: int = Field(default=1, description="Score for screaming")

    # === Alert Thresholds ===
    threshold_attention: int = Field(default=8, description="Score threshold for attention alert")
    threshold_robbery: int = Field(default=10, description="Score threshold for robbery alert")

    # === Stream Token Settings ===
    stream_token_ttl_seconds: int = Field(default=300, description="Stream token TTL in seconds (alert-based)")
    stream_token_secret: str = Field(default="sos-camera-secret-key-2024", description="Token HMAC secret")
    # Fixed view key for the SOS-Camera frontend (always valid, no expiry).
    # Set a strong value in .env: STREAM_VIEW_KEY=<your-secret>
    stream_view_key: str = Field(
        default="sos-cam-view-2024",
        description="Fixed key for SOS-Camera frontend to access the annotated RTSP stream"
    )

    # === Monitor Webhook ===
    monitor_webhook_url: str = Field(
        default=f"http://{_SERVER_HOST}:8002/api/webhook/alert",
        description="Monitor service webhook URL"
    )
    monitor_webhook_key: str = Field(
        default="whk_eebeb703af83f504ed43bd52a57bc3b6875f",
        description="Webhook API key"
    )

    # === Server Settings ===
    host: str = Field(default="0.0.0.0")
    port: int = Field(default=8001)
    debug: bool = Field(default=True)

    # === CORS ===
    cors_origins: list = Field(
        default=[
            "http://localhost:5173", "http://localhost:3000", "http://127.0.0.1:5173",
            f"http://{_SERVER_HOST}:5173", f"http://{_SERVER_HOST}:5174",
        ]
    )

    # === Snapshot settings ===
    snapshot_dir: str = Field(default="./snapshots", description="Directory to save snapshots")
    snapshots_on_alert: int = Field(default=3, description="Number of snapshots on alert")

    # === Test video settings ===
    video_dir: str = Field(default="./videos", description="Thư mục chứa video test (upload từ giao diện)")

    # === Redis Settings ===
    redis_host: str = Field(default="localhost", description="Redis host")
    redis_port: int = Field(default=6379, description="Redis port")

    class Config:
        env_file = ".env"
        env_file_encoding = "utf-8"
        extra = "ignore"


# Behavior score table
BEHAVIOR_SCORES = {
    # Image detection behaviors
    "weapon": {"label": "Vũ khí (súng/dao)", "score": 10, "type": "image", "auto_robbery": True},
    "mask_backpack": {"label": "Đeo balo + bịt mặt", "score": 2, "type": "image", "auto_robbery": False},
    "hands_up": {"label": "Giơ tay", "score": 3, "type": "image", "auto_robbery": False},
    "fear_crouch": {"label": "Sợ hãi/Cúi rạp", "score": 2, "type": "image", "auto_robbery": False},
    "threat_fight": {"label": "Đe dọa/Ẩu đả", "score": 3, "type": "image", "auto_robbery": False},
    # Audio detection behaviors
    "gunshot": {"label": "Tiếng súng nổ", "score": 3, "type": "audio", "auto_robbery": False},
    "glass_break": {"label": "Tiếng kính vỡ", "score": 1, "type": "audio", "auto_robbery": False},
    "screaming": {"label": "Tiếng la hét", "score": 1, "type": "audio", "auto_robbery": False},
}

# Singleton config instance
config = CameraConfig()
