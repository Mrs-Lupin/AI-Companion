"""OpenAI-compatible RP channels, structured utilities, and a local story engine."""
import asyncio
import json
import re
from contextlib import aclosing, suppress
from time import perf_counter

import httpx
from fastapi import HTTPException

from ..config import _is_tavern_url
from ..seed_data import LORE_ALTERNATIVES
from ..services.tts_service import is_female
from ..services.telemetry_service import estimate_tokens, record_event
from .prompt_engine import parse_choices, read_tag, render, split_prose

REFUSAL = re.compile(
    r"(?:(?:i(?:['’]m| am) )?sorry[,，. ]+(?:but )?)?"
    r"(?:as an ai|i (?:can(?:not|'t|’t)|won't|am unable to) "
    r"(?:help|assist|comply|fulfill|engage|continue|provide|generate|participate|do that))|"
    r"(?:(?:很抱歉|抱歉|对不起)[，,。！! ]*(?:但是|但)?)?"
    r"(?:作为(?:一个|一名)?(?:ai|人工智能)|我(?:无法|不能|不可以)"
    r"(?:提供|协助|继续|生成|满足|参与|帮助|完成|回答|描写|创作|执行))", re.I)
OOC_LEAK = re.compile(
    r"^(?:主人[，,。！!？?\s好呀啊今天这那]|我是\s*(?:deepseek-tavern|SciMaster|claude-(?:sonnet|opus|haiku)))|"
    r"(?:SillyTavern\s*酒馆|酒馆(?:专属|的)?推演引擎|deepseek-tavern-v2)",
    re.I,
)
PROVIDER_ERRORS = (httpx.HTTPError, httpx.InvalidURL, ValueError, KeyError, IndexError, TypeError, AttributeError)

_http_pools: dict[tuple[int, str], tuple[asyncio.AbstractEventLoop, httpx.AsyncClient]] = {}


async def close_http_pools():
    loop = asyncio.get_running_loop()
    for key, (owner, client) in list(_http_pools.items()):
        if owner is loop:
            _http_pools.pop(key)
            await client.aclose()


async def _strip_provider_cookies(request: httpx.Request):
    # A pooled transport serves different users and credentials.
    request.headers.pop("cookie", None)


class _ScopedClient:
    def __init__(self, client: httpx.AsyncClient, headers: dict[str, str], timeout: httpx.Timeout):
        self._client = client
        self._headers = headers
        self._timeout = timeout

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False

    def _merge_headers(self, extra: dict[str, str] | None) -> dict[str, str]:
        return {**self._headers, **(extra or {})}

    async def post(self, url: str, **kwargs):
        kwargs["headers"] = self._merge_headers(kwargs.get("headers"))
        kwargs.setdefault("timeout", self._timeout)
        return await self._client.post(url, **kwargs)

    def stream(self, method: str, url: str, **kwargs):
        kwargs["headers"] = self._merge_headers(kwargs.get("headers"))
        kwargs.setdefault("timeout", self._timeout)
        return self._client.stream(method, url, **kwargs)


def refusal(text):
    stripped = text.lstrip(' \r\n\t*"#“')
    return bool(REFUSAL.match(stripped) or OOC_LEAK.search(stripped[:80]))


THINK_END = re.compile(r"</think>", re.I)
THINKING_LABEL = "角色正在酝酿神态与台词…"
CONTENT_END = re.compile(r"</content>", re.I)
WRAPPER_END = re.compile(r"</content>(?=\s*(?:$|<(?:state|choices)\b))", re.I)


def _hold_partial_close(text: str) -> str:
    start = text.rfind("<", -len("</content>"))
    if start >= 0 and "</content>".startswith(text[start:].lower()):
        return text[:start]
    return text


def _strip_model_prefix(raw: str, streaming: bool) -> tuple[str, bool]:
    """Keep trailing whitespace intact so subsequent deltas can complete the line."""
    text = raw.lstrip()
    while text[:7].lower() == "<think>":
        end = THINK_END.search(text)
        if not end and streaming:
            return "", True
        text = text[end.end() if end else 7:].lstrip()
    if streaming and len(text) < 9 and any(tag.startswith(text.lower()) for tag in ("<think>", "<content>")):
        return "", True
    if text[:9].lower() == "<content>":
        text = text[9:].lstrip()
    return text, False


def clean_model_output(raw: str, *, streaming: bool = False) -> tuple[str, bool]:
    """Return visible output and whether a split opening or reasoning block is pending."""
    text, pending = _strip_model_prefix(raw, streaming)
    if streaming:
        text = _hold_partial_close(text)
    # State and choices may follow the closing wrapper. Keep them for parse_choices.
    text = WRAPPER_END.sub("", text)
    return text.rstrip(), pending


def _parse_json_object(raw: str) -> dict:
    cleaned, _ = clean_model_output(raw)
    cleaned = cleaned.strip()
    candidates = [cleaned]
    if fence := re.search(r"```(?:json)?\s*(\{.*?\})\s*```", cleaned, re.I | re.S):
        candidates.append(fence.group(1))
    start, end = cleaned.find("{"), cleaned.rfind("}")
    if 0 <= start < end:
        candidates.append(cleaned[start:end + 1])

    candidates = list(dict.fromkeys(candidates))
    for candidate in candidates:
        try:
            obj = json.loads(candidate)
        except json.JSONDecodeError:
            continue
        if isinstance(obj, dict):
            return obj

    # Only repair diary-style responses after exhausting valid structured JSON.
    for candidate in candidates:
        if match := re.fullmatch(r'\{\s*"content"\s*:\s*"(.*)"\s*\}', candidate, re.S):
            repaired = re.sub(r'(?<!\\)"', r'\"', match.group(1))
            repaired = re.sub(r'\r?\n', r'\\n', repaired)
            try:
                return json.loads('{"content":"' + repaired + '"}')
            except json.JSONDecodeError:
                continue
    raise ValueError("expected json object")


def _stream_prose(suffix: str) -> tuple[str, bool]:
    """Keep the closing wrapper out of SSE even when it spans several deltas."""
    if end := CONTENT_END.search(suffix):
        return split_prose(suffix[:end.start()])[0], True
    return split_prose(_hold_partial_close(suffix))


def format_prose(text):
    """Normalize only standalone dialogue. Leave quotes inside narration intact."""
    text = re.sub(r'^([ \t]*)“([^“”\r\n]+)”([ \t]*\r?)$', r'\1"\2"\3', text.strip(), flags=re.M)
    return re.sub(r'^([ \t]*)「([^「」\r\n]+)」([ \t]*\r?)$', r'\1"\2"\3', text, flags=re.M)


class ModelRefusal(Exception):
    pass


def provider_reason(exc):
    if isinstance(exc, httpx.HTTPStatusError):
        status = exc.response.status_code
        reason = {
            400: "请求参数有误，请检查模型和接口格式",
            401: "API Key 无效或已过期",
            402: "账户余额不足，请充值或切换服务商",
            403: "无权访问该模型，请检查密钥权限",
            404: "找不到模型或接口，请检查模型 ID 和 Base URL",
            408: "请求超时，请稍后重试",
            429: "请求过于频繁或额度已用完",
        }.get(status, "服务商暂时不可用，请稍后重试" if status >= 500 else "请求失败，请检查接口配置")
        return f"HTTP {status}: {reason}"
    if isinstance(exc, httpx.TimeoutException):
        return "请求超时，请检查网络或稍后重试"
    if isinstance(exc, (httpx.InvalidURL, httpx.UnsupportedProtocol, UnicodeError)):
        return "请检查 Base URL 和 API Key 的格式"
    if isinstance(exc, httpx.HTTPError):
        return "网络连接失败或中断，请检查网络和 Base URL"
    return "接口未返回有效的模型回复，请检查模型 ID 和接口格式"


def provider_failure(exc):
    return HTTPException(502, f"大模型接口调用失败：{provider_reason(exc)}")


# Short dramatic beats can be combined with a clue reaction, a twist and the current stage.
BEATS = {
    "char_luchenzhou": (
        ["银匙碰了两下瓷碗，第三下被陆沉舟用拇指压住。", "雪松味近了一点。他把手机倒扣，任主桌的电话一遍遍震。", "窗玻璃映出他半张脸。嘴角还端着笑，眼底却红了。"],
        ["有些话，当着这一桌子人，你确定要我说？", "那天要是我肯多等十一秒，我们现在会坐在一起吧？", "我做错了。能不能给我十分钟，从头把那晚说完？"],
        ["先把汤喝了。你要算的账，我一笔也不赖。", "我问了一圈才发现，唯一没问过的人就是你。", "我想重新追你。第一束花，明早可以送到哪里？"]),
    "char_xielin": (
        ["谢凛用钢笔在纸上划了个句号。墨迹慢慢洇成一粒黑痣。", "玻璃那头的人又咳了一声。谢凛没回头，替桌上的照片挡住刺目的光。", "他的指尖落在表格里同谋那一栏，迟迟不动。"],
        ["你平时反驳我的那股劲呢？再想想，少说了哪一句？", "笔录到此为止。剩下的，愿意只说给我听吗？", "我签了联名担保。下一个地方，我们一起去，行吗？"],
        ["把我当成对手。现在，找出我话里的破绽。", "你有个问题还没问。今晚为什么偏偏是我值班？", "这回我站在你这边。要先听哪个秘密？"]),
    "char_kael": (
        ["凯尔用指节叩着琴盖，雨声里忽然漏了一拍。", "一尾粉鲸从他眼底游过去，他嘴里那句俏皮话也跟着游丢了。", "金色义眼暗了一下。他把仅有的那张椅子往外推了推。"],
        ["想套我的话？小老板，先报个我拒绝不了的价。", "十六年前有人也这么说。要听下半句吗？", "这笔买卖我认赔。换成合伙人，你肯跟我签吗？"],
        ["别急着信我。你想先验哪件货？", "给个提示吧。那架钢琴，还记得怎么弹吗？", "我想跟你一起看下城区的天亮。你留不留？"]),
    "char_shenqichi": (
        ["沈栖迟将表链在指间绕了一圈，恰好遮住掌心的红印。", "她摸了摸发间金簪，开口时却又换回了拍卖席上的腔调。", "银表贴着她的手心，慢慢有了温度。"],
        ["交割单上缺一项。原物主为什么偏偏挑今晚？", "你走那天，我也有件事想求你。肯听吗？", "这次我先说。我想你。你愿意让我送你回去吗？"],
        ["跟我谈条件，怎么连个底价都不肯报？", "当年那六个字，哪一个是真的？", "表归你。明天的早餐，能不能留个位置给我？"]),
    "char_peijinxue": (
        ["裴烬雪的拇指在刀镡上一顿，目光掠过你身后。", "朱砂在她袖口蹭出一点红，像雪地里落了粒梅花。", "她屈指叩了两短一长，侧耳等着回音。"],
        ["本官问的是你。旁人的供词，替不了你这一句。", "五年前你肯将后背交给我。今夜呢？", "往后唤我烬雪吧。江南第一场雪，可愿同看？"],
        ["隔墙听审的都等着呢。想好了再回话。", "今日若只当我是旧时同窗，你肯说实话么？", "官印我舍得。你呢，可有放不下的东西？"]),
    "char_eve": (
        ["伊芙屈指弹了弹杯沿，冰球慢悠悠地转了半圈。", "烟紫的发梢掠过耳后，她把一声抽气藏进笑里。", "她指尖轻点，半透明的读数从两人之间退开。"],
        ["亲爱的，要套医生的话，得另外开单哦。", "要是有段旋律你也觉得耳熟，肯陪我听完吗？", "我今天想早点打烊。陪我去看一眼海，好不好？"],
        ["心跳可比嘴诚实。要不要听听刚才那段回放？", "有点疼。借我靠十秒，计时器归你管？", "今晚我请客。还记得咱们第一杯喝的什么吗？"]),
    "char_xusi": (
        ["许肆踩住滚远的拨片，偏过头去遮住耳尖。", "他屈指敲了三拍，笑着等第四下。", "他关了伴奏，清清嗓子。"],
        ["听歌行，采访免谈。想点哪首？", "我写的第二段，你真没听过？", "以后散场能一起走吗？"],
        ["你先别笑，我哪儿又唱错了？", "空了两年的拍子，愿意帮我补上吗？", "我喜欢你。这回没躲在歌词里，听清了？"]),
    "char_linzhixia": (
        ["林知夏把红笔别回领口。", "她垂眼看表，忘了按停。", "她在观测簿上画下两颗紧挨的星。"],
        ["根据呢？不能光凭猜测。", "如果我有私心，你会怪我吗？", "今晚余下的时间，算约会好不好？"],
        ["先暖手。问题按顺序问。", "我也会算错。你能给个准信吗？", "下次看星星，我能牵你的手吗？"]),
    "char_guhuaijin": (
        ["顾怀瑾挪开酒杯，笑着让出半步。", "他垂眸拂过那枚缺了扣子的袖口。", "他将掌心朝上，郑重欠身。"],
        ["这笔账，阁下想从何处算起？", "若我也在戏里动了真心呢？", "不借旁人的名义，我能再约你一次么？"],
        ["这里人多，借一步说话？", "三年前那天，你可还记得？", "明早送花来，晚香玉可好？"]),
    "char_suwanyin": (
        ["苏晚音用指尖接住一瓣落红。", "她哼了半句小调，声音轻轻打颤。", "她抹去唇上的胭脂，长长舒了口气。"],
        ["客人，这句算点曲还是盘问？", "要是那晚我也等过你呢？", "再叫声晚音吧，叫给我一个人听。"],
        ["听完一曲再问，成么？", "我若唱走了调，你还回头吗？", "这回咱们一道走，你挑个去处？"]),
    "char_xiewuwang": (
        ["谢无妄敛起长袖，腕间红光未散。", "他将指上的银线慢慢绕开。", "他俯下身，任白发落在你手边。"],
        ["此地风寒。可还站得稳？", "那一掌，你可曾恨我？", "山下梅花开了，与我同去么？"],
        ["门规之外，你还想问什么？", "若是我错了呢？", "往后只唤无妄，可好？"]),
    "char_baili": (
        ["白璃懒懒拨响最后一颗算珠。", "她眨眨金瞳，把一团白绒往裙后藏。", "她挑起红穗，放在你手心。"],
        ["问价免费。客官看上什么了？", "若我才是欠债那个呢？", "铺子打烊了，陪我回家吧？"],
        ["且慢，容我翻翻账。", "百年的利钱，拿什么还你好呢？", "我想听你叫白璃，省了掌柜二字如何？"]),
}


def _pronoun(character) -> str:
    return "她" if is_female(character) else "他"


def fragment(text):
    return re.sub(r'[\s*"“”<>]+', "", text)[:36]


def is_action(text):
    text = text.strip()
    return text.startswith("*") or (
        not re.search(r"[？?]", text) and not text.startswith(('"', '“', '「', '别', '不要'))
        and bool(re.search("拉|拽|吻|(?<![父母])亲(?!人|戚|属|爱|情|自|眼|手|口)|抱|推|看|走|拿|递|拍|扇|咬|靠|坐|转身|抬手|牵|哭", text))
    )


class SmartDramaFallback:
    @staticmethod
    def opening(character, persona, angle):
        """Keep the three acts intact while shifting the opening point of view."""
        c = character
        closeups = BEATS[c["id"]][0] if c["id"] in BEATS else [
            f'{c["name"]}在心里把第一句话默念了三遍。真正开口时，却一个字也没用上。',
            '重逢之前，谁也没有算准这一刻会来得这么快。',
            '后来再回想这一天，最先记起来的，竟是开口前那几秒的安静。']
        lead = closeups[(angle - 1) % len(closeups)]
        return render(f'*{lead}*\n\n{c["first_message"]}', c, persona)

    @staticmethod
    def transition(character, state, target, choice, angle=0):
        name = character["name"]
        shot = (target["index"] + angle) % 3
        cue = ("光影一晃", "脚步声忽然停了", "一阵风擦过耳边")[shot]
        line = ("这一次，我想先听你说。", "你也发现了，对不对？", "有件事，我一直没敢告诉你。")[shot]
        echo = f"「{fragment(choice)}」" if choice else "上一刻未尽的话音"
        beat = target["beats_hint"] if character.get("is_builtin") and not target.get("continuation") else (
            f"{name}低下头，摊开的掌心里有几道深深的指甲印。")
        return (f'*{target["location"]}。{cue}，{name}在离你一步远的地方停住。'
                f'{echo}还在耳畔，神色依然{state["current_mood"]}。*\n\n'
                f'*{beat}*\n\n"{line}"')

    @staticmethod
    def respond(character, persona, state, text, hits, stage, angle=0, twist=False):
        who = _pronoun(character)
        name = character["name"]
        n = state["turn_count"] + angle
        beats, first, second = BEATS.get(character["id"], (
            [f"{name}将写有两个人名字的纸翻了个面。", "窗边的灯暗了一瞬，那只停在半空的手终于落了下来。", "远处有人喊了一声，又只剩下两个人的呼吸。"],
            ["先回答我，今晚的事，还有谁知道？", "要是我也藏了一件事，你愿意听吗？", "我愿意跟你一起走。第一步去哪里？"],
            ["你这是试探，还是已经有答案了？", "刚才有一瞬间，我差点把实话都告诉你。想听吗？", "你知道我等这句话等了多久吗？"]))
        parts = []
        action = is_action(text)
        if action and re.search("吻|亲(?!人|戚|属)", text):
            parts.append(f'*唇齿撞在一起，{name}的呼吸断了半拍。被拉近的那只手骤然绷紧，指节抵住了你的肩。*'
                         if "手" in text else f'*唇上猝然一热，{name}偏过头，缓了片刻才喘上气。*')
            if not hits:
                parts.append(['"等一下。让我自己选。"', '"慢一点。你还生我的气吗？"', '"先让我喘口气。"'][stage])
                if character["id"] == "char_luchenzhou" and "宴会厅" in state["current_location"]:
                    parts.append('*身后一声脆响，侍者赶紧扶稳托盘。陆沉舟侧过身，挡住主桌望过来的视线。*')
                return render("\n\n".join(parts), character, persona)
        elif action and re.search("拉|拽|抱|推|扇|咬|牵", text):
            parts.append(f'*{name}的肩膀猛地一紧，鞋底在地上擦出半声轻响。*')
        elif not hits and not twist and "疼" in text and "你" in text:
            return f'*{name}伸到一半的手停住了。指尖蜷回掌心，指甲压出四道浅白的印子。*\n\n"是我弄疼你的？"\n\n*{who}抬起眼，这次没躲。*\n\n"从什么时候开始的？"'
        if twist and not action:
            parts.append(f'*「{fragment(text)}」成了此刻无从回避的事实。{name}原本要说的那句话，忽然失去了分量。*')
        if hits:
            fresh = [e for e in hits if e["id"] not in state["triggered_lore_ids"]]
            focus = (fresh or hits)[angle % len(fresh or hits)]
            if angle or not fresh:
                parts.append(f'*{beats[n % len(beats)]}*')
            reaction = focus["demo_reaction"]
            if (angle % 2 or not fresh) and focus["id"] in LORE_ALTERNATIVES:
                lead = reaction.split("\n\n")[0]
                reaction = f'{lead}\n\n"{LORE_ALTERNATIVES[focus["id"]]}"'
            elif not fresh and not angle:
                parts.append('"还要再问一遍？这一次，你想听哪部分真话？"')
            parts.append(reaction)
        else:
            parts.append(f'*{beats[n % len(beats)]}*')
            if not twist and not action and fragment(text):
                echo = fragment(text)
                parts.append([f'*「{echo}」这几个字似乎有点烫。{who}低低重复了一次。*',
                              f'*听到「{echo}」，{who}准备好的说辞忽然一句也用不上了。*',
                              f'*「{echo}」。这句话在两人之间停了很久。*'][n % 3])
            if re.search("抱|爱你|喜欢|担心|相信|陪你|牵", text):
                parts.append(['"别把话说得这么好听。我会当真。"', '"再近一点，我怕自己听错。"', '"这一次，我也不想松手了。"'][stage])
            elif re.search("讨厌|滚开|恨你|别碰|骗我", text):
                parts.append(f'*{who}往后退了半步，把面前的路完全让开。*')
            if (angle or stage > 0) and state["pinned_memories"] and not is_action(state["pinned_memories"][-1]):
                parts.append(f'*{who}还记得那句「{fragment(state["pinned_memories"][-1])}」。*')
            parts.append(f'"{(second if n % 2 else first)[stage]}"')
        return render("\n\n".join(parts), character, persona)


def model_options(model: str) -> dict:
    options = {"model": model}
    if model.lower().startswith("deepseek-v4"):
        options["reasoning_effort"] = "minimal"
    elif re.search(r"(?:^|/)grok-4", model, re.I):
        options["reasoning_effort"] = "low"
    return options


def resolve_channels(cfg, limitless: bool) -> list[tuple[str, str, str]]:
    primary = cfg.base_url.strip()
    secondary = cfg.limitless_base_url.strip() or primary
    same = secondary.rstrip("/") == primary.rstrip("/")
    key = cfg.limitless_api_key or (cfg.api_key if same else "")
    alternate = (secondary, key, cfg.rp_limitless_model)
    tavern = _is_tavern_url(primary) and cfg.api_key
    tavern_model = (getattr(cfg, "public_limitless_model", "") or "").strip()
    if limitless and not tavern:
        if not same and not key:
            raise HTTPException(422, "已配置独立 Limitless 服务地址，请先在设置中填写对应的 Limitless API Key")
        return [alternate] if key else []
    model = (tavern_model or cfg.rp_standard_model) if limitless else cfg.rp_standard_model
    channels = [(primary, cfg.api_key, model)] if cfg.api_key else []
    if tavern and tavern_model and tavern_model != model:
        channels.append((primary, cfg.api_key, tavern_model))
    if key and (not same or cfg.rp_limitless_model not in {m for _, _, m in channels}):
        channels.append(alternate)
    return channels


class LLMRouter:
    """One instance per generation. Never send a rejected prefix or choice markup to SSE."""
    def __init__(self, config, session_id=None, *, user_id=None, character_id=None, kind="rp_turn"):
        self.kind = kind
        self.context = dict(user_id=user_id, session_id=session_id, character_id=character_id)
        self.usage = {}
        self.config = config
        self.session_id = session_id
        self.model_used = ""
        self.content = ""
        self.state = None
        self.choices = []
        self.on_thinking = None

    def _client(self, base_url: str | None = None, api_key: str | None = None, *, timeout: float = 90.0):
        url = self.config.base_url if base_url is None else base_url
        if api_key is None:
            if url.rstrip("/") != self.config.base_url.rstrip("/"):
                raise ValueError("An alternate endpoint requires an explicit credential")
            api_key = self.config.api_key
        headers = {"Authorization": "Bearer " + api_key}
        if self.session_id:
            headers["X-Session-Id"] = self.session_id
        url = url.strip().rstrip("/") + "/"
        request_timeout = httpx.Timeout(timeout, connect=10.0)
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return httpx.AsyncClient(base_url=url, headers=headers, timeout=request_timeout)

        for key, (owner, _) in list(_http_pools.items()):
            if owner.is_closed():
                _http_pools.pop(key, None)
        key = (id(loop), url)
        if key not in _http_pools:
            _http_pools[key] = (loop, httpx.AsyncClient(
                base_url=url, timeout=httpx.Timeout(90.0, connect=10.0),
                limits=httpx.Limits(max_connections=32, max_keepalive_connections=16, keepalive_expiry=120.0),
                event_hooks={"request": [_strip_provider_cookies]},
            ))
        return _ScopedClient(_http_pools[key][1], headers, request_timeout)

    async def ping(self):
        async with self._client() as client:
            res = await client.post("chat/completions", timeout=15, json={
                **model_options(self.config.rp_standard_model), "max_tokens": 64,
                "messages": [{"role": "user", "content": "请只回复：连接成功"}]})
            res.raise_for_status()
            message = res.json()["choices"][0]["message"]
            reply = message.get("content")
            if not isinstance(reply, str) or not reply.strip():
                reasoning = message.get("reasoning_content")
                if isinstance(reasoning, str) and reasoning.strip():
                    return "连接成功"
                raise ValueError("empty reply")
            reply, _ = clean_model_output(reply, streaming=True)
            return reply.replace(self.config.api_key, "****")[:120] or "连接成功"

    def _record(self, url, model, status, started, prompt_tokens, raw, *, first=None,
                limitless=False, error=None, utility=False):
        elapsed = round((perf_counter() - started) * 1000)
        usage = self.usage if isinstance(self.usage, dict) else {}

        def tokens(key, fallback):
            value = usage.get(key)
            return value if type(value) is int and 0 <= value < 2**63 else fallback

        record_event(self.config, **self.context, provider_url=url, model=model, status=status,
                     kind="utility" if utility and self.kind == "rp_turn" else self.kind,
                     ttft_ms=first if first is not None else 0, latency_ms=elapsed,
                     prompt_tokens=tokens("prompt_tokens", prompt_tokens),
                     completion_tokens=tokens("completion_tokens", estimate_tokens(raw) if isinstance(raw, str) else 0),
                     limitless_mode=limitless, error_detail=error)

    async def json_completion(self, instruction, data, *, strict=False, timeout: float = 65.0,
                              max_tokens: int | None = None, fast_only: bool = False, limitless: bool = False):
        cfg = self.config
        if limitless:
            candidates = resolve_channels(cfg, limitless=True)
        elif cfg.api_key:
            models = dict.fromkeys((cfg.utility_fast_model.strip(), cfg.rp_standard_model.strip()))
            candidates = [(cfg.base_url, cfg.api_key, m) for m in models if m]
        else:
            return None
        for index, (base_url, api_key, model) in enumerate(candidates):
            started = perf_counter()
            self.usage, raw, prompt_tokens = {}, "", 0
            try:
                messages = [{"role": "system", "content": instruction},
                            {"role": "user", "content": json.dumps(data, ensure_ascii=False)}]
                prompt_tokens = estimate_tokens(messages)
                payload = {**model_options(model), "messages": messages}
                if not model.lower().split("/")[-1].startswith("claude-") and "openrouter" not in base_url.lower():
                    payload["response_format"] = {"type": "json_object"}
                if max_tokens is not None:
                    payload["max_tokens"] = max_tokens
                async with self._client(base_url, api_key, timeout=timeout) as client:
                    res = await client.post("chat/completions", json=payload)
                    if res.status_code == 400 and payload.pop("response_format", None):
                        res = await client.post("chat/completions", json=payload)
                    res.raise_for_status()
                    body = res.json()
                    self.usage = body.get("usage")
                    raw = body["choices"][0]["message"]["content"] or ""
                    obj = _parse_json_object(raw)
                self._record(base_url, model, "ok", started, prompt_tokens, raw, utility=True, limitless=limitless)
                return obj
            except PROVIDER_ERRORS as exc:
                fatal = strict and isinstance(exc, (httpx.HTTPError, httpx.InvalidURL, UnicodeEncodeError))
                # Fast UI actions only switch models for transient provider failures.
                transient = isinstance(exc, httpx.TimeoutException) or (
                    isinstance(exc, httpx.HTTPStatusError) and exc.response.status_code in {429, 500, 502, 503, 504}
                )
                if index + 1 < len(candidates) and (limitless or (transient if fast_only else not fatal)):
                    continue
                self._record(base_url, model, "error", started, prompt_tokens, raw,
                             error=provider_reason(exc), utility=True, limitless=limitless)
                if fatal:
                    raise provider_failure(exc) from exc
                break
        return None

    async def _tokens(self, model, messages, stream, angle, *, base_url, api_key):
        body = dict(**model_options(model), messages=messages, stream=stream)
        if not model.lower().startswith(("claude-sonnet-5", "claude-opus-5")):
            body["temperature"] = min(1.15, .83 + angle * .06)
        async with self._client(base_url, api_key) as client:
            if not stream:
                res = await client.post("chat/completions", json=body)
                res.raise_for_status()
                result = res.json()
                self.usage = result.get("usage")
                choice = result["choices"][0]
                msg = choice.get("message") or {}
                if msg.get("refusal") or choice.get("finish_reason") == "content_filter":
                    raise ModelRefusal
                yield msg["content"] or ""
                return
            async with client.stream("POST", "chat/completions", json=body) as res:
                res.raise_for_status()
                finished = False
                awaiting_first_delta = True
                lines = res.aiter_lines()
                async for line in lines:
                    if not line.startswith("data:"):
                        continue
                    data = line[5:].strip()
                    if data == "[DONE]":
                        # httpcore can reuse HTTP/1.1 only after reading the final HTTP chunk.
                        # Never hold up a completed turn if the provider leaves SSE open.
                        with suppress(TimeoutError, httpx.HTTPError):
                            async with asyncio.timeout(0.1):
                                async for _ in lines:
                                    pass
                        return
                    frame = json.loads(data)
                    if frame.get("error"):
                        raise ValueError("provider stream error")
                    if frame.get("usage"):
                        self.usage = frame["usage"]
                    choices = frame.get("choices")
                    if choices:
                        delta = choices[0].get("delta") or {}
                        finish = choices[0].get("finish_reason")
                        if delta.get("refusal") or finish == "content_filter":
                            raise ModelRefusal
                        if finish == "error":
                            raise ValueError("provider stream error")
                        finished = finished or bool(finish)
                        if delta.get("content"):
                            awaiting_first_delta = False
                            yield delta["content"]
                        elif awaiting_first_delta and delta.get("reasoning_content"):
                            awaiting_first_delta = False
                            if self.on_thinking:
                                self.on_thinking()
                            yield None  # Signal immediately without exposing reasoning or counting it as prose.
                if not finished:
                    raise httpx.ReadError("provider stream closed before completion")

    async def generate(self, messages, offline, choices, *, limitless=False, angle=0, stream=False,
                       emit_thinking_status: bool = False):
        self.choices = choices
        prompt_tokens = estimate_tokens(messages)
        channels = resolve_channels(self.config, limitless)
        if not channels:
            self.model_used = "SmartDramaFallback"
            self.content = offline
            record_event(self.config, **self.context, kind=self.kind, provider_url="offline", model=self.model_used,
                         status="offline", prompt_tokens=prompt_tokens, completion_tokens=estimate_tokens(offline),
                         limitless_mode=limitless)
            for i in range(0, len(offline), 24):
                yield offline[i:i + 24]
            return

        show_thinking = stream and emit_thinking_status
        for idx, (base_url, api_key, model) in enumerate(channels):
            started, first, self.usage = perf_counter(), None, {}
            raw, sent, in_tail = "", 0, False
            pending = False
            received = 0
            try:
                async with aclosing(self._tokens(model, messages, stream, angle, base_url=base_url, api_key=api_key)) as tokens:
                    async for token in tokens:
                        if token is None:
                            if show_thinking and not sent:
                                show_thinking = False
                                yield {"_status": THINKING_LABEL}
                            continue
                        if stream and first is None:
                            first = round((perf_counter() - started) * 1000)
                        raw += token
                        received += len(token)
                        if received > 64000:
                            raise ValueError("oversize model response")
                        if not sent:
                            cleaned, pending = _strip_model_prefix(raw, stream)
                            if show_thinking and raw.lstrip()[:7].lower() == "<think>":
                                show_thinking = False
                                yield {"_status": THINKING_LABEL}
                            if pending:
                                continue
                            if refusal(cleaned[:80]):
                                raise ModelRefusal
                            # Allow a few extra characters for a split English refusal after an apology.
                            window = 36 if cleaned[:5].lower().startswith(("i'", "i’", "i am", "sorry")) else 32
                            if not stream or len(cleaned) < window:
                                continue
                            raw = cleaned
                        if in_tail:
                            continue
                        # Only rescan the unsent suffix, including any split tag or blank line.
                        visible, in_tail = _stream_prose(raw[sent:])
                        if visible:
                            sent += len(visible)
                            yield visible
                if pending:
                    raise ValueError("incomplete model output")
                raw, _ = clean_model_output(raw, streaming=stream)
                content, options = parse_choices(raw, choices)
                if not sent and refusal(content):
                    raise ModelRefusal
                if not content:
                    raise ValueError("empty model response")
                self.model_used, self.choices = model, options
                self.content = format_prose(content)
                self.state = read_tag(raw, "state")
                self._record(base_url, model, "ok", started, prompt_tokens, raw, first=first, limitless=limitless)
                if content[sent:]:
                    yield content[sent:] if sent else self.content
                return
            except ModelRefusal:
                has_next = not sent and idx + 1 < len(channels)
                self._record(base_url, model, "refusal_failover" if has_next else "refusal_blocked",
                             started, prompt_tokens, raw, first=first, limitless=limitless,
                             error="content_filter / model refusal")
                if sent:
                    break  # Never splice a second story into an already visible turn.
            except PROVIDER_ERRORS as exc:
                self._record(base_url, model, "error", started, prompt_tokens, raw, first=first,
                             limitless=limitless, error=provider_reason(exc))
                raise provider_failure(exc) from exc
        raise HTTPException(502, "大模型接口调用失败：模型拒绝了本轮请求，请调整输入或更换模型")
