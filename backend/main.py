"""
SOSAlert — ứng dụng hợp nhất (trước là SOS-Camera :8001 + SOS-Monitor :8002).

Một tiến trình phục vụ: API trung tâm, DB, WebSocket, và 2-4 luồng phân tích
camera. Xem KIEN-TRUC-GOP-MOT-APP.md.
"""
import asyncio
import logging
import os
import re
import uuid
from contextlib import asynccontextmanager

import uvicorn
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from sqlalchemy import func, select

from api import alerts, auth as auth_api, cameras, dashboard, stores, stream, users, webhook, ws
from auth import hash_password
from config import DEFAULT_ADMIN, config
from database import AsyncSessionLocal, engine
from models import User
from services import alert_service
from services.background import background_loop
from services.camera_supervisor import supervisor
from services.ws_manager import ws_manager

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
)
logger = logging.getLogger("sosalert")


async def seed_admin() -> None:
    """
    Tạo tài khoản quản trị đầu tiên nếu DB chưa có người dùng nào.

    Khác bản cũ: đặt `must_change_password = True` để buộc đổi mật khẩu mặc
    định, và KHÔNG seed camera mẫu nào (camera do người dùng thêm, hoặc đã có
    sẵn trong DB). Bản cũ seed 4 camera với webhook key ghi cứng trong mã nguồn.
    """
    async with AsyncSessionLocal() as db:
        count = (await db.execute(select(func.count()).select_from(User))).scalar()
        if count:
            return
        db.add(User(
            id=str(uuid.uuid4()),
            username=DEFAULT_ADMIN["username"],
            password_hash=hash_password(DEFAULT_ADMIN["password"]),
            full_name=DEFAULT_ADMIN["full_name"],
            role=DEFAULT_ADMIN["role"],
            is_active=True,
            must_change_password=True,
        ))
        await db.commit()
        logger.warning(
            "✅ Đã tạo tài khoản quản trị '%s' với mật khẩu mặc định — "
            "ĐỔI NGAY ở lần đăng nhập đầu.", DEFAULT_ADMIN["username"],
        )


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Chạy khi backend khởi động/tắt: tạo thư mục, tạo tài khoản admin mặc định,
    gắn hook reset điểm, bật tác vụ nền (tự đóng cảnh báo, hạ camera offline),
    nạp model và khởi động các camera; khi tắt thì dừng tất cả.
    """
    for d in (config.snapshot_dir, config.hls_output_dir, config.video_dir):
        os.makedirs(d, exist_ok=True)

    await seed_admin()

    # Cho alert_service biết cách reset điểm hành vi, không cần gọi HTTP ngược
    # như bản cũ (Monitor → HTTP → SOS-Camera).
    alert_service.set_score_reset_hook(supervisor.reset_score)

    worker_count = await supervisor.start_all()
    bg_task = asyncio.create_task(background_loop(), name="background")

    logger.info(
        "✅ SOSAlert chạy ở http://%s:%d | %d luồng camera | AI: %s",
        config.host, config.port, worker_count,
        "bật" if supervisor.vision_available else f"tắt ({supervisor.vision_error})",
    )
    try:
        yield
    finally:
        bg_task.cancel()
        try:
            await bg_task
        except (asyncio.CancelledError, Exception):
            pass
        await supervisor.stop_all()
        await engine.dispose()
        logger.info("🛑 SOSAlert đã dừng")


app = FastAPI(
    title="SOSAlert API",
    description="Hệ thống giám sát và cảnh báo cướp — bản hợp nhất",
    version="2.0.0",
    lifespan=lifespan,
)

# CORS: allow_credentials=True không dùng được với allow_origins=["*"].
app.add_middleware(
    CORSMiddleware,
    allow_origins=list(set(config.cors_origins)),
    allow_origin_regex=(
        rf"https?://(localhost|127\.0\.0\.1|{re.escape(config.server_host)}|"
        rf"{re.escape(config.public_domain)}|"
        r"192\.168\.\d+\.\d+|10\.\d+\.\d+\.\d+|172\.(1[6-9]|2\d|3[01])\.\d+\.\d+)(:\d+)?"
    ),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["Content-Type", "Content-Length"],
)

os.makedirs(config.snapshot_dir, exist_ok=True)
app.mount("/snapshots", StaticFiles(directory=config.snapshot_dir), name="snapshots")

for r in (auth_api.router, users.router, stores.router, cameras.router,
          alerts.router, dashboard.router, webhook.router, ws.router, stream.router):
    app.include_router(r)


@app.get("/api/health", tags=["health"])
async def health():
    """Kiểm tra sức khoẻ hệ thống: camera nào đang chạy, AI có sẵn không, số người đang xem."""
    return {
        "status": "ok",
        "service": "SOSAlert",
        "version": app.version,
        "cameras_running": supervisor.running_ids(),
        "vision_available": supervisor.vision_available,
        "vision_error": supervisor.vision_error,
        "ws_clients": ws_manager.count(),
        "webhook_url": "/api/webhook/alert",
    }


if __name__ == "__main__":
    uvicorn.run(
        "main:app",
        host=config.host,
        port=config.port,
        reload=config.debug,
        reload_excludes=["snapshots/*", "hls_output/*", "videos/*", "*.db", "*.sqlite3"],
        log_level="info",
    )
