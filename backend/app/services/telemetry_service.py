"""Best-effort operational metrics. Never store prompts, responses or credentials."""
import asyncio
import math
import re
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import date, timedelta
from urllib.parse import urlsplit

import httpx

from .. import config, db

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


async def _billing_get(client, url, key, **kwargs):
    res = await client.get(url, headers={"Authorization": f"Bearer {key}"}, **kwargs)
    res.raise_for_status()
    return res.json()


def _amount(value):
    amount = float(value)
    if not math.isfinite(amount):
        raise ValueError("non-finite billing amount")
    return amount


_BILLING_ERRORS = (httpx.HTTPError, httpx.InvalidURL, ValueError, KeyError, TypeError, AttributeError, OverflowError)


async def _openrouter_budget(client, key):
    try:
        body = await _billing_get(client, "https://openrouter.ai/api/v1/key", key)
        data = body.get("data") or {}
        limit, remaining = data.get("limit"), data.get("limit_remaining")
        used = data.get("usage")
        if remaining is None or _amount(limit or 0) <= 0:
            budgets = data.get("budgets") or []
            if not budgets:
                return None
            budget = budgets[0]
            limit, remaining, used = budget["limit_usd"], budget["remaining_usd"], budget.get("spend_usd")
        limit, remaining = _amount(limit), _amount(remaining)
        if limit > 0:
            return dict(budget_limit=limit, budget_used=max(0.0, _amount(used or (limit - remaining))),
                        budget_remaining=max(0.0, remaining))
    except _BILLING_ERRORS:
        return None


async def _tavern_usage(client, root, key):
    today = date.today()
    try:
        usage = await _billing_get(client, f"{root}/usage", key, params={
            "start_date": (today - timedelta(days=30)).isoformat(),
            "end_date": (today + timedelta(days=1)).isoformat(),
        })
        return _amount(usage["total_usage"]) / 100.0
    except _BILLING_ERRORS:
        return None


async def fetch_gateway_billing(cfg) -> dict | None:
    try:
        if cfg.api_key and "/yz" in cfg.base_url:
            async with httpx.AsyncClient(timeout=httpx.Timeout(3.0, connect=1.5)) as client:
                root = cfg.base_url.split("/yz", 1)[0] + "/yz"
                body = await _billing_get(client, f"{root}/v1/billing/apikey", cfg.api_key)
                data = body.get("data") or {}
                return dict(provider=host_label(cfg.base_url), budget_limit=_amount(data["budgetLimit"]),
                            budget_used=_amount(data.get("budgetUsed", 0)),
                            budget_remaining=_amount(data.get("budgetRemaining", 0)))

        openrouter = cfg.limitless_api_key and "openrouter.ai" in (cfg.limitless_base_url or "").lower()
        tavern = cfg.api_key and config._is_tavern_url(cfg.base_url)
        if not (openrouter or tavern):
            return None
        async with httpx.AsyncClient(timeout=httpx.Timeout(3.5, connect=1.5)) as client:
            root = cfg.base_url.rstrip("/") + "/dashboard/billing"
            budget = usage = None
            if openrouter and tavern:
                budget, usage = await asyncio.gather(_openrouter_budget(client, cfg.limitless_api_key),
                                                     _tavern_usage(client, root, cfg.api_key))
            elif openrouter:
                budget = await _openrouter_budget(client, cfg.limitless_api_key)
            else:
                usage = await _tavern_usage(client, root, cfg.api_key)
            if budget:
                suffix = f" · Tavern近30日${usage:.2f}" if usage is not None else ""
                return dict(provider="openrouter.ai" + suffix, **budget)
            if usage is not None:
                subscription = await _billing_get(client, f"{root}/subscription", cfg.api_key)
                limit = _amount(subscription["hard_limit_usd"])
                if limit >= 10_000_000:
                    return dict(provider="deepseektavern.com", budget_limit=0.0,
                                budget_used=round(usage, 2), budget_remaining=0.0)
                if limit > 0:
                    return dict(provider="deepseektavern.com", budget_limit=limit,
                                budget_used=usage, budget_remaining=max(0.0, limit - usage))
    except _BILLING_ERRORS:
        return None
