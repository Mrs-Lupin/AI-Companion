"""Account credentials, revocable sessions and HTTP access checks."""
import asyncio
import hashlib
import hmac
import os
import re
import secrets
import smtplib
import ssl
from email.message import EmailMessage
from datetime import datetime, timedelta
from typing import Annotated

from fastapi import Depends, HTTPException, Request

from . import config, db
from .services import wallet_service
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
    return wallet_service.enrich_public_user(row)

def _claim_legacy(conn, user_id):
    conn.execute("UPDATE sessions SET user_id=? WHERE user_id IS NULL", (user_id,))
    conn.execute("UPDATE characters SET owner_user_id=? WHERE is_builtin=0 AND owner_user_id IS NULL", (user_id,))
    seeds = [p["id"] for p in PERSONAS] + ["persona_male"]
    conn.execute(f"""UPDATE personas SET user_id=? WHERE user_id IS NULL
                     AND id NOT IN ({','.join('?' for _ in seeds)})""", (user_id, *seeds))
    # A legacy custom default could have deactivated the shared seed.
    conn.execute("""UPDATE personas SET is_default=1 WHERE id='persona_default'
                    AND NOT EXISTS (SELECT 1 FROM personas WHERE user_id IS NULL AND is_default=1)""")


def _enabled(row):
    if row["is_disabled"]:
        raise HTTPException(403, "该账号已被管理员停用")


def _migrate_guest(conn, guest_id: str | None, target_uid: str):
    if not guest_id or guest_id == target_uid:
        return
    if not conn.execute("SELECT 1 FROM users WHERE id=? AND is_guest=1", (guest_id,)).fetchone():
        return
    conn.execute("UPDATE sessions SET user_id=? WHERE user_id=?", (target_uid, guest_id))
    conn.execute("UPDATE characters SET owner_user_id=? WHERE owner_user_id=?", (target_uid, guest_id))
    has_default = conn.execute("SELECT 1 FROM personas WHERE user_id=? AND is_default=1", (target_uid,)).fetchone()
    if has_default:
        conn.execute("UPDATE personas SET is_default=0 WHERE user_id=?", (guest_id,))
    conn.execute("UPDATE personas SET user_id=? WHERE user_id=?", (target_uid, guest_id))
    conn.execute("""INSERT OR IGNORE INTO user_bookmarks (user_id, character_id, created_at)
                    SELECT ?, character_id, created_at FROM user_bookmarks WHERE user_id=?""",
                 (target_uid, guest_id))
    conn.execute("UPDATE telemetry_events SET user_id=? WHERE user_id=?", (target_uid, guest_id))
    conn.execute("DELETE FROM users WHERE id=? AND is_guest=1", (guest_id,))


def _create_user(conn, username, password_hash, display_name, email, verified=False):
    first = conn.execute("SELECT 1 FROM users WHERE COALESCE(is_guest, 0)=0 LIMIT 1").fetchone() is None
    now = db.now()
    row = dict(id=db.uid("user"), username=username, display_name=display_name or username,
               password_hash=password_hash, role="admin" if first else "user", created_at=now,
               email=email, email_verified=verified, is_disabled=False, is_guest=False, last_active_at=now)
    db.insert(conn, "users", row)
    wallet_service.grant_signup_bonus(conn, row)
    if first:
        _claim_legacy(conn, row["id"])
    return row


def create_guest():
    now = db.now()
    with db.connect(write=True) as conn:
        username = "guest_" + secrets.token_hex(6)
        while conn.execute("SELECT 1 FROM users WHERE username=?", (username,)).fetchone():
            username = "guest_" + secrets.token_hex(6)
        row = dict(id=db.uid("guest"), username=username, display_name="试玩访客",
                   password_hash=hash_password(secrets.token_urlsafe(24)), role="user",
                   created_at=now, email=None, email_verified=False, is_disabled=False,
                   is_guest=True, credits=3, last_active_at=now)
        db.insert(conn, "users", row)
        db.insert(conn, "credit_ledger", dict(id=db.uid("ledger"), user_id=row["id"], delta=3,
                                              balance_after=3, kind="guest_trial",
                                              note="游客免登录试玩礼遇（3 轮体验）", created_at=now))
        return issue_token(conn, row["id"]), public_user(row)


def register(username: str, password: str, display_name: str | None = None, email: str | None = None,
             *, guest_id: str | None = None):
    password_hash = hash_password(password)
    email = email.lower() if email else None
    with db.connect(write=True) as conn:
        if conn.execute("SELECT 1 FROM users WHERE username=?", (username,)).fetchone():
            raise HTTPException(409, "该用户名已被注册")
        if email and conn.execute("SELECT 1 FROM users WHERE LOWER(email)=?", (email,)).fetchone():
            raise HTTPException(409, "该邮箱已被绑定")
        row = _create_user(conn, username, password_hash, display_name, email)
        _migrate_guest(conn, guest_id, row["id"])
        return issue_token(conn, row["id"]), public_user(row)


def _sign_in(conn, uid, **changes):
    row = db.get(conn, "users", uid)
    _enabled(row)
    changes["last_active_at"] = db.now()
    db.update(conn, "users", uid, changes)
    return issue_token(conn, uid), public_user(row | changes)


def login(username: str, password: str, *, guest_id: str | None = None):
    with db.connect() as conn:
        row = conn.execute("SELECT * FROM users WHERE (username=? OR LOWER(email)=?) AND COALESCE(is_guest, 0)=0",
                           (username, username.lower())).fetchone()
    if not row or not verify_password(password, row["password_hash"]):
        raise HTTPException(401, "用户名或密码错误")
    with db.connect(write=True) as conn:
        _migrate_guest(conn, guest_id, row["id"])
        return _sign_in(conn, row["id"])


def update_profile(uid: str, *, display_name: str | None = None,
                   current_password: str | None = None, new_password: str | None = None) -> dict:
    with db.connect(write=True) as conn:
        row = db.get(conn, "users", uid)
        if not row or row.get("is_guest"):
            raise HTTPException(403, "请先注册正式账号后再修改个人资料")
        changes: dict = {}
        if display_name is not None:
            changes["display_name"] = display_name
        if new_password is not None:
            if not current_password or not verify_password(current_password, row["password_hash"]):
                raise HTTPException(401, "当前密码不正确")
            changes["password_hash"] = hash_password(new_password)
        if changes:
            db.update(conn, "users", uid, changes)
        return public_user(db.get(conn, "users", uid))


def _send_smtp(cfg, email, code):
    message = EmailMessage()
    message["Subject"] = "Velvet 登录验证码"
    message["From"] = cfg.smtp_from or cfg.smtp_user
    message["To"] = email
    message.set_content(f"你的 Velvet 登录验证码为 {code}，10 分钟内有效。请勿转发。如非本人操作，请忽略。")
    message.add_alternative(f"<p>你的 Velvet 登录验证码</p><h2>{code}</h2>"
                            "<p>10 分钟内有效，请勿转发。如非本人操作，请忽略。</p>", subtype="html")
    context = ssl.create_default_context()
    secure = cfg.smtp_port == 465
    server = (smtplib.SMTP_SSL(cfg.smtp_host, cfg.smtp_port, timeout=10, context=context)
              if secure else smtplib.SMTP(cfg.smtp_host, cfg.smtp_port, timeout=10))
    with server:
        if not secure:
            server.starttls(context=context)
        server.login(cfg.smtp_user, cfg.smtp_password)
        server.send_message(message, to_addrs=[email])


async def send_email_code(email, *, preview):
    email = email.lower()
    cfg = config.settings()
    code = f"{secrets.randbelow(1_000_000):06d}"
    cid = db.uid("code")
    # Reserve the cooldown transactionally, then release the lock before SMTP.
    with db.connect(write=True) as conn:
        now = db.now()
        created = datetime.fromisoformat(now)
        last = conn.execute("SELECT created_at FROM email_codes WHERE email=? ORDER BY created_at DESC LIMIT 1",
                            (email,)).fetchone()
        if last and created - datetime.fromisoformat(last[0]) < timedelta(seconds=60):
            raise HTTPException(429, "验证码发送过于频繁，请 60 秒后再试")
        preview = preview or conn.execute("SELECT 1 FROM users WHERE COALESCE(is_guest, 0)=0 LIMIT 1").fetchone() is None
        conn.execute("UPDATE email_codes SET used_at=?, code_preview=NULL WHERE email=? AND used_at IS NULL",
                     (now, email))
        db.insert(conn, "email_codes", dict(id=cid, email=email, created_at=now,
                  code_hash=token_digest(email + ":" + code), code_preview=None if cfg.smtp_configured else code,
                  expires_at=(created + timedelta(minutes=10)).isoformat(timespec="microseconds")))
    if cfg.smtp_configured:
        try:
            await asyncio.to_thread(_send_smtp, cfg, email, code)
        except (OSError, ValueError, smtplib.SMTPException) as exc:
            with db.connect(write=True) as conn:
                conn.execute("DELETE FROM email_codes WHERE id=?", (cid,))
            raise HTTPException(502, "邮件发送失败，请检查 SMTP 配置或稍后重试") from exc
        return dict(delivery="smtp")
    return dict(delivery="local_preview", dev_code=code if preview else None)


def verify_email_login(email, code, display_name=None, *, guest_id: str | None = None):
    email = email.lower()
    with db.connect(write=True) as conn:
        now = db.now()
        row = conn.execute("""SELECT * FROM email_codes WHERE email=? AND purpose='login'
                              AND used_at IS NULL AND expires_at>? ORDER BY created_at DESC LIMIT 1""",
                           (email, now)).fetchone()
        if row and row["attempts"] >= 5:
            raise HTTPException(429, "验证码错误次数过多，请重新获取")
        if row and hmac.compare_digest(row["code_hash"], token_digest(email + ":" + code)):
            conn.execute("UPDATE email_codes SET used_at=?, code_preview=NULL WHERE id=?", (now, row["id"]))
            existing = conn.execute("SELECT id FROM users WHERE LOWER(email)=? AND COALESCE(is_guest, 0)=0", (email,)).fetchone()
            if existing:
                _migrate_guest(conn, guest_id, existing["id"])
                return _sign_in(conn, existing["id"], email_verified=True)
            prefix = email.split("@")[0]
            stem = re.sub(r"[^\w.-]", "_", prefix)[:26]
            username = stem if len(stem) >= 3 else stem + "_" + secrets.token_hex(2)
            while conn.execute("SELECT 1 FROM users WHERE username=?", (username,)).fetchone():
                username = stem + "_" + secrets.token_hex(2)
            user = _create_user(conn, username, hash_password(secrets.token_urlsafe(32)),
                                display_name or prefix[:60], email, verified=True)
            _migrate_guest(conn, guest_id, user["id"])
            return issue_token(conn, user["id"]), public_user(user)
        if row:
            conn.execute("UPDATE email_codes SET attempts=attempts+1 WHERE id=?", (row["id"],))
    # Exit the transaction normally so failed attempts survive the error response.
    raise HTTPException(401, "验证码错误或已过期")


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
        if row:
            _enabled(row)
            return public_user(db.decode(row))


def require_user(user: Annotated[dict | None, Depends(optional_user)]) -> dict:
    if user is None:
        raise HTTPException(401, "请先登录账号后再继续")
    return user


def require_admin(user: Annotated[dict, Depends(require_user)]) -> dict:
    if user["role"] != "admin":
        raise HTTPException(403, "仅管理员账号可修改全局模型与密钥配置")
    return user
