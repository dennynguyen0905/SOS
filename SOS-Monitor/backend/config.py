"""
SOS-Monitor Configuration
"""
from pydantic_settings import BaseSettings
from pydantic import Field
import os

# IP/hostname of the server, reachable from browsers on the LAN.
# Exported by start.sh (SERVER_HOST=...); falls back to localhost.
_SERVER_HOST = os.getenv("SERVER_HOST", "localhost")


class MonitorConfig(BaseSettings):
    # Public server IP/hostname (used for CORS and default camera URLs)
    server_host: str = Field(default=_SERVER_HOST)

    # === Server ===
    host: str = Field(default="0.0.0.0")
    port: int = Field(default=8002)
    debug: bool = Field(default=True)

    # === Database ===
    database_url: str = Field(default="postgresql+asyncpg://postgres:postgres@localhost:5432/sosalert")

    # === JWT Auth ===
    jwt_secret: str = Field(default="sos-monitor-jwt-secret-2024-super-secure")
    jwt_algorithm: str = Field(default="HS256")
    jwt_expire_minutes: int = Field(default=480)  # 8 hours

    # === Webhook Security ===
    webhook_api_key: str = Field(default="sos-webhook-secret-key-2024")

    # === CORS ===
    cors_origins: list = Field(
        default=[
            "http://localhost:5174", "http://localhost:3001", "http://127.0.0.1:5174", "http://localhost:5173",
            f"http://{_SERVER_HOST}:5173", f"http://{_SERVER_HOST}:5174",
        ]
    )

    # === Alert Settings ===
    alert_retention_days: int = Field(default=30)

    class Config:
        env_file = ".env"
        env_file_encoding = "utf-8"
        extra = "ignore"


config = MonitorConfig()

# Default admin credentials (change in production!)
DEFAULT_ADMIN = {
    "username": "admin",
    "password": "Admin@SOS2024!",
    "full_name": "System Administrator",
    "role": "super_admin",
}

# Role permissions
ROLES = {
    "super_admin": {
        "label": "Quản trị viên cao cấp",
        "permissions": ["*"],  # All permissions
    },
    "admin": {
        "label": "Quản trị viên",
        "permissions": [
            "view_dashboard", "view_map", "manage_cameras",
            "manage_alerts", "view_alerts", "manage_users",
        ],
    },
    "operator": {
        "label": "Vận hành viên",
        "permissions": [
            "view_dashboard", "view_map", "view_alerts",
            "acknowledge_alerts", "view_cameras",
        ],
    },
    "viewer": {
        "label": "Người xem",
        "permissions": ["view_dashboard", "view_map", "view_alerts"],
    },
}
