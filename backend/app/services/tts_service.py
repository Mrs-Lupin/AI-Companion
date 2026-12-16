"""Gateway speech synthesis with a bounded in-memory cache of MP3 URLs."""
import base64
import json
import re
from collections import OrderedDict
from functools import lru_cache
from time import perf_counter
from typing import Literal
from urllib.parse import urlsplit

import httpx
from fastapi import HTTPException

from ..schemas import TTSResponse
from .telemetry_service import record_event

MODEL = "doubao-seed-tts-2.0"
TAVERN_MODEL = "tavern-speech-2.8-turbo"
TAVERN_SPEAKERS = {
    "char_luchenzhou": "male-qn-badao-jingpin",
    "char_xielin": "lengdan_xiongzhang",
    "char_kael": "Chinese (Mandarin)_Unrestrained_Young_Man",
    "char_shenqichi": "wumei_yujie",
    "char_peijinxue": "Chinese (Mandarin)_Mature_Woman",
    "char_eve": "Chinese (Mandarin)_Soft_Girl",
    "char_xusi": "junlang_nanyou",
    "char_linzhixia": "danya_xuejie",
    "char_guhuaijin": "male-qn-jingying-jingpin",
    "char_suwanyin": "female-chengshu-jingpin",
    "char_xiewuwang": "bingjiao_didi",
    "char_baili": "qiaopi_mengmei",
}
CACHE_SIZE = 256
SPEAKERS = {
    "char_luchenzhou": "zh_male_m191_uranus_bigtts",
    "char_xielin": "zh_male_taocheng_uranus_bigtts",
    "char_kael": "zh_male_liufei_uranus_bigtts",
    "char_shenqichi": "zh_female_meilinvyou_saturn_bigtts",
    "char_peijinxue": "zh_female_vv_uranus_bigtts",
    "char_eve": "zh_female_xiaohe_uranus_bigtts",
    "char_xusi": "zh_male_dayi_saturn_bigtts",
    "char_linzhixia": "zh_female_vv_uranus_bigtts",
    "char_guhuaijin": "zh_male_m191_uranus_bigtts",
    "char_suwanyin": "zh_female_meilinvyou_saturn_bigtts",
    "char_xiewuwang": "zh_male_taocheng_uranus_bigtts",
    "char_baili": "zh_female_xiaohe_uranus_bigtts",
}
VOICE_PROFILES = {
    "char_luchenzhou": ("低沉禁欲、磁性克制的上位者男低音，尾音稳而有压迫感", -6, -3),
    "char_xielin": ("散漫慵懒、尾音微挑的清冷权臣嗓音，三分笑意藏着七分锋利算计", -4, -2),
    "char_kael": ("冷硬沙哑、呼吸极稳的废土猎人低音，吐字简短克制", -3, -2),
    "char_shenqichi": ("慵懒矜贵、微哑性感的豪门御姐低音，语调从容松弛带掌控感", -6, -3),
    "char_peijinxue": ("清冷凛冽如碎玉落冰的镇北女帅声线，平时克制锋利", -4, -1),
    "char_eve": ("空灵柔和、近耳轻语般的仿生歌姬声线，带细腻脆弱呼吸感", -7, -4),
    "char_xusi": ("摇滚主唱演出后微哑的青年嗓，抢拍嘴硬，叫到对方名字时忽然收轻", 3, 1),
    "char_linzhixia": ("清澈冷静的学姐声线，数字咬字准确，关心的话说得轻而快", -2, -3),
    "char_guhuaijin": ("旧上海银行家文雅圆润的男中音，称呼郑重，问句前留半拍笑意", -5, -2),
    "char_suwanyin": ("沪上歌女带磁性的丝绒女中音，尾字有曲调，动情时换气微颤", -3, -2),
    "char_xiewuwang": ("清寒疏离的剑尊声线，字间留白，痛意压在极低的尾音里", -9, -4),
    "char_baili": ("金瞳掌柜含笑的柔亮女声，懒懒拖长称呼，讨价时俏皮上扬", 1, -2),
}
DELIVERY_MODES = (
    ("whisper", re.compile(r"耳廓|耳畔|耳边|贴近|俯身|凑近|压低|低语|耳语|气音|气息|呼吸灼热|呼吸凌乱|喉结|沙哑|低哑|呢喃|轻声"),
     "压低嗓音贴在耳畔克制低语，带轻微沙哑气声与呼吸拉扯感", -6, -6),
    ("vulnerable", re.compile(r"发抖|轻颤|微颤|颤抖|红了眼|眼眶|眼底泛红|嗓音发紧|哑得|刺痛|忍痛|闭了闭眼|攥紧|指节泛白|失控|哽咽|脆弱"),
     "强撑镇定却情绪动摇，嗓音微哑发紧，尾音带极轻的隐忍颤意", -5, -4),
    ("confront", re.compile(r"冷笑|嗤笑|厉声|喝问|质问|驳回|寒光|冷冽|锋利|怒意|拍案|逼视|审视|警告|滚|闭嘴"),
     "语气冷冽锋利、压着审视与威压感，字句清晰有力", 4, 3),
    ("tease", re.compile(r"轻笑|低笑|笑了一声|笑意|微醺|懒洋洋|漫不经心|戏谑|调侃|挑眉|勾唇|似笑非笑|晃了晃酒杯|慵懒"),
     "语调松弛慵懒、带三分漫不经心的低笑与暧昧试探感", -2, -1),
    ("urgent", re.compile(r"急促|喘息|猛地|拽住|扣住手腕|警报|枪声|快走|小心|屏住呼吸|骤然"),
     "呼吸紧绷短促，语速略快带临场紧迫感", 6, 2),
    ("tender", re.compile(r"温柔|柔和|轻轻|抚过|擦去|叹息|叹了口气|软下|偏爱|纵容|安抚|哄"),
     "卸下防备、语气温柔低缓带叹息般的纵容与安抚感", -4, -3),
)
STAGE_DELIVERY = {
    0: ("态度保持初遇的疏离戒备与试探距离感", 0, 0),
    1: ("态度在克制中透出暗流拉扯与微妙动摇", -1, 0),
    2: ("态度卸下心防，亲昵贴近且带偏爱纵容", -2, -1),
}
FEMALE = re.compile(
    r"女性|女生|女人|女孩|少女|女主|女士|女声|女王|御姐|姐姐|她|(?:^|是|一位|一名|性别[：:\s]*)女"
    r"|\b(female|woman|girl|she)\b", re.I)


def is_female(character):
    if character["id"] in SPEAKERS:
        return character["id"] in ("char_shenqichi", "char_peijinxue", "char_eve",
                                   "char_linzhixia", "char_suwanyin", "char_baili")
    tags = character.get("tags") or []
    descriptions = (character.get(k) or "" for k in ("description", "personality", "synopsis"))
    return any("女" in tag or FEMALE.search(tag) for tag in tags) or any(map(FEMALE.search, descriptions))


def speaker_for(character):
    if character["id"] in SPEAKERS:
        return SPEAKERS[character["id"]]
    if is_female(character):
        return "zh_female_vv_uranus_bigtts"
    return "zh_male_dayi_saturn_bigtts"


def prepare_spoken_text(raw_text: str) -> str:
    text = re.sub(r"\s+", " ", raw_text).strip().strip('"“”*').strip()
    text = re.sub(r"\.{3,}", "……", text)
    text = re.sub(r"--+", "——", text)[:500]
    if not text:
        raise HTTPException(422, "请输入要朗读的台词。")
    return text


def build_acting_direction(
    character: dict,
    spoken_text: str,
    *,
    action_context: str | None = None,
    mood: str | None = None,
    stage: int | None = None,
) -> tuple[str, int, int]:
    profile = VOICE_PROFILES.get(character.get("id"))
    if profile is None:
        persona = ("自然贴耳、有呼吸起伏的沉浸式女性角色对白声线" if is_female(character)
                   else "自然低沉、有呼吸起伏的沉浸式男性角色对白声线")
        profile = (persona, -4, -2)
    persona, base_rate, base_loud = profile
    clean_action = re.sub(r"[\s*]+", " ", action_context or "").strip()
    clean_mood = re.sub(r"[\s*]+", " ", mood or "").strip()
    # A matched scene beat takes precedence over the session's changing mood on replay.
    delivery, rate_delta, loud_delta = next(
        ((clause, rate, loud) for cue in (clean_action, clean_mood) if cue
         for _, pattern, clause, rate, loud in DELIVERY_MODES if pattern.search(cue)),
        ("情绪克制内敛的真实影视对手戏口吻，重音自然", 0, 0),
    )
    clauses = [persona, delivery]
    if stage in STAGE_DELIVERY:
        attitude, rate, loud = STAGE_DELIVERY[stage]
        clauses.append(attitude)
        rate_delta += rate
        loud_delta += loud
    if clean_action:
        beat = clean_action[:42].rstrip("，、；：,. ")
        clauses.append(f"贴合动作神态「{beat}」")
    if "……" in spoken_text or "——" in spoken_text:
        clauses.append("停顿处留出自然呼吸气口")
        rate_delta -= 2
    elif spoken_text.endswith(("？", "?")) and len(spoken_text) <= 28:
        clauses.append("句尾尾音自然微扬带追问试探感")
    elif spoken_text.endswith(("！", "!")):
        rate_delta += 2
        loud_delta += 2

    speech_rate = max(-22, min(18, base_rate + rate_delta))
    loudness_rate = max(-15, min(10, base_loud + loud_delta))
    direction = ("请用" + "，".join(clauses) + "演绎，切忌播音朗读腔。")[:180]
    return direction, speech_rate, loudness_rate


def _tts_backend(config) -> Literal["doubao", "tavern", "offline"]:
    if not config.api_key:
        return "offline"
    if "/yz" in config.base_url:
        return "doubao"
    host = (urlsplit(config.base_url).hostname or "").lower()
    if host == "deepseektavern.com" or host.endswith(".deepseektavern.com"):
        return "tavern"
    return "offline"


def _tavern_prosody(direction: str, speech_rate: int) -> tuple[float, str]:
    speed = round(max(0.75, min(1.25, 1.0 + speech_rate / 100)), 2)
    for cue, emotion in (("冷冽锋利", "angry"), ("隐忍颤意", "sad"),
                         ("漫不经心的低笑", "happy"), ("呼吸紧绷短促", "fearful")):
        if cue in direction:
            return speed, emotion
    return speed, "calm"


async def _tavern_audio(client, root, api_key, speaker, spoken_text, direction, speech_rate):
    speed, emotion = _tavern_prosody(direction, speech_rate)
    response = await client.post(
        f"{root}/audio/speech",
        headers={"Authorization": f"Bearer {api_key}"},
        json={"model": TAVERN_MODEL, "input": spoken_text, "voice": speaker,
              "speed": speed, "emotion": emotion, "response_format": "mp3"},
    )
    response.raise_for_status()
    raw = response.content
    if not (0 < len(raw) <= 8_000_000 and (
            raw.startswith(b"ID3") or (len(raw) >= 2 and raw[0] == 0xFF and raw[1] & 0xE0 == 0xE0))):
        raise ValueError("invalid tavern audio")
    return "data:audio/mpeg;base64," + base64.b64encode(raw).decode("ascii")


@lru_cache(maxsize=1)
def _audio_cache(gateway_root, key_hash):
    # Discard the old account's URLs when the configured gateway or credential changes.
    return OrderedDict()


def _cache_entry(config, character, text, *, backend, action_context=None, mood=None, stage=None):
    spoken_text = prepare_spoken_text(text)
    if backend == "tavern":
        root = config.base_url.rstrip("/")
        speaker = TAVERN_SPEAKERS.get(character["id"])
        if not speaker:
            speaker = "female-yujie-jingpin" if is_female(character) else "male-qn-jingying-jingpin"
    else:
        root = config.base_url.split("/yz", 1)[0] + "/yz"
        speaker = speaker_for(character)
    direction, speech_rate, loudness_rate = build_acting_direction(
        character, spoken_text, action_context=action_context, mood=mood, stage=stage)
    cache = _audio_cache(root, hash(config.api_key))
    key = (speaker, spoken_text, direction, speech_rate, loudness_rate)
    return root, cache, key


def is_cached_or_offline(config, character, text, *, action_context=None, mood=None, stage=None):
    backend = _tts_backend(config)
    if backend == "offline":
        return True
    _, cache, key = _cache_entry(
        config, character, text, backend=backend, action_context=action_context, mood=mood, stage=stage)
    return key in cache


async def synthesize(config, character, text, *, user_id=None, session_id=None,
                     action_context=None, mood=None, stage=None):
    started = perf_counter()
    backend = _tts_backend(config)
    model = TAVERN_MODEL if backend == "tavern" else MODEL

    def log(status, provider=None, error=None):
        record_event(config, kind="tts", user_id=user_id, character_id=character["id"], session_id=session_id,
                     provider_url=provider or config.base_url, model="browser" if status == "offline" else model,
                     status=status, latency_ms=0 if provider else round((perf_counter() - started) * 1000),
                     error_detail=error)

    if backend == "offline":
        log("offline", "offline")
        return TTSResponse(audio_url=None, provider="browser", voice_direction=None)
    root, cache, key = _cache_entry(
        config, character, text, backend=backend, action_context=action_context, mood=mood, stage=stage)
    speaker, spoken_text, direction, speech_rate, loudness_rate = key
    if key in cache:
        cache.move_to_end(key)
        log("cache_hit", "cache")
        return TTSResponse(audio_url=cache[key], provider=model, voice_direction=direction)

    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(20, connect=5)) as client:
            if backend == "tavern":
                url = await _tavern_audio(client, root, config.api_key, speaker, spoken_text, direction, speech_rate)
            else:
                response = await client.post(
                    f"{root}/api/v3/tts/unidirectional",
                    headers={"Authorization": f"Bearer {config.api_key}", "X-Api-Resource-Id": "seed-tts-2.0"},
                    json={"model": MODEL, "req_params": {
                        "text": spoken_text, "speaker": speaker,
                        "audio_params": {"format": "mp3", "sample_rate": 24000,
                                         "speech_rate": speech_rate, "loudness_rate": loudness_rate},
                        "additions": json.dumps({"context_texts": [direction]}, ensure_ascii=False),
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
    # Inline MP3s can be several MB each. Bound retained data on small deployments.
    while len(cache) > CACHE_SIZE or (backend == "tavern" and sum(map(len, cache.values())) > 32_000_000):
        cache.popitem(last=False)
    return TTSResponse(audio_url=url, provider=model, voice_direction=direction)
