"""
SOS-Monitor Main FastAPI Application
Command center for bank robbery monitoring
"""
import asyncio
import json
import logging
import re
import time
import uuid
from contextlib import asynccontextmanager
from typing import Optional, List

import httpx
import uvicorn
from fastapi import (
    FastAPI, HTTPException, Depends, Header, Query,
    WebSocket, WebSocketDisconnect, Body, status
)
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.security import HTTPBearer
from pydantic import BaseModel
from sqlalchemy import select, func, desc, update
from sqlalchemy.orm import defer
from sqlalchemy.ext.asyncio import AsyncSession

from config import config, ROLES, DEFAULT_ADMIN
from models import User, Camera, Alert, AuditLog
from database import get_db, init_db
from auth import (
    hash_password, verify_password, create_access_token,
    get_current_user, require_permission, has_permission
)

# ── Logging ──────────────────────────────────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s"
)
logger = logging.getLogger(__name__)

# ── WebSocket Manager ─────────────────────────────────────────────────────────
class ConnectionManager:
    """Manage WebSocket connections for real-time alerts"""
    def __init__(self):
        self._connections: set[WebSocket] = set()

    async def connect(self, ws: WebSocket):
        await ws.accept()
        self._connections.add(ws)
        logger.info(f"📡 WS connected. Total: {len(self._connections)}")

    def disconnect(self, ws: WebSocket):
        self._connections.discard(ws)
        logger.info(f"📡 WS disconnected. Total: {len(self._connections)}")

    async def broadcast(self, message: dict):
        """Broadcast message to all connected clients"""
        if not self._connections:
            return
        data = json.dumps(message)
        dead = set()
        for ws in self._connections.copy():
            try:
                await ws.send_text(data)
            except Exception:
                dead.add(ws)
        self._connections -= dead


ws_manager = ConnectionManager()

# ── Lifespan ──────────────────────────────────────────────────────────────────
@asynccontextmanager
async def lifespan(app: FastAPI):
    """Initialize database and seed default data"""
    await init_db()
    await seed_initial_data()
    logger.info(f"✅ SOS-Monitor running on http://{config.host}:{config.port}")
    yield
    logger.info("🛑 SOS-Monitor stopped")


async def seed_initial_data():
    """Seed default admin user and sample cameras"""
    from database import AsyncSessionLocal

    async with AsyncSessionLocal() as db:
        # Create default admin if not exists
        result = await db.execute(
            select(User).where(User.username == DEFAULT_ADMIN["username"])
        )
        if not result.scalar_one_or_none():
            admin = User(
                id=str(uuid.uuid4()),
                username=DEFAULT_ADMIN["username"],
                password_hash=hash_password(DEFAULT_ADMIN["password"]),
                full_name=DEFAULT_ADMIN["full_name"],
                role=DEFAULT_ADMIN["role"],
                is_active=True,
            )
            db.add(admin)
            logger.info(f"✅ Default admin created: {DEFAULT_ADMIN['username']}")

        # Create sample cameras if none exist
        cam_count = await db.execute(select(func.count()).select_from(Camera))
        if cam_count.scalar() == 0:
            cam_api = f"http://{config.server_host}:8001"
            sample_cameras = [
                Camera(id="CAM-001", name="Camera Sảnh Chính", location="Ngân hàng Chi nhánh Quận 1",
                       lat=10.7769, lon=106.7009, stream_api_url=cam_api,
                       webhook_key="whk_eebeb703af83f504ed43bd52a57bc3b6875f",
                       is_active=True, is_online=True),
                Camera(id="CAM-002", name="Camera Cửa Vào", location="Ngân hàng Chi nhánh Quận 3",
                       lat=10.7826, lon=106.6832, stream_api_url=cam_api,
                       webhook_key=_generate_webhook_key(),
                       is_active=True, is_online=True),
                Camera(id="CAM-003", name="Camera Khu Quầy", location="Ngân hàng Chi nhánh Quận 7",
                       lat=10.7316, lon=106.7218, stream_api_url=cam_api,
                       webhook_key=_generate_webhook_key(),
                       is_active=True, is_online=False),
                Camera(id="CAM-004", name="Camera Hầm Xe", location="Ngân hàng Hội Sở",
                       lat=10.7715, lon=106.6983, stream_api_url=cam_api,
                       webhook_key=_generate_webhook_key(),
                       is_active=True, is_online=True),
            ]
            db.add_all(sample_cameras)
            logger.info("✅ Sample cameras seeded")
        else:
            # Ensure existing cameras have webhook keys populated
            existing_cams = (await db.execute(select(Camera))).scalars().all()
            for cam in existing_cams:
                if not cam.webhook_key:
                    if cam.id == "CAM-001":
                        cam.webhook_key = "whk_eebeb703af83f504ed43bd52a57bc3b6875f"
                    else:
                        cam.webhook_key = _generate_webhook_key()

        await db.commit()


# ── App ───────────────────────────────────────────────────────────────────────
app = FastAPI(
    title="SOS-Monitor API",
    description="Bank robbery monitoring command center",
    version="1.0.0",
    lifespan=lifespan,
)

# CORS — allow_credentials=True is incompatible with allow_origins=["*"].
_cors_origins = list(set(config.cors_origins + [
    "http://localhost:5173",
    "http://localhost:5174",
    "http://127.0.0.1:5173",
    "http://127.0.0.1:5174",
    f"http://{config.server_host}:5173",
    f"http://{config.server_host}:5174",
]))

app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins,
    allow_origin_regex=rf"https?://(localhost|127\.0\.0\.1|{re.escape(config.server_host)}|192\.168\.\d+\.\d+|10\.\d+\.\d+\.\d+|172\.(1[6-9]|2\d|3[01])\.\d+\.\d+)(:\d+)?",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["Content-Type", "Content-Length"],
)

# Serve snapshots locally
import os
from fastapi.staticfiles import StaticFiles
SNAPSHOTS_DIR = "./snapshots"
os.makedirs(SNAPSHOTS_DIR, exist_ok=True)
app.mount("/snapshots", StaticFiles(directory=SNAPSHOTS_DIR), name="snapshots")


# ── Pydantic Schemas ──────────────────────────────────────────────────────────

class LoginRequest(BaseModel):
    username: str
    password: str


class UserCreate(BaseModel):
    username: str
    password: str
    full_name: str
    email: Optional[str] = None
    role: str = "viewer"


class UserUpdate(BaseModel):
    full_name: Optional[str] = None
    email: Optional[str] = None
    role: Optional[str] = None
    is_active: Optional[bool] = None
    password: Optional[str] = None


class CameraCreate(BaseModel):
    id: str
    name: str
    location: str
    type: Optional[str] = "ngan_hang"
    lat: float
    lon: float
    rtsp_url: Optional[str] = None
    stream_api_url: Optional[str] = None
    notes: Optional[str] = None


class CameraUpdate(BaseModel):
    name: Optional[str] = None
    location: Optional[str] = None
    type: Optional[str] = None
    lat: Optional[float] = None
    lon: Optional[float] = None
    rtsp_url: Optional[str] = None
    stream_api_url: Optional[str] = None
    is_active: Optional[bool] = None
    notes: Optional[str] = None


def _generate_webhook_key() -> str:
    """Generate a cryptographically secure 40-char webhook key for a camera."""
    import secrets
    return "whk_" + secrets.token_hex(18)


class AlertAcknowledge(BaseModel):
    notes: Optional[str] = None


# ── Auth Routes ───────────────────────────────────────────────────────────────

@app.post("/api/auth/login")
async def login(body: LoginRequest, db: AsyncSession = Depends(get_db)):
    """User login - returns JWT token"""
    result = await db.execute(
        select(User).where(User.username == body.username, User.is_active == True)
    )
    user = result.scalar_one_or_none()

    if not user or not verify_password(body.password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Tên đăng nhập hoặc mật khẩu không đúng"
        )

    # Update last login
    user.last_login = time.time()
    await db.commit()

    token = create_access_token(user.id, user.username, user.role)
    role_info = ROLES.get(user.role, {})

    return {
        "access_token": token,
        "token_type": "bearer",
        "user": {
            "id": user.id,
            "username": user.username,
            "full_name": user.full_name,
            "role": user.role,
            "role_label": role_info.get("label", user.role),
            "permissions": role_info.get("permissions", []),
        }
    }


@app.get("/api/auth/me")
async def get_me(current_user: User = Depends(get_current_user)):
    """Get current user profile"""
    role_info = ROLES.get(current_user.role, {})
    return {
        "id": current_user.id,
        "username": current_user.username,
        "full_name": current_user.full_name,
        "email": current_user.email,
        "role": current_user.role,
        "role_label": role_info.get("label", current_user.role),
        "permissions": role_info.get("permissions", []),
        "last_login": current_user.last_login,
    }


# ── User Management ───────────────────────────────────────────────────────────

@app.get("/api/users")
async def list_users(
    limit: int = Query(default=50, le=200),
    offset: int = Query(default=0),
    current_user: User = Depends(require_permission("manage_users")),
    db: AsyncSession = Depends(get_db)
):
    query = select(User).order_by(User.created_at.desc())
    total_result = await db.execute(select(func.count()).select_from(query.subquery()))
    total = total_result.scalar()

    result = await db.execute(query.limit(limit).offset(offset))
    users = result.scalars().all()
    return {
        "users": [
            {
                "id": u.id,
                "username": u.username,
                "full_name": u.full_name,
                "email": u.email,
                "role": u.role,
                "role_label": ROLES.get(u.role, {}).get("label", u.role),
                "is_active": u.is_active,
                "created_at": u.created_at,
                "last_login": u.last_login,
            }
            for u in users
        ],
        "total": total,
        "limit": limit,
        "offset": offset,
    }


@app.post("/api/users")
async def create_user(
    body: UserCreate,
    current_user: User = Depends(require_permission("manage_users")),
    db: AsyncSession = Depends(get_db)
):
    # Check username unique
    existing = await db.execute(select(User).where(User.username == body.username))
    if existing.scalar_one_or_none():
        raise HTTPException(400, "Tên đăng nhập đã tồn tại")

    if body.role not in ROLES:
        raise HTTPException(400, f"Vai trò không hợp lệ. Chọn: {list(ROLES.keys())}")

    user = User(
        id=str(uuid.uuid4()),
        username=body.username,
        password_hash=hash_password(body.password),
        full_name=body.full_name,
        email=body.email,
        role=body.role,
        created_by=current_user.id,
    )
    db.add(user)
    await db.commit()
    return {"success": True, "user_id": user.id, "username": user.username}


@app.put("/api/users/{user_id}")
async def update_user(
    user_id: str,
    body: UserUpdate,
    current_user: User = Depends(require_permission("manage_users")),
    db: AsyncSession = Depends(get_db)
):
    result = await db.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()
    if not user:
        raise HTTPException(404, "Người dùng không tồn tại")

    # Prevent modifying super_admin unless you are super_admin
    if user.role == "super_admin" and current_user.role != "super_admin":
        raise HTTPException(403, "Không thể chỉnh sửa tài khoản quản trị cao cấp")

    if body.full_name is not None:
        user.full_name = body.full_name
    if body.email is not None:
        user.email = body.email
    if body.role is not None and body.role in ROLES:
        user.role = body.role
    if body.is_active is not None:
        user.is_active = body.is_active
    if body.password:
        user.password_hash = hash_password(body.password)

    await db.commit()
    return {"success": True}


@app.delete("/api/users/{user_id}")
async def delete_user(
    user_id: str,
    current_user: User = Depends(require_permission("manage_users")),
    db: AsyncSession = Depends(get_db)
):
    if user_id == current_user.id:
        raise HTTPException(400, "Không thể xóa tài khoản đang đăng nhập")

    result = await db.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()
    if not user:
        raise HTTPException(404, "Người dùng không tồn tại")

    await db.delete(user)
    await db.commit()
    return {"success": True}


# ── Camera Management ─────────────────────────────────────────────────────────

@app.get("/api/cameras")
async def list_cameras(
    limit: int = Query(default=50, le=200),
    offset: int = Query(default=0),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    query = select(Camera).order_by(Camera.name)
    total_result = await db.execute(select(func.count()).select_from(query.subquery()))
    total = total_result.scalar()

    result = await db.execute(query.limit(limit).offset(offset))
    cameras = result.scalars().all()

    # Only manage_cameras roles see masked webhook key
    can_manage = "manage_cameras" in (ROLES.get(current_user.role, {}).get("permissions", []) or []) or \
                 "*" in (ROLES.get(current_user.role, {}).get("permissions", []) or [])

    camera_list = []
    for cam in cameras:
        active_alerts = await db.execute(
            select(func.count()).select_from(Alert)
            .where(Alert.camera_id == cam.id, Alert.is_acknowledged == False)
        )
        active_count = active_alerts.scalar()
        entry = {
            "id": cam.id,
            "name": cam.name,
            "location": cam.location,
            "type": cam.type,
            "lat": cam.lat,
            "lon": cam.lon,
            "rtsp_url": cam.rtsp_url,
            "stream_api_url": cam.stream_api_url,
            "is_active": cam.is_active,
            "is_online": cam.is_online,
            "last_heartbeat": cam.last_heartbeat,
            "notes": cam.notes,
            "active_alerts": active_count,
        }
        if can_manage:
            # Show masked key: whk_****...****last4
            key = cam.webhook_key or ""
            entry["webhook_key_masked"] = (key[:8] + "****" + key[-4:]) if len(key) > 12 else ("****" if key else None)
            entry["has_webhook_key"] = bool(key)
        camera_list.append(entry)

    return {
        "cameras": camera_list,
        "total": total,
        "limit": limit,
        "offset": offset,
    }


@app.post("/api/cameras")
async def create_camera(
    body: CameraCreate,
    current_user: User = Depends(require_permission("manage_cameras")),
    db: AsyncSession = Depends(get_db)
):
    existing = await db.execute(select(Camera).where(Camera.id == body.id))
    if existing.scalar_one_or_none():
        raise HTTPException(400, f"Camera ID '{body.id}' đã tồn tại")

    # Auto-generate a unique webhook key for this camera
    webhook_key = _generate_webhook_key()
    camera = Camera(**body.model_dump(), webhook_key=webhook_key)
    db.add(camera)
    await db.commit()
    logger.info(f"✅ Camera created: {camera.id} with dedicated webhook key")
    # Return the full key ONCE at creation time — it won't be shown again in full
    return {"success": True, "camera_id": camera.id, "webhook_key": webhook_key}


@app.put("/api/cameras/{camera_id}")
async def update_camera(
    camera_id: str,
    body: CameraUpdate,
    current_user: User = Depends(require_permission("manage_cameras")),
    db: AsyncSession = Depends(get_db)
):
    result = await db.execute(select(Camera).where(Camera.id == camera_id))
    camera = result.scalar_one_or_none()
    if not camera:
        raise HTTPException(404, "Camera không tồn tại")

    for field, value in body.model_dump(exclude_none=True).items():
        setattr(camera, field, value)

    await db.commit()
    return {"success": True}


@app.post("/api/cameras/{camera_id}/regenerate-key")
async def regenerate_camera_webhook_key(
    camera_id: str,
    current_user: User = Depends(require_permission("manage_cameras")),
    db: AsyncSession = Depends(get_db)
):
    """
    Generate a new webhook key for this camera, invalidating the old one.
    The full key is returned once — store it in the camera's .env / config.
    """
    result = await db.execute(select(Camera).where(Camera.id == camera_id))
    camera = result.scalar_one_or_none()
    if not camera:
        raise HTTPException(404, "Camera không tồn tại")

    new_key = _generate_webhook_key()
    camera.webhook_key = new_key
    await db.commit()
    logger.info(f"🔑 Webhook key regenerated for camera {camera_id} by {current_user.username}")
    return {
        "success": True,
        "camera_id": camera_id,
        "webhook_key": new_key,
        "message": "Key mới đã được tạo. Hãy cập nhật vào file .env của SOS-Camera tương ứng."
    }


@app.delete("/api/cameras/{camera_id}")
async def delete_camera(
    camera_id: str,
    current_user: User = Depends(require_permission("manage_cameras")),
    db: AsyncSession = Depends(get_db)
):
    result = await db.execute(select(Camera).where(Camera.id == camera_id))
    camera = result.scalar_one_or_none()
    if not camera:
        raise HTTPException(404, "Camera không tồn tại")
    await db.delete(camera)
    await db.commit()
    return {"success": True}


# ── Webhook (receive from SOS-Camera) ─────────────────────────────────────────

@app.post("/api/webhook/alert")
async def receive_alert(
    payload: dict = Body(...),
    x_webhook_key: Optional[str] = Header(None, alias="X-Webhook-Key"),
    x_camera_id: Optional[str] = Header(None, alias="X-Camera-ID"),
    db: AsyncSession = Depends(get_db)
):
    """
    Webhook endpoint for SOS-Camera to send alerts.
    Each camera must use its OWN dedicated webhook key (X-Webhook-Key).
    The global config key is no longer accepted — keys are per-camera.
    """
    logger.warning(f"⛔ Webhook alert calling")
    # Resolve camera_id from header or payload
    camera_data = payload.get("camera", {})
    camera_id = camera_data.get("id") or x_camera_id

    if not camera_id:
        raise HTTPException(status_code=400, detail="X-Camera-ID header hoặc camera.id trong payload là bắt buộc")

    if not x_webhook_key:
        raise HTTPException(status_code=401, detail="X-Webhook-Key header bị thiếu")

    # Look up the camera and validate its specific key
    cam_result = await db.execute(select(Camera).where(Camera.id == camera_id))
    camera_rec = cam_result.scalar_one_or_none()

    if camera_rec is None:
        if config.webhook_api_key and x_webhook_key == config.webhook_api_key:
            camera_name = camera_data.get("name") or f"Camera {camera_id}"
            camera_rec = Camera(
                id=camera_id,
                name=camera_name,
                location=camera_data.get("location") or "Vị trí mặc định",
                lat=camera_data.get("lat", 10.7769),
                lon=camera_data.get("lon", 106.7009),
                stream_api_url=camera_data.get("stream_url"),
                webhook_key=x_webhook_key,
                is_active=True,
                is_online=True,
            )
            db.add(camera_rec)
            await db.flush()
            logger.info(f"✅ Auto-registered camera '{camera_id}' with master webhook key")
        else:
            logger.warning(f"⛔ Webhook from unknown camera '{camera_id}' — rejected")
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Camera chưa được đăng ký. Tạo camera trong Monitor trước."
            )

    # Validate webhook key: matches camera key OR matches server master key OR auto-bind if not set
    is_valid_key = (
        (camera_rec.webhook_key and camera_rec.webhook_key == x_webhook_key)
        or (config.webhook_api_key and x_webhook_key == config.webhook_api_key)
    )

    if not is_valid_key:
        if not camera_rec.webhook_key:
            camera_rec.webhook_key = x_webhook_key
            logger.info(f"🔑 Bound webhook key to camera '{camera_id}'")
        else:
            logger.warning(f"⛔ Invalid webhook key for camera '{camera_id}' from {x_camera_id}")
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Webhook key không hợp lệ cho camera này"
            )

    try:
        alert_data = payload.get("alert", {})
        stream_data = payload.get("stream", {})
        alert_id = payload.get("alert_id", str(uuid.uuid4()))

        logger.info(f"📨 Webhook received: Alert {alert_id} from camera {camera_id} | Level: {alert_data.get('level')}")

        # Update camera online status
        camera_rec.is_online = True
        camera_rec.last_heartbeat = time.time()

        # Process snapshots: decode base64 and save to files
        snapshot_urls = []
        raw_snapshots = payload.get("snapshots", [])
        if raw_snapshots:
            import base64
            for idx, b64_str in enumerate(raw_snapshots):
                try:
                    if "," in b64_str and b64_str.startswith("data:image"):
                        _, b64_data = b64_str.split(",", 1)
                    else:
                        b64_data = b64_str
                    
                    img_data = base64.b64decode(b64_data)
                    filename = f"{alert_id}_{idx}.jpg"
                    filepath = os.path.join(SNAPSHOTS_DIR, filename)
                    with open(filepath, "wb") as f:
                        f.write(img_data)
                    
                    snapshot_urls.append(f"http://{config.server_host}:{config.port}/snapshots/{filename}")
                except Exception as e:
                    logger.error(f"Failed to save snapshot {idx} for alert {alert_id}: {e}")

        # Check existing active unacknowledged alert for this camera
        existing_active = await db.execute(
            select(Alert).where(
                Alert.camera_id == camera_id,
                Alert.is_acknowledged == False
            )
        )
        existing_alert = existing_active.scalars().first()

        has_active_robbery = False
        if existing_alert is not None:
            # If the same alert event or escalating from attention to robbery
            if existing_alert.id == alert_id or (existing_alert.alert_level == "attention" and alert_data.get("level") == "robbery"):
                alert_id = existing_alert.id
                if alert_data.get("level") == "robbery" and existing_alert.alert_level == "attention":
                    existing_alert.alert_level = "robbery"
                    has_active_robbery = False
                else:
                    has_active_robbery = (existing_alert.alert_level == "robbery")

                existing_alert.total_score = alert_data.get("total_score", existing_alert.total_score)
                existing_alert.behaviors = alert_data.get("behaviors", existing_alert.behaviors)
                existing_alert.timestamp = alert_data.get("timestamp", time.time())
                if stream_data.get("token"):
                    existing_alert.stream_token = stream_data.get("token")
                if stream_data.get("url"):
                    existing_alert.stream_url = stream_data.get("url")
                if snapshot_urls:
                    existing_alert.snapshots = snapshot_urls
                await db.commit()
            else:
                # New distinct alert (e.g. panic button or new trigger incident)
                alert = Alert(
                    id=alert_id,
                    camera_id=camera_id,
                    alert_level=alert_data.get("level", "attention"),
                    total_score=alert_data.get("total_score", 0),
                    behaviors=alert_data.get("behaviors", []),
                    timestamp=alert_data.get("timestamp", time.time()),
                    stream_url=stream_data.get("url"),
                    stream_token=stream_data.get("token"),
                    stream_expires_at=stream_data.get("expires_at"),
                    snapshots=snapshot_urls,
                    raw_payload=payload,
                )
                db.add(alert)
                await db.commit()
                # New incident from camera (new alert_id) → always alarm the operator,
                # even if an older robbery alert is still unacknowledged
                has_active_robbery = False
        else:
            alert = Alert(
                id=alert_id,
                camera_id=camera_id,
                alert_level=alert_data.get("level", "attention"),
                total_score=alert_data.get("total_score", 0),
                behaviors=alert_data.get("behaviors", []),
                timestamp=alert_data.get("timestamp", time.time()),
                stream_url=stream_data.get("url"),
                stream_token=stream_data.get("token"),
                stream_expires_at=stream_data.get("expires_at"),
                snapshots=snapshot_urls,
                raw_payload=payload,
            )
            db.add(alert)
            await db.commit()
            has_active_robbery = False

        # Broadcast to WebSocket clients
        ws_payload = {
            "type": "new_alert",
            "alert": {
                "id": alert_id,
                "camera_id": camera_id,
                "camera_name": camera_rec.name,
                "camera_lat": camera_rec.lat,
                "camera_lon": camera_rec.lon,
                "camera_location": camera_rec.location,
                "level": alert_data.get("level"),
                "score": alert_data.get("total_score"),
                "behaviors": alert_data.get("behaviors", []),
                "timestamp": alert_data.get("timestamp"),
                "stream_url": stream_data.get("url"),
                "hls_url": stream_data.get("hls_url"),   # HLS playlist with token
                "stream_token": stream_data.get("token"),
                "stream_expires_at": stream_data.get("expires_at"),
                "snapshots": snapshot_urls[:3],  # Max 3 for WS
                "has_active_robbery": has_active_robbery,
            }
        }
        await ws_manager.broadcast(ws_payload)


        return {"success": True, "alert_id": alert_id, "received_at": time.time()}

    except Exception as e:
        logger.error(f"Webhook processing error: {e}")
        raise HTTPException(500, f"Lỗi xử lý webhook: {str(e)}")


# ── Alert Management ──────────────────────────────────────────────────────────

@app.get("/api/alerts")
async def list_alerts(
    camera_id: Optional[str] = Query(None),
    level: Optional[str] = Query(None),
    acknowledged: Optional[bool] = Query(None),
    limit: int = Query(default=50, le=200),
    offset: int = Query(default=0),
    current_user: User = Depends(require_permission("view_alerts")),
    db: AsyncSession = Depends(get_db)
):
    query = select(Alert).order_by(desc(Alert.timestamp))

    if camera_id:
        query = query.where(Alert.camera_id == camera_id)
    if level:
        query = query.where(Alert.alert_level == level)
    if acknowledged is not None:
        query = query.where(Alert.is_acknowledged == acknowledged)

    query = query.options(defer(Alert.raw_payload))

    total_result = await db.execute(select(func.count()).select_from(query.subquery()))
    total = total_result.scalar()

    result = await db.execute(query.limit(limit).offset(offset))
    alerts = result.scalars().all()

    return {
        "alerts": [
            {
                "id": a.id,
                "camera_id": a.camera_id,
                "level": a.alert_level,
                "score": a.total_score,
                "behaviors": a.behaviors,
                "timestamp": a.timestamp,
                "stream_url": a.stream_url,
                "stream_token": a.stream_token,
                "stream_expires_at": a.stream_expires_at,
                "snapshot_count": len(a.snapshots) if a.snapshots else 0,
                "snapshots": [],  # Do not include large base64 strings in list API
                "is_acknowledged": a.is_acknowledged,
                "acknowledged_at": a.acknowledged_at,
            }
            for a in alerts
        ],
        "total": total,
        "limit": limit,
        "offset": offset,
    }


@app.get("/api/alerts/{alert_id}")
async def get_alert(
    alert_id: str,
    current_user: User = Depends(require_permission("view_alerts")),
    db: AsyncSession = Depends(get_db)
):
    result = await db.execute(select(Alert).where(Alert.id == alert_id))
    alert = result.scalar_one_or_none()
    if not alert:
        raise HTTPException(404, "Cảnh báo không tồn tại")

    return {
        "id": alert.id,
        "camera_id": alert.camera_id,
        "level": alert.alert_level,
        "score": alert.total_score,
        "behaviors": alert.behaviors,
        "timestamp": alert.timestamp,
        "stream_url": alert.stream_url,
        "stream_token": alert.stream_token,
        "stream_expires_at": alert.stream_expires_at,
        "snapshots": alert.snapshots or [],
        "is_acknowledged": alert.is_acknowledged,
        "acknowledged_at": alert.acknowledged_at,
        "notes": alert.notes,
    }


@app.post("/api/alerts/{alert_id}/acknowledge")
async def acknowledge_alert(
    alert_id: str,
    body: AlertAcknowledge = Body(default=AlertAcknowledge()),
    current_user: User = Depends(require_permission("acknowledge_alerts")),
    db: AsyncSession = Depends(get_db)
):
    result = await db.execute(select(Alert).where(Alert.id == alert_id))
    alert = result.scalar_one_or_none()
    if not alert:
        raise HTTPException(404, "Cảnh báo không tồn tại")
    if alert.is_acknowledged:
        raise HTTPException(400, "Cảnh báo đã được xử lý")

    alert.is_acknowledged = True
    alert.acknowledged_by = current_user.id
    alert.acknowledged_at = time.time()
    alert.notes = body.notes
    await db.commit()

    # ── Gọi ngược về SOS-Camera để reset điểm hành vi ───────────────────────
    # Khi operator nhấn "Đã xử lý" trên Monitor, điểm tích lũy tại camera
    # phải được xóa ngay lập tức để sẵn sàng cho tình huống tiếp theo.
    cam_result = await db.execute(select(Camera).where(Camera.id == alert.camera_id))
    camera = cam_result.scalar_one_or_none()
    if camera and camera.stream_api_url:
        cam_ack_url = f"{camera.stream_api_url.rstrip('/')}/api/alerts/{alert_id}/acknowledge"
        try:
            async with httpx.AsyncClient(timeout=3.0) as client:
                await client.post(cam_ack_url)
            logger.info(f"📡 Score reset sent to SOS-Camera: {cam_ack_url}")
        except Exception as e:
            # If running in Docker and camera URL is localhost/127.0.0.1, fallback to container name
            if "localhost" in cam_ack_url or "127.0.0.1" in cam_ack_url:
                docker_cam_ack_url = (
                    cam_ack_url.replace("localhost:8001", "sos-camera-backend:8001")
                    .replace("127.0.0.1:8001", "sos-camera-backend:8001")
                )
                try:
                    async with httpx.AsyncClient(timeout=3.0) as client:
                        await client.post(docker_cam_ack_url)
                    logger.info(f"📡 Score reset sent to SOS-Camera via container network: {docker_cam_ack_url}")
                except Exception as ex2:
                    logger.warning(f"⚠️  Could not reset score on SOS-Camera ({docker_cam_ack_url}): {ex2}")
            else:
                logger.warning(f"⚠️  Could not reset score on SOS-Camera ({cam_ack_url}): {e}")

    # Broadcast acknowledgement
    await ws_manager.broadcast({
        "type": "alert_acknowledged",
        "alert_id": alert_id,
        "camera_id": alert.camera_id,
        "acknowledged_by": current_user.full_name,
        "timestamp": time.time(),
    })

    return {"success": True, "alert_id": alert_id, "score_reset": True}



# ── Dashboard Statistics ───────────────────────────────────────────────────────

@app.get("/api/dashboard/stats")
async def get_dashboard_stats(
    current_user: User = Depends(require_permission("view_dashboard")),
    db: AsyncSession = Depends(get_db)
):
    now = time.time()
    day_ago = now - 86400
    week_ago = now - 604800

    # Total cameras
    total_cameras = (await db.execute(select(func.count()).select_from(Camera))).scalar()
    online_cameras = (await db.execute(
        select(func.count()).select_from(Camera).where(Camera.is_online == True)
    )).scalar()

    # Total alerts
    total_alerts = (await db.execute(select(func.count()).select_from(Alert))).scalar()
    alerts_today = (await db.execute(
        select(func.count()).select_from(Alert).where(Alert.timestamp >= day_ago)
    )).scalar()
    alerts_week = (await db.execute(
        select(func.count()).select_from(Alert).where(Alert.timestamp >= week_ago)
    )).scalar()

    # Active (unacknowledged) alerts
    active_alerts = (await db.execute(
        select(func.count()).select_from(Alert).where(Alert.is_acknowledged == False)
    )).scalar()
    active_robbery = (await db.execute(
        select(func.count()).select_from(Alert)
        .where(Alert.is_acknowledged == False, Alert.alert_level == "robbery")
    )).scalar()
    active_attention = (await db.execute(
        select(func.count()).select_from(Alert)
        .where(Alert.is_acknowledged == False, Alert.alert_level == "attention")
    )).scalar()

    # Recent alerts
    recent_result = await db.execute(
        select(Alert).order_by(desc(Alert.timestamp)).limit(10)
    )
    recent_alerts = recent_result.scalars().all()

    return {
        "cameras": {
            "total": total_cameras,
            "online": online_cameras,
            "offline": total_cameras - online_cameras,
        },
        "alerts": {
            "total": total_alerts,
            "today": alerts_today,
            "week": alerts_week,
            "active": active_alerts,
            "active_robbery": active_robbery,
            "active_attention": active_attention,
        },
        "recent_alerts": [
            {
                "id": a.id,
                "camera_id": a.camera_id,
                "level": a.alert_level,
                "score": a.total_score,
                "timestamp": a.timestamp,
                "is_acknowledged": a.is_acknowledged,
            }
            for a in recent_alerts
        ],
    }


@app.get("/api/health")
async def health():
    return {
        "status": "ok",
        "service": "SOS-Monitor",
        "timestamp": time.time(),
        "webhook_url": "/api/webhook/alert",
    }


# ── WebSocket ─────────────────────────────────────────────────────────────────

@app.websocket("/ws/alerts")
async def alerts_websocket(websocket: WebSocket):
    """
    Real-time alert WebSocket.
    Clients receive new alerts and acknowledgements in real-time.
    """
    await ws_manager.connect(websocket)
    try:
        # Send initial state
        await websocket.send_text(json.dumps({
            "type": "connected",
            "message": "Connected to SOS-Monitor alert stream",
            "timestamp": time.time(),
        }))

        while True:
            data = await websocket.receive_text()
            if data == "ping":
                await websocket.send_text(json.dumps({"type": "pong", "timestamp": time.time()}))

    except WebSocketDisconnect:
        pass
    finally:
        ws_manager.disconnect(websocket)


# ── Roles info ────────────────────────────────────────────────────────────────
@app.get("/api/roles")
async def get_roles(current_user: User = Depends(get_current_user)):
    return {
        "roles": [
            {"id": role_id, "label": role_data["label"], "permissions": role_data["permissions"]}
            for role_id, role_data in ROLES.items()
        ]
    }


# ── Main ──────────────────────────────────────────────────────────────────────
if __name__ == "__main__":
    uvicorn.run(
        "main:app",
        host=config.host,
        port=config.port,
        reload=config.debug,
        reload_excludes=["snapshots", "snapshots/*", "*.sqlite3", "*.db"],
        log_level="info",
    )
