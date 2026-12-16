"""Gateway speech synthesis with a bounded in-memory cache of MP3 URLs."""
import re
from collections import OrderedDict
from functools import lru_cache
from time import perf_counter
from urllib.parse import urlsplit

import httpx
from fastapi import HTTPException

from ..schemas import TTSResponse
from .telemetry_service import record_event

MODEL = "doubao-seed-tts-2.0"
CACHE_SIZE = 256
SPEAKERS = {
    "char_luchenzhou": "zh_male_m191_uranus_bigtts",
    "char_xielin": "zh_male_taocheng_uranus_bigtts",
    "char_kael": "zh_male_liufei_uranus_bigtts",
    "char_shenqichi": "zh_female_meilinvyou_saturn_bigtts",
    "char_peijinxue": "zh_female_vv_uranus_bigtts",
    "char_eve": "zh_female_xiaohe_uranus_bigtts",
}
FEMALE = re.compile(
    r"女性|女生|女人|女孩|少女|女主|女士|女声|女王|御姐|姐姐|她|(?:^|是|一位|一名|性别[：:\s]*)女"
    r"|\b(female|woman|girl|she)\b", re.I)


def is_female(character):
    if character["id"] in SPEAKERS:
        return character["id"] in ("char_shenqichi", "char_peijinxue", "char_eve")
    tags = character.get("tags") or []
    descriptions = (character.get(k) or "" for k in ("description", "personality", "synopsis"))
    return any("女" in tag or FEMALE.search(tag) for tag in tags) or any(map(FEMALE.search, descriptions))


def speaker_for(character):
    if character["id"] in SPEAKERS:
        return SPEAKERS[character["id"]]
    if is_female(character):
        return "zh_female_vv_uranus_bigtts"
    return "zh_male_dayi_saturn_bigtts"


@lru_cache(maxsize=1)
def _audio_cache(gateway_root, key_hash):
    # Discard the old account's URLs when the configured gateway or credential changes.
    return OrderedDict()


def _cache_entry(config, character, text):
    root = config.base_url.split("/yz", 1)[0] + "/yz"
    clean_text = text.strip().strip('"“”*')[:500]
    if not clean_text.strip():
        raise HTTPException(422, "请输入要朗读的台词。")
    speaker = speaker_for(character)
    cache = _audio_cache(root, hash(config.api_key))
    key = (speaker, clean_text)
    return root, cache, key


def is_cached_or_offline(config, character, text):
    if not config.api_key or "/yz" not in config.base_url:
        return True
    _, cache, key = _cache_entry(config, character, text)
    return key in cache


async def synthesize(config, character, text, *, user_id=None, session_id=None):
    started = perf_counter()

    def log(status, provider=None, error=None):
        record_event(config, kind="tts", user_id=user_id, character_id=character["id"], session_id=session_id,
                     provider_url=provider or config.base_url, model="browser" if status == "offline" else MODEL,
                     status=status, latency_ms=0 if provider else round((perf_counter() - started) * 1000),
                     error_detail=error)

    if not config.api_key or "/yz" not in config.base_url:
        log("offline", "offline")
        return TTSResponse(audio_url=None, provider="browser")
    root, cache, key = _cache_entry(config, character, text)
    speaker, clean_text = key
    if key in cache:
        cache.move_to_end(key)
        log("cache_hit", "cache")
        return TTSResponse(audio_url=cache[key], provider=MODEL)

    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(20, connect=5)) as client:
            response = await client.post(
                f"{root}/api/v3/tts/unidirectional",
                headers={"Authorization": f"Bearer {config.api_key}", "X-Api-Resource-Id": "seed-tts-2.0"},
                json={"model": MODEL, "req_params": {
                    "text": clean_text, "speaker": speaker,
                    "audio_params": {"format": "mp3", "sample_rate": 24000},
                }},
            )
            response.raise_for_status()
            result = response.json()
            url = result["data"]["audioUrl"]
            if result["success"] is not True or result.get("code", 200) != 200 or not isinstance(url, str):
                raise ValueError("invalid synthesis result")
            parts = urlsplit(url)
            if parts.scheme not in {"https", "http"} or not parts.hostname:
                raise ValueError("invalid audio URL")
    except (httpx.NetworkError, httpx.TimeoutException) as exc:
        log("error", error=type(exc).__name__)
        raise HTTPException(503, "语音服务暂时无法连接。") from exc
    except httpx.HTTPStatusError as exc:
        status = exc.response.status_code
        log("error", error=f"HTTP {status}")
        raise HTTPException(status if status in (404, 503) else 502, "语音服务请求失败，请检查配置。") from exc
    except (httpx.HTTPError, httpx.InvalidURL, ValueError, KeyError, TypeError) as exc:
        log("error", error=type(exc).__name__)
        raise HTTPException(502, "语音服务未返回有效音频。") from exc

    log("ok")
    cache[key] = url
    cache.move_to_end(key)
    if len(cache) > CACHE_SIZE:
        cache.popitem(last=False)
    return TTSResponse(audio_url=url, provider=MODEL)
