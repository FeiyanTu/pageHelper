"""认证：邮箱登录 / 注册（复用 fmea 库 users 表，仅新增不删改）。

- 密码哈希：sha256(password + JWT_SECRET)，与 fmea-agent 完全一致
- Token：JWT（HS256，JWT_SECRET 与 fmea 一致），7 天有效
- 只读 users 表 / 只做 INSERT，不修改其他字段与其他表
"""
import datetime
import hashlib
import logging

import psycopg2
import psycopg2.extras
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jose import JWTError, jwt

from app.core.config import settings
from app.db import close_conn, get_conn

logger = logging.getLogger(__name__)

_bearer = HTTPBearer(auto_error=False)


def hash_password(password: str) -> str:
    return hashlib.sha256((password + settings.JWT_SECRET).encode()).hexdigest()


def verify_password(password: str, hash_str: str) -> bool:
    return hash_password(password) == hash_str


def create_token(user: dict) -> str:
    payload = {
        "user_id": user["id"],
        "username": user.get("username", ""),
        "email": user.get("email", ""),
        "display_name": user.get("display_name", ""),
        "role": user.get("role", "user"),
        "exp": datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(
            days=settings.TOKEN_EXPIRE_DAYS),
    }
    return jwt.encode(payload, settings.JWT_SECRET, algorithm=settings.JWT_ALGORITHM)


def decode_token(token: str) -> dict:
    return jwt.decode(token, settings.JWT_SECRET, algorithms=[settings.JWT_ALGORITHM])


def get_user_by_email(email: str) -> dict | None:
    conn = get_conn()
    try:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute("SELECT * FROM users WHERE email = %s OR username = %s",
                        (email, email))
            row = cur.fetchone()
            return dict(row) if row else None
    finally:
        close_conn(conn)


def register_user(email: str, password: str, display_name: str = "") -> dict:
    """新增用户（邮箱唯一）。返回用户信息 dict。"""
    conn = get_conn()
    try:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute("SELECT id FROM users WHERE email = %s OR username = %s",
                        (email, email))
            if cur.fetchone():
                raise ValueError("该邮箱已注册")
            pw_hash = hash_password(password)
            cur.execute(
                """INSERT INTO users (username, password_hash, display_name, email, role_code, role)
                   VALUES (%s, %s, %s, %s, 'engineer', 'user') RETURNING id, username, email, display_name, role_code, role""",
                (email, pw_hash, display_name or email.split("@")[0], email))
            row = dict(cur.fetchone())
            conn.commit()
            return row
    finally:
        close_conn(conn)


def get_current_user(cred: HTTPAuthorizationCredentials | None = Depends(_bearer)) -> dict:
    if not cred:
        raise HTTPException(401, "未登录：请先登录")
    try:
        payload = decode_token(cred.credentials)
    except JWTError:
        raise HTTPException(401, "登录已失效，请重新登录")
    user = get_user_by_email(payload.get("email") or payload.get("username") or "")
    if not user:
        raise HTTPException(401, "用户不存在")
    return user
