"""
Xác thực và phân quyền — JWT + RBAC.

Giữ nguyên cách làm của SOS-Monitor (bảng ROLES tĩnh trong config). Thêm:
- `require_any_permission` cho endpoint chấp nhận nhiều quyền.
- `decode_token_optional` dùng cho WebSocket (token qua query ?token=).
"""
from datetime import datetime, timedelta, timezone
from typing import Optional

import bcrypt
from fastapi import Depends, HTTPException, Security, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jose import JWTError, jwt
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from config import ROLES, config
from database import get_db
from models import User

security = HTTPBearer()


def hash_password(password: str) -> str:
    """Băm mật khẩu bằng bcrypt (có salt ngẫu nhiên) trước khi lưu DB."""
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()


def verify_password(plain: str, hashed: str) -> bool:
    """So mật khẩu người dùng nhập với bản băm trong DB."""
    try:
        return bcrypt.checkpw(plain.encode(), hashed.encode())
    except Exception:
        return False


def create_access_token(user_id: str, username: str, role: str) -> str:
    """Tạo JWT đăng nhập chứa mã người dùng, tên, vai trò và hạn dùng."""
    now = datetime.now(timezone.utc)
    payload = {
        "sub": user_id,
        "username": username,
        "role": role,
        "exp": now + timedelta(minutes=config.jwt_expire_minutes),
        "iat": now,
    }
    return jwt.encode(payload, config.jwt_secret, algorithm=config.jwt_algorithm)


def decode_token(token: str) -> dict:
    """Giải mã và kiểm tra chữ ký/hạn của JWT; sai thì trả lỗi 401."""
    try:
        return jwt.decode(token, config.jwt_secret, algorithms=[config.jwt_algorithm])
    except JWTError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token không hợp lệ hoặc đã hết hạn",
            headers={"WWW-Authenticate": "Bearer"},
        )


def decode_token_optional(token: Optional[str]) -> Optional[dict]:
    """Giải mã token nhưng không ném lỗi — dùng cho WebSocket."""
    if not token:
        return None
    try:
        return jwt.decode(token, config.jwt_secret, algorithms=[config.jwt_algorithm])
    except JWTError:
        return None


async def get_current_user(
    credentials: HTTPAuthorizationCredentials = Security(security),
    db: AsyncSession = Depends(get_db),
) -> User:
    """Dependency của FastAPI: lấy người dùng đang đăng nhập từ header Authorization: Bearer <JWT>."""
    payload = decode_token(credentials.credentials)
    result = await db.execute(
        select(User).where(User.id == payload.get("sub"), User.is_active == True)  # noqa: E712
    )
    user = result.scalar_one_or_none()
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Người dùng không tồn tại hoặc đã bị vô hiệu hóa",
        )
    return user


def _perms(user: User) -> list:
    """Danh sách quyền của vai trò người dùng (bảng ROLES trong config)."""
    return ROLES.get(user.role, {}).get("permissions", []) or []


def has_permission(user: User, permission: str) -> bool:
    """Người dùng có quyền này không ('*' = toàn quyền)."""
    perms = _perms(user)
    return "*" in perms or permission in perms


def require_permission(permission: str):
    """Tạo dependency chặn API nếu người dùng thiếu quyền (lỗi 403)."""
    async def check(current_user: User = Depends(get_current_user)) -> User:
        """Kiểm tra quyền của người dùng hiện tại."""
        if not has_permission(current_user, permission):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Không có quyền thực hiện hành động này: {permission}",
            )
        return current_user
    return check


def create_stream_token(camera_id: str) -> tuple[str, float]:
    """
    Token xem luồng ngắn hạn, KHÔNG dùng `jwt_secret` — token này lộ ra trong
    URL (query string của HLS/ảnh), nên ký bằng khoá riêng và tách phạm vi
    theo `camera_id` để lộ một luồng không kéo theo lộ quyền truy cập khác.
    """
    now = datetime.now(timezone.utc)
    expires_at = now + timedelta(seconds=config.stream_token_ttl_seconds)
    payload = {"camera_id": camera_id, "purpose": "stream", "exp": expires_at}
    token = jwt.encode(payload, config.stream_token_secret, algorithm=config.jwt_algorithm)
    return token, expires_at.timestamp()


def verify_stream_token(token: Optional[str], camera_id: str) -> bool:
    """True nếu token hợp lệ, còn hạn, và đúng camera — không ném lỗi."""
    if not token:
        return False
    try:
        payload = jwt.decode(token, config.stream_token_secret, algorithms=[config.jwt_algorithm])
    except JWTError:
        return False
    return payload.get("purpose") == "stream" and payload.get("camera_id") == camera_id


def require_any_permission(*permissions: str):
    """Như require_permission nhưng chỉ cần có MỘT trong các quyền."""
    async def check(current_user: User = Depends(get_current_user)) -> User:
        """Kiểm tra người dùng có ít nhất một quyền trong danh sách."""
        if not any(has_permission(current_user, p) for p in permissions):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Không có quyền thực hiện hành động này: {' hoặc '.join(permissions)}",
            )
        return current_user
    return check
