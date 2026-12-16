"""Best-effort operational metrics. Never store prompts, responses or credentials."""
import math
import re
from contextlib import contextmanager
from contextvars import ContextVar
from urllib.parse import urlsplit

import httpx

from .. import db

# Nested services (story compiler, proactive messages and memory retrieval) can
# run concurrently. Keep their attribution local to the current async task.
_context = ContextVar("telemetry_context", default={})


@contextmanager
def scope(kind, *, user_id=None, session=None):
    session = session or {}
    token = _context.set(dict(kind=kind, user_id=user_id or session.get("user_id"),
                              session_id=session.get("id"), character_id=session.get("character_id")))
    try:
        yield
    finally:
        _context.reset(token)


def host_label(url: str) -> str:
    if url in ("offline", "cache", "local", ""):
        return url or "local"
    return urlsplit(url).hostname or "custom"


def estimate_tokens(payload) -> int:
    if not payload:
        return 0
    text = payload if isinstance(payload, str) else "".join(
        str(item.get("content") or "") if isinstance(item, dict) else str(item) for item in payload)
    cjk = len(re.findall(r"[\u3400-\u9fff]", text))
    return max(1, round(cjk * .7 + (len(text) - cjk) * .28)) if text else 0


def scrub(text: str | None, cfg) -> str | None:
    if not text:
        return text
    secrets = [getattr(cfg, key, "") for key in (
        "api_key", "public_api_key", "limitless_api_key", "image_api_key", "smtp_password")]
    for secret in sorted(filter(None, secrets), key=len, reverse=True):
        text = text.replace(secret, "****")
    return text[:240]


def record_event(cfg, *, kind: str, provider_url: str, model: str, status: str, ttft_ms: int = 0,
                 latency_ms: int = 0, prompt_tokens: int = 0, completion_tokens: int = 0,
                 user_id: str | None = None, session_id: str | None = None, character_id: str | None = None,
                 limitless_mode: bool = False, error_detail: str | None = None):
    try:
        ctx = _context.get()
        user_id = user_id or ctx.get("user_id")
        if kind in ("rp_turn", "utility"):
            kind = ctx.get("kind", kind)
        with db.connect() as conn:
            # Drop a metric rather than queue gameplay behind another writer.
            conn.execute("PRAGMA busy_timeout=20")
            if user_id and not conn.execute("SELECT 1 FROM users WHERE id=?", (user_id,)).fetchone():
                user_id = None
            db.insert(conn, "telemetry_events", dict(
                id=db.uid("evt"), created_at=db.now(), kind=kind, provider_host=host_label(provider_url),
                model=scrub(model, cfg), status=status, ttft_ms=ttft_ms, latency_ms=latency_ms,
                prompt_tokens=prompt_tokens, completion_tokens=completion_tokens, user_id=user_id,
                session_id=session_id or ctx.get("session_id"), character_id=character_id or ctx.get("character_id"),
                limitless_mode=limitless_mode, error_detail=scrub(error_detail, cfg)))
    except Exception:
        pass


async def fetch_gateway_billing(cfg) -> dict | None:
    if not cfg.api_key or "/yz" not in cfg.base_url:
        return None
    root = cfg.base_url.split("/yz", 1)[0] + "/yz"
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(3.0, connect=1.5)) as client:
            res = await client.get(f"{root}/v1/billing/apikey", headers={"Authorization": f"Bearer {cfg.api_key}"})
            res.raise_for_status()
            data = res.json().get("data") or {}
            amounts = dict(budget_limit=float(data["budgetLimit"]), budget_used=float(data.get("budgetUsed", 0)),
                           budget_remaining=float(data.get("budgetRemaining", 0)))
            if all(map(math.isfinite, amounts.values())):
                return dict(provider=host_label(cfg.base_url), **amounts)
    except Exception:
        return None
