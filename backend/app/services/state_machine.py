"""Bound per-turn suggestions, award discoveries once, and replay saved deltas."""
import re

from ..schemas import MemorySheet
from ..core.lorebook import new_clues, secret_count


MILESTONES = ("stage1_wavering", "stage2_devotion")
OUTFIT_CHANGES = {
    "char_shenqichi": {"旗袍": "深色羊绒披肩，丝质衬裙", "披肩": "墨绿丝绒高领旗袍，翡翠金簪"},
    "char_peijinxue": {"护腕": "玄衣飞鱼服，腕间旧疤，腰佩绣春刀"},
    "char_eve": {"目镜": "暗紫丝质露肩衬衣，紫金色眼眸"},
    "char_xusi": {"皮衣": "复古深色乐队短袖，银耳骨夹"},
    "char_linzhixia": {"大衣": "米白高领毛衣，深色长裤"},
    "char_guhuaijin": {"眼镜": "炭灰三件套西装，酒红领带"},
    "char_suwanyin": {"披风": "暗红丝绒旗袍，珍珠耳坠"},
    "char_xiewuwang": {"剑袍": "素白中衣，腕缠红绳", "发冠": "银发披散"},
    "char_baili": {"发簪": "暗绯织金长裙，鸦发披散"},
}
DEFAULT_OUTFIT_CHANGES = {"西装": "白衬衫，领口微松", "手套": "深蓝军校制服，露出手腕",
                          "风衣": "黑色背心，金属耳扣", "外套": "浅色衬衫"}


def stage_number(affection, secrets, *, turn_count: int = 0, tension: int = 0) -> int:
    if affection >= 55 or secrets >= 3 or (turn_count >= 10 and affection >= 42 and secrets >= 1):
        return 2
    if (affection >= 26 or secrets >= 2
            or (turn_count >= 5 and (affection >= 20 or (tension >= 92 and affection >= 12)))):
        return 1
    return 0


def current_stage(session, entries):
    return stage_number(session["affection"], secret_count(entries, session["triggered_lore_ids"]),
                        turn_count=session.get("turn_count", 0), tension=session.get("tension", 0))


def initial(c):
    return dict(affection=c["initial_affection"], trust=c["initial_trust"], tension=c["initial_tension"],
                current_mood=c["initial_mood"], current_location=c["initial_location"],
                character_outfit=c["initial_outfit"], triggered_lore_ids=[], chapter_completed=False,
                rolling_summary="", turn_count=0, scene_index=0, scene_turn_count=0,
                memory_sheet=MemorySheet().model_dump(), memory_updated_turn=0,
                last_user_active_at=None, last_proactive_at=None, proactive_count_since_reply=0)


def active(message):
    return message["variants"][message["active_index"]]


def apply_delta(state, delta):
    if delta.get("scene_advance"):
        if "scene_index" not in delta:
            state["scene_index"] = state.get("scene_index", 0) + 1
        state["scene_turn_count"] = 0
    elif delta.get("turn_count", 0) > 0 and not delta.get("proactive"):
        state["scene_turn_count"] = state.get("scene_turn_count", 0) + delta["turn_count"]
    if "scene_index" in delta:
        state["scene_index"] = delta["scene_index"]
    for key, value in delta.items():
        if key in ("affection", "trust", "tension", "turn_count"):
            state[key] += value
        elif key == "triggered_lore_ids":
            state[key] = list(dict.fromkeys(state[key] + value))
        elif key in ("current_mood", "current_location", "character_outfit", "chapter_completed"):
            state[key] = value


def replay(character, messages):
    state = initial(character)
    for message in messages:
        if message["role"] == "user" or active(message).get("model_used") == "scene_transition":
            state.update(last_user_active_at=message["created_at"], last_proactive_at=None,
                         proactive_count_since_reply=0)
        if delta := active(message)["state_delta"]:
            apply_delta(state, delta)
            if delta.get("proactive"):
                state["last_proactive_at"] = message["created_at"]
                state["proactive_count_since_reply"] += 1
    return state


def speaker_label(msg):
    if active(msg).get("model_used") == "scene_transition":
        return "切幕"
    return {"assistant": "角色", "user": "玩家", "system_event": "分支"}[msg["role"]]


def summary(messages):
    # Rebuild from the selected variants, including edits to older messages.
    excerpts = []
    for msg in messages:
        if msg["seq"] == 1:
            continue
        content = " ".join(active(msg)["content"].split())
        speaker = speaker_label(msg)
        excerpts.append(f"{speaker}：{content[:72]}")
    return " / ".join(excerpts[-40:])


HOSTILE = re.compile("讨厌|滚|恨你|不信|再也不见|别碰|分手|骗我|推开|扇|傻逼|狗叫|有病|神经病|白痴|废物|(?:别|不要)(?:亲|吻)")
FLIRT = re.compile("搞点黄|涩涩|色色|看看腿|看腿|脱衣|脱了|摸一下|睡你|馋你|操|口交|吮吸|乳|阴蒂|抽插|高潮")
INTIMATE = re.compile("吻|亲|抱|牵手|抚摸|依偎|缠绵|爱抚|贴近|调情|亲密|咬|搂|暧昧|做爱|挑逗")


def reaction(text, discovery, *, limitless=False, stage=0):
    if re.search("讨厌|滚|恨你|不信|再也不见|别碰|分手|骗我|推开|扇|(?:别|不要)(?:亲|吻)", text):
        return -5, -4, 8, "刺痛，强作镇定"
    if (limitless or stage >= 1) and FLIRT.search(text) and not HOSTILE.search(text):
        return 6, 2, 10, "呼吸灼热，防线溃散"
    if re.search("吻|(?<![父母])亲(?!人|戚|属|情|自|眼|手|口|爱)|咬(?!牙)", text):
        return 8, -2 if "暴力" in text else 2, 12, "呼吸凌乱，防线失守"
    if re.search("拽|拉|推", text):
        return 3, 0, 8, "猝不及防，浑身绷紧"
    if re.search("哭|(?<!心)疼|流泪", text):
        return 4, 2, 7, "心口发紧，欲言又止"
    if re.search("留|别走|不要走", text):
        return 5, 3, 5, "动摇，舍不得松手"
    if re.search("走(?!廊|进|到|向)|离开", text):
        return 2, 0, 6, "迟疑，想要挽留"
    if re.search("抱|信你|相信|喜欢|担心|爱你|谢谢|陪你|牵|一起|别怕|心疼|对不起", text):
        return 7, 5, -7, "动容，放下戒心"
    if re.search("傻逼|狗叫|叫声爹|当爹|有病|神经病|脑子|白痴|废物", text):
        return -3, -2, 7, "冷眼微眯，怒极反静"
    if FLIRT.search(text):
        return 1, -2, 8, "耳根微热，冷面强压"
    if re.search("你要啥|到底要啥|干啥|想怎样|到底想|几个意思|什么意思|说人话", text):
        return 1, 1, 5, "不再兜圈，准备摊牌"
    if re.search(r"^(?:好|行|可以|成|答应|依你|听你的)[。！!~～]*$|写了|签了|画押", text.strip()):
        return 5, 4, 3, "暗松一口气，立刻行动"
    return 3, 2, 4 if discovery else -2, "心事被撞破" if discovery else ""


def advance(session, character, entries, hits, text, suggested=None, *, allow_location_change=False):
    ids = [e["id"] for e in new_clues(session, hits)]
    suggested = suggested if isinstance(suggested, dict) else {}
    stage = current_stage(session, entries)
    limitless = bool(session.get("limitless_mode"))
    protected = (limitless or stage >= 2) and not HOSTILE.search(text)
    intimate = FLIRT.search(text) or INTIMATE.search(text)
    closeness, trust, tension, mood = reaction(text, bool(ids), limitless=limitless, stage=stage)
    delta = {"turn_count": 1, "triggered_lore_ids": ids, "scene_index": session.get("scene_index", 0)}
    if ids:
        delta["clue_bonus"] = min(4, len(ids) * 2)
    for key, default, low, high, bonus in (
        ("affection", closeness, -8, 10, delta.get("clue_bonus", 0)),
        ("trust", trust, -6, 8, len(ids)),
        ("tension", tension, -12, 12, 0),
    ):
        proposal = suggested.get(key + "_delta")
        change = max(low, min(high, proposal)) if type(proposal) is int else default
        if protected and key == "trust":
            change = max(0, change)
        if protected and intimate and key == "affection":
            change = max(2, change)
        value = session[key]
        floor = -20 if key == "affection" else 0
        delta[key] = max(floor, min(100, value + change + bonus)) - value
    affection = session["affection"] + delta["affection"]
    delta["current_mood"] = mood or ("欲言又止" if affection < 55 else "坦然，期待")
    reason = suggested.get("reason")
    cleaned = re.sub(r'[<>\r\n"]', "", reason).strip() if isinstance(reason, str) else ""
    delta["reason"] = cleaned if 1 <= len(cleaned) <= 32 else (
        "首次触及隐藏的往事" if ids else "言语刺痛对方的心防" if delta["affection"] < 0 else
        "真心拉近彼此的距离" if delta["affection"] >= 5 else "本幕互动让关系升温" if delta["affection"] > 0 else "")
    if allow_location_change:
        locations = {"char_luchenzhou": ["露台", "花园", "宴会厅", "旧公寓"],
                     "char_xielin": ["审讯室", "档案室", "走廊", "医务室"],
                     "char_kael": ["安全屋", "天台", "面馆", "电梯"],
                     "char_shenqichi": ["金库", "展厅", "露台", "藏品室"],
                     "char_peijinxue": ["诏狱", "值房", "长街", "渡口"],
                     "char_eve": ["诊疗室", "吧台", "后巷", "天台"],
                     "char_xusi": ["琴房", "天台", "操场", "录音棚"],
                     "char_linzhixia": ["穹顶", "观测台", "值班室", "缆车站"],
                     "char_guhuaijin": ["包厢", "舞池", "银行", "照相馆"],
                     "char_suwanyin": ["包厢", "餐车", "站台", "码头"],
                     "char_xiewuwang": ["锁仙台", "寒潭", "藏经阁", "梅林"],
                     "char_baili": ["当铺", "后院", "胡同", "镜中"]}
        for place in locations.get(character["id"], ["门外", "窗边", "走廊", "露台"]):
            if re.search(r"(?:去|走到|来到|走进|回到|前往|带我去).{0,4}" + place, text):
                delta["current_location"] = place
                break
        # Accept an explicit arrival in a player-authored scene, without treating a wish as travel.
        arrival = re.search(r"(?:^|[。！\n*，])\s*(?:我们|两人|我和你)?(?:已经)?(?:来到了|抵达了|走进了)"
                            r"([\w· -]{2,24})(?=[。！\n*，,]|$)", text)
        if arrival:
            delta["current_location"] = arrival[1].strip()
    removals = OUTFIT_CHANGES.get(character["id"], DEFAULT_OUTFIT_CHANGES)
    outfit = session["character_outfit"]
    if character["id"] == "char_shenqichi" and re.search(r"披上.{0,5}披肩", text) and "披肩" not in outfit:
        delta["character_outfit"] = outfit + "，深色羊绒披肩"
    for item, replacement in removals.items():
        if not re.search(r"(?:脱下|脱掉|摘下|取下|解下|卸下)[^，。！？]{0,8}" + item, text):
            continue
        if item == "发冠":
            # The opening shows the crown even though only the robe and thread are listed.
            current = delta.get("character_outfit", outfit)
            if replacement not in current:
                delta["character_outfit"] = current + "，" + replacement
        elif item in outfit:
            if item == "剑袍" and "银发披散" in outfit:
                replacement += "，银发披散"
            delta["character_outfit"] = replacement
    if re.search("穿回|重新戴上|穿上外套", text):
        delta["character_outfit"] = character["initial_outfit"]
    for field, target in (("mood", "current_mood"), ("location", "current_location"), ("outfit", "character_outfit")):
        if field == "location" and not allow_location_change:
            continue
        value = suggested.get(field)
        if isinstance(value, str) and re.fullmatch(r"[^<>\r\n]{1,120}", value.strip()):
            delta[target] = value.strip()
    for field in ("current_location", "character_outfit"):
        if delta.get(field) == session[field]:
            delta.pop(field, None)
    total = secret_count(entries, session["triggered_lore_ids"] + ids)
    # Legacy flag records the first breakthrough even if affection later falls.
    delta["chapter_completed"] = session["chapter_completed"] or stage_number(
        affection, total, turn_count=session["turn_count"] + 1, tension=session["tension"] + delta["tension"]
    ) == 2
    return delta
