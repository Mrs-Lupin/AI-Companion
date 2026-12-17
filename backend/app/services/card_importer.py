"""SillyTavern V2/V3 cards. Pillow decodes both PNG tEXt and bounded zTXt."""
import base64
import json
from io import BytesIO

from PIL import Image

from .. import config, db
from ..seed_data import custom_character, default_scene_chapters, lore, story_title

MAX_UPLOAD = 8 * 1024 * 1024


def _unpack(filename, raw):
    if len(raw) > MAX_UPLOAD:
        raise ValueError("Card exceeds 8 MiB")
    if filename.lower().endswith(".json"):
        return json.loads(raw.decode("utf-8-sig")), None
    if not filename.lower().endswith(".png"):
        raise ValueError("Expected a PNG or JSON card")
    with Image.open(BytesIO(raw), formats=["PNG"]) as image:
        if image.width * image.height > 16_000_000:
            raise ValueError("PNG dimensions too large")
        chunks = image.text
        for field in ("ccv3", "chara"):
            if chunks.get(field):
                obj = json.loads(base64.b64decode("".join(chunks[field].split()), validate=True))
                clean = image.convert("RGBA")
                clean.info.clear()
                return obj, clean
    raise ValueError("Missing chara or ccv3")


def _string(value, limit=8000):
    return value.strip()[:limit] if isinstance(value, str) else ""


def _strings(values):
    if isinstance(values, str):
        values = values.split(",")
    return [v.strip()[:120] for v in values if isinstance(v, str) and v.strip()] if isinstance(values, list) else []


def _number(value, default):
    try:
        return max(-10000, min(10000, int(value)))
    except (ValueError, OverflowError, TypeError):
        return default


def parse_card(filename, raw):
    try:
        obj, portrait = _unpack(filename, raw)
        data = obj.get("data", obj)
        name = _string(data.get("name"), 120)
        if not name:
            raise ValueError("Missing character name")
        context = _string(data.get("scenario")) or _string(data.get("description")) or f"与{name}的重逢"
        cid = db.uid("card")
        character = custom_character(cid, name, "导入角色", context, "故事起点")
        character.update(title=story_title(name), tags=_strings(data.get("tags"))[:24] or ["导入角色"],
                         personality="\n".join(filter(None, [_string(data.get(k)) for k in ("description", "personality")]))
                         or character["personality"])
        for src, dest in (("first_mes", "first_message"), ("mes_example", "mes_example")):
            if value := _string(data.get(src), 24000):
                character[dest] = value
        entries = (data.get("character_book") or {}).get("entries") or []
        if not isinstance(entries, list) or len(entries) > 256:
            raise ValueError("Invalid lorebook size")
        book = []
        for i, entry in enumerate(entries):
            if not entry.get("enabled", True):
                continue
            content = _string(entry.get("content"), 4000)
            if not content:
                continue
            keys = _strings(entry.get("keys"))[:32]
            if entry.get("use_regex"):
                keys = [key if key.startswith("/") else "regex:" + key for key in keys]
            title = _string(entry.get("name") or entry.get("comment"), 100) or (keys or [f"线索 {i+1}"])[0]
            ext = entry.get("extensions") or {}
            marker = (keys or [title])[0].replace('"', "").replace("*", "")
            reaction = f'*{name}的目光忽然定住，指尖在桌边点了一下。*\n\n"关于{marker}，你已经知道多少了？"'
            book.append(lore(cid, i, title, "past", keys, content, reaction,
                             _number(ext.get("min_affection", entry.get("min_affection")), -20),
                             bool(ext.get("is_secret_flag", True)),
                             _number(entry.get("priority", entry.get("insertion_order")), 10)))
        if book:
            character["chapter_clue"] = "试着从「" + book[0]["title"] + "」问起。"
    except (ValueError, TypeError, AttributeError, OSError, SyntaxError, Image.DecompressionBombError,
            RecursionError, OverflowError) as exc:
        raise ValueError("Invalid character card. Expected JSON or PNG with chara/ccv3 metadata.") from exc
    if portrait is not None:
        dest = config.uploads_dir() / f"{cid}.png"
        dest.parent.mkdir(parents=True, exist_ok=True)
        with dest.open("xb") as output:
            portrait.save(output, format="PNG")
        character["avatar_url"] = f"/api/uploads/{dest.name}"
    character["scene_chapters"] = default_scene_chapters(dict(character, scene_chapters=None))
    return character, book
