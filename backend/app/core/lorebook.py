"""Turn-local lore activation and distinct, persistent clue progress."""
import hashlib
import json
import re

from .. import db
from .embedding_client import char_ngrams, cosine_similarity, embed_texts, ngram_similarity


def matches(keyword, text):
    if not keyword:
        return False
    if keyword.startswith("regex:") or (keyword.startswith("/") and keyword.endswith(("/", "/i"))):
        pattern = keyword[6:] if keyword.startswith("regex:") else keyword[1:keyword.rfind("/")]
        # Card regexes are untrusted. Allow anchors, classes, alternation and
        # single repeats, but no nested expressions, backreferences or repeat chains.
        if (not pattern or len(pattern) > 128 or re.search(r"[(){}]|\\[1-9]", pattern)
                or sum(pattern.count(c) for c in "*+?") > 1):
            return False
        try:
            return bool(re.search(pattern, text, re.I))
        except re.error:
            return False
    return keyword.casefold() in text.casefold()


CONCEPT_GROUPS: tuple[set[str], ...] = (
    {"胃", "肚子", "绞痛", "绞着", "痉挛", "胃疼", "没吃", "饿", "胃药", "止痛", "药盒", "药片"},
    {"钻戒", "戒指", "粉钻", "婚戒", "订婚", "婚约", "联姻", "未婚妻", "尺寸", "无名指"},
    {"发烧", "高烧", "淋雨", "雨夜", "旧公寓", "醒酒汤", "煮汤", "备用钥匙", "门锁"},
    {"监控", "录像", "七分钟", "母带", "删除", "抹去", "定罪", "不在场证明", "审讯", "笔录"},
    {"手铐", "手腕", "白手套", "手套", "疤痕", "烫伤", "旧伤", "袖口"},
    {"悬赏", "赏金", "买命", "通缉", "委托", "雇主", "草莓糖", "糖纸", "报酬"},
    {"义眼", "金色瞳孔", "钢琴", "琴盖", "弹琴", "曲谱", "十六年前", "孤儿院", "下城区"},
    {"航班", "机票", "出国", "留学", "十一秒", "未接来电", "拉黑", "语音信箱"},
    {"怀表", "银表", "旧表", "表链", "拍品", "拍卖", "举牌", "交割单", "赎回", "底价"},
    {"金库", "保险柜", "07号", "钥匙", "利息", "七百三十天", "旗袍", "金簪", "掌心"},
    {"画押", "签字", "写名字", "签名", "名字", "红框", "供状", "认罪", "口供", "谋逆", "密信", "伪造"},
    {"路引", "私印", "朱砂", "出城", "劫狱", "逃跑", "带我走", "假死", "龟息", "瓷瓶", "药瓶", "解药"},
    {"红烛", "蜡烛", "迷香", "狱卒", "暗哨", "隔墙", "门外", "两短一长", "五更", "三司"},
    {"断桥", "五年前", "决裂", "竹马", "师父", "参本", "弹劾", "奏折", "御史", "告你", "护腕", "旧疤"},
    {"共感", "神经", "神经线", "心跳", "读数", "测谎", "诊疗", "医生", "复诊", "止痛", "主回路"},
    {"清吧", "调酒", "酒杯", "冰球", "打烊", "目镜", "义体", "紫金", "唱片", "黑胶", "旋律"},
    {"节拍器", "摆针", "节奏", "打拍子", "走慢", "钟摆", "螺丝"},
    {"母带", "录音", "轨名", "磁带", "未发表", "编号"},
    {"观星", "星雨", "流星雨", "双子座", "辐射点", "陨星", "划过"},
    {"锁台", "预约单", "值班簿", "预订", "同行", "名额"},
    {"翡翠", "戒托", "婚戒", "刻字", "指环", "内圈", "玉戒"},
    {"白鹭", "单足", "点曲单", "水鸟", "暗号", "杯垫"},
    {"船票", "钢印", "登船", "单程", "航程", "渡轮", "特许"},
    {"讣告", "码头", "假死", "报丧", "火场", "遗物"},
    {"同命结", "红绳", "命魂", "活扣", "魂魄", "生死相连", "姻缘线"},
    {"道心", "无情道", "道印", "碎玉", "修为", "破戒"},
    {"契书", "新契", "阳寿", "典当", "寿数", "十年", "折寿"},
    {"铜镜", "藤椅", "合照", "倒影", "相片", "六人", "褪色"},
)


def heading(entry):
    words = " ".join(k for k in entry["keywords"] if not k.startswith(("regex:", "/")))
    return f"{entry['title']} {words}"


def associative_score(entry: dict, text: str) -> float:
    # A short courtroom action is specific enough on its own, unlike “名字”.
    signals = set()
    if entry.get("character_id") == "char_peijinxue":
        if re.search(r"写(?:谁|我|你|他|她)?的?名字", text):
            signals.add("写名字")
        if re.search(r"(?<!警)告你", text):
            signals.add("告你")
    if not signals and len(text.strip()) < 4:
        return 0.0
    corpus = f"{heading(entry)} {entry['content']}"
    overlap = ngram_similarity(text, corpus)
    score = overlap if overlap >= .36 and len(char_ngrams(text)) >= 4 else 0.0
    for group in CONCEPT_GROUPS:
        q = sum(term in text or term in signals for term in group)
        if not q or (q == 1 and overlap < .16 and group.isdisjoint(signals)):
            continue
        e = sum(term in corpus for term in group)
        if e >= 2:
            score = max(score, .38 + .03 * (q + e) + overlap)
    return score


def best_two(scored, threshold):
    ranked = sorted(scored, key=lambda pair: -pair[0])
    return [entry for score, entry in ranked[:2] if score >= threshold]


def scan_lorebook(entries, text, affection):
    eligible = [e for e in entries if e["min_affection"] <= affection]
    exact = [e for e in eligible if any(matches(k, text) for k in e["keywords"])]
    related = best_two(((associative_score(e, text), e) for e in eligible if e not in exact), .36)
    return sorted(exact + related, key=lambda item: -item["priority"])


async def scan_lorebook_hybrid(cfg, entries, text, affection) -> list[dict]:
    hits = list({e["id"]: e for e in scan_lorebook(entries, text, affection)}.values())
    if not cfg.api_key or not cfg.embedding_model or len(text.strip()) < 6:
        return hits
    known = {e["id"] for e in hits}
    remaining = {e["id"]: e for e in entries if e["min_affection"] <= affection and e["id"] not in known}
    if not remaining:
        return hits
    docs = {k: f"{heading(e)}：{e['content'][:500]}" for k, e in remaining.items()}
    hashes = {k: hashlib.sha256(doc.encode()).hexdigest() for k, doc in docs.items()}
    model = cfg.embedding_model
    cached = {}
    with db.connect() as conn:
        placeholders = ",".join("?" for _ in docs)
        rows = conn.execute(f"""SELECT lore_id, text_hash, embedding_json FROM lore_embeddings
                                WHERE model=? AND lore_id IN ({placeholders})""", (model, *docs))
        for key, text_hash, value in rows:
            if hashes[key] == text_hash:
                cached[key] = json.loads(value)
    missing = [k for k in docs if k not in cached]
    vectors = await embed_texts(cfg, [text, *(docs[k] for k in missing)])
    if not vectors:
        return hits
    if missing:
        with db.connect(write=True) as conn:
            for key, vec in zip(missing, vectors[1:]):
                cached[key] = vec
                conn.execute("""INSERT OR REPLACE INTO lore_embeddings(lore_id,model,text_hash,embedding_json)
                                SELECT id,?,?,? FROM lorebook_entries WHERE id=?""",
                             (model, hashes[key], json.dumps(vec), key))
    hits += best_two(((cosine_similarity(vectors[0], cached[k]), e) for k, e in remaining.items()), .42)
    return sorted(hits, key=lambda e: -e["priority"])


def clue(entry):
    return {"id": entry["id"], "title": entry["title"]}


def new_clues(session, hits):
    known = set(session["triggered_lore_ids"])
    return [clue(e) for e in hits if e["id"] not in known]


def secret_count(entries, ids):
    ids = set(ids)
    return sum(1 for e in entries if e["is_secret_flag"] and e["id"] in ids)


def available(entries, session):
    seen = set(session["triggered_lore_ids"])
    return [e for e in entries if e["id"] not in seen and e["min_affection"] <= session["affection"]]
