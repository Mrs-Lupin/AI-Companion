"""Render the current scene with Gemini, FLUX, or a local illustration."""
import asyncio
import base64
import re
from html import escape
from pathlib import Path
from time import perf_counter
from urllib.parse import urlsplit
from uuid import uuid4

import httpx

from .. import config, db
from ..core.llm_router import LLMRouter, PROVIDER_ERRORS
from .telemetry_service import record_event

# Ink, reflected light, accent, handwritten line, milestone inscription
PALETTES = {
    "char_luchenzhou": ("#251529", "#ec804c", "#ffe1ab", "那碗汤凉了，明天我再煮。", "钥匙还在。今晚我等你敲门。"),
    "char_xielin": ("#0e1a31", "#407b9c", "#bfedf4", "这一页不入卷。", "这一次，签在你身边。"),
    "char_kael": ("#130f37", "#e93189", "#65f4fb", "留着抵房租，小老板。", "天亮了。合伙人，早啊。"),
    "char_shenqichi": ("#10231f", "#3d9b82", "#ffe4b5", "表替你留着，利息另算。", "07号柜的钥匙，本来就只配了两把。"),
    "char_peijinxue": ("#241016", "#c94a4a", "#ffd6a5", "此页供状，不入刑部档。", "五更过了。往后天高海阔，换我随你。"),
    "char_eve": ("#19112b", "#9d4edd", "#72efdd", "这杯算诊金，下不为例。", "主回路都借你了，余生记得按时复诊。"),
}


PORTRAITS = Path(__file__).resolve().parents[3] / "frontend" / "public"
GEMINI_MODEL = "gemini-3.1-flash-image-preview"


def image_key(config):
    gateway = "/yz" in config.base_url or "/yz" in config.image_base_url
    return config.image_api_key or (config.api_key if gateway else "")


def gemini_root(config):
    base = config.image_base_url if "/yz" in config.image_base_url else config.base_url
    if "/yz" in base or config.image_model.startswith("gemini-"):
        return base.split("/yz", 1)[0] + "/yz"
    return None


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


async def direct(config, character, session, scene, finale):
    anchor = character["visual_anchor"]
    lighting = "intimate reflected light" if finale else "moody cinematic chiaroscuro"
    prompt = (f"Analog instant film, adult portrait, {anchor}, {lighting}, soft film grain, no text. "
              f"{session['current_location']}，{session['character_outfit']}，{session['current_mood']}。{scene[:180]}")
    # Gemini accepts the original scene directly, including the Chinese dialogue.
    if image_key(config) and config.api_key and not gemini_root(config):
        obj = await LLMRouter(config, session["id"], user_id=session.get("user_id"),
                              character_id=character["id"], kind="image_prompt").json_completion(
            'Visual director: turn the scene into a concise English FLUX portrait prompt. Keep the adult '
            'subject, outfit, location, color and lighting. No typography. Return JSON {"prompt":"..."}.',
            {"scene": prompt})
        if obj and isinstance(obj.get("prompt"), str) and obj["prompt"].strip():
            return obj["prompt"][:1600]
    return prompt


def _save_photo(mime: str, raw_b64: str) -> str | None:
    if not isinstance(raw_b64, str) or len(raw_b64) > 13_333_336:
        return None
    try:
        raw = base64.b64decode(raw_b64, validate=True)
    except ValueError:
        return None
    if not 0 < len(raw) <= 10_000_000:
        return None
    if mime == "image/png" and raw.startswith(b"\x89PNG"):
        ext = "png"
    elif mime == "image/jpeg" and raw.startswith(b"\xff\xd8"):
        ext = "jpg"
    elif mime == "image/webp" and raw.startswith(b"RIFF") and raw[8:12] == b"WEBP":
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
    parts = [{"text": "Keep the exact same character facial features, hair, and art style as the reference "
                      "image if provided. Render a dramatic cinematic 3:4 vertical illustration of the current "
                      "scene (no text, no watermark, no speech bubbles): " + prompt}]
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


async def cloud(config, prompt, character):
    key = image_key(config)
    if not key:
        return None
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(65, connect=8)) as client:
            root = gemini_root(config)
            if root:
                model = config.image_model if config.image_model.startswith("gemini-") else GEMINI_MODEL
                return await gemini_image(client, root, model, key, prompt, character)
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


async def make_moment(config, character, session, scene, custom_note=None, finale=False):
    cid = character["id"]
    palette = PALETTES.get(cid, ("#17203e", "#af6586", "#ffdea9", "今晚的事，替我记着。", "这一刻，我想留久一点。"))
    note = custom_note or palette[4 if finale else 3]
    created = db.now()
    stamp = f"{session['current_location']} · {created[:10]} {created[11:16]} UTC"
    started = perf_counter()
    prompt = await direct(config, character, session, scene, finale)
    image = await cloud(config, prompt, character)
    root = gemini_root(config)
    model = GEMINI_MODEL if root and not config.image_model.startswith("gemini-") else config.image_model
    record_event(config, kind="polaroid", user_id=session.get("user_id"), session_id=session["id"], character_id=cid,
                 provider_url=(root or config.image_base_url) if image else "offline",
                 model=model if image else "SVG", status="ok" if image else "offline",
                 latency_ms=round((perf_counter() - started) * 1000))
    if not image:
        image = illustration(cid, palette, stamp, note, finale, session["turn_count"])
    return dict(id=db.uid("photo"), session_id=session["id"], character_id=cid,
                image_url=image, polaroid_note=note, location_stamp=stamp, prompt_used=prompt,
                is_finale=finale, created_at=created)
