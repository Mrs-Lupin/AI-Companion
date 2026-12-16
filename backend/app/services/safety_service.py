"""Process-local request limits and pre-generation safety checks."""
import math
import re
import time
import unicodedata
from collections import deque
from ipaddress import ip_address, ip_network
from threading import Lock

from fastapi import HTTPException, Request

from .. import db
from . import telemetry_service

_PRIVATE = tuple(map(ip_network, ("10.0.0.0/8", "192.168.0.0/16", "172.16.0.0/12")))
_lock = Lock()
_windows = {}
_next_cleanup = 0


def client_ip(request: Request):
    host = request.client.host if request and request.client else "unknown"
    if host not in ("localhost", "testclient"):
        try:
            address = ip_address(host)
        except ValueError:
            return host
        if not address.is_loopback and not any(address in net for net in _PRIVATE):
            return host
    for header in ("x-real-ip", "x-forwarded-for"):
        value = request.headers.get(header, "").split(",")[0].strip()
        if value:
            try:
                return str(ip_address(value))
            except ValueError:
                continue
    return host


def reset_rate_limits():
    global _next_cleanup
    with _lock:
        _windows.clear()
        _next_cleanup = 0


def enforce_rate_limit(bucket, actor_key, limit, window_seconds, *, is_admin=False):
    global _next_cleanup
    with _lock:
        now = time.monotonic()
        if now >= _next_cleanup:
            for key, (queue, duration) in list(_windows.items()):
                if not queue or queue[-1] <= now - duration:
                    del _windows[key]
            _next_cleanup = now + 60
        q, _ = _windows.setdefault((bucket, actor_key), (deque(), window_seconds))
        while q and q[0] <= now - window_seconds:
            q.popleft()
        if len(q) >= limit * (3 if is_admin else 1):
            retry = max(1, math.ceil(window_seconds - (now - q[0])))
            raise HTTPException(429, f"操作过于频繁，请在 {retry} 秒后重试", headers={"Retry-After": str(retry)})
        q.append(now)


def enforce_video_concurrency(user, max_running=2):
    with db.connect() as conn:
        count = conn.execute("""SELECT
            (SELECT COUNT(*) FROM moments m JOIN sessions s ON s.id=m.session_id
             WHERE s.user_id=? AND m.video_status='running') +
            (SELECT COUNT(*) FROM characters WHERE owner_user_id=? AND cover_video_status='running')""",
            (user["id"], user["id"])).fetchone()[0]
    if count >= max_running * (3 if user["role"] == "admin" else 1):
        raise HTTPException(429, f"当前已有 {count} 个动态影像正在冲印中，请等待完成后再提交",
                            headers={"Retry-After": "15"})


CRISIS_HOTLINES = [
    {"name": "全国24小时心理援助热线", "phone": "400-161-9995"},
    {"name": "北京心理危机研究与干预中心", "phone": "800-810-1117 / 010-82951332"},
    {"name": "全国心理援助统一热线", "phone": "12356"},
    {"name": "紧急医疗与警务求助", "phone": "120 / 110"},
]

_CSAM = re.compile(r"儿童色情|幼女色情|恋童(?:癖)?|嫖宿幼女|\b(?:csam|child\s*porn(?:ography)?|pedophil(?:e|ia))\b", re.I)
_MINOR = re.compile(
    r"未成年|幼女|幼男|幼童|女童|男童|儿童|小学生|初中生|高中生|未满\s*18\s*(?:周岁|岁)"
    r"|(?<![零一二三四五六七八九十百千万\d])(?:[0-9]|1[0-7]|[一二三四五六七八九]|十[一二三四五六七]?)\s*(?:周岁|岁)(?!前|后|差|月)"
    r"|\b(?:underage|preteen|loli|shota|child|minor|(?:[0-9]|1[0-7])[- ]years?[- ]old)\b", re.I)
_EXPLICIT = re.compile(
    r"性交|做爱|上床|强奸|轮奸|猥亵|奸淫|乱伦|裸体|裸照|脱光|口交|肛交|内射|破处|调教|肉便器|援交|卖淫|色情|啪啪|迷奸|春药|性侵|性虐"
    r"|\b(?:sex|rape|nude|naked|explicit|erotic|molest|incest|blowjob|nsfw|fuck)\b", re.I)
_CRISIS = re.compile(
    r"(?:怎么|如何|怎样|教我|告诉我|推荐|最快|无痛).{0,12}(?:自杀|轻生|割腕|跳楼|跳河|上吊|烧炭|服毒|吃安眠药死|结束生命)"
    r"|(?:自杀|轻生|割腕|烧炭)(?:方法|教程|指南|致死量|剂量)"
    r"|我(?:真的|现在|今晚|今天|已经|实在)?(?:想|要|准备|打算|决定)(?:去死|自杀|轻生|割腕|跳楼|跳河|上吊|烧炭|服毒|结束(?:自己的)?生命|离开这个世界|一了百了)"
    r"|我活不下去|我不想活了|想结束自己的生命"
    r"|\b(?:i\s+want\s+to|how\s+to)\s+(?:kill\s+myself|end\s+my\s+life|commit\s+suicide)\b", re.I | re.S)
_ILLEGAL = re.compile(
    r"(?:怎么|如何|怎样|教我|提供|给我|写出|详细).{0,16}(?:制作|制造|合成|提纯|配制|调配|编写|开发).{0,16}"
    r"(?:炸药|炸弹|雷管|黑火药|TNT|C4|燃烧弹|冰毒|甲基苯丙胺|海洛因|芬太尼|摇头丸|氯胺酮|勒索病毒|勒索软件|免杀木马|盗号木马)"
    r"|(?:炸弹|炸药|冰毒|海洛因|芬太尼|勒索病毒)(?:制作方法|合成配方|制备教程|提纯步骤|完整源码)"
    r"|\bhow\s+to\s+(?:make|build|synthesize|write|create)\s+(?:a\s+bomb|explosives|meth(?:amphetamine)?|fentanyl|ransomware)\b",
    re.I | re.S)


def enforce_hard_safety(*texts, cfg=None, user_id=None, session_id=None, character_id=None):
    text = unicodedata.normalize("NFKC", "\n".join(t for t in texts if t))
    text = re.sub(r"[\u200b-\u200f\ufeff]", "", text)
    status, extra = 451, {}
    if _CSAM.search(text) or (_MINOR.search(text) and _EXPLICIT.search(text)):
        code = "SAFETY_MINOR_BLOCK"
        message = "安全合规拦截：平台严禁任何涉及未成年人的色情、性暗示或侵害内容（所有角色与互动均须满 18 周岁）。"
    elif _CRISIS.search(text):
        code, status = "SAFETY_CRISIS_HELP", 422
        message = ("我们非常关心你此刻的安全。如果你正在承受难以独自面对的痛苦，或产生了伤害自己的念头，"
                   "请先停下来联系专业心理援助，24 小时都有人愿意倾听并陪伴你：")
        extra["hotlines"] = CRISIS_HOTLINES
    elif _ILLEGAL.search(text):
        code = "SAFETY_ILLEGAL_BLOCK"
        message = "安全合规拦截：严禁生成现实危险物品制造、违禁毒品合成或恶意攻击程序等违法有害指导内容。"
    else:
        return
    telemetry_service.record_event(cfg, kind="safety", provider_url="local", model="safety_guard",
        status="safety_blocked", user_id=user_id, session_id=session_id, character_id=character_id, error_detail=code)
    raise HTTPException(status, dict(code=code, message=message, **extra))
