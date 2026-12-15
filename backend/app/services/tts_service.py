"""Gateway speech synthesis with a bounded in-memory cache of MP3 URLs."""
import re
from collections import OrderedDict
from functools import lru_cache
from urllib.parse import urlsplit

import httpx
from fastapi import HTTPException

from ..schemas import TTSResponse

MODEL = "doubao-seed-tts-2.0"
CACHE_SIZE = 256
SPEAKERS = {
    "char_luchenzhou": "zh_male_m191_uranus_bigtts",
    "char_xielin": "zh_male_taocheng_uranus_bigtts",
    "char_kael": "zh_male_liufei_uranus_bigtts",
}
FEMALE = re.compile(
    r"女性|女生|女人|女孩|少女|女主|女士|女声|女王|御姐|姐姐|她|(?:^|是|一位|一名|性别[：:\s]*)女"
    r"|\b(female|woman|girl|she)\b", re.I)


def speaker_for(character):
    if character["id"] in SPEAKERS:
        return SPEAKERS[character["id"]]
    tags = character.get("tags") or []
    descriptions = (character.get(k) or "" for k in ("description", "personality", "synopsis"))
    if any("女" in tag or FEMALE.search(tag) for tag in tags) or any(map(FEMALE.search, descriptions)):
        return "zh_female_vv_uranus_bigtts"
    return "zh_male_dayi_saturn_bigtts"


@lru_cache(maxsize=1)
def _audio_cache(gateway_root, key_hash):
    # Discard the old account's URLs when the configured gateway or credential changes.
    return OrderedDict()


async def synthesize(config, character, text):
    if not config.api_key or "/yz" not in config.base_url:
        return TTSResponse(audio_url=None, provider="browser")
    root = config.base_url.split("/yz", 1)[0] + "/yz"
    clean_text = text.strip().strip('"“”*')[:500]
    if not clean_text.strip():
        raise HTTPException(422, "请输入要朗读的台词。")
    speaker = speaker_for(character)
    cache = _audio_cache(root, hash(config.api_key))
    key = (speaker, clean_text)
    if key in cache:
        cache.move_to_end(key)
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
        raise HTTPException(503, "语音服务暂时无法连接。") from exc
    except httpx.HTTPStatusError as exc:
        status = exc.response.status_code
        raise HTTPException(status if status in (404, 503) else 502, "语音服务请求失败，请检查配置。") from exc
    except (httpx.HTTPError, httpx.InvalidURL, ValueError, KeyError, TypeError) as exc:
        raise HTTPException(502, "语音服务未返回有效音频。") from exc

    cache[key] = url
    cache.move_to_end(key)
    if len(cache) > CACHE_SIZE:
        cache.popitem(last=False)
    return TTSResponse(audio_url=url, provider=MODEL)
