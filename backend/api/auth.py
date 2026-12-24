"""Đăng nhập, thông tin người dùng hiện tại, bảng vai trò."""
import time
from typing import Optional

from fastapi import APIRouter, Body, Depends, HTTPException, Request, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from auth import (
    create_access_token, get_current_user, hash_password, verify_password,
)
from config import ROLES
from database import get_db
from models import User
from services.alert_service import audit

router = APIRouter(prefix="/api", tags=["auth"])


class LoginRequest(BaseModel):
    """Dữ liệu đăng nhập: tên đăng nhập + mật khẩu."""
    username: str
    password: str


class ChangePasswordRequest(BaseModel):
    """Dữ liệu đổi mật khẩu: mật khẩu cũ + mật khẩu mới."""
    current_password: str
    new_password: str


def _user_payload(user: User) -> dict:
    """Thông tin người dùng trả về frontend (kèm nhãn vai trò và danh sách quyền)."""
    role_info = ROLES.get(user.role, {})
    return {
        "id": user.id,
        "username": user.username,
        "full_name": user.full_name,
        "email": user.email,
        "role": user.role,
        "role_label": role_info.get("label", user.role),
        "permissions": role_info.get("permissions", []),
        "must_change_password": bool(user.must_change_password),
    }


@router.post("/auth/login")
async def login(body: LoginRequest, request: Request, db: AsyncSession = Depends(get_db)):
    """POST /api/auth/login: kiểm tra mật khẩu (bcrypt), trả JWT và thông tin người dùng, ghi nhật ký đăng nhập."""
    result = await db.execute(
        select(User).where(User.username == body.username, User.is_active == True)  # noqa: E712
    )
    user = result.scalar_one_or_none()

    if not user or not verify_password(body.password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Tên đăng nhập hoặc mật khẩu không đúng",
        )

    user.last_login = time.time()
    await audit(
        db, user_id=user.id, action="login", resource_type="user", resource_id=user.id,
        ip_address=request.client.host if request.client else None,
    )
    await db.commit()

    return {
        "access_token": create_access_token(user.id, user.username, user.role),
        "token_type": "bearer",
        "user": _user_payload(user),
    }


@router.get("/auth/me")
async def get_me(current_user: User = Depends(get_current_user)):
    """GET /api/auth/me: thông tin người dùng đang đăng nhập."""
    return {**_user_payload(current_user), "last_login": current_user.last_login}


@router.post("/auth/change-password")
async def change_password(
    body: ChangePasswordRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Đổi mật khẩu của chính mình — dùng cho luồng buộc đổi lần đầu."""
    if not verify_password(body.current_password, current_user.password_hash):
        raise HTTPException(400, "Mật khẩu hiện tại không đúng")
    if len(body.new_password) < 8:
        raise HTTPException(400, "Mật khẩu mới phải từ 8 ký tự")
    if body.new_password == body.current_password:
        raise HTTPException(400, "Mật khẩu mới phải khác mật khẩu cũ")

    current_user.password_hash = hash_password(body.new_password)
    current_user.must_change_password = False
    await audit(
        db, user_id=current_user.id, action="change_password",
        resource_type="user", resource_id=current_user.id,
    )
    await db.commit()
    return {"success": True}


@router.get("/roles")
async def get_roles(current_user: User = Depends(get_current_user)):
    """GET /api/roles: danh sách vai trò và quyền (cho màn quản lý người dùng)."""
    return {
        "roles": [
            {"id": rid, "label": r["label"], "permissions": r["permissions"]}
            for rid, r in ROLES.items()
        ]
    }
