"""Time-passage checks and assistant-only beats with immutable replay deltas."""
from datetime import datetime, timezone

from .. import db
from ..core.llm_router import LLMRouter, _pronoun
from ..core.prompt_engine import build_prompt
from . import state_machine as state

MIN_IDLE_MINUTES = 30
MAX_UNANSWERED_PROACTIVE = 2
MOODS = ("冷着脸看时间，指尖微躁", "频频看手机，心神不宁", "压不住牵挂，主动寻来")
WAITING_MOODS = {
    "char_peijinxue": ("侧耳听更，指尖微躁", "频频望向门外，心神不宁", "压不住牵挂，主动寻来"),
    "char_xusi": ("嘴硬，指尖抢拍", "反复调弦，心不在焉", "收起玩笑，盼你应声"),
    "char_linzhixia": ("低头计时，佯装镇定", "频频走神，笔尖停顿", "放下记录，流露牵挂"),
    "char_guhuaijin": ("含笑看表，略显焦躁", "无心应酬，望向窗外", "收起客套，难掩担忧"),
    "char_suwanyin": ("含笑低唱，眼神游移", "曲调微乱，心神不宁", "歌声渐歇，牵挂难掩"),
    "char_xiewuwang": ("敛眸静候，指尖微动", "侧耳听风，眉心微蹙", "难掩牵挂，轻唤本名"),
    "char_baili": ("笑拨算珠，金瞳微眯", "无心算账，频频张望", "掩不住焦急，主动示好"),
}
FOLLOWUP_ACTIONS = {
    "char_peijinxue": "裴烬雪将催问的纸条折了又展，终究还是亲自开了口。",
    "char_xusi": "许肆按住琴弦，清了两次嗓子才开口。",
    "char_linzhixia": "林知夏收起记录纸，把身边的椅子拉了出来。",
    "char_guhuaijin": "顾怀瑾合上怀表，目光越过人群，落在窗上的雨痕里。",
    "char_suwanyin": "苏晚音停了调子，轻轻揉了揉喉咙。",
    "char_xiewuwang": "谢无妄侧耳听了许久，才将红绳拢回心口。",
    "char_baili": "白璃揽过酒壶，嘴上叹着气，手里已经斟满两杯。",
}
BEATS = {
    "char_luchenzhou": ("陆沉舟把早已凉透的茶推开。屏幕亮了又暗，他终于摘下腕表，搁在桌边。",
                      "有空回个字。车还在楼下。", "司机我让他先回了。你要走的话，我送你。"),
    "char_xielin": ("谢凛的钢笔停在落款处，墨水洇过一条横线。他换了张纸，还是没能写下日期。",
                   "这段时间，算我欠你。还愿意接着说吗？", "刚才那句不记进笔录。只当是我想知道你还好吗。"),
    "char_kael": ("凯尔把糖纸叠成一只小船，推到空着的杯子旁。通讯器亮起，指尖的糖渍在屏上留了一道痕。",
                  "小老板，计时器我可停了。赏个回音？", "再不出声，我可要拿那颗糖抵等你的工钱了。"),
    "char_shenqichi": ("沈栖迟又给那只停摆的怀表上了半圈弦。表没走，她也没走。",
                       "交割时间过了。给你破个例，再等一会儿。", "不收滞纳金。只想知道，你那边雨停了吗？"),
    "char_peijinxue": ("裴烬雪拂去袖上的雪，屈指叩了两短一长。迟迟等不到第四声。",
                       "听见了便应一声。点个头也成。", "再不应我，我可要唤你的小字了。"),
    "char_eve": ("伊芙看着那条安静的波形，指尖悄悄按停了计费器。",
                 "喂，亲爱的，听得到就赏我一个心跳？", "好吧，我认输。免费续杯，换你说句话。"),
    "char_xusi": ("许肆反复拨着同一根弦，第四拍又空了出来。",
                  "喂，帮忙数个四？", "好吧，琴调好了。我就是想听你出个声。"),
    "char_linzhixia": ("林知夏在记录纸上点了一串小小的墨点，又去试杯壁的温度。",
                       "牛奶快凉了。要我再温一次吗？", "云要散了。身边的位置还给你留着。"),
    "char_guhuaijin": ("顾怀瑾看了一眼怀表，示意乐队再奏一支慢曲。",
                       "舞曲又起了，可肯赏光？", "再等一曲也无妨。我怕的是你独自淋雨。"),
    "char_suwanyin": ("苏晚音将玫瑰别在耳边，故意哼错了半句。",
                      "这位客人，怎么连错音也不挑了？", "我嗓子都唱哑了，换你说句好听的吧。"),
    "char_xiewuwang": ("谢无妄抚平袖边散开的银线，红绳轻轻一动。",
                       "若听得见，牵一下红绳便好。", "风雪未歇。我在此处，等你唤我。"),
    "char_baili": ("白璃拨得算盘噼里啪啦响，眼睛却只往门口瞄。",
                   "客官，再晾着我可要收利息了。", "罢了，算我倒贴。回句话，送一壶酒。"),
}


def elapsed_label(minutes: float) -> str:
    if minutes < 90:
        return f"{round(minutes)} 分钟后"
    if minutes < 360:
        return f"{max(1, round(minutes / 60))} 小时后 · 夜色渐深"
    if minutes < 1440:
        return "隔天清晨"
    return f"{max(1, round(minutes / 1440))} 天后"


async def proactive_variant(game, delta, label, reason_hint=None, angle=0):
    c, s = game.character, game.session
    action, first, second = BEATS.get(c["id"], (
        f"{c['name']}把写到一半的话删掉。隔了一会儿，屏幕上又跳出一行短短的字。",
        "刚才那句话，你还想听完吗？", "我还在。等你想说的时候再说，好吗？"))
    followup = ((s.get("proactive_count_since_reply") or 0) + angle) % 2
    if followup:
        action = FOLLOWUP_ACTIONS.get(c["id"], f"{c['name']}盯着上一条消息，又把手指从撤回键上挪开。")
    offline = f'*{label}，{s["current_location"]}。{action}*\n\n"{second if followup else first}"'
    who = _pronoun(c)
    choices = [f"告诉{who}刚才为什么没回话", f"问{who}是不是一直在等我", "轻声说「我在，你接着说」"]
    prompt = build_prompt(c, game.persona, s, game.history, [], game.entries, angle)
    hint = f"（情境素材：{reason_hint}）" if reason_hint else ""
    prompt.append(dict(role="user", content=(
        f"【时光流逝：{label}。玩家在上一幕后一直没有回应{hint}。请以{c['name']}的身份主动打破沉默，"
        '发来一段符合当前场景、阶段锁与性格的动作和环境描写与简短口语试探（90~180字，严格使用 *动作* 与 "台词" 分段），'
        '并在末尾附上 <choices>["选项一","选项二","选项三"]</choices>。禁止重复上一句台词。】')))
    router = LLMRouter(game.config, session_id=s["id"])
    async for _ in router.generate(prompt, offline, choices, limitless=s["limitless_mode"], stream=False, angle=angle):
        pass
    return dict(content=router.content, model_used=router.model_used, triggered_lores=[],
                choices=router.choices, state_delta=delta, created_at=db.now())


async def check_and_generate_proactive(game, simulate_minutes: int = 0, reason_hint: str | None = None):
    s = game.session

    def skip(reason):
        return dict(triggered=False, reason=reason, elapsed_label="", message=None)

    if (s.get("proactive_count_since_reply") or 0) >= MAX_UNANSWERED_PROACTIVE:
        return skip("cooldown_max_unanswered")
    if not simulate_minutes and s["turn_count"] < 1:
        return skip("no_prior_turns")
    anchor = s.get("last_proactive_at") or s.get("last_user_active_at") or s["updated_at"]
    now = datetime.fromisoformat(db.now())
    then = datetime.fromisoformat(anchor) if anchor else now
    if then.tzinfo is None:
        then = then.replace(tzinfo=timezone.utc)
    minutes = max(0, (now - then).total_seconds() / 60) + simulate_minutes
    if minutes < MIN_IDLE_MINUTES:
        return skip("idle_too_short")
    label = elapsed_label(minutes)
    tension = s["tension"]
    moods = WAITING_MOODS.get(game.character["id"], MOODS)
    delta = dict(scene_index=s.get("scene_index", 0), turn_count=0, triggered_lore_ids=[], affection=0,
                 trust=-1 if minutes >= 180 and s["trust"] > 10 and s["affection"] < 40 else 0,
                 tension=min(100, tension + (3 if tension >= 45 else 2)) - tension,
                 current_mood=moods[state.current_stage(s, game.entries)], proactive=True,
                 elapsed_minutes=round(minutes))
    return dict(triggered=True, reason="ok", elapsed_label=label,
                variant_data=await proactive_variant(game, delta, label, reason_hint))
