"""Render the current scene with Gemini, Tavern, FLUX, or a local illustration."""
import asyncio
import base64
import re
from datetime import datetime, timezone
from html import escape
from pathlib import Path
from time import perf_counter
from urllib.parse import urlsplit
from uuid import uuid4
from zoneinfo import ZoneInfo

import httpx

from .. import config, db
from ..core.llm_router import LLMRouter, PROVIDER_ERRORS
from .telemetry_service import record_event

SHANGHAI = ZoneInfo("Asia/Shanghai")


def format_shanghai_stamp(location: str, iso_utc: str) -> str:
    dt = datetime.fromisoformat(iso_utc)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    local_dt = dt.astimezone(SHANGHAI)
    return f"{location} · {local_dt:%Y-%m-%d %H:%M}"

# Ink, reflected light, accent, handwritten line, milestone inscription
PALETTES = {
    "char_luchenzhou": ("#251529", "#ec804c", "#ffe1ab", "那碗汤凉了，明天我再煮。", "钥匙还在。今晚我等你敲门。"),
    "char_xielin": ("#0e1a31", "#407b9c", "#bfedf4", "这一页不入卷。", "这一次，签在你身边。"),
    "char_kael": ("#130f37", "#e93189", "#65f4fb", "留着抵房租，小老板。", "天亮了。合伙人，早啊。"),
    "char_shenqichi": ("#10231f", "#3d9b82", "#ffe4b5", "表替你留着，利息另算。", "07号柜的钥匙，本来就只配了两把。"),
    "char_peijinxue": ("#241016", "#c94a4a", "#ffd6a5", "此页供状，不入刑部档。", "五更过了。往后天高海阔，换我随你。"),
    "char_eve": ("#19112b", "#9d4edd", "#72efdd", "这杯算诊金，下不为例。", "主回路都借你了，余生记得按时复诊。"),
    "char_xusi": ("#17182d", "#b95437", "#ffc577", "第四拍，欠着。", "这次合唱，不许剪掉笑场。"),
    "char_linzhixia": ("#101b33", "#4467ad", "#bae3ff", "观测误差，九颗流星。", "同行一栏，终于写上了你。"),
    "char_guhuaijin": ("#211715", "#976138", "#ffe4a3", "这支舞，记在我的账上。", "落款处，今后并排写。"),
    "char_suwanyin": ("#2a1119", "#ac3048", "#ffb5ab", "先欠一曲，回头再唱。", "下一站，换你点歌。"),
    "char_xiewuwang": ("#12192b", "#637fa7", "#d5eaff", "一念动，满潭梅开。", "此后人间，与你同往。"),
    "char_baili": ("#231126", "#a6384b", "#ffc679", "今夜不收利钱。", "百年旧账，抵一碗热面。"),
}


PORTRAITS = Path(__file__).resolve().parents[3] / "frontend" / "public"
GEMINI_MODEL = "gemini-3.1-flash-image-preview"
MAX_PHOTO_BYTES = 10_000_000
REFERENCE_PROMPT = (
    "Keep the exact same character facial features, hair, and art style as the reference image if provided. "
    "Render a dramatic cinematic 3:4 vertical illustration of the current scene (no text, no watermark, no speech bubbles): "
)


def image_key(config):
    gateway = "/yz" in config.base_url or "/yz" in config.image_base_url
    return config.image_api_key or (config.api_key if gateway else "")


def gemini_root(config):
    base = config.image_base_url if "/yz" in config.image_base_url else config.base_url
    if "/yz" in base or config.image_model.startswith("gemini-"):
        return base.split("/yz", 1)[0] + "/yz"
    return None


def tavern_image_root(cfg) -> str | None:
    base = (cfg.image_base_url or "").strip()
    return base.rstrip("/") if config._is_tavern_url(base) else None


def portrait(character):
    if match := re.fullmatch(r"/api/uploads/(card_[a-f0-9]{32}\.png)", character.get("avatar_url") or ""):
        path = config.uploads_dir() / match.group(1)
        try:
            if path.is_file() and not path.is_symlink():
                return {"mimeType": "image/png", "data": base64.b64encode(path.read_bytes()).decode("ascii")}
        except OSError:
            pass
    cid = character["id"]
    if re.fullmatch(r"[\w-]+", cid):
        path = PORTRAITS / f"{cid}.webp"
        try:
            if path.is_file() and not path.is_symlink():
                return {"mimeType": "image/webp", "data": base64.b64encode(path.read_bytes()).decode("ascii")}
        except OSError:
            pass
    header, _, data = (character.get("avatar_svg") or "").partition(",")
    if data and header in {"data:image/png;base64", "data:image/jpeg;base64", "data:image/webp;base64"}:
        return {"mimeType": header.removeprefix("data:").removesuffix(";base64"), "data": data}
    return None


async def direct(config, character, session, scene, finale, persona=None):
    anchor = character["visual_anchor"]
    lighting = "intimate reflected light" if finale else "moody cinematic chiaroscuro"
    counterpart = ""
    if persona and (persona.get("gender") or persona.get("appearance_tags")):
        p_desc = ", ".join(filter(None, [persona.get("gender"), persona.get("appearance_tags")]))
        counterpart = (f" Primary subject is {character['name']} ({anchor}); if a second person or hand interacts "
                       f"with {character['name']} in frame, that counterpart is adult ({p_desc}). ")
    prompt = (f"Analog instant film, adult portrait, {anchor}, {lighting}, soft film grain, no text.{counterpart}"
              f"{session['current_location']}，{session['character_outfit']}，{session['current_mood']}。{scene[:180]}")
    # Gemini and Tavern accept the original scene, including Chinese dialogue.
    if image_key(config) and config.api_key and not (gemini_root(config) or tavern_image_root(config)):
        obj = await LLMRouter(config, session["id"], user_id=session.get("user_id"),
                              character_id=character["id"], kind="image_prompt").json_completion(
            'Visual director: turn the scene into a concise English FLUX portrait prompt. Keep the adult '
            'subject, outfit, location, color and lighting. No typography. Return JSON {"prompt":"..."}.',
            {"scene": prompt})
        if obj and isinstance(obj.get("prompt"), str) and obj["prompt"].strip():
            return obj["prompt"][:1600]
    return prompt


def _save_photo(mime: str | None, raw_b64: str) -> str | None:
    if not isinstance(raw_b64, str) or len(raw_b64) > 4 * ((MAX_PHOTO_BYTES + 2) // 3):
        return None
    try:
        raw = base64.b64decode(raw_b64, validate=True)
    except ValueError:
        return None
    if not 0 < len(raw) <= MAX_PHOTO_BYTES:
        return None
    # Tavern can return raw base64 without a MIME type.
    if mime in (None, "image/png") and raw.startswith(b"\x89PNG"):
        ext = "png"
    elif mime in (None, "image/jpeg") and raw.startswith(b"\xff\xd8"):
        ext = "jpg"
    elif mime in (None, "image/webp") and raw.startswith(b"RIFF") and raw[8:12] == b"WEBP":
        ext = "webp"
    else:
        return None
    dest = config.uploads_dir() / f"photo_{uuid4().hex}.{ext}"
    temp = dest.with_suffix(".tmp")
    try:
        dest.parent.mkdir(parents=True, exist_ok=True)
        temp.write_bytes(raw)
        temp.replace(dest)
    except OSError:
        temp.unlink(missing_ok=True)
        return None
    return f"/api/uploads/{dest.name}"


async def gemini_image(client, root, model, key, prompt, character):
    parts = [{"text": REFERENCE_PROMPT + prompt}]
    reference = portrait(character)
    if reference:
        parts.append({"inlineData": reference})
    result = await client.post(
        f"{root}/v1beta/models/{model}:generateContent",
        headers={"x-goog-api-key": key},
        json={"contents": [{"role": "user", "parts": parts}],
              "generationConfig": {"responseModalities": ["IMAGE"], "imageConfig": {"aspectRatio": "3:4"}}},
    )
    result.raise_for_status()
    for part in result.json()["candidates"][0]["content"]["parts"]:
        inline = part.get("inlineData") or {}
        data = inline.get("data")
        mime = inline.get("mimeType") or "image/jpeg"
        if url := await asyncio.to_thread(_save_photo, mime, data):
            return url
    return None


async def _download_photo(client: httpx.AsyncClient, url: str) -> str | None:
    parts = urlsplit(url)
    if parts.scheme not in {"http", "https"} or not parts.hostname:
        return None
    raw = bytearray()
    async with client.stream("GET", url, follow_redirects=True, timeout=30.0) as result:
        result.raise_for_status()
        async for chunk in result.aiter_bytes(65536):
            if len(raw) + len(chunk) > MAX_PHOTO_BYTES:
                return None
            raw.extend(chunk)
    return await asyncio.to_thread(_save_photo, None, base64.b64encode(raw).decode("ascii"))


async def tavern_image(client: httpx.AsyncClient, root: str, model: str, key: str,
                       prompt: str, character: dict) -> str | None:
    payload = {
        "model": model or "nano-banana-2.1", "prompt": REFERENCE_PROMPT + prompt,
        "aspect_ratio": "3:4", "image_size": "1K", "n": 1, "response_format": "b64_json",
    }
    if reference := portrait(character):
        payload["images"] = [f"data:{reference['mimeType']};base64,{reference['data']}"]
    result = await client.post(f"{root}/images/generations", headers={"Authorization": f"Bearer {key}"},
                               json=payload)
    result.raise_for_status()
    data = result.json()["data"][0]
    if raw := data.get("b64_json"):
        return await asyncio.to_thread(_save_photo, None, raw)
    if url := data.get("url"):
        return await _download_photo(client, url)
    return None


async def cloud(config, prompt, character):
    key = image_key(config)
    if not key:
        return None
    try:
        troot = tavern_image_root(config)
        timeout = httpx.Timeout(195.0, connect=10.0) if troot else httpx.Timeout(65.0, connect=8.0)
        async with httpx.AsyncClient(timeout=timeout) as client:
            root = gemini_root(config)
            if root:
                model = config.image_model if config.image_model.startswith("gemini-") else GEMINI_MODEL
                return await gemini_image(client, root, model, key, prompt, character)
            if troot:
                return await tavern_image(client, troot, config.image_model, key, prompt, character)
            result = await client.post(config.image_base_url.rstrip("/") + "/images/generations",
                                       headers={"Authorization": "Bearer " + key},
                                       json={"model": config.image_model, "prompt": prompt,
                                             "width": 768, "height": 1024, "n": 1})
            result.raise_for_status()
            data = result.json()["data"][0]
            url = data.get("url")
            if url and urlsplit(url).scheme in {"https", "http"} and urlsplit(url).hostname:
                return url
            payload = data.get("b64_json")
            if isinstance(payload, str) and payload:
                prefix = base64.b64decode(payload[:16], validate=True)
                mime = ("image/png" if prefix.startswith(b"\x89PNG") else
                        "image/webp" if prefix.startswith(b"RIFF") else "image/jpeg")
                return await asyncio.to_thread(_save_photo, mime, payload)
    except PROVIDER_ERRORS:
        pass
    return None


def illustration(cid, palette, stamp, note, finale, turn):
    ink, light, glow = palette[:3]
    stars = "".join(f'<circle cx="{(i*137+turn*13)%640}" cy="{(i*i*47)%560}" r="{1+i%4}" opacity=".{2+i%6}"/>'
                    for i in range(64))
    if cid == "char_kael":
        detail = "".join(f'<path d="M{x} 0l-180 700" stroke="{glow}" opacity=".24"/>' for x in range(0, 860, 19))
        detail += f'<path d="M0 280Q140 160 204 215T430 205Q300 320 97 261L39 318Z" fill="{glow}" opacity=".4"/>'
    elif cid == "char_xielin":
        detail = f'<g stroke="{glow}" stroke-width="4" fill="none"><circle cx="382" cy="251" r="168"/><path d="M382 99V251L272 132M0 473L173 340L272 440L480 290L640 404"/></g>'
    elif cid == "char_shenqichi":
        detail = (f'<g fill="none" stroke="{glow}" stroke-width="5"><path d="M36 32Q102 150 156 70" stroke-dasharray="6 4"/>'
                  '<circle cx="156" cy="88" r="18"/><circle cx="156" cy="181" r="75"/><circle cx="156" cy="181" r="64" '
                  'stroke-dasharray="3 30.5"/><path d="M173 222L156 181L173 234"/></g>')
    elif cid == "char_peijinxue":
        detail = (f'<g fill="{light}" stroke="{glow}" stroke-width="3"><path d="M79 432V216H122V432M531 382V152H568V382"/>'
                  f'<path fill="{glow}" d="M100 215Q65 198 108 139Q104 166 116 184Q126 203 100 215M550 151Q521 139 557 85Q551 109 564 123Q573 143 550 151"/></g>')
    elif cid == "char_eve":
        detail = (f'<g fill="none" stroke="{glow}" stroke-width="4"><circle cx="177" cy="172" r="107"/>'
                  '<circle cx="177" cy="172" r="92"/><circle cx="177" cy="172" r="28"/>'
                  '<path d="M0 172H90L110 145L129 196L144 172H320L351 132L372 197L398 81L426 246L460 172H640"/></g>')
    elif cid == "char_xusi":
        detail = (f'<g fill="none" stroke="{glow}" stroke-width="5"><path d="M62 321L107 112H149L194 321Z'
                  'M128 289L206 95M48 135Q128 46 211 127" /><path d="M169 154l25 10" stroke-width="23"/></g>')
    elif cid == "char_linzhixia":
        detail = (f'<g stroke="{glow}" stroke-width="3"><path d="M329 38L91 167M488 31L200 188M587 80L522 116"/>'
                  '<circle cx="91" cy="167" r="6"/><circle cx="200" cy="188" r="4"/><circle cx="522" cy="116" r="3"/></g>')
    elif cid == "char_guhuaijin":
        detail = (f'<g fill="none" stroke="{glow}" stroke-width="5"><path d="M48 390V58H592V390M62 370V72H578V370"/>'
                  '<circle cx="137" cy="155" r="51"/><circle cx="204" cy="155" r="51"/>'
                  '<path d="M119 105L137 83L155 105L137 119Z" fill="#76d1aa"/></g>')
    elif cid == "char_suwanyin":
        detail = (f'<g fill="none" stroke="{glow}" stroke-width="5"><rect x="59" y="60" width="522" height="350" rx="45"/>'
                  '<path d="M320 60V410M59 250H581M59 271H581M122 381Q161 304 127 185M140 290Q67 260 88 225Q143 249 140 290"/>'
                  f'<path fill="{light}" d="M127 205Q66 199 85 124Q104 82 143 111Q182 88 183 153Q167 197 127 205M85 124Q169 137 127 205Q115 145 182 126"/></g>')
    elif cid == "char_xiewuwang":
        detail = ('<path d="M13 194C200 15 186 284 328 146S476 299 642 124" stroke="#f45b68" stroke-width="5" fill="none"/>'
                  + "".join(f'<path d="M{x} {y}l6 -20 6 20 20 6 -20 6 -6 20 -6 -20 -20 -6Z"/>'
                            for x, y in [(91, 232), (189, 72), (540, 261)]))
    elif cid == "char_baili":
        detail = "".join(
            f'<g transform="translate({x} {y})" stroke="{glow}" stroke-width="4"><path d="M0 -220V120"/>'
            f'<rect x="-46" y="-65" width="92" height="130" rx="38" fill="{light}"/>'
            '<ellipse rx="23" ry="65" fill="none"/><path d="M-27 -65H27M-27 65H27"/></g>'
            for x, y in [(115, 166), (532, 122)])
    else:
        detail = "".join(f'<path d="M{x} 0v{y}" stroke="{glow}"/><circle cx="{x}" cy="{y}" r="8"/>'
                         for x, y in [(80, 202), (136, 157), (198, 116), (502, 145), (562, 219)])
    svg = f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 640 860">
    <defs><linearGradient id="sky" x2="0" y2="1"><stop stop-color="{ink}"/><stop offset=".62" stop-color="{light}"/><stop offset="1" stop-color="{ink}"/></linearGradient>
    <clipPath id="frame"><rect x="26" y="26" width="588" height="661"/></clipPath></defs>
    <rect width="640" height="860" fill="#f9f2e4"/>
    <g clip-path="url(#frame)" fill="{glow}"><rect width="640" height="700" fill="url(#sky)"/>
    <circle cx="382" cy="{318 if finale else 251}" r="{192 if finale else 145}" opacity=".75"/>
    {detail}{stars}
    <g fill="{ink}"><path d="M0 620V501H116V413H177V542H290V446H478V344H560V464H640V700H0Z" opacity=".6"/>
    <path d="M14 694Q68 541 199 486L219 428Q140 375 180 280Q203 205 297 237L351 269L321 270L333 313L325 340L345 369L329 377L313 416L274 417L279 476Q388 535 406 694Z"/>
    <path d="M316 692Q348 557 424 523L426 482L391 479L365 437L380 409Q374 339 458 336Q537 338 532 449L577 544L621 701Z"/></g>
    <path d="M321 270L333 313L325 340L345 369L329 377L313 416L274 417M365 437L380 409Q374 339 458 336" stroke="{glow}" stroke-width="3" fill="none"/>
    </g><g fill="{ink}"><text x="40" y="731" letter-spacing="2" font-size="18">{'MILESTONE' if finale else 'MOMENT'} / {escape(stamp[:36])}</text>
    <text x="320" y="799" text-anchor="middle" font-family="Kaiti SC,STKaiti,cursive" font-size="27" transform="rotate(-3 320 799)">{escape(note[:20])}</text></g></svg>'''
    return "data:image/svg+xml;base64," + base64.b64encode(svg.encode()).decode()


async def make_moment(config, character, session, scene, custom_note=None, finale=False, persona=None):
    cid = character["id"]
    palette = PALETTES.get(cid, ("#17203e", "#af6586", "#ffdea9", "今晚的事，替我记着。", "这一刻，我想留久一点。"))
    note = custom_note or palette[4 if finale else 3]
    created = db.now()
    stamp = format_shanghai_stamp(session["current_location"], created)
    started = perf_counter()
    prompt = await direct(config, character, session, scene, finale, persona=persona)
    image = await cloud(config, prompt, character)
    root = gemini_root(config)
    model = GEMINI_MODEL if root and not config.image_model.startswith("gemini-") else config.image_model
    record_event(config, kind="polaroid", user_id=session.get("user_id"), session_id=session["id"], character_id=cid,
                 provider_url=(root or tavern_image_root(config) or config.image_base_url) if image else "offline",
                 model=model if image else "SVG", status="ok" if image else "offline",
                 latency_ms=round((perf_counter() - started) * 1000))
    if not image:
        image = illustration(cid, palette, stamp, note, finale, session["turn_count"])
    return dict(id=db.uid("photo"), session_id=session["id"], character_id=cid,
                image_url=image, polaroid_note=note, location_stamp=stamp, prompt_used=prompt,
                is_finale=finale, created_at=created)
