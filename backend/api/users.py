"""Quản lý người dùng — cần quyền manage_users."""
import uuid
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from auth import hash_password, require_permission
from config import ROLES
from database import get_db
from models import User
from services.alert_service import audit

router = APIRouter(prefix="/api/users", tags=["users"])


class UserCreate(BaseModel):
    """Dữ liệu tạo người dùng (tên đăng nhập, mật khẩu, họ tên, vai trò, cửa hàng phụ trách)."""
    username: str
    password: str
    full_name: str
    email: Optional[str] = None
    role: str = "viewer"


class UserUpdate(BaseModel):
    """Dữ liệu sửa người dùng (chỉ trường được gửi mới đổi)."""
    full_name: Optional[str] = None
    email: Optional[str] = None
    role: Optional[str] = None
    is_active: Optional[bool] = None
    password: Optional[str] = None


@router.get("")
async def list_users(
    limit: int = Query(default=50, le=200),
    offset: int = Query(default=0),
    current_user: User = Depends(require_permission("manage_users")),
    db: AsyncSession = Depends(get_db),
):
    """GET /api/users: danh sách người dùng (phân trang), chỉ quản trị viên."""
    total = (await db.execute(select(func.count()).select_from(User))).scalar()
    result = await db.execute(
        select(User).order_by(User.created_at.desc()).limit(limit).offset(offset)
    )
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
                "must_change_password": bool(u.must_change_password),
            }
            for u in result.scalars().all()
        ],
        "total": total,
        "limit": limit,
        "offset": offset,
    }


@router.post("")
async def create_user(
    body: UserCreate,
    current_user: User = Depends(require_permission("manage_users")),
    db: AsyncSession = Depends(get_db),
):
    """POST /api/users: tạo người dùng, mật khẩu được băm bcrypt."""
    existing = await db.execute(select(User).where(User.username == body.username))
    if existing.scalar_one_or_none():
        raise HTTPException(400, "Tên đăng nhập đã tồn tại")
    if body.role not in ROLES:
        raise HTTPException(400, f"Vai trò không hợp lệ. Chọn: {list(ROLES.keys())}")
    if len(body.password) < 8:
        raise HTTPException(400, "Mật khẩu phải từ 8 ký tự")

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
    await audit(
        db, user_id=current_user.id, action="user_created",
        resource_type="user", resource_id=user.id, details={"role": body.role},
    )
    await db.commit()
    return {"success": True, "user_id": user.id, "username": user.username}


@router.put("/{user_id}")
async def update_user(
    user_id: str,
    body: UserUpdate,
    current_user: User = Depends(require_permission("manage_users")),
    db: AsyncSession = Depends(get_db),
):
    """PUT /api/users/{id}: sửa họ tên, email, vai trò, khoá/mở tài khoản; có mật khẩu mới (≥ 8 ký tự) thì băm lại bằng bcrypt."""
    user = (await db.execute(select(User).where(User.id == user_id))).scalar_one_or_none()
    if not user:
        raise HTTPException(404, "Người dùng không tồn tại")
    if user.role == "super_admin" and current_user.role != "super_admin":
        raise HTTPException(403, "Không thể chỉnh sửa tài khoản quản trị cao cấp")

    if body.full_name is not None:
        user.full_name = body.full_name
    if body.email is not None:
        user.email = body.email
    if body.role is not None:
        if body.role not in ROLES:
            raise HTTPException(400, f"Vai trò không hợp lệ. Chọn: {list(ROLES.keys())}")
        user.role = body.role
    if body.is_active is not None:
        user.is_active = body.is_active
    if body.password:
        if len(body.password) < 8:
            raise HTTPException(400, "Mật khẩu phải từ 8 ký tự")
        user.password_hash = hash_password(body.password)
        user.must_change_password = False

    await audit(
        db, user_id=current_user.id, action="user_updated",
        resource_type="user", resource_id=user.id,
    )
    await db.commit()
    return {"success": True}


@router.delete("/{user_id}")
async def delete_user(
    user_id: str,
    current_user: User = Depends(require_permission("manage_users")),
    db: AsyncSession = Depends(get_db),
):
    """DELETE /api/users/{id}: xoá người dùng; không cho xoá tài khoản đang đăng nhập, chỉ super_admin xoá được super_admin."""
    if user_id == current_user.id:
        raise HTTPException(400, "Không thể xóa tài khoản đang đăng nhập")
    user = (await db.execute(select(User).where(User.id == user_id))).scalar_one_or_none()
    if not user:
        raise HTTPException(404, "Người dùng không tồn tại")
    if user.role == "super_admin" and current_user.role != "super_admin":
        raise HTTPException(403, "Không thể xóa tài khoản quản trị cao cấp")

    await db.delete(user)
    await audit(
        db, user_id=current_user.id, action="user_deleted",
        resource_type="user", resource_id=user_id,
    )
    await db.commit()
    return {"success": True}
