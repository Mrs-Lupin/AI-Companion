"""Account credentials, revocable sessions and HTTP access checks."""
import hashlib
import hmac
import os
import secrets
from datetime import datetime, timedelta
from typing import Annotated

from fastapi import Depends, HTTPException, Request

from . import db
from .seed_data import PERSONAS

TOKEN_TTL_DAYS = 30
COOKIE_NAME = "velvet_session"


def _derive(password: str, salt: bytes) -> bytes:
    return hashlib.scrypt(password.encode("utf-8"), salt=salt, n=16384, r=8, p=1, dklen=32)


def hash_password(password: str) -> str:
    salt = os.urandom(16)
    return f"scrypt${salt.hex()}${_derive(password, salt).hex()}"


def verify_password(password: str, stored: str) -> bool:
    if not isinstance(stored, str) or not isinstance(password, str):
        return False
    try:
        scheme, salt_hex, digest_hex = stored.split("$")
        salt, expected = bytes.fromhex(salt_hex), bytes.fromhex(digest_hex)
        if scheme != "scrypt" or len(salt) != 16 or len(expected) != 32:
            return False
        return hmac.compare_digest(_derive(password, salt), expected)
    except (ValueError, TypeError):
        return False


def token_digest(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def issue_token(conn, user_id: str) -> str:
    raw = secrets.token_urlsafe(32)
    created = db.now()
    expires = datetime.fromisoformat(created) + timedelta(days=TOKEN_TTL_DAYS)
    db.insert(conn, "auth_sessions", dict(token_hash=token_digest(raw), user_id=user_id,
                                          expires_at=expires.isoformat(timespec="microseconds"), created_at=created))
    return raw


def public_user(row: dict) -> dict:
    return {k: row[k] for k in ("id", "username", "display_name", "role", "created_at")}


def _claim_legacy(conn, user_id):
    conn.execute("UPDATE sessions SET user_id=? WHERE user_id IS NULL", (user_id,))
    conn.execute("UPDATE characters SET owner_user_id=? WHERE is_builtin=0 AND owner_user_id IS NULL", (user_id,))
    seeds = [p["id"] for p in PERSONAS] + ["persona_male"]
    conn.execute(f"""UPDATE personas SET user_id=? WHERE user_id IS NULL
                     AND id NOT IN ({','.join('?' for _ in seeds)})""", (user_id, *seeds))
    # A legacy custom default could have deactivated the shared seed.
    conn.execute("""UPDATE personas SET is_default=1 WHERE id='persona_default'
                    AND NOT EXISTS (SELECT 1 FROM personas WHERE user_id IS NULL AND is_default=1)""")


def register(username: str, password: str, display_name: str | None = None):
    password_hash = hash_password(password)
    with db.connect(write=True) as conn:
        first = conn.execute("SELECT 1 FROM users LIMIT 1").fetchone() is None
        if conn.execute("SELECT 1 FROM users WHERE username=?", (username,)).fetchone():
            raise HTTPException(409, "该用户名已被注册")
        row = dict(id=db.uid("user"), username=username, display_name=display_name or username,
                   password_hash=password_hash, role="admin" if first else "user", created_at=db.now())
        db.insert(conn, "users", row)
        if first:
            _claim_legacy(conn, row["id"])
        return issue_token(conn, row["id"]), public_user(row)


def login(username: str, password: str):
    with db.connect() as conn:
        row = conn.execute("SELECT * FROM users WHERE username=?", (username,)).fetchone()
    if not row or not verify_password(password, row["password_hash"]):
        raise HTTPException(401, "用户名或密码错误")
    with db.connect(write=True) as conn:
        return issue_token(conn, row["id"]), public_user(row)


def extract_raw_token(request: Request) -> str | None:
    header = request.headers.get("authorization", "")
    if header.lower().startswith("bearer "):
        return header[7:].strip()
    return request.cookies.get(COOKIE_NAME)


def logout(request: Request):
    if raw := extract_raw_token(request):
        with db.connect(write=True) as conn:
            conn.execute("DELETE FROM auth_sessions WHERE token_hash=?", (token_digest(raw),))


def optional_user(request: Request) -> dict | None:
    raw = extract_raw_token(request)
    if not raw:
        return None
    with db.connect() as conn:
        row = conn.execute("""SELECT u.* FROM auth_sessions a JOIN users u ON u.id=a.user_id
                              WHERE a.token_hash=? AND a.expires_at>?""", (token_digest(raw), db.now())).fetchone()
        return public_user(row) if row else None


def require_user(user: Annotated[dict | None, Depends(optional_user)]) -> dict:
    if user is None:
        raise HTTPException(401, "请先登录账号后再继续")
    return user


def require_admin(user: Annotated[dict, Depends(require_user)]) -> dict:
    if user["role"] != "admin":
        raise HTTPException(403, "仅管理员账号可修改全局模型与密钥配置")
    return user
