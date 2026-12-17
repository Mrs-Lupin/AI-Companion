"""Balance and ledger writes share one BEGIN IMMEDIATE transaction."""
import secrets
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException

from .. import db

SIGNUP_BONUS = 80
DAILY_CHECKIN_REGULAR = 25
DAILY_CHECKIN_VIP = 50
SHANGHAI_TZ = timezone(timedelta(hours=8))
ALPHABET = "23456789ABCDEFGHJKLMNPQRSTUVWXYZ"
RP = ("rp_turn", "scene_advance", "reroll", "branch", "proactive")
BASE_COSTS = dict.fromkeys((*RP, "inspiration", "memory_consolidate", "tts"), 1)
BASE_COSTS.update(story_compiler=3, polaroid=5, video=20)


def today_shanghai():
    return datetime.now(SHANGHAI_TZ).date().isoformat()


def _utc(value):
    try:
        stamp = datetime.fromisoformat(value)
        return stamp.astimezone(timezone.utc) if stamp.tzinfo else stamp.replace(tzinfo=timezone.utc)
    except (TypeError, ValueError, OverflowError):
        return None


def is_vip_active(vip_expires_at, ref_iso=None):
    expiry, ref = _utc(vip_expires_at), _utc(ref_iso or db.now())
    return bool(expiry and ref and expiry > ref)


def _price(kind, vip, limitless=False):
    base = BASE_COSTS[kind]
    if vip:
        return int(base * .8) if kind in ("story_compiler", "polaroid", "video") else 0
    return 2 if limitless and kind in RP else base


def calculate_cost(user, kind, *, live_provider, limitless=False):
    if not live_provider or user["role"] == "admin":
        return 0
    return _price(kind, is_vip_active(user.get("vip_expires_at")), limitless)


def pricing_sheet(is_vip=False):
    prices = {kind: _price(kind, is_vip) for kind in BASE_COSTS}
    prices["rp_turn_limitless"] = _price("rp_turn", is_vip, True)
    return prices


def enrich_public_user(row):
    public = {k: row[k] for k in ("id", "username", "display_name", "role", "created_at",
                                  "email", "email_verified", "is_disabled", "last_active_at")}
    return dict(public, is_guest=bool(row.get("is_guest")),
                credits=int(row["credits"] if row.get("credits") is not None else SIGNUP_BONUS),
                vip_expires_at=row.get("vip_expires_at"), is_vip=is_vip_active(row.get("vip_expires_at")),
                checked_in_today=row.get("last_checkin_date") == today_shanghai())


def _user(conn, uid):
    row = db.get(conn, "users", uid)
    if not row:
        raise HTTPException(404, "账号不存在")
    return row


def _ledger(conn, uid, delta, balance, kind, note, *, stamp=None, entry_id=None):
    db.insert(conn, "credit_ledger", dict(id=entry_id or db.uid("led"), user_id=uid, delta=delta,
              balance_after=balance, kind=kind, note=note[:200], created_at=stamp or db.now()))


def grant_signup_bonus(conn, user_row):
    user_row["credits"] = SIGNUP_BONUS
    _ledger(conn, user_row["id"], SIGNUP_BONUS, SIGNUP_BONUS, "signup_bonus", "新账号注册礼遇",
            stamp=user_row["created_at"])


def _change(conn, row, delta, kind, note, *, entry_id=None, **changes):
    balance = row["credits"] + delta
    if balance < 0:
        raise HTTPException(422, "调整后的水晶余额不能为负")
    db.update(conn, "users", row["id"], dict(changes, credits=balance))
    _ledger(conn, row["id"], delta, balance, kind, note, entry_id=entry_id)


def reserve_credits(user, kind, *, live_provider, limitless=False, note=""):
    if not live_provider:
        return None
    with db.connect(write=True) as conn:
        row = _user(conn, user["id"])
        cost = calculate_cost(row, kind, live_provider=True, limitless=limitless)
        if not cost:
            return None
        balance = row["credits"]
        if balance < cost:
            raise HTTPException(402, detail=dict(code="INSUFFICIENT_CREDITS", required=cost, balance=balance,
                message=f"灵感水晶不足（本次需 {cost} 水晶，当前剩余 {balance} 水晶），可每日签到或使用兑换码补充。"))
        entry_id = db.uid("led")
        _change(conn, row, -cost, kind, note or kind, entry_id=entry_id)
        return dict(user_id=row["id"], amount=cost, kind=kind, note=note or kind,
                    refunded=False, ledger_id=entry_id)


def refund_receipt(receipt, reason="上游服务异常自动退回"):
    if not receipt or receipt.get("refunded") or receipt.get("amount", 0) <= 0:
        return False
    # A deterministic refund ID also protects against duplicate callbacks with copied receipts.
    with db.connect(write=True) as conn:
        refund_id = "refund_" + receipt.setdefault("ledger_id", db.uid("led"))
        row = db.get(conn, "users", receipt["user_id"])
        if not row or db.get(conn, "credit_ledger", refund_id):
            return False
        _change(conn, row, receipt["amount"], "refund", f"{receipt['note']} · {reason}", entry_id=refund_id)
    receipt["refunded"] = True
    return True


refund_credits = refund_receipt


@contextmanager
def charge(user, kind, **kwargs):
    receipt = reserve_credits(user, kind, **kwargs)
    try:
        yield receipt
    except BaseException:
        refund_receipt(receipt)
        raise


def wallet_snapshot_conn(conn, user_id):
    row = enrich_public_user(_user(conn, user_id))
    vip = row["is_vip"]
    prices = pricing_sheet(vip)
    if row["role"] == "admin":
        prices = dict.fromkeys(prices, 0)
    return dict(credits=row["credits"], is_vip=vip, vip_expires_at=row["vip_expires_at"],
                checked_in_today=row["checked_in_today"], daily_reward=DAILY_CHECKIN_VIP if vip else DAILY_CHECKIN_REGULAR,
                pricing=prices, ledger=db.query(conn, """SELECT * FROM credit_ledger WHERE user_id=?
                    ORDER BY created_at DESC, rowid DESC LIMIT 30""", user_id))


def wallet_snapshot(user_id):
    with db.connect() as conn:
        return wallet_snapshot_conn(conn, user_id)


def daily_checkin(user_id):
    with db.connect(write=True) as conn:
        row = _user(conn, user_id)
        today = today_shanghai()
        if row["last_checkin_date"] == today:
            raise HTTPException(409, "今日已领取过签到水晶，明天再来吧")
        vip = is_vip_active(row["vip_expires_at"])
        reward = DAILY_CHECKIN_VIP if vip else DAILY_CHECKIN_REGULAR
        _change(conn, row, reward, "daily_checkin", f"{'VIP 双倍' if vip else '每日'}剧场签到 ({today})",
                last_checkin_date=today)
        return dict(reward=reward, wallet=wallet_snapshot_conn(conn, user_id))


def _vip_change(row, days):
    if not days:
        return {}
    now = _utc(db.now())
    start = max(now, _utc(row["vip_expires_at"]) or now)
    try:
        expiry = start + timedelta(days=days)
    except OverflowError:
        raise HTTPException(422, "VIP 有效期超出范围")
    return dict(vip_expires_at=expiry.isoformat() if expiry > now else None)


def admin_adjust_user_wallet(user_id, credits_delta, vip_days_delta, note):
    if not (credits_delta or vip_days_delta):
        raise HTTPException(422, "请输入水晶或 VIP 天数增减")
    with db.connect(write=True) as conn:
        row = _user(conn, user_id)
        label = note or "管理员调整"
        if vip_days_delta:
            label += f" · VIP {vip_days_delta:+d} 天"
        _change(conn, row, credits_delta, "admin_adjust", label, **_vip_change(row, vip_days_delta))


def create_redeem_codes(admin_id, body):
    if not (body.credits or body.vip_days):
        raise HTTPException(422, "请填写水晶数量或 VIP 天数")
    if body.custom_code and body.count != 1:
        raise HTTPException(422, "自定义通用口令码单次仅可创建 1 个")
    stamp = db.now()
    expiry = (_utc(stamp) + timedelta(days=body.expires_in_days)).isoformat() if body.expires_in_days else None
    created = []
    with db.connect(write=True) as conn:
        while len(created) < body.count:
            code = body.custom_code or body.prefix + "".join(
                "-" + "".join(secrets.choice(ALPHABET) for _ in range(4)) for _ in range(3))
            code = code.upper()
            if conn.execute("SELECT 1 FROM redeem_codes WHERE code=?", (code,)).fetchone():
                if body.custom_code:
                    raise HTTPException(409, "该兑换码已存在")
                continue
            row = dict(code=code, batch_name=body.batch_name, credits=body.credits, vip_days=body.vip_days,
                       max_uses=body.max_uses, used_count=0, expires_at=expiry, is_active=True,
                       created_by=admin_id, created_at=stamp)
            db.insert(conn, "redeem_codes", row)
            created.append(row)
    return created


def redeem_code(user_id, raw_code):
    code = raw_code.strip().upper()
    with db.connect(write=True) as conn:
        rows = db.query(conn, "SELECT * FROM redeem_codes WHERE code=?", code)
        if not rows:
            raise HTTPException(404, "兑换码不存在，请核对后重试")
        card = rows[0]
        if not card["is_active"]:
            raise HTTPException(410, "该兑换码已停用或作废")
        if card["expires_at"] and not is_vip_active(card["expires_at"]):
            raise HTTPException(410, "该兑换码已过期")
        if conn.execute("SELECT 1 FROM redeem_uses WHERE code=? AND user_id=?", (code, user_id)).fetchone():
            raise HTTPException(409, "你已使用过该兑换码，不可重复领取")
        if card["used_count"] >= card["max_uses"]:
            raise HTTPException(409, "该兑换码名额已被领完")
        row = _user(conn, user_id)
        conn.execute("UPDATE redeem_codes SET used_count=used_count+1 WHERE code=?", (code,))
        db.insert(conn, "redeem_uses", dict(code=code, user_id=user_id, redeemed_at=db.now()))
        days, credits = card["vip_days"], card["credits"]
        note = f"兑换卡密 {code}" + (f" (+{days}天VIP)" if days else "")
        _change(conn, row, credits, "redeem_code", note, **_vip_change(row, days))
        return dict(code=code, credits_added=credits, vip_days_added=days, wallet=wallet_snapshot_conn(conn, user_id))
