"""Hook to open-ended story. The local story uses the hook as evidence in a time loop."""
import re

from .. import db
from ..core.llm_router import LLMRouter, format_prose, fragment
from ..seed_data import custom_character, default_scene_chapters, lore, phone, story_title


def _local(hook, name, category):
    cid = db.uid("story")
    subject = fragment(hook).strip("。？！") or "那一天"
    place = next((s for s in ("医院", "学校", "机场", "王宫", "海边", "剧院", "星舰", "雪山", "酒吧", "书店")
                  if s in hook), "旧城")
    station = place + "尽头的终点站"
    c = custom_character(cid, name, category, hook, station)
    c.update(
        title="末班车上的第十三封信", tags=[category, "记忆回环", "午夜来信"],
        synopsis=f"{hook}\n\n关于这件事，你记得的只有一次。{name}却已经过了十二个一模一样的午夜。"
                 f"每当列车开出{station}，你就会忘记这个人，只有提前寄出的东西能从第二天回到前一晚。"
                 "今晚，信箱里多了第十三封信，寄件人是你。里面写着一个让世界继续运转的办法，代价是把遗忘的人换成对方。"
                 "你还不知道，那张需要两个人签字的同意书，已经有人签了一半。",
        chapter_clue="核对信封上的邮戳，问问那张车票被打过几次孔。",
        personality=f"{name}，{category}故事里的另一位成年主角。{hook}。记得十二次离别，习惯用精确的数字代替悲伤。说谎前会揉耳垂。",
        first_message=f'''*{station}，十一点四十七分。*

*老式广播里响起一阵沙沙声。一个很像你的声音，把同一句话读了三遍。*

"「{subject}。」"

*第三遍结束，候车室里所有的灯同时熄灭。再亮起来时，长椅对面坐着一个人，膝头摆了一排信封。十二个，邮票一律倒贴。*

"这次比昨天早了十七秒。"

*{name}按停一只秒表，抬起眼。右边耳垂红得厉害，像是刚让人用力拧过。*

"别紧张。我们第一次见。"

*话音才落，站台上卖热茶的婆婆就隔窗喊了句老规矩吗。那人嗯了一声，伸出两根手指。两杯茶，一杯加糖，另一杯用凉水兑到刚好能入口。*

⸻

*桌下的信箱响了一声。*

*信箱早在十年前就让人焊死了，投信口长着一层白锈。此刻，一只崭新的牛皮纸信封却从缝隙里挤出来，轻飘飘地落在那双鞋面上。邮戳是明天。*

*{name}俯身去拾，指尖碰到署名便缩了一下。*

"{{{{user}}}}。"

*这个名字被念得太熟了。尾音落下去，又兜回来，轻轻碰了一下上颚。仿佛在无人的地方，已经这样练习过千百遍。*

"你有没有给自己写过信？比如，怕明天忘记今天，就把今天最要紧的一件事写下来。"

*信封裂开一角，露出一张打了十二个孔的车票。每个小孔旁都用铅笔标着当天的天气。晴，雨，晴。十二个日期却完全相同。*

⸻

*末班车进站，风从隧道深处涌上来，吹散了长椅上那一排旧信。*

*有一张正面朝上。纸上只写了一个问题：如果再来一次，故事的开头依旧是「{subject}」，你会选谁留下？*

*下面密密麻麻，全是同一个人的签名。最后一个名字，墨迹新得还泛着光。*

*{name}把钢笔帽拔下来，攥在手里。远处有人在摇铃催客，第一声过后，车窗里的人影就淡了一半。*

"我知道你有很多话想问。先挑最要紧的那句。"

*第二声铃响。一只手把第十三封信放到了桌子正中，压在信口的指尖微微发抖。*

"还有一分钟。你想先拆信，还是先听我承认，刚才哪句话骗了你？"''',
        phone_templates={
            "stage0": phone(f"别相信第一句：{subject}", "热茶两份，十一点四十七。", "同一天收到十二封信", "站长", "钟又慢了十七秒。"),
            "stage1": phone("这一次能不能慢一点告别。", "信箱封口有新锈。", "失去记忆的人还认得字迹吗", "卖茶婆婆", "今天还要加糖吗？"),
            "stage2": phone("明天换你先认出我。", "钢笔在左边。", "回程票 两人", "站长", "第三声铃后，我再等你们一分钟。")})
    c["stage_secrets"]["stage1"]["hidden_secret"] = "自己经历过十二次午夜。"
    c["stage_secrets"]["stage2"]["hidden_secret"] = "同意书上已经有了自己的签名。"
    rows = [
        ("明天的邮戳", "item", "邮戳/信封/日期", "信是玩家从明天寄回来的", "他用拇指蹭了一下红印", "印泥没干。你明天，想寄什么给我？"),
        ("十二个孔的车票", "item", "车票/打孔/末班车", "一个孔代表一次被抹去的告别", "票边被指腹磨出毛刺", "一共十二个。还想让我数第十三次吗？"),
        ("循环的广播", "scene", "广播/声音/录音", f"「{subject}」是玩家的留言", "他捂住右耳，左耳却朝向喇叭", "这句话，你还记得录给谁的吗？"),
        ("说谎时的耳垂", "weakness", "耳垂/说谎/骗我", "第一次见面是谎言", "他的耳垂又红了", "好吧，昨天我也这样跟你打过招呼。信吗？"),
        ("两杯热茶", "past", "婆婆/热茶/加糖", "卖茶人也记得十二次午夜", "他把糖包一粒粒排齐", "她才是第一个认出你的人。要请她过来吗？"),
        ("慢十七秒的钟", "scene", "秒表/钟/十七秒", "站长每晚替他们争取十七秒", "他伸手按停秒表", "这十七秒，算谁偷来的？"),
        ("缺一半的签名", "past", "签名/签字/同意书", "同意书上已有一个人的签名", "他的笔尖偏出方格", "轮到我忘记你的时候，你会来找我吗？"),
        ("迟到的第三声铃", "weakness", "铃声/摇铃/回程", "钟楼里留着两张盖过章的联票", "他的手终于从信上移开", "要不要一起赌一次，看看终点在哪里？")]
    book = [lore(cid, i, title, kind, keys, f"{truth}。", f'*{beat}。*\n\n"{line}"',
                 26 if i >= 7 else -20) for i, (title, kind, keys, truth, beat, line) in enumerate(rows, 1)]
    c["scene_chapters"] = default_scene_chapters(dict(c, scene_chapters=None))
    return c, book


async def compile_story(config, hook, name=None, category=None):
    fallback = _local(hook, name or "闻时", category or "悬疑言情")
    if not config.api_key:
        return fallback
    # Request a coherent package, never combine unrelated generated and fallback plot threads.
    c, _ = fallback
    fields = ("name", "category", "title", "tagline", "synopsis", "chapter_goal", "chapter_clue",
              "personality", "first_message", "mes_example", "visual_anchor", "initial_location",
              "initial_outfit")
    template = {k: "string" for k in fields}
    template["scene_chapters"] = [dict(title="", location="", goal="", beats_hint="", transition_options=["", ""])]
    template["stages"] = [dict(lock="", secret="", draft="", note="", search="", contact="", chat="")]
    template["lores"] = [dict(title="", category="item|past|scene|weakness", keywords=[""], content="", demo_reaction="")]
    result = await LLMRouter(config).json_completion(
        "你是中文互动小说编剧。依据 hook 和指定姓名、类型创作全员成年的开放式故事，返回严格 JSON。只设定前史和开场冲突，标题不加章节编号。"
        "first_message 写700至1000字，三幕用两个⸻分隔，旁白用*单星号*。"
        "chapter_goal 描写当下的关系张力，chapter_clue 提供可观察的细节。stages 按戒备、动摇、破冰写三组情感倾向、过往秘密与手机彩蛋。"
        "lores 恰好八条不同线索，含关键词。content 只写过去已发生的客观事实、道具和人物前史。禁止预设未来事件、玩家选择或结局。demo_reaction 用开场格式写此刻的微表情和回应。"
        "scene_chapters 可选，提供三幕的标题、不同地点、目标、冲突提示和两个转场行动。首幕地点与 initial_location 一致，末幕可自由续写。"
        "遵照 schema，其余值必须填写。"
        "JSON 字符串内除对话包裹外勿使用未转义英文双引号；first_message 对话可用「」或转义双引号。",
        dict(hook=hook, name=name, category=category, schema=template), timeout=135.0)
    try:
        def string(x):
            if not isinstance(x, str) or not x.strip() or len(x) > 6000:
                raise ValueError
            return x.strip()

        values = {k: string(result[k]) for k in fields}
        values["title"] = story_title(values["title"])
        raw_story = string(result["first_message"])
        if raw_story.count("⸻") != 2:
            normalized = re.sub(r"(?:\r?\n)\s*(?:---+|———+|___+|\*\*\*+)\s*(?:\r?\n)", "\n\n⸻\n\n", raw_story)
            if normalized.count("⸻") == 2:
                raw_story = normalized
        story = format_prose(raw_story)
        values["first_message"] = story
        if (not 420 <= len(story) <= 2400 or story.count("⸻") != 2 or "*" not in story
                or not any(q in story for q in ('"', '“', '「'))):
            return fallback
        if len(result["lores"]) != 8 or len(result["stages"]) != 3:
            return fallback
        entries, phones, locks = [], {}, {}
        seen_titles: set[str] = set()
        for i, row in enumerate(result["lores"], 1):
            keys = row["keywords"]
            if not isinstance(keys, list) or not keys or row["category"] not in ("item", "past", "scene", "weakness"):
                return fallback
            title = string(row["title"])
            if title in seen_titles:
                title = f"{title[:92]}·{i}"
            seen_titles.add(title)
            entries.append(lore(c["id"], i, title, row["category"], [string(k) for k in keys],
                                string(row["content"]), string(row["demo_reaction"]), 26 if i >= 7 else -20))
        for i, row in enumerate(result["stages"]):
            key = f"stage{i}"
            phones[key] = phone(*(string(row[k]) for k in ("draft", "note", "search", "contact", "chat")))
            locks[key] = dict(c["stage_secrets"][key], behavior_lock=string(row["lock"]), hidden_secret=string(row["secret"]))
        generated = custom_character(c["id"], name or values["name"], category or values["category"], hook)
        values.update(name=name or values["name"], category=category or values["category"])
        generated.update(values, _compiled_live=True, phone_templates=phones, stage_secrets=locks)
        generated["scene_chapters"] = default_scene_chapters(dict(generated, scene_chapters=result.get("scene_chapters")))
        return generated, entries
    except (KeyError, TypeError, ValueError):
        return fallback
