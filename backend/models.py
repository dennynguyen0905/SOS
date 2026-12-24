"""
SOSAlert — mô hình dữ liệu (SQLAlchemy ORM).

Thay đổi so với bản SOS-Monitor cũ:
- Thêm bảng `stores` (cửa hàng/chi nhánh) và `cameras.store_id`.
- Thêm vòng đời sự cố cho `alerts` (status/resolution/reviewed_*) và `severity`.
- `cameras` thêm `detection_interval_ms` để điều tiết CPU khi nhiều camera.
Mọi cột cũ giữ nguyên tên và nghĩa để không vỡ API cũ.
"""
import time

from sqlalchemy import (
    Boolean, Column, Float, ForeignKey, Index, Integer, JSON, String, Text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, relationship

# JSONB trên PostgreSQL (lọc/đánh chỉ mục theo khoá được), JSON ở nơi khác.
JSONType = JSON().with_variant(JSONB(), "postgresql")


class Base(DeclarativeBase):
    """Lớp gốc của mọi bảng SQLAlchemy."""
    pass


class User(Base):
    """Bảng người dùng: tài khoản, mật khẩu đã băm bcrypt, vai trò (quyền), cửa hàng được phân công."""
    __tablename__ = "users"

    id = Column(String(36), primary_key=True)
    username = Column(String(100), unique=True, nullable=False, index=True)
    password_hash = Column(String(255), nullable=False)
    full_name = Column(String(200), nullable=False)
    email = Column(String(200), nullable=True)
    role = Column(String(50), default="viewer", nullable=False)
    is_active = Column(Boolean, default=True)
    created_at = Column(Float, default=time.time)
    last_login = Column(Float, nullable=True)
    created_by = Column(String(36), ForeignKey("users.id"), nullable=True)
    # Buộc đổi mật khẩu lần đăng nhập đầu (tài khoản admin mặc định).
    must_change_password = Column(Boolean, default=False, nullable=False)


class Store(Base):
    """Cửa hàng / chi nhánh — một cửa hàng có nhiều camera."""
    __tablename__ = "stores"

    id = Column(String(50), primary_key=True)
    name = Column(String(200), nullable=False)
    area = Column(String(100), nullable=True, index=True)  # "Quận 1", "Hội Sở"
    address = Column(String(500), nullable=True)
    phone = Column(String(50), nullable=True)
    lat = Column(Float, nullable=True)
    lon = Column(Float, nullable=True)
    is_active = Column(Boolean, default=True, nullable=False)
    created_at = Column(Float, default=time.time)
    notes = Column(Text, nullable=True)

    cameras = relationship("Camera", back_populates="store")


class Camera(Base):
    """Bảng camera: tên, vị trí, cửa hàng, nguồn video (RTSP/file), trạng thái online và lần heartbeat cuối."""
    __tablename__ = "cameras"

    id = Column(String(50), primary_key=True)
    name = Column(String(200), nullable=False)
    # Giữ `location` (chuỗi tự do) để không vỡ code cũ, dù đã có store_id.
    location = Column(String(500), nullable=False)
    store_id = Column(String(50), ForeignKey("stores.id"), nullable=True, index=True)
    type = Column(String(50), default="ngan_hang", nullable=False)
    lat = Column(Float, nullable=False)
    lon = Column(Float, nullable=False)
    rtsp_url = Column(String(500), nullable=True)
    # Chỉ còn dùng cho camera NGOÀI hệ thống (gửi webhook từ dịch vụ riêng).
    # Camera nội bộ: worker đọc rtsp_url ở trên.
    stream_api_url = Column(String(500), nullable=True)
    webhook_key = Column(String(200), nullable=True)
    is_active = Column(Boolean, default=True)
    is_online = Column(Boolean, default=False)
    last_heartbeat = Column(Float, nullable=True)
    created_at = Column(Float, default=time.time)
    notes = Column(Text, nullable=True)
    # Nhịp phân tích riêng (ms). NULL = supervisor tự tính theo số camera.
    detection_interval_ms = Column(Integer, nullable=True)

    store = relationship("Store", back_populates="cameras")
    alerts = relationship("Alert", back_populates="camera_rel")


class Alert(Base):
    """Bảng cảnh báo: camera, mức (attention/robbery), điểm, mức nghiêm trọng 1-3, các hành vi
    (kèm bbox), ảnh bằng chứng, trạng thái xử lý (mở/đang xử lý/đã đóng) và người xử lý.
    """
    __tablename__ = "alerts"

    id = Column(String(36), primary_key=True)
    camera_id = Column(String(50), ForeignKey("cameras.id"), nullable=False, index=True)
    alert_level = Column(String(20), nullable=False)  # "attention" | "robbery"
    # 1 = chú ý, 2 = báo động, 3 = nguy cấp (vũ khí/tiếng súng/nút vật lý).
    # Thêm mới, KHÔNG thay thế alert_level.
    severity = Column(Integer, nullable=True, index=True)
    total_score = Column(Integer, nullable=False)
    behaviors = Column(JSONType, nullable=True)  # [{behavior, label, score, ...}]
    timestamp = Column(Float, nullable=False, index=True)

    # Truy cập luồng video
    stream_url = Column(String(500), nullable=True)
    stream_token = Column(String(200), nullable=True)
    stream_expires_at = Column(Float, nullable=True)

    # Ảnh bằng chứng — ĐƯỜNG DẪN TƯƠNG ĐỐI "/snapshots/<file>".
    # Bản ghi cũ có thể là URL tuyệt đối hoặc data URL base64.
    snapshots = Column(JSONType, nullable=True)

    # ── Vòng đời sự cố ────────────────────────────────────────────────────────
    status = Column(String(20), nullable=True, index=True)
    resolution = Column(String(20), nullable=True)  # "confirmed" | "false_alarm"
    reviewed_by = Column(String(36), ForeignKey("users.id"), nullable=True)
    reviewed_at = Column(Float, nullable=True)

    # Trường dẫn xuất, giữ cho tương thích: True khi status đã kết thúc.
    is_acknowledged = Column(Boolean, default=False, index=True)
    acknowledged_by = Column(String(36), ForeignKey("users.id"), nullable=True)
    acknowledged_at = Column(Float, nullable=True)
    notes = Column(Text, nullable=True)

    raw_payload = Column(JSONType, nullable=True)

    camera_rel = relationship("Camera", back_populates="alerts")
    acknowledged_user = relationship("User", foreign_keys=[acknowledged_by])
    reviewed_user = relationship("User", foreign_keys=[reviewed_by])

    __table_args__ = (
        Index("ix_alerts_camera_ack", "camera_id", "is_acknowledged"),
        Index("ix_alerts_status_ts", "status", "timestamp"),
    )


class AuditLog(Base):
    """Bảng nhật ký thao tác của người dùng (đăng nhập, xử lý cảnh báo, sửa camera...)."""
    __tablename__ = "audit_logs"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(String(36), ForeignKey("users.id"), nullable=True)
    action = Column(String(100), nullable=False)
    resource_type = Column(String(50), nullable=True)
    resource_id = Column(String(100), nullable=True)
    details = Column(JSONType, nullable=True)
    timestamp = Column(Float, default=time.time, index=True)
    ip_address = Column(String(50), nullable=True)
