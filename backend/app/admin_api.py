"""Administrator-only reporting and account controls. No gameplay code runs on reads."""
import asyncio
import json
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Response

from . import auth, config, db, schemas
from .core.lorebook import secret_count
from .services import state_machine as state, wallet_service as wallet
from .services.telemetry_service import fetch_gateway_billing


def private_response(response: Response):
    response.headers["Cache-Control"] = "private, no-store"


router = APIRouter(prefix="/api/admin", dependencies=[Depends(auth.require_admin), Depends(private_response)])
STAGES = ("戒备", "动摇", "破冰")


def percent(n, total):
    return round(100 * n / total, 1) if total else 0.0


def scalar(conn, sql, *params):
    return conn.execute(sql, params).fetchone()[0]


def reporting(conn):
    conn.execute("PRAGMA query_only=ON")
    # SQLite's built-in lower() only handles ASCII.
    conn.create_function("fold", 1, lambda text: (text or "").casefold(), deterministic=True)


ACTIVITY = """
 SELECT user_id, created_at AS at FROM sessions
 UNION ALL SELECT user_id, last_user_active_at FROM sessions
 UNION ALL SELECT s.user_id, m.created_at FROM messages m JOIN sessions s ON m.session_id=s.id WHERE m.role='user'
 UNION ALL SELECT id, last_active_at FROM users
 UNION ALL SELECT id, created_at FROM users
"""
AVG_TTFT = """COALESCE(ROUND(AVG(ttft_ms) FILTER(
    WHERE status='ok' AND kind IN ('rp_turn','scene_advance','reroll','proactive') AND ttft_ms>0),1),0)"""
METRICS = """
 COUNT(*) calls, COALESCE(SUM(prompt_tokens+completion_tokens),0) total_tokens,
 COUNT(*) FILTER(WHERE status IN ('refusal_failover','refusal_blocked')) refusals,
 COUNT(*) FILTER(WHERE status='error') errors,
 COUNT(*) FILTER(WHERE status='refusal_failover') failovers
"""


def daily_activity(conn, today, days):
    dates = [(today - timedelta(days=i)).isoformat() for i in reversed(range(days))]
    daily = {d: dict(date=d, messages=0, active_users=0, calls=0, tokens=0, refusals=0, errors=0) for d in dates}
    for sql in (
        "SELECT date(created_at) day, COUNT(*) messages FROM messages WHERE created_at>=? GROUP BY day",
        f"SELECT date(at) day, COUNT(DISTINCT user_id) active_users FROM ({ACTIVITY}) WHERE at>=? GROUP BY day",
        f"SELECT date(created_at) day, {METRICS} FROM telemetry_events WHERE created_at>=? GROUP BY day",
    ):
        for row in db.query(conn, sql, dates[0]):
            if row["day"] in daily:
                if "total_tokens" in row:
                    row["tokens"] = row.pop("total_tokens")
                daily[row.pop("day")].update(row)
    return list(daily.values())


def retention(conn, today, days):
    # Include only signup cohorts whose entire target UTC day has elapsed.
    result = []
    for lag in (1, 7):
        end = today - timedelta(days=lag)
        row = db.query(conn, """SELECT COUNT(*) eligible, COUNT(*) FILTER(WHERE EXISTS(
            SELECT 1 FROM sessions s JOIN messages m ON m.session_id=s.id
            WHERE s.user_id=u.id AND m.role='user' AND date(m.created_at)=date(u.created_at, ?)
            )) retained FROM users u WHERE COALESCE(u.is_guest,0)=0 AND u.created_at>=? AND u.created_at<?""",
            f"+{lag} days", (end - timedelta(days=days)).isoformat(), end.isoformat())[0]
        result.append(dict(day=lag, **row, rate=percent(row["retained"], row["eligible"])))
    return result


@router.get("/overview")
async def overview(days: int = 7):
    report, billing = await asyncio.gather(
        asyncio.to_thread(overview_snapshot, max(1, min(90, days))),
        fetch_gateway_billing(config.settings()))
    return dict(report, billing=billing)


def overview_snapshot(days):
    now = datetime.now(timezone.utc)
    since = (now - timedelta(days=days)).isoformat()
    with db.connect() as conn:
        reporting(conn)
        k = db.query(conn, """SELECT COUNT(*) total_users, COUNT(*) FILTER(WHERE is_disabled) disabled_users
                            FROM users WHERE COALESCE(is_guest,0)=0""")[0]
        active = db.query(conn, f"""SELECT COUNT(DISTINCT user_id) FILTER(WHERE at>=?) active_users_24h,
                          COUNT(DISTINCT user_id) active_users_window FROM ({ACTIVITY}) WHERE at>=?""",
                          (now - timedelta(hours=24)).isoformat(), since)[0]
        k.update(active)
        k.update(total_credits_balance=scalar(conn, "SELECT COALESCE(SUM(credits),0) FROM users WHERE COALESCE(is_guest,0)=0"),
                 vip_users=scalar(conn, "SELECT COUNT(*) FROM users WHERE COALESCE(is_guest,0)=0 AND vip_expires_at>?", now.isoformat()),
                 redeemed_codes_window=scalar(conn, "SELECT COUNT(*) FROM redeem_uses WHERE redeemed_at>=?", since),
                 safety_blocks_window=scalar(conn, """SELECT COUNT(*) FROM telemetry_events
                    WHERE created_at>=? AND status='safety_blocked'""", since))
        k.update(db.query(conn, """SELECT COUNT(*) total_sessions, COALESCE(SUM(turn_count),0) total_turns,
                  COALESCE(ROUND(AVG(turn_count),1),0.0) avg_turns_per_session FROM sessions""")[0])
        k.update(total_diaries=scalar(conn, "SELECT COUNT(*) FROM diaries"),
                 total_polaroids=scalar(conn, "SELECT COUNT(*) FROM moments"),
                 proactive_messages_sent=scalar(conn, """SELECT COUNT(*) FROM messages WHERE role='assistant'
                    AND (variants_json LIKE '%"proactive": true%' OR variants_json LIKE '%"proactive":true%')"""))
        metrics = db.query(conn, f"""SELECT {METRICS}, {AVG_TTFT} ttft
                  FROM telemetry_events WHERE created_at>=?""", since)[0]
        k.update(calls_window=metrics["calls"], total_tokens_window=metrics["total_tokens"],
                 refusal_count_window=metrics["refusals"], failover_count_window=metrics["failovers"],
                 error_count_window=metrics["errors"], avg_ttft_ms=metrics["ttft"])
        models = db.query(conn, f"""SELECT kind, provider_host, model, {METRICS},
                 COUNT(*) FILTER(WHERE status IN ('ok','cache_hit')) ok_calls,
                 {AVG_TTFT} avg_ttft_ms,
                 ROUND(AVG(latency_ms),1) avg_latency_ms, SUM(prompt_tokens) prompt_tokens,
                 SUM(completion_tokens) completion_tokens FROM telemetry_events WHERE created_at>=?
                 GROUP BY kind,provider_host,model ORDER BY calls DESC""", since)
        for model in models:
            model.update(ok_rate=percent(model["ok_calls"], model["calls"]),
                         refusal_rate=percent(model["refusals"], model["calls"]),
                         failover_rate=percent(model["failovers"], model["calls"]))
        alerts = db.query(conn, """SELECT t.*,u.username,u.display_name,c.name character_name FROM telemetry_events t
              LEFT JOIN users u ON t.user_id=u.id LEFT JOIN characters c ON t.character_id=c.id
              WHERE t.created_at>=? AND t.status IN ('refusal_failover','refusal_blocked','safety_blocked','error')
              ORDER BY t.created_at DESC LIMIT 25""", since)
        codes = db.query(conn, """SELECT email,code_preview,expires_at,created_at FROM email_codes
              WHERE code_preview IS NOT NULL AND used_at IS NULL AND expires_at>? ORDER BY created_at DESC""", db.now())
        entries = lore_index(conn)
        stages = Counter(state.current_stage(s, entries[s["character_id"]]) for s in db.query(conn,
            "SELECT character_id,affection,trust,tension,turn_count,triggered_lore_ids_json FROM sessions"))
        funnel = [dict(stage=i, label=label, count=stages[i], percentage=percent(stages[i], k["total_sessions"]))
                  for i, label in enumerate(STAGES)]
        result = dict(kpis=k, stage_funnel=funnel, daily_series=daily_activity(conn, now.date(), days),
                      retention=retention(conn, now.date(), days), models=models, recent_alerts=alerts,
                      pending_email_codes=codes)
    return result


@router.delete("/alerts", response_model=schemas.AdminClearAlertsResponse)
def clear_alerts(scope: Literal["error", "all"] = "error"):
    # Safety blocks remain in the audit trail even when clearing all model alerts.
    statuses = ("error",) if scope == "error" else ("error", "refusal_failover", "refusal_blocked")
    marks = ",".join("?" * len(statuses))
    with db.connect(write=True) as conn:
        deleted = conn.execute(f"DELETE FROM telemetry_events WHERE status IN ({marks})", statuses).rowcount
    return {"ok": True, "deleted": deleted}


USER_ROWS = """
 SELECT u.credits,u.vip_expires_at,u.last_checkin_date,u.id,u.username,u.display_name,u.role,u.email,u.email_verified,u.is_disabled,u.is_guest,u.last_active_at,u.created_at,
 (SELECT COUNT(*) FROM sessions WHERE user_id=u.id) session_count,
 (SELECT COALESCE(SUM(turn_count),0) FROM sessions WHERE user_id=u.id) total_turns,
 (SELECT COUNT(*) FROM sessions s JOIN messages m ON s.id=m.session_id WHERE s.user_id=u.id) message_count,
 (SELECT COUNT(*) FROM sessions s JOIN diaries d ON s.id=d.session_id WHERE s.user_id=u.id) diary_count,
 (SELECT COUNT(*) FROM sessions s JOIN moments p ON s.id=p.session_id WHERE s.user_id=u.id) polaroid_count,
 (SELECT COUNT(*) FROM characters WHERE owner_user_id=u.id AND NOT is_builtin) custom_character_count,
 (SELECT COUNT(*) FROM user_bookmarks WHERE user_id=u.id) bookmark_count,
 (SELECT c.name FROM sessions s JOIN characters c ON c.id=s.character_id WHERE s.user_id=u.id
  GROUP BY c.id ORDER BY SUM(s.turn_count) DESC,COUNT(*) DESC,c.name LIMIT 1) favorite_character_name
 FROM users u
"""


def account(row):
    return dict(row, is_vip=wallet.is_vip_active(row["vip_expires_at"]),
                checked_in_today=row["last_checkin_date"] == wallet.today_shanghai())


@router.get("/users")
def users(q: str = "", role: Literal["", "admin", "user", "disabled"] = "", sort: str = "recent"):
    order = {"credits": "u.credits", "created": "u.created_at", "turns": "total_turns"}.get(sort, "COALESCE(u.last_active_at,u.created_at)")
    filters, params = ["COALESCE(u.is_guest, 0)=0"], []
    if q.strip():
        filters.append("(" + " OR ".join(f"instr(fold(u.{field}), fold(?))"
                       for field in ("id", "username", "display_name", "email")) + ")")
        params.extend([q.strip()] * 4)
    if role == "disabled":
        filters.append("u.is_disabled=1")
    elif role:
        filters.append("u.role=?")
        params.append(role)
    with db.connect() as conn:
        reporting(conn)
        sql = USER_ROWS + " WHERE " + " AND ".join(filters) + f" ORDER BY {order} DESC,u.id"
        return [account(row) for row in db.query(conn, sql, *params)]


@router.patch("/users/{user_id}")
def patch_user(user_id: str, body: schemas.AdminUserPatch, admin: Annotated[dict, Depends(auth.require_admin)]):
    if user_id == admin["id"] and (body.is_disabled or body.role == "user"):
        raise HTTPException(422, "不能停用当前登录账号或移除自己的管理员权限")
    with db.connect(write=True) as conn:
        target = db.get(conn, "users", user_id)
        if not target:
            raise HTTPException(404, "账号不存在")
        if body.email_verified and not target["email"]:
            raise HTTPException(422, "该账号未绑定邮箱")
        changes = body.model_dump(exclude_none=True)
        if changes:
            db.update(conn, "users", user_id, changes)
        if not scalar(conn, "SELECT 1 FROM users WHERE role='admin' AND is_disabled=0 LIMIT 1"):
            raise HTTPException(422, "系统至少需要保留一名可用管理员")
        if body.is_disabled:
            conn.execute("DELETE FROM auth_sessions WHERE user_id=?", (user_id,))
        return account(db.query(conn, USER_ROWS + " WHERE u.id=?", user_id)[0])


def lore_index(conn):
    index = defaultdict(list)
    for e in db.query(conn, """SELECT id,character_id,title,category,is_secret_flag FROM lorebook_entries
                             ORDER BY priority DESC,rowid"""):
        index[e["character_id"]].append(e)
    return index


# Match the stored JSON and an escaped literal (quotes, newlines, etc.) without
# expanding every nonmatching message into rows with json_tree.
MATCH_VARIANTS = "(instr(fold(variants_json), ?) OR instr(fold(variants_json), ?))"


def excerpt(conn, sid, q, needles):
    for row in conn.execute(f"""SELECT variants_json FROM messages WHERE session_id=?
                            AND {MATCH_VARIANTS} ORDER BY seq DESC""", (sid, *needles)):
        for v in db.decode(row)["variants"]:
            for text in [v["content"], *v.get("choices", []), *[e["title"] for e in v.get("triggered_lores", [])]]:
                pos = text.casefold().find(q.casefold())
                if pos >= 0:
                    start = max(0, min(pos - max(0, (90-len(q))//2), len(text)-90))
                    return text[start:start+90]
    return None


@router.get("/sessions")
def sessions(user_id: str = "", character_id: str = "", stage: int | None = None, limitless: bool | None = None,
             q: str = "", limit: int = 50, offset: int = 0):
    offset, limit, q = max(0, offset), max(1, min(200, limit)), q.strip()
    filters, params = ["1"], []
    for column, value in (("user_id", user_id), ("character_id", character_id), ("limitless_mode", limitless)):
        if value is not None and value != "":
            filters.append(f"s.{column}=?")
            params.append(value)
    needles = (q.casefold(), json.dumps(q, ensure_ascii=False)[1:-1].casefold())
    if q:
        fields = ("s.title", "s.what_if_premise", "u.username", "u.display_name", "u.email", "c.name")
        filters.append("(" + " OR ".join(f"instr(fold({field}),?)" for field in fields) +
                       f" OR EXISTS (SELECT 1 FROM messages m WHERE m.session_id=s.id AND {MATCH_VARIANTS}))")
        params.extend([needles[0]] * len(fields))
        params.extend(needles)
    with db.connect() as conn:
        reporting(conn)
        entries = lore_index(conn)
        rows = conn.execute("""SELECT s.id,s.user_id,s.character_id,s.title,s.parent_session_id,s.what_if_premise,
                s.limitless_mode,s.affection,s.trust,s.tension,s.triggered_lore_ids_json,s.turn_count,s.updated_at,
                u.username,u.display_name,u.email,c.name character_name FROM sessions s
                LEFT JOIN users u ON u.id=s.user_id JOIN characters c ON c.id=s.character_id WHERE """
                + " AND ".join(filters) + " ORDER BY s.updated_at DESC,s.id", params)
        total, items = 0, []
        for row in rows:
            s = db.decode(row)
            current = state.current_stage(s, entries[s["character_id"]])
            if stage is not None and current != stage:
                continue
            if offset <= total < offset + limit:
                items.append(dict(s, stage=current, matched_excerpt=excerpt(conn, s["id"], q, needles) if q else None,
                                  message_count=scalar(conn, "SELECT COUNT(*) FROM messages WHERE session_id=?", s["id"])))
            total += 1
        return dict(total=total, items=items)


@router.get("/sessions/{session_id}")
def detail(session_id: str):
    with db.connect() as conn:
        reporting(conn)
        s = db.get(conn, "sessions", session_id)
        if not s:
            raise HTTPException(404, "会话不存在")
        owner = db.get(conn, "users", s["user_id"]) if s["user_id"] else None
        c = db.get(conn, "characters", s["character_id"])
        entries = db.lores(conn, c["id"])
        known = s["triggered_lore_ids"]
        for entry in entries:
            entry["is_unlocked"] = entry["id"] in known or not entry["is_secret_flag"]
        c.update(lorebook=entries, lorebook_count=len(entries), secret_count=sum(e["is_secret_flag"] for e in entries))
        stage = state.current_stage(s, entries)
        chunks = db.query(conn, "SELECT * FROM memory_chunks WHERE session_id=? ORDER BY start_seq", session_id)
        s.update(stage=stage, stage_label=c["stage_secrets"][f"stage{stage}"]["label"], character_name=c["name"],
                 unlocked_secret_count=secret_count(entries, known), memory_chunks_count=len(chunks))
        return dict(session=s, owner=auth.public_user(owner) if owner else None, character=c,
                    persona=db.get(conn, "personas", s["persona_id"]), messages=db.messages(conn, session_id),
                    memory_chunks=chunks, diaries=db.query(conn, "SELECT * FROM diaries WHERE session_id=? ORDER BY created_at", session_id),
                    moments=db.query(conn, "SELECT * FROM moments WHERE session_id=? ORDER BY created_at", session_id),
                    telemetry=db.query(conn, "SELECT * FROM telemetry_events WHERE session_id=? ORDER BY created_at", session_id))


def character_stats(conn, cid=None):
    entries = lore_index(conn)
    cards = db.query(conn, """SELECT c.id,c.name,c.title,c.is_public,c.is_builtin,c.owner_user_id,
                (SELECT COUNT(*) FROM user_bookmarks WHERE character_id=c.id) bookmark_count
                FROM characters c WHERE (? IS NULL OR c.id=?) ORDER BY c.is_builtin DESC,c.created_at DESC""", cid, cid)
    messages = {row["character_id"]: row for row in db.query(conn, """
        SELECT s.character_id,COUNT(*) assistant_messages, SUM(json_array_length(m.variants_json)>1) rerolled_messages,
               SUM(json_array_length(m.variants_json)-1) extra_swipes
        FROM messages m JOIN sessions s ON m.session_id=s.id WHERE m.role='assistant' AND m.seq>1
        AND (? IS NULL OR s.character_id=?) GROUP BY s.character_id""", cid, cid)}
    groups = defaultdict(list)
    for s in db.query(conn, """SELECT user_id,character_id,turn_count,affection,tension,triggered_lore_ids_json
            FROM sessions WHERE (? IS NULL OR character_id=?)""", cid, cid):
        groups[s["character_id"]].append(s)
    for c in cards:
        group, lore = groups[c["id"]], entries[c["id"]]
        stages = Counter(state.current_stage(s, lore) for s in group)
        unlocked = Counter(key for s in group for key in set(s["triggered_lore_ids"]))
        n, turns = len(group), sum(s["turn_count"] for s in group)
        stats = messages.get(c["id"], dict(assistant_messages=0, rerolled_messages=0, extra_swipes=0))
        c.update(stats)
        c.update(session_count=n, unique_users=len({s["user_id"] for s in group if s["user_id"]}),
                 total_turns=turns, avg_turns=round(turns/n, 1) if n else 0.0,
                 reroll_rate=percent(c["rerolled_messages"], c["assistant_messages"]),
                 stage1_sessions=stages[1]+stages[2], stage2_sessions=stages[2],
                 stage1_rate=percent(stages[1]+stages[2], n), stage2_rate=percent(stages[2], n),
                 lore_stats=[dict(e, unlocked_count=unlocked[e["id"]], unlock_rate=percent(unlocked[e["id"]], n))
                             for e in lore])
    return cards


@router.get("/characters/stats")
def characters():
    with db.connect() as conn:
        reporting(conn)
        return character_stats(conn)


@router.patch("/characters/{char_id}")
def patch_character(char_id: str, body: schemas.AdminCharacterPatch):
    with db.connect(write=True) as conn:
        c = db.get(conn, "characters", char_id)
        if not c:
            raise HTTPException(404, "角色不存在")
        if c["is_builtin"] and not body.is_public:
            raise HTTPException(422, "内置角色始终保持公开")
        db.update(conn, "characters", char_id, dict(is_public=body.is_public))
        return character_stats(conn, char_id)[0]


@router.post("/users/{user_id}/credits")
def adjust_credits(user_id: str, body: schemas.AdminCreditAdjust):
    wallet.admin_adjust_user_wallet(user_id, body.credits_delta, body.vip_days_delta, body.note)
    with db.connect() as conn:
        return account(db.query(conn, USER_ROWS + " WHERE u.id=?", user_id)[0])


@router.post("/redeem-codes")
def create_codes(body: schemas.AdminRedeemCreate, admin: Annotated[dict, Depends(auth.require_admin)]):
    return dict(created=wallet.create_redeem_codes(admin["id"], body))


@router.patch("/redeem-codes/{code}")
def patch_code(code: str, body: schemas.AdminRedeemPatch) -> schemas.RedeemCodeRow:
    code = code.strip().upper()
    with db.connect(write=True) as conn:
        if not conn.execute("UPDATE redeem_codes SET is_active=? WHERE code=?", (body.is_active, code)).rowcount:
            raise HTTPException(404, "兑换码不存在")
        return db.query(conn, "SELECT * FROM redeem_codes WHERE code=?", code)[0]


@router.get("/redeem-codes")
def redeem_codes(q: str = "", status: Literal["", "active", "exhausted", "inactive"] = "") -> schemas.AdminRedeemListResponse:
    available = "is_active AND (expires_at IS NULL OR expires_at > :now)"
    active = f"({available}) AND used_count < max_uses"
    filters = {"": "1", "active": active, "exhausted": f"({available}) AND used_count >= max_uses",
               "inactive": f"NOT ({available})"}
    params = dict(now=db.now(), query=q.strip())
    with db.connect() as conn:
        reporting(conn)
        summary = conn.execute(f"""SELECT COUNT(*) total_codes, COUNT(*) FILTER(WHERE {active}) active_codes,
            COALESCE(SUM(used_count),0) total_redemptions, COALESCE(SUM(used_count*credits),0) total_credits_redeemed
            FROM redeem_codes""", params).fetchone()
        rows = conn.execute(f"""SELECT * FROM redeem_codes WHERE ({filters[status]})
            AND (instr(fold(code),fold(:query)) OR instr(fold(batch_name),fold(:query)))
            ORDER BY created_at DESC, rowid DESC LIMIT 200""", params)
        return dict(summary=dict(summary), items=[db.decode(row) for row in rows])
