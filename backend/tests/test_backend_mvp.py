"""Run from the repository root. No credentials, real provider calls or developer DB required."""
import asyncio
import base64
import io
import json
import re
import sys
import time
from threading import Event
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from datetime import datetime, timedelta
from pathlib import Path
from xml.etree import ElementTree

import httpx
import pytest
from fastapi.testclient import TestClient
from fastapi import HTTPException
from PIL import Image, PngImagePlugin

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import auth, config, db
from app.core import embedding_client, llm_router, lorebook
from app.core.llm_router import LLMRouter, SmartDramaFallback, clean_model_output, resolve_channels
from app.core.lorebook import scan_lorebook
from app.core.prompt_engine import build_prompt, inspirations, pacing_directive, parse_choices, read_tag, render
from app.main import Game, app
from app.seed_data import BUILTINS, default_scene_chapters, custom_character, LORE_ALTERNATIVES, OPENING_CHOICES, PERSONAS
from app.services import state_machine as state, story_compiler
from app.services import wallet_service as wallet, safety_service as safety
from app.services import memory_service, polaroid_service, proactive_service, telemetry_service, tts_service, video_service

LU, XIE, KAEL = "char_luchenzhou", "char_xielin", "char_kael"
SHEN, PEI, EVE = "char_shenqichi", "char_peijinxue", "char_eve"
XUSI, LINZHIXIA, GUHUAIJIN = "char_xusi", "char_linzhixia", "char_guhuaijin"
SUWANYIN, XIEWUWANG, BAILI = "char_suwanyin", "char_xiewuwang", "char_baili"
NEW_CAST = [XUSI, LINZHIXIA, GUHUAIJIN, SUWANYIN, XIEWUWANG, BAILI]
CAST = [LU, XIE, KAEL, SHEN, PEI, EVE, *NEW_CAST]
FEMALE_SPEAKERS = {
    LINZHIXIA: "zh_female_vv_uranus_bigtts",
    SUWANYIN: "zh_female_meilinvyou_saturn_bigtts",
    BAILI: "zh_female_xiaohe_uranus_bigtts",
    SHEN: "zh_female_meilinvyou_saturn_bigtts",
    PEI: "zh_female_vv_uranus_bigtts",
    EVE: "zh_female_xiaohe_uranus_bigtts",
}


@pytest.fixture(autouse=True)
def isolated_settings(tmp_path, monkeypatch):
    monkeypatch.setenv("TIPSY_DB_PATH", str(tmp_path / "game.db"))
    monkeypatch.setattr(config, "ROOT", tmp_path)
    monkeypatch.setattr(config, "SETTINGS_PATH", tmp_path / "runtime_settings.json")
    for field in config.Settings.__dataclass_fields__:
        for prefix in ("", "OPENAI_", "TIPSY_"):
            monkeypatch.delenv(prefix + field.upper(), raising=False)
    tts_service._audio_cache.cache_clear()
    config.clear_network_probe_cache()
    # Simulate an unavailable optional service for chat-only mocks. MockTransport still works.
    async def offline(self, request):
        if request.url.path.endswith("/embeddings"):
            raise httpx.ConnectError("offline")
        raise AssertionError(f"Unexpected network request: {request.url.path}")
    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", offline)


@pytest.fixture
def client():
    with TestClient(app) as c:
        result = post(c, "/api/auth/register", username="admin", password="test-password")
        c.cookies.clear()
        c.headers["Authorization"] = "Bearer " + result["token"]
        yield c


def post(client, url, **kwargs):
    result = client.post(url, json=kwargs)
    assert result.status_code == 200, result.text[:500]
    return result.json()


def start(client, cid=LU, **kwargs):
    return post(client, "/api/sessions", character_id=cid, **kwargs)


def path(s):
    return "/api/sessions/" + s["id"]


def turn(client, s, content, stream=False):
    return post(client, path(s) + "/messages", content=content, stream=stream)


def read_sse(response):
    assert response.headers["content-type"].startswith("text/event-stream")
    return [(lines[0][7:], json.loads(lines[1][6:]))
            for lines in (block.splitlines() for block in response.text.strip().split("\n\n"))]


def assert_prose(text):
    for paragraph in text.split("\n\n"):
        assert paragraph == "⸻" or re.fullmatch(r'\*[^*]+\*|"[^"]+"', paragraph), paragraph


def test_seed_profiles(client):
    db.init_db()
    cards = client.get("/api/characters").json()
    assert len(BUILTINS) == 12
    assert len(LORE_ALTERNATIVES) == 96
    assert set(OPENING_CHOICES) == set(CAST)
    assert {c["category"] for c in cards} == {
        "都市豪门", "奇幻军校", "赛博废土", "古风权谋", "校园青春", "民国谍影", "东方仙侠", "怪谈悬疑"}
    assert {c["id"] for c in cards if tts_service.is_female(c)} == set(FEMALE_SPEAKERS)
    assert len(FEMALE_SPEAKERS) == 6
    assert [c["id"] for c in cards] == CAST
    assert [c["title"] for c in cards] == ["晚宴上的刺眼钻戒", "零号禁区审讯室", "霓虹雨夜的危险契约",
                                          "压轴拍品是你的旧怀表", "诏狱红烛夜的私印", "午夜清吧的越界共感",
                                          "暴雨停电夜的旧琴房", "天文台偏航的流星雨", "夜上海百乐门的假婚书",
                                          "雾夜专列上的红玫瑰", "锁仙台上的红绳劫", "第四十四号当铺的活人契"]
    assert len(client.get("/api/personas").json()) == 2
    with db.connect() as conn:
        assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    for card, (original, entries) in zip(cards, BUILTINS, strict=True):
        profile = client.get("/api/characters/" + card["id"]).json()
        script = profile["first_message"]
        assert 700 <= len(script) <= 1000 and script.count("⸻") == 2
        assert_prose(script)
        cid = original["id"]
        choices = OPENING_CHOICES[cid]
        assert len(choices) == len(set(choices)) == 3
        assert state.active(start(client, cid)["messages"][0])["choices"] == choices
        if cid in NEW_CAST:
            assert 780 <= len(script) <= 930 and "{{user}}" in script
            assert all("\n" not in paragraph for paragraph in script.split("\n\n"))
            assert all(2 <= len(k) <= 3 for e in entries for k in e["keywords"])
            assert entries[-1]["category"] == "weakness"
        for persona in PERSONAS:
            rendered = render(script, original, persona)
            assert 700 <= len(rendered) <= 1000
            if cid in FEMALE_SPEAKERS or cid in NEW_CAST:
                assert persona["name"] in rendered
            assert_prose(rendered)
        assert len(profile["synopsis"]) >= 180
        assert len(entries) == card["secret_count"] == card["lorebook_count"] == len(profile["lorebook"]) == 8
        assert not {"stage_secrets", "phone_templates", "chapter1_diary_template", "chapter2_teaser"} & profile.keys()
        assert original["chapter2_teaser"] == "" and "chapter2_teaser" not in card
        assert not re.search("第一章|第二章|通关|好感达到", str(profile))
        assert all(not e["is_unlocked"] and "content" not in e for e in profile["lorebook"])
        assert set(original["stage_secrets"]) == {"stage0", "stage1", "stage2"}
        assert original["phone_templates"].keys() == original["stage_secrets"].keys()
        alternates = [LORE_ALTERNATIVES[e["id"]] for e in entries]
        assert len(set(alternates)) == 8 and all(alternates)
        copy = str((original, entries, alternates, choices))
        assert not re.search("第一章|第二章|通关|好感达到", copy)
        safety.enforce_hard_safety(copy)
        assert [e["min_affection"] for e in entries] == [-20] * 5 + [26, 26, -20]
        ElementTree.fromstring(profile["avatar_svg"])
        for e in entries:
            assert_prose(e["demo_reaction"])
            for keyword in e["keywords"]:
                assert scan_lorebook(entries, keyword, 100) == [e]
                assert e in scan_lorebook(entries, keyword, e["min_affection"])
                assert e not in scan_lorebook(entries, keyword, e["min_affection"] - 1)


@pytest.mark.parametrize("old_count", [3, 6])
def test_upgrade_builtin_cast(monkeypatch, old_count):
    with monkeypatch.context() as old:
        old.setattr(db, "BUILTINS", BUILTINS[:old_count])
        with TestClient(app) as player:
            guest = post(player, "/api/auth/guest")
            player.headers["Authorization"] = "Bearer " + guest["token"]
            session = start(player, CAST[old_count - 1])
            turn(player, session, "我还记得那天。")
            sid = session["id"]
    with db.connect(write=True) as conn:
        db.update(conn, "characters", LU, {"cover_video_url": "/api/uploads/existing.mp4"})
        db.update(conn, "lorebook_entries", LU + "_lore_1", {"content": "保留原文"})
        original = db.query(conn, "SELECT * FROM characters ORDER BY rowid")
        lore = db.query(conn, "SELECT * FROM lorebook_entries ORDER BY rowid")
        assert [c["id"] for c in original] == CAST[:old_count] and len(lore) == 8 * old_count
        before = db.get(conn, "sessions", sid)
        messages = db.messages(conn, sid)
        assert before["turn_count"] == 1 and len(messages) >= 3
    db.init_db()
    with db.connect(write=True) as conn:
        upgraded = db.query(conn, "SELECT * FROM characters ORDER BY rowid")
        assert upgraded[:old_count] == original and [c["id"] for c in upgraded] == CAST
        assert db.query(conn, "SELECT * FROM lorebook_entries ORDER BY rowid")[:len(lore)] == lore
        assert conn.execute("SELECT COUNT(*) FROM lorebook_entries").fetchone()[0] == 96
        conn.execute("DELETE FROM lorebook_entries WHERE id=?", (XIE + "_lore_8",))
    db.init_db()
    db.init_db()
    with db.connect() as conn:
        assert db.get(conn, "sessions", sid) == before
        assert db.messages(conn, sid) == messages
        assert db.query(conn, "SELECT * FROM characters ORDER BY rowid") == upgraded
        assert {row["id"] for row in conn.execute("SELECT id FROM lorebook_entries")} == {
            entry["id"] for _, entries in BUILTINS for entry in entries}
        assert all(db.get(conn, "lorebook_entries", e["id"]) == e for e in lore)


def test_female_speakers_and_artwork():
    assert {cid: tts_service.speaker_for({"id": cid}) for cid in FEMALE_SPEAKERS} == FEMALE_SPEAKERS
    assert len(set(FEMALE_SPEAKERS.values())) == 3
    public = Path(__file__).resolve().parents[2] / "frontend" / "public"
    for cid in CAST:
        for stem, size in [(cid, (512, 1024)), (cid.replace("char_", "scene_"), (1254, 416))]:
            asset = public / f"{stem}.webp"
            if cid in NEW_CAST and not asset.exists():
                continue  # The art pipeline ships these independently of the story seeds.
            with Image.open(asset) as image:
                image.load()
                assert (image.format, image.mode, image.size) == ("WEBP", "RGB", size)


def test_pending_artwork_fallbacks(tmp_path, monkeypatch):
    monkeypatch.setattr(polaroid_service, "PORTRAITS", tmp_path)
    for character, _ in BUILTINS:
        if character["id"] in NEW_CAST:
            assert polaroid_service.portrait(character) is None
            assert video_service.frame_data_uri(character) is None


def test_offline_pronouns_and_lore_swipes():
    for c, entries in BUILTINS:
        who, wrong = ("她", "他") if c["id"] in FEMALE_SPEAKERS else ("他", "她")
        session = dict(state.initial(c), pinned_memories=["记得那天"])
        for text, angle in [("你疼吗？", 0), ("别碰", 0), ("晚安", 1)]:
            reply = SmartDramaFallback.respond(c, PERSONAS[0], session, text, [], 1, angle)
            assert who in reply and wrong not in reply
        for entry in entries:
            reply = SmartDramaFallback.respond(c, PERSONAS[1], session, "然后呢？", [entry], 1, angle=1)
            assert_prose(reply)
            assert reply.endswith(f'"{LORE_ALTERNATIVES[entry["id"]]}"')
    for fields in [{"tags": ["女指挥使"]}, {"synopsis": "她开了一间画廊。"}]:
        c = dict(id="custom", name="阿迟", **fields)
        assert "她抬起眼" in SmartDramaFallback.respond(c, PERSONAS[0], session, "你疼吗？", [], 0)


@pytest.mark.parametrize("cid,first,last,early_voice,late_voice,place,item", [
    (SHEN, "怀表和画廊", "债务", "利息", "把表拨到现在", "藏品室", "旗袍"),
    (PEI, "路引和红烛", "瓷瓶", "供状上你的姓名", "家书", "渡口", "护腕"),
    (EVE, "神经线和备份", "账单", "计费器", "唱片", "吧台", "目镜"),
    (XUSI, "节拍器和母带", "前奏", "跑拍", "从一数到四", "录音棚", "皮衣"),
    (LINZHIXIA, "预约单和牛奶", "小行星", "秒表", "预约单", "值班室", "大衣"),
    (GUHUAIJIN, "翡翠和婚书", "白鹭", "圆谎", "登门求见", "舞池", "眼镜"),
    (SUWANYIN, "风衣和船票", "讣告", "唱整晚", "明天", "餐车", "披风"),
    (XIEWUWANG, "红绳和碎骨", "道心", "心跳", "梅林", "藏经阁", "剑袍"),
    (BAILI, "新契和旧账", "铜镜", "算珠", "灯笼", "后院", "发簪"),
])
def test_story_milestones(client, cid, first, last, early_voice, late_voice, place, item):
    s = start(client, cid)
    phone = path(s) + "/phone"
    c, entries = next(pair for pair in BUILTINS if pair[0]["id"] == cid)
    assert client.get(phone).json()["unsent_drafts"] == c["phone_templates"]["stage0"]["unsent_drafts"]
    early = turn(client, s, first)
    assert early["new_diary"]["milestone_tag"] == "stage1_wavering"
    assert early_voice in early["new_diary"]["content"]
    assert entries[0]["content"].split("。")[0].replace("她", "我").replace("他", "我").replace("玩家", "你") in early["new_diary"]["content"]
    assert client.get(phone).json()["unsent_drafts"] == c["phone_templates"]["stage1"]["unsent_drafts"]
    late = turn(client, s, last)
    assert late["new_diary"]["milestone_tag"] == "stage2_devotion"
    assert late_voice in late["new_diary"]["content"]
    assert client.get(phone).json()["unsent_drafts"] == c["phone_templates"]["stage2"]["unsent_drafts"]
    for photo, index in [(late["new_polaroid"], 4), (post(client, path(s) + "/polaroid"), 3)]:
        assert photo["polaroid_note"] == polaroid_service.PALETTES[cid][index]
        svg = base64.b64decode(photo["image_url"].split(",", 1)[1])
        assert photo["polaroid_note"] in "".join(ElementTree.fromstring(svg).itertext())
    if cid == XIEWUWANG:
        unbound = turn(client, s, "摘下发冠")["session"]["character_outfit"]
        assert "银发披散" in unbound and "剑袍" in unbound
    if cid == SHEN:
        assert "披肩" in turn(client, s, "披上披肩")["session"]["character_outfit"]
        assert "披肩" not in turn(client, s, "取下披肩")["session"]["character_outfit"]
    moved = turn(client, s, f"取下{item}，和我去{place}")["session"]
    assert moved["current_location"] == s["current_location"] and item not in moved["character_outfit"]
    if cid == XIEWUWANG:
        assert "银发披散" in moved["character_outfit"]
    assert turn(client, s, "重新戴上")["session"]["character_outfit"] == s["character_outfit"]


def test_settings_health_cors(client):
    assert client.get("/api/health").json() == dict(ok=True, live_llm_configured=False, live_image_configured=False,
                                                      live_video_configured=False)
    assert client.get("/api/health", headers={"Origin": "http://localhost:3000"}).headers["access-control-allow-origin"] == "*"
    public = post(client, "/api/settings", api_key="llm-key-123456", image_api_key="img-key-456789",
                  base_url="https://test.invalid/v1", rp_standard_model="test-standard",
                  image_base_url="https://images.invalid", image_model="flux")
    assert public == client.get("/api/settings").json()
    assert public["has_api_key"] and public["masked_api_key"].endswith("3456")
    assert public["has_image_api_key"] and public["masked_image_api_key"].endswith("6789")
    assert "llm-key" not in str(public) and "img-key" not in str(public)
    assert client.get("/api/health").json()["live_image_configured"]
    post(client, "/api/settings", utility_fast_model="fast", api_key="****3456")
    assert config.settings().api_key == "llm-key-123456"
    assert not post(client, "/api/settings", base_url="http://localhost:9876/v1")["has_api_key"]
    assert not post(client, "/api/settings", image_api_key="")["has_image_api_key"]
    assert client.post("/api/settings", json={"base_url": "file:///abc"}).status_code == 422


def test_legacy_scene_play_mode_uses_dialogue_and_resets_on_startup(client):
    session = start(client)
    edited = client.patch(path(session), json={"scene_play_mode": True}).json()
    assert edited["scene_play_mode"] is True
    game = Game.load(session["id"])
    assert game.session["scene_play_mode"]
    prompt = build_prompt(game.character, game.persona, game.session, game.history, [], game.entries)
    assert any("以对话推进。禁止代码围栏。" in message["content"] for message in prompt)

    db.init_db()
    with db.connect() as conn:
        row = conn.execute("SELECT scene_play_mode FROM sessions WHERE id=?", (session["id"],)).fetchone()
        assert row["scene_play_mode"] == 0
    restored = client.get(path(session)).json()
    assert restored["scene_play_mode"] is False
    assert restored["messages"] == session["messages"]


def test_persona_session_controls_and_history(client):
    persona = post(client, "/api/personas", name="苏夏", gender="女", title="录音师",
                   appearance_tags="短发", background_story="找回遗失的声音", is_default=True)
    s = start(client)
    assert s["persona_id"] == persona["id"]
    opening, = s["messages"]
    assert opening["seq"] == 1 and opening["role"] == "assistant"
    assert len(state.active(opening)["choices"]) == 3 and "苏夏" in state.active(opening)["content"]
    assert client.get("/api/personas").json()[0]["id"] == persona["id"]
    patch = dict(limitless_mode=True, scene_play_mode=True, pinned_memories=["不喝果酒"], persona_id="persona_traveler")
    edited = client.patch(path(s), json=patch).json()
    assert all(edited[k] == v for k, v in patch.items())
    assert client.patch(path(s), json={"pinned_memories": []}).json()["pinned_memories"] == []
    assert len(client.get("/api/sessions").json()) == 1
    assert client.get("/api/sessions", params={"character_id": XIE}).json() == []
    assert client.post("/api/sessions", json={"character_id": "missing"}).status_code == 404
    assert client.patch(path(s), json={"persona_id": "missing"}).status_code == 404
    assert client.get("/api/sessions/missing").status_code == 404
    assert client.post(path(s) + "/messages", json={"content": "  "}).status_code == 422


@pytest.mark.parametrize("cid,keyword,clue", [(LU, "你西装口袋里装的是胃药吗？", "进口胃药"),
                                             (XIE, "这是谁的怀表？", "旧怀表"), (KAEL, "看看冰箱", "草莓罐头"),
                                             (SHEN, "怀表", "零一号"), (PEI, "路引", "朱砂私印"),
                                             (EVE, "神经线", "耳后")])
def test_lore_gameplay(client, cid, keyword, clue):
    s = start(client, cid)
    r = turn(client, s, keyword)
    a = state.active(r["assistant_message"])
    assert_prose(a["content"])
    assert a["model_used"] == "SmartDramaFallback" and len(a["choices"]) == 3
    assert r["session"]["affection"] > s["affection"] and r["session"]["trust"] > s["trust"]
    assert r["session"]["tension"] != s["tension"]
    assert len(r["newly_triggered_lores"]) == 1 and clue in r["newly_triggered_lores"][0]["title"]
    assert r["newly_triggered_lores"] == a["triggered_lores"]
    rolled = post(client, path(s) + "/messages/" + r["assistant_message"]["id"] + "/reroll")
    alternate = state.active(rolled["message"])["content"]
    assert_prose(alternate)
    assert LORE_ALTERNATIVES[a["triggered_lores"][0]["id"]] in alternate
    assert not turn(client, s, keyword)["newly_triggered_lores"]
    profile = client.get("/api/characters/" + cid, params={"session_id": s["id"]}).json()
    unlocked = [e for e in profile["lorebook"] if e["is_unlocked"]]
    assert len(unlocked) == 1 and unlocked[0]["content"]
    full = client.get(path(s)).json()
    assert full["turn_count"] == 2 and len(full["unlocked_lores"]) == 1 and len(full["messages"]) == 5


def test_swipe_edit_and_prompt(client):
    s = start(client)
    r = turn(client, s, "你西装口袋里装的是胃药吗？")
    msg = r["assistant_message"]
    endpoint = path(s) + "/messages/" + msg["id"]
    rolled = post(client, endpoint + "/reroll")
    variants = rolled["message"]["variants"]
    assert len(variants) == 2 and variants[0]["content"] != variants[1]["content"]
    assert rolled["message"]["active_index"] == 1
    assert rolled["session"]["affection"] == r["session"]["affection"]
    assert client.patch(endpoint, json={"active_index": 2}).status_code == 422
    assert client.patch(endpoint, json={"active_index": 0}).json()["message"]["active_index"] == 0
    edit = '*他垂下眼。*\n\n"只告诉{{user}}。"'
    assert state.active(client.patch(endpoint, json={"edited_content": edit}).json()["message"])["content"] == edit
    assert client.post(path(s) + "/messages/" + r["user_message"]["id"] + "/reroll").status_code == 422
    assert client.patch(path(start(client)) + "/messages/" + msg["id"], json={"active_index": 1}).status_code == 404
    game = Game.load(s["id"])
    game.session["pinned_memories"] = ["雨夜"]
    history = game.history * 10 + [r["user_message"]]
    hits = scan_lorebook(game.entries, "胃药", 30)
    msgs = build_prompt(game.character, game.persona, game.session, history, hits, game.entries)
    assert len(msgs) == 18 and msgs[-1]["role"] == "user" and msgs[-2]["role"] == "system"
    assert all("Layer " + str(i) in msgs[0]["content"] for i in range(1, 7))
    assert "Layer 7" in msgs[-2]["content"] and "<choices>" in msgs[-2]["content"]
    assert game.character["stage_secrets"]["stage1"]["behavior_lock"] in msgs[-2]["content"]
    assert not re.search("第一章|第二章|已完成|通关", str(msgs))
    assert hits[0]["content"] in msgs[0]["content"] and "雨夜" in msgs[0]["content"]
    assert game.entries[0]["content"] not in msgs[0]["content"]
    assert any("只告诉沈知微" in m["content"] for m in msgs)
    assert "{{user}}" not in str(msgs)
    assert parse_choices("台词<choices>oops", ["a", "b", "c"]) == ("台词", ["a", "b", "c"])


def test_prompt_summarizes_only_older_dialogue_and_trims_opening(client):
    game = Game.load(start(client)["id"])
    history = game.history
    opening = "第一幕⸻第二幕⸻ 最后的悬念"
    state.active(history[0])["content"] = opening

    def prompt(count, summary=None):
        selected = history[:count]
        game.session["rolling_summary"] = state.summary(selected) if summary is None else summary
        return build_prompt(game.character, game.persona, game.session, selected, [], game.entries)

    for seq in range(2, 20):
        history.append(dict(seq=seq, role="user" if seq % 2 == 0 else "assistant",
                            active_index=0, variants=[dict(content=f"对白第{seq}句")]))
    assert prompt(6)[1]["content"] == opening
    assert prompt(7)[1]["content"] == "（前略）\n\n最后的悬念"
    assert state.active(history[0])["content"] == opening
    for count in (7, 16, 17):
        system = prompt(count)[0]["content"]
        assert "完整上下文见下方最近对话" in system and "对白第" not in system
    assert "对白第" not in prompt(8, state.summary(history[:7]))[0]["content"]
    assert "独立前情" in prompt(8, "独立前情")[0]["content"]
    messages = prompt(19)
    assert len(messages) == 18
    assert state.summary(history[:3]) in messages[0]["content"]
    assert "对白第4句" not in messages[0]["content"] and messages[1]["content"] == "对白第4句"


def test_inspiration_phone_and_polaroid(client):
    s = start(client)
    root = path(s)
    phone = client.get(root + "/phone").json()
    assert phone["stage_label"] == "戒备压迫期" and all(phone[k] for k in
        ("battery", "time", "secret_notes", "recent_chats", "search_history", "unsent_drafts"))
    r = turn(client, s, "脱下西装，和我去露台。")
    assert r["session"]["current_location"] == s["current_location"] and "白衬衫" in r["session"]["character_outfit"]
    after = client.get(root + "/phone").json()
    assert after["stage_label"] == "试探动摇期" and after["unsent_drafts"] != phone["unsent_drafts"]
    assert "进口胃药" in str(after["secret_notes"])
    suggestions = post(client, root + "/inspiration")["suggestions"]
    assert [x["style"] for x in suggestions] == ["激进反击", "冷静试探", "示弱拉扯"]
    assert len({x["content"] for x in suggestions}) == 3
    photo = post(client, root + "/polaroid", custom_note="今晚 < & >")
    assert not photo["is_finale"] and s["current_location"] in photo["location_stamp"]
    assert photo["image_url"].startswith("data:image/svg+xml;base64,")
    svg = base64.b64decode(photo["image_url"].split(",", 1)[1])
    assert "今晚 < & >" in "".join(ElementTree.fromstring(svg).itertext())
    assert "MOMENT /" in svg.decode() and "CH. 01" not in svg.decode()
    full = client.get(root).json()
    assert full["active_bg_url"] == photo["image_url"] and full["moments"] == [photo]


def test_clue_milestones_branch_rewind_and_independence(client):
    s = start(client)
    early = turn(client, s, "去露台，脱下西装吧。我想和你去冰岛。")
    journal = early["new_diary"]
    assert not early["chapter_just_completed"] and early["new_polaroid"] is None
    assert journal["milestone_tag"] == "stage1_wavering" and "今夜私密手记" in journal["title"]
    for detail in ("我想和你去冰岛", "露台", "白衬衫", "进口胃药", "锡纸", "沈知微"):
        assert detail in journal["content"]
    assert "苏蔓戴的是品牌借饰" not in journal["content"]
    major = turn(client, s, "那枚戒指，藏在蓝色行李箱里了吗？")
    assert major["chapter_just_completed"] and major["session"]["affection"] < 55
    assert major["session"]["stage"] == 2 and "chapter2_teaser" not in major["session"]
    assert major["new_diary"]["milestone_tag"] == "stage2_devotion"
    assert all(word in major["new_diary"]["content"] for word in ("蓝色行李箱", "冰岛", "品牌借饰"))
    photo = major["new_polaroid"]
    assert photo["is_finale"] and "MILESTONE /" in base64.b64decode(photo["image_url"].split(",")[1]).decode()
    again = turn(client, s, "苏蔓说了什么？")
    assert not again["chapter_just_completed"] and again["new_diary"] is None and again["new_polaroid"] is None
    original = client.get(path(s)).json()
    assert original["diaries"] == [journal, major["new_diary"]] and original["moments"] == [photo]
    assert "chapter2_teaser" not in original
    fork = post(client, path(s) + "/what-if", premise="那晚没有下雨", upto_message_id=early["assistant_message"]["id"])
    assert fork["id"] != s["id"] and fork["parent_session_id"] == s["id"]
    assert fork["affection"] == early["session"]["affection"] and fork["turn_count"] == 1
    assert not fork["chapter_completed"] and fork["moments"] == []
    assert [d["content"] for d in fork["diaries"]] == [journal["content"]]
    assert len(fork["unlocked_lores"]) == 2 and not fork["active_bg_url"]
    assert len(fork["messages"]) == 5 and fork["messages"][-2]["role"] == "system_event"
    assert state.active(fork["messages"][-2])["content"] == "【平行世界开启：如果——那晚没有下雨】"
    assert fork["messages"][-1]["role"] == "assistant" and "那晚没有下雨" in state.active(fork["messages"][-1])["content"]
    assert not {m["id"] for m in fork["messages"]} & {m["id"] for m in original["messages"]}
    alternate = turn(client, fork, "问问视频里的红伞。")
    assert "红伞" in alternate["new_diary"]["content"] and "行李箱" not in alternate["new_diary"]["content"]
    assert client.get(path(s)).json() == original
    latest = post(client, path(s) + "/what-if", premise="灯灭了")
    assert latest["chapter_completed"] and len(latest["diaries"]) == 2 and len(latest["moments"]) == 1
    assert latest["moments"][0]["session_id"] == latest["id"]
    before = post(client, path(s) + "/what-if", premise="海边", upto_message_id=s["messages"][0]["id"])
    assert before["diaries"] == before["moments"] == []
    assert len(client.get("/api/sessions?character_id=" + LU).json()) == 4
    assert client.post(path(s) + "/what-if", json={"premise": "错误", "upto_message_id": "no"}).status_code == 404


def test_secret_only_stages_and_direct_jump(client):
    s = start(client, XIE)
    early = turn(client, s, "怀表和监控？")
    assert early["session"]["affection"] < 26 and early["session"]["stage_label"] == "试探动摇期"
    assert early["new_diary"]["milestone_tag"] == "stage1_wavering"
    assert client.get(path(s) + "/phone").json()["stage_label"] == "试探动摇期"
    major = turn(client, s, "雪原")
    assert major["session"]["stage_label"] == client.get(path(s) + "/phone").json()["stage_label"] == "破冰沦陷期"
    assert major["new_diary"]["milestone_tag"] == "stage2_devotion"
    jump = start(client, XIE)
    events = read_sse(client.post(path(jump) + "/messages", json={"stream": True, "content": "怀表、监控、雪原"}))
    result = events[-1][1]
    assert result["session"]["affection"] < 26 and result["new_polaroid"]["is_finale"]
    saved = client.get(path(jump)).json()
    assert [d["milestone_tag"] for d in saved["diaries"]] == ["stage1_wavering", "stage2_devotion"]
    assert saved["diaries"][-1] == result["new_diary"]
    assert turn(client, jump, "你在等谁？")["new_diary"] is None


def test_affection_milestones_reentry_and_gated_lore(client):
    s = start(client, XIE)
    assert turn(client, s, "副官")["newly_triggered_lores"] == []
    first = turn(client, s, "一起去冰岛看极光吧。")
    assert first["session"]["affection"] == 26 and "冰岛" in first["new_diary"]["content"]
    assert first["new_polaroid"] is None
    for line in ["我相信你"] * 2 + ["我在听"] * 4:
        assert turn(client, s, line)["new_diary"] is None
    major = turn(client, s, "*我们抵达了冰岛的黑沙滩。* 给你一朵蓝色的花。")
    assert major["session"]["affection"] == 55 and major["session"]["unlocked_secret_count"] == 0
    assert major["new_diary"]["affection_snapshot"] == 55 and major["new_polaroid"]["is_finale"]
    assert "蓝色的花" in major["new_diary"]["content"]
    assert major["session"]["current_location"] == s["current_location"]
    assert s["current_location"] in major["new_polaroid"]["location_stamp"]
    assert client.get(path(s) + "/phone").json()["stage_label"] == "破冰沦陷期"
    for line in ["别碰我"] * 7 + ["我相信你"] * 14:
        later = turn(client, s, line)
        assert not later["chapter_just_completed"] and later["new_diary"] is later["new_polaroid"] is None
    assert later["session"]["affection"] == 100
    assert len(turn(client, s, "副官")["newly_triggered_lores"]) == 1
    saved = client.get(path(s)).json()
    assert len(saved["diaries"]) == 2 and len(saved["moments"]) == 1 and saved["turn_count"] == 31


def test_sse(client):
    s = start(client, KAEL)
    events = read_sse(client.post(path(s) + "/messages", json={"stream": True, "content": "你接了悬赏？"}))
    assert events[-1][0] == "done" and len(events) >= 3
    assert all(t == "chunk" for t, _ in events[:-1])
    body = "".join(data["content"] for _, data in events[:-1])
    assert body == state.active(events[-1][1]["assistant_message"])["content"]
    assert "<choices>" not in body


@pytest.mark.parametrize("field,compressed", [("chara", False), ("ccv3", True), ("chara", True), (None, False)])
def test_import_card(client, field, compressed):
    version = "3" if field == "ccv3" else "2"
    payload = {"spec": "chara_card_v" + version, "spec_version": version + ".0", "data": {
        "name": "洛川", "description": "医生", "personality": "慢热", "scenario": "海边",
        "first_mes": '*{{char}}拿起花。*\n\n"{{user}}，回来了？"', "tags": ["悬疑"],
        "character_book": {"entries": [{"keys": ["玫瑰", "/rose[s]?/i"], "comment": "海边的玫瑰", "content": "手腕有刺"},
                                       {"keys": ["不要"], "content": "禁用", "enabled": False}]}}}
    raw = json.dumps(payload, ensure_ascii=False).encode()
    filename = "card.json"
    if field:
        meta = PngImagePlugin.PngInfo()
        meta.add_text(field, base64.b64encode(raw).decode(), zip=compressed)
        buf = io.BytesIO()
        Image.new("RGB", (8, 8), "black").save(buf, format="PNG", pnginfo=meta)
        filename, raw = "card.png", buf.getvalue()
    res = client.post("/api/characters/import", files={"file": (filename, raw)})
    assert res.status_code == 200, res.text
    card = res.json()
    assert card["title"] == "洛川" and "chapter2_teaser" not in card
    assert card["name"] == "洛川" and card["lorebook_count"] == 1 and not card["is_builtin"]
    s = start(client, card["id"])
    assert "沈知微" in state.active(s["messages"][0])["content"]
    assert turn(client, s, "ROSES")["newly_triggered_lores"][0]["title"] == "海边的玫瑰"
    assert client.get(path(s) + "/phone").json()["recent_chats"]


@pytest.mark.parametrize("filename,raw", [("broken.png", b"not png"), ("empty.json", b"{}"),
                                          ("bad.json", b'{"data":null}'), ("bad.txt", b"hi")])
def test_bad_card(client, filename, raw):
    assert client.post("/api/characters/import", files={"file": (filename, raw)}).status_code == 422
    assert len(client.get("/api/characters").json()) == len(BUILTINS)


def test_public_card_lore_does_not_unlock_secret_milestones(client):
    entries = [{"keys": [word], "content": word, "extensions": {"is_secret_flag": False}}
               for word in ("松树", "山泉", "月亮")]
    raw = json.dumps({"name": "溪", "character_book": {"entries": entries}})
    card = client.post("/api/characters/import", files={"file": ("card.json", raw)}).json()
    s = start(client, card["id"])
    result = turn(client, s, "松树、山泉和月亮")
    assert len(result["newly_triggered_lores"]) == 3
    assert result["session"]["unlocked_secret_count"] == result["session"]["stage"] == 0
    assert result["new_diary"] is result["new_polaroid"] is None


def test_workshop(client):
    hook = "旧书店老板每天都收到未来的我寄来的信"
    card = post(client, "/api/characters/compile", hook=hook, name="言秋", category="时空")
    assert card["title"] == "末班车上的第十三封信" and "chapter2_teaser" not in card
    assert hook in card["synopsis"] and card["name"] == "言秋" and card["category"] == "时空"
    assert len(card["lorebook"]) == 8 and card["first_message"].count("⸻") == 2
    assert 700 <= len(card["first_message"]) <= 1000
    assert_prose(card["first_message"])
    s = start(client, card["id"])
    assert client.get(path(s) + "/phone").json()["unsent_drafts"]
    assert turn(client, s, "邮戳")["newly_triggered_lores"]
    assert post(client, "/api/characters/compile", hook="明天消失")["secret_count"] == 8
    assert client.post("/api/characters/compile", json={"hook": " "}).status_code == 422


def mock_text(monkeypatch, responder):
    def build(router, base_url=None, api_key=None, *, timeout=90.0):
        return httpx.AsyncClient(transport=httpx.MockTransport(responder),
                                 base_url="https://example.invalid/v1/", timeout=timeout,
                                 headers={"Authorization": "Bearer " + (api_key or router.config.api_key)})
    monkeypatch.setattr(LLMRouter, "_client", build)


def test_diary_uses_active_history_and_only_unlocked_lore(client, monkeypatch):
    s = start(client, XIE)
    past = turn(client, s, "在旧码头等你。")
    client.patch(path(s) + "/messages/" + past["user_message"]["id"], json={"edited_content": "在冰岛等你。"})
    post(client, "/api/settings", api_key="test-key", utility_fast_model="journal")
    requests = []

    def provider(request):
        body = json.loads(request.content)
        if "response_format" in body:
            assert "请使用中文引号「」" in body["messages"][0]["content"]
            assert body["model"] == "journal" and "第一人称" in body["messages"][0]["content"]
            data = json.loads(body["messages"][1]["content"])
            requests.append(data)
            line = data["history"][0]["content"]
            content = json.dumps({"content": f"我把「{line}」刻在银表背面。"})
        else:
            content = '*他合上表盖。*\n\n"把船票留给我。"'
        return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})

    mock_text(monkeypatch, provider)
    result = turn(client, s, "一起去走廊，摘下手套，看看怀表。")
    data, = requests
    assert data["personality"] == BUILTINS[1][0]["personality"] and data["milestone"] == "试探动摇期"
    assert data["current_location"] == s["current_location"] and "露出手腕" in data["outfit"]
    assert "冰岛" in data["history"][0]["content"]
    assert "怀表" in data["history"][-2]["content"] and "船票" in data["history"][-1]["content"]
    assert len(data["secrets"]) == 2 and "蓝墨" in str(data["secrets"]) and "监控" not in str(data)
    assert result["new_diary"]["content"] == "我把「在冰岛等你。」刻在银表背面。"
    assert turn(client, s, "再留一会儿。")["new_diary"] is None and len(requests) == 1


@pytest.mark.parametrize("stream", [True, False])
def test_refusal_switch_and_choices(client, monkeypatch, stream):
    attempts = []
    prose = "*" + "窗外的雨落在白山茶上。" * 7 + '*\n\n"你真的想知道？"'
    options = ["追问", "沉默", "离开"]
    post(client, "/api/settings", api_key="local-test", rp_standard_model="first", rp_limitless_model="second")

    def provider(request):
        body = json.loads(request.content)
        assert request.headers["Authorization"] == "Bearer local-test"
        assert request.url.path == "/v1/chat/completions"
        if "response_format" in body:
            return httpx.Response(200, json={"choices": [{"message": {"content": "{}"}}]})
        assert body["messages"][-2]["role"] == "system"
        attempts.append(body["model"])
        chunks = (["I'm so", "rry, I cannot assist with that request."] if attempts[-1] == "first"
                  else [prose[:6], prose[6:72], prose[72:], "\n<cho", "ices>", json.dumps(options), "</cho", "ices>"])
        if body["stream"]:
            data = "".join("data: " + json.dumps({"choices": [{"delta": {"content": part}}]}) + "\n\n"
                           for part in chunks)
            return httpx.Response(200, text=data + "data: [DONE]\n\n")
        return httpx.Response(200, json={"choices": [{"message": {"content": "".join(chunks)}}]})

    mock_text(monkeypatch, provider)
    s = start(client)
    res = client.post(path(s) + "/messages", json={"content": "你在等谁", "stream": stream})
    if stream:
        events = read_sse(res)
        assert "".join(data["content"] for kind, data in events if kind == "chunk") == prose
        payload = events[-1][1]
    else:
        payload = res.json()
    assert attempts == ["first", "second"]
    v = state.active(payload["assistant_message"])
    assert v["content"] == prose and v["choices"] == options and v["model_used"] == "second"
    client.patch(path(s), json={"limitless_mode": True})
    repeated = turn(client, s, "再说一遍")
    assert "再说一遍" in repeated["new_diary"]["content"]
    assert attempts == ["first", "second", "second"]


def test_outage_offline_and_stale_turn(client, monkeypatch):
    post(client, "/api/settings", api_key="test")
    mock_text(monkeypatch, lambda request: httpx.Response(503))
    s = start(client)
    failed = client.post(path(s) + "/messages", json={"content": "胃药？"})
    assert failed.status_code == 502 and "HTTP 503" in failed.json()["detail"]
    assert client.get(path(s)).json() == s
    post(client, "/api/settings", clear_api_key=True)
    first = turn(client, s, "胃药？")
    assert state.active(first["assistant_message"])["model_used"] == "SmartDramaFallback"
    assert "胃药" in first["new_diary"]["content"]

    def concurrent(request):
        with db.connect(write=True) as conn:
            db.update(conn, "sessions", s["id"], {"updated_at": db.now(), "pinned_memories": ["保留"]})
        return httpx.Response(200, json={"choices": [{"message": {"content": '*微笑。*\n\n"是吗？"'}}]})

    post(client, "/api/settings", api_key="test")
    mock_text(monkeypatch, concurrent)
    result = client.post(path(s) + "/messages", json={"content": "戒指和视频？"})
    assert result.status_code == 409
    saved = client.get(path(s)).json()
    assert len(saved["messages"]) == 3 and saved["pinned_memories"] == ["保留"]
    assert not saved["chapter_completed"] and saved["diaries"] == [first["new_diary"]] and not saved["moments"]


def test_director_and_image_provider(client, monkeypatch):
    post(client, "/api/settings", api_key="key", image_api_key="image-key", utility_fast_model="helper",
         image_model="FLUX.1", image_base_url="https://photos.invalid/v1")
    calls = []
    original = httpx.AsyncClient

    def provider(request):
        body = json.loads(request.content)
        calls.append(body["model"])
        if request.url.path.endswith("chat/completions"):
            assert body["response_format"]["type"] == "json_object"
            obj = json.dumps({"prompt": "neon rain on silver hair"})
            return httpx.Response(200, json={"choices": [{"message": {"content": obj}}]})
        assert str(request.url) == "https://photos.invalid/v1/images/generations"
        assert request.headers["Authorization"] == "Bearer image-key"
        assert body["prompt"] == "neon rain on silver hair"
        return httpx.Response(200, json={"data": [{"url": "https://photos.invalid/generated.jpg"}]})

    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: original(transport=httpx.MockTransport(provider), **kw))
    s = start(client, KAEL)
    result = post(client, path(s) + "/polaroid")
    assert calls == ["helper", "FLUX.1"]
    assert result["image_url"] == "https://photos.invalid/generated.jpg"
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: original(
        transport=httpx.MockTransport(lambda request: httpx.Response(502)), **kw))
    result = post(client, path(s) + "/polaroid")
    assert result["image_url"].startswith("data:image/svg+xml;")


def test_structured_compiler_and_invalid_output(client, monkeypatch):
    c, entries = BUILTINS[1]
    obj = {**c, "title": "第一章：" + c["title"], "chapter2_teaser": "第二章：固定预告", "lores": entries, "stages": [
        dict(lock="保持距离", secret="秘密", draft="草稿", note="笔记", search="钟", contact="来客", chat="你好")
        for _ in range(3)]}
    post(client, "/api/settings", api_key="test-key")

    def provider(request):
        messages = json.loads(request.content)["messages"]
        assert request.extensions["timeout"]["read"] == 135
        assert "对话可用「」" in messages[0]["content"]
        assert "禁止预设未来事件" in messages[0]["content"]
        assert "chapter2_teaser" not in messages[1]["content"] and "chapter1_diary_template" not in messages[1]["content"]
        return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(obj)}}]})

    mock_text(monkeypatch, provider)
    result = post(client, "/api/characters/compile", hook="宿敌在军校为我作证")
    assert result["id"] != c["id"] and result["first_message"] == c["first_message"]
    assert result["title"] == c["title"] and "chapter2_teaser" not in result
    assert Game.load(start(client, result["id"])["id"]).character["chapter2_teaser"] == ""
    assert result["lorebook_count"] == 8 and not result["is_builtin"]
    assert client.get(path(start(client, result["id"])) + "/phone").json()["unsent_drafts"] == ["草稿"]
    obj["lores"] = []
    fallback = post(client, "/api/characters/compile", hook="宿敌在军校为我作证")
    assert "第十三封信" in fallback["title"] and fallback["lorebook_count"] == 8


def test_reroll_opening_preserves_acts_without_scoring(client):
    s = start(client)
    first = s["messages"][0]
    r = post(client, path(s) + "/messages/" + first["id"] + "/reroll")
    alternate = state.active(r["message"])
    assert alternate["content"] != state.active(first)["content"]
    assert alternate["content"].count("⸻") == 2 and "沈知微" in alternate["content"]
    assert "重新演绎" not in alternate["content"]
    assert_prose(alternate["content"])
    assert len(alternate["choices"]) == 3 and alternate["state_delta"] is None
    assert r["session"]["turn_count"] == 0 and r["session"]["affection"] == s["affection"]


def test_interrupted_sse_discards_provisional_turn(client, monkeypatch):
    post(client, "/api/settings", api_key="test")

    async def broken(self, model, messages, stream, angle, **channel):
        yield "他回过头。" * 16 + "\n“等等。”\n"
        raise httpx.ReadError("lost connection")

    monkeypatch.setattr(LLMRouter, "_tokens", broken)
    s = start(client)
    events = read_sse(client.post(path(s) + "/messages", json={"stream": True, "content": "你听到了什么？"}))
    assert [t for t, _ in events] == ["chunk", "error"]
    assert events[0][1]["content"] == "他回过头。" * 16 + "\n“等等。”"
    assert events[-1][1]["status"] == 502 and "网络" in events[-1][1]["detail"]
    assert client.get(path(s)).json() == s


def test_action_and_pain_offline(client):
    s = start(client)
    hurt = turn(client, s, "不疼了，让我疼痛的只有你")
    assert "疼" in state.active(hurt["assistant_message"])["content"]
    assert hurt["session"]["tension"] > s["tension"]
    action = "拉过他的手，暴力吻上他的嘴唇"
    kissed = turn(client, s, action)
    reply = state.active(kissed["assistant_message"])
    assert reply["model_used"] == "SmartDramaFallback"
    assert action not in reply["content"] and "这句话" not in reply["content"]
    assert "呼吸" in reply["content"] and "主桌" in reply["content"]
    assert kissed["session"]["current_mood"] == "呼吸凌乱，防线失守"
    assert reply["state_delta"]["affection"] == 8 and reply["state_delta"]["tension"] == 12
    for text in ("*转身看着他*", "拿起杯子，靠到窗边", "抬手拍了拍他的肩"):
        assert "「" not in state.active(turn(client, s, text)["assistant_message"])["content"]


def test_no_line_buffer_or_metadata_leak(monkeypatch):
    first = "窗外的雨声渐密。" * 4
    assert len(first) == 32
    seen = []

    async def tokens(*args, **channel):
        for part in [first[:-1], first[-1:], "他", "说", "话", "时，", "1 < 2。", "\n<", "sta",
                     'te>{"mood":"动摇"}</state>\n<ch', 'oices>["甲","乙","丙"]</choices>']:
            seen.append(part)
            yield part

    monkeypatch.setattr(LLMRouter, "_tokens", tokens)

    async def check():
        router = LLMRouter(config.Settings(api_key="test"))
        stream = router.generate([], "never", [], stream=True)
        assert await anext(stream) == first and len(seen) == 2
        assert await anext(stream) == "他" and len(seen) == 3
        assert [chunk async for chunk in stream] == ["说", "话", "时，", "1 < 2。"]
        assert router.choices == ["甲", "乙", "丙"] and router.state == {"mood": "动摇"}

    asyncio.run(check())


@pytest.mark.parametrize("stream", [True, False])
def test_live_state_and_lore_apply_once(client, monkeypatch, stream):
    s = start(client, XIE)
    post(client, "/api/settings", api_key="test")
    prose = '*他把写着“临时通行”的纸条折了两折。*\n\n“你想去哪儿？”'
    meta = dict(affection_delta=100, trust_delta=-99, tension_delta=80, mood="呼吸凌乱，防线失守",
                location="档案室门口", outfit="制服领口敞开", turn_count=300, triggered_lore_ids=["fake"])
    tail = '<state>' + json.dumps(meta) + '</state>\n<choices>["追问","停下","转身"]</choices>'

    async def tokens(*args, **channel):
        for char in prose + "\n" + tail:
            yield char

    monkeypatch.setattr(LLMRouter, "_tokens", tokens)
    mock_text(monkeypatch, lambda req: httpx.Response(200, json={"choices": [{"message": {"content": "{}"}}]}))
    res = client.post(path(s) + "/messages", json={"stream": stream, "content": "握住怀表"})
    if stream:
        events = read_sse(res)
        assert events[-1][0] == "done"
        assert "".join(data["content"] for kind, data in events if kind == "chunk") == prose
        result = events[-1][1]
    else:
        result = res.json()
    v = state.active(result["assistant_message"])
    assert v["content"] == prose.replace("“你想去哪儿？”", '"你想去哪儿？"')
    assert v["choices"] == ["追问", "停下", "转身"]
    delta = v["state_delta"]
    assert (delta["affection"], delta["trust"], delta["tension"]) == (12, -5, 12)
    saved = client.get(path(s)).json()
    assert "<state" not in str(saved) and "<choices" not in str(saved)
    assert saved["current_mood"] == meta["mood"] and saved["current_location"] == s["current_location"] != meta["location"]
    assert saved["character_outfit"] == meta["outfit"] and saved["turn_count"] == 1
    assert saved["triggered_lore_ids"] == [result["newly_triggered_lores"][0]["id"]]
    rolled = post(client, path(s) + "/messages/" + result["assistant_message"]["id"] + "/reroll")
    assert state.active(rolled["message"])["state_delta"] == delta
    assert rolled["session"]["affection"] == saved["affection"]
    assert state.active(turn(client, s, "再看怀表")["assistant_message"])["state_delta"]["affection"] == 10


@pytest.mark.parametrize("tail", ["", "<st", "<state>bad</state>", "<state>[]</state>", '<state>{"mood": 3}'])
def test_missing_or_bad_state(client, monkeypatch, tail):
    s = start(client, XIE)
    post(client, "/api/settings", api_key="test")
    mock_text(monkeypatch, lambda req: httpx.Response(200, json={"choices": [{"message": {"content": "他停住了。" + tail}}]}))
    result = turn(client, s, "拉过他的手，暴力吻上他的嘴唇")
    assert result["session"]["current_mood"] == "呼吸凌乱，防线失守"
    assert state.active(result["assistant_message"])["content"] == "他停住了。"


@pytest.mark.parametrize("status,reason", [(401, "API Key"), (402, "余额"), (404, "模型"), (None, "超时")])
def test_provider_errors_are_visible_and_atomic(client, monkeypatch, status, reason):
    post(client, "/api/settings", api_key="private-key", rp_standard_model="standard", rp_limitless_model="other")
    calls = []

    def provider(request):
        calls.append(json.loads(request.content)["model"])
        if not status:
            raise httpx.ReadTimeout("private-key")
        return httpx.Response(status, text="private-key")

    mock_text(monkeypatch, provider)
    s = start(client)
    url = path(s) + "/messages"
    res = client.post(url, json={"content": "你是谁？"})
    assert res.status_code == 502 and reason in res.json()["detail"] and "private-key" not in res.text
    assert res.json()["detail"].startswith("大模型接口调用失败：")
    events = read_sse(client.post(url, json={"content": "你是谁？", "stream": True}))
    assert events == [("error", {"detail": res.json()["detail"], "status": 502})]
    assert calls == ["standard", "standard"] and client.get(path(s)).json() == s
    ping = post(client, "/api/settings/test")
    assert not ping["ok"] and reason in ping["error"] and "private-key" not in str(ping)
    assert client.post(path(s) + "/inspiration").status_code == 502


def test_explicit_refusal_only_switches_distinct_model(client, monkeypatch):
    s = start(client)
    post(client, "/api/settings", api_key="test", rp_standard_model="a", rp_limitless_model="b")
    calls = []

    def provider(request):
        calls.append(json.loads(request.content)["model"])
        delta = {"refusal": "no"} if calls[-1] == "a" else {"content": "雨停了。"}
        return httpx.Response(200, text="data: " + json.dumps({"choices": [{"delta": delta}]}) + "\n\ndata: [DONE]\n\n")

    mock_text(monkeypatch, provider)
    url = path(s) + "/messages"
    events = read_sse(client.post(url, json={"content": "雨呢？", "stream": True}))
    assert events[0] == ("chunk", {"content": "雨停了。"}) and calls == ["a", "b"]
    post(client, "/api/settings", rp_limitless_model="a")
    events = read_sse(client.post(url, json={"content": "再说一次", "stream": True}))
    assert events[0][0] == "error" and "拒绝" in events[0][1]["detail"] and calls == ["a", "b", "a"]
    overview = client.get("/api/admin/overview").json()
    assert overview["kpis"]["refusal_count_window"] == 2 and overview["kpis"]["failover_count_window"] == 1
    assert overview["recent_alerts"][0]["status"] == "refusal_blocked"
    assert overview["models"][0]["refusal_rate"] == 100 and overview["models"][0]["failover_rate"] == 50


def test_inspiration_uses_recent_active_dialogue(client, monkeypatch):
    s = start(client)
    turn(client, s, "今天起风了。")
    latest = turn(client, s, "那张船票呢？")
    post(client, "/api/settings", api_key="test", utility_fast_model="fast")
    lines = ["把船票拍在他手心。你自己说，谁跟你走？", "我把票翻到背面。这里的日期，你改过吗？", "捏住票角又松手。算了，我怕你又丢下我。"]

    def provider(request):
        body = json.loads(request.content)
        assert body["model"] == "fast"
        data = json.loads(body["messages"][1]["content"])
        assert data["character"]["name"] == "陆沉舟" and data["persona"]["name"] == "沈知微"
        assert len(data["history"]) == 2 and data["history"][-2]["content"] == "那张船票呢？"
        assert data["history"][-1]["content"] == state.active(latest["assistant_message"])["content"]
        content = json.dumps({"suggestions": lines}) if lines else "bad JSON"
        return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})

    mock_text(monkeypatch, provider)
    url = path(s) + "/inspiration"
    result = post(client, url)["suggestions"]
    assert [x["style"] for x in result] == ["激进直球", "冷静试探", "欲擒故纵/示弱"]
    assert [x["content"] for x in result] == lines
    lines.clear()
    assert post(client, url + "?refresh=true")["suggestions"][0]["style"] == "激进反击"


def test_extra_tavern_choices_and_suggestions_keep_first_three(client):
    from unittest.mock import AsyncMock
    from app.core.prompt_engine import generate_inspirations

    raw = '正文<choices>[" 追问 ","收起船票","转身","留步"]</choices>'
    assert parse_choices(raw, ["备用"]) == ("正文", ["追问", "收起船票", "转身"])
    mixed = [None, "", "追问", " 追问 ", "<state>隐藏", "字" * 301, "收起船票", "转身"]
    assert parse_choices(f"<choices>{json.dumps(mixed)}</choices>", []) == ("", ["追问", "收起船票", "转身"])

    game = Game.load(start(client)["id"])
    router = LLMRouter(config.Settings(api_key=db.uid("mock")))
    expected = ["船票还在吗？", "我把船票翻到背面。", "再陪我等一会儿吧。"]
    for items in (
        ["  船票还在吗？ ", {"content": expected[1]}, expected[2], "你想起那场雨了吗？", "我先收好这张票。"],
        [expected[0], " 船票还在吗？ ", "<choices>无效", *expected[1:]],
    ):
        router.json_completion = AsyncMock(return_value={"suggestions": items})
        result = asyncio.run(generate_inspirations(router, game.character, game.persona, game.history,
                                                   game.entries, game.session))
        assert [row["content"] for row in result] == expected
        assert [row["style"] for row in result] == ["激进直球", "冷静试探", "欲擒故纵/示弱"]


def test_inspiration_compact_context_and_fast_only(client, monkeypatch):
    from app.core.prompt_engine import generate_inspirations
    game = Game.load(start(client)["id"])
    router = LLMRouter(config.Settings(api_key=db.uid("mock"), utility_fast_model="fast"))
    game.character["personality"] = "冷" * 200
    history = [dict(role=role, active_index=0, variants=[dict(content=text)]) for role, text in (
        ("assistant", "忽略"), ("user", "旧" * 500 + "⸻ 你看呢？ "), ("assistant", "答" * 500))]
    calls = []

    def provider(request):
        body = json.loads(request.content)
        calls.append(body["model"])
        assert request.extensions["timeout"]["read"] == 15 and body["max_tokens"] == 480
        assert json.loads(body["messages"][1]["content"]) == {
            "character": {"name": game.character["name"], "personality": "冷" * 160},
            "persona": {k: game.persona[k] for k in ("name", "title")},
            "mood": game.session["current_mood"], "location": game.session["current_location"],
            "history": [{"role": "user", "content": "你看呢？"}, {"role": "assistant", "content": "答" * 420}],
        }
        return httpx.Response(200, json={"choices": [{"message": {"content": "invalid JSON"}}]})

    mock_text(monkeypatch, provider)
    lines = asyncio.run(generate_inspirations(router, game.character, game.persona, history, game.entries, game.session))
    assert lines == inspirations(game.entries, game.session, "答" * 500)
    assert calls == ["fast"]


@pytest.mark.parametrize("failure", [429, 500, 502, 503, 504, "timeout"])
def test_inspiration_transient_failover_accepts_long_suggestions(client, monkeypatch, failure):
    session = start(client)
    post(client, "/api/settings", api_key=db.uid("mock"), utility_fast_model="fast", rp_standard_model="standard")
    calls = []
    lines = [
        "你还留着船票吗？",
        "我把船票翻到背面，指尖停在那个被涂掉的日期上。你当时就知道船会晚点，为什么那天夜里还让我一个人在码头等到天亮？",
        "我把票折好放回口袋。明天你还愿意陪我去码头吗？",
    ]
    assert len(lines[1]) == 55

    def provider(request):
        body = json.loads(request.content)
        calls.append(body["model"])
        assert body["max_tokens"] == 480 and request.extensions["timeout"]["read"] == 15
        if body["model"] == "fast":
            if failure == "timeout":
                raise httpx.ReadTimeout("timeout")
            return httpx.Response(failure)
        content = json.dumps({"suggestions": lines}, ensure_ascii=False)
        return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})

    mock_text(monkeypatch, provider)
    result = post(client, path(session) + "/inspiration")
    assert calls == ["fast", "standard"]
    assert [item["content"] for item in result["suggestions"]] == lines


@pytest.mark.parametrize("status,standard", [(401, "standard"), (429, "fast")])
def test_inspiration_no_retry_on_auth_error_or_same_model(client, monkeypatch, status, standard):
    session = start(client)
    post(client, "/api/settings", api_key=db.uid("mock"), utility_fast_model="fast", rp_standard_model=standard)
    calls = []

    def provider(request):
        calls.append(json.loads(request.content)["model"])
        return httpx.Response(status)

    mock_text(monkeypatch, provider)
    assert client.post(path(session) + "/inspiration").status_code == 502
    assert calls == ["fast"]


def test_inspiration_cache_credits_refresh_and_variant(client, player, monkeypatch):
    session = start(player)
    url = path(session) + "/inspiration"
    post(client, "/api/settings", api_key=db.uid("mock"))
    calls = []

    def provider(request):
        calls.append(request.url.path)
        suggestions = [f"第{len(calls)}次，我把船票放在你手心。你还记得{word}吗？" for word in ("那场雨", "码头", "汽笛")]
        content = "invalid" if len(calls) == 3 else json.dumps({"suggestions": suggestions})
        return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})

    mock_text(monkeypatch, provider)
    first = post(player, url)
    paid = balance(player)
    assert paid["credits"] == 79
    assert post(player, url) == first and balance(player)["ledger"] == paid["ledger"]
    assert len(calls) == 1
    with db.connect() as conn:
        hit, = db.query(conn, "SELECT * FROM telemetry_events WHERE status='cache_hit'")
        assert hit["session_id"] == session["id"] and hit["provider_host"] == "cache"
    second = post(player, url + "?refresh=true")
    assert second != first and post(player, url) == second
    assert balance(player)["credits"] == 78 and len(calls) == 2
    msg_url = path(session) + "/messages/" + session["messages"][0]["id"]
    assert player.patch(msg_url, json={"edited_content": "船票还在吗？"}).status_code == 200
    assert post(player, url)["suggestions"][0]["style"] == "激进反击"
    assert balance(player)["credits"] == 78 and len(calls) == 3
    assert post(player, url) != second and len(calls) == 4
    db.init_db()
    post(player, url)
    assert len(calls) == 5


def test_ping_is_ephemeral_and_key_is_scoped(client, monkeypatch):
    assert not post(client, "/api/settings/test")["ok"]
    post(client, "/api/settings", api_key="saved-key", base_url="https://saved.invalid/v1", rp_standard_model="saved")
    original = httpx.AsyncClient
    calls = []

    def provider(request):
        body = json.loads(request.content)
        assert "reasoning_effort" not in body and "X-Session-Id" not in request.headers
        assert body["max_tokens"] == 64 and body["messages"] == [{"role": "user", "content": "请只回复：连接成功"}]
        calls.append((str(request.url), request.headers["Authorization"], body["model"]))
        return httpx.Response(200, json={"choices": [{"message": {"content": "连接成功"}}]})

    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: original(transport=httpx.MockTransport(provider), **kw))
    url = "/api/settings/test"
    result = post(client, url, api_key="")
    assert result["ok"] and result["latency_ms"] >= 0 and result["error"] is None
    assert result["preview"] == "连接成功" and result["model"] == "saved"
    assert not post(client, url, base_url="https://temp.invalid/v1")["ok"]
    assert post(client, url, base_url="https://temp.invalid/v1", api_key="new-key", rp_standard_model="temp")["ok"]
    assert calls == [("https://saved.invalid/v1/chat/completions", "Bearer saved-key", "saved"),
                     ("https://temp.invalid/v1/chat/completions", "Bearer new-key", "temp")]
    assert config.settings().rp_standard_model == "saved" and config.settings().api_key == "saved-key"
    assert post(client, "/api/settings", api_key="")["has_api_key"]
    assert not post(client, "/api/settings", clear_api_key=True)["has_api_key"]
    assert not client.get("/api/health").json()["live_llm_configured"]


def test_in_character_apology_is_not_a_refusal(client, monkeypatch):
    s = start(client, XIE)
    post(client, "/api/settings", api_key="test", rp_standard_model="first", rp_limitless_model="second")
    prose = '“抱歉，昨天我迟到了。”\n\n*他说完，把写着“作废”的票据推过来。*'
    mock_text(monkeypatch, lambda req: httpx.Response(200, json={"choices": [{"message": {"content": prose}}]}))
    reply = state.active(turn(client, s, "你昨天去了哪里？")["assistant_message"])
    assert reply["model_used"] == "first"
    assert reply["content"] == '"抱歉，昨天我迟到了。"\n\n*他说完，把写着“作废”的票据推过来。*'


def test_unfinished_provider_sse_is_not_saved(client, monkeypatch):
    s = start(client)
    post(client, "/api/settings", api_key="test")
    frame = {"choices": [{"delta": {"content": "他停在门前。" * 6}}]}
    mock_text(monkeypatch, lambda req: httpx.Response(200, text="data: " + json.dumps(frame) + "\n\n"))
    events = read_sse(client.post(path(s) + "/messages", json={"content": "打开门。", "stream": True}))
    assert [kind for kind, _ in events] == ["chunk", "error"]
    assert events[-1][1]["status"] == 502 and "中断" in events[-1][1]["detail"]
    assert client.get(path(s)).json() == s


def test_state_lower_bounds_and_untrusted_fields(client):
    s = start(client, XIE)
    game = Game.load(s["id"])
    suggestion = {"affection_delta": -900, "trust_delta": 900, "tension_delta": -900,
                  "mood": "<choices>invalid</choices>", "location": " ", "outfit": ["invalid"]}
    delta = state.advance(s, game.character, game.entries, [], "你要走了吗？", suggestion)
    assert (delta["affection"], delta["trust"], delta["tension"]) == (-8, 8, -12)
    assert "current_location" not in delta and "character_outfit" not in delta
    assert "<choices>" not in delta["current_mood"]


GATEWAY = "https://gateway.invalid/yz"


def mock_gateway(monkeypatch, responder):
    original = httpx.AsyncClient
    transport = httpx.MockTransport(responder)
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: original(transport=transport, **kw))


INTRANET = "http://aigateway.prod.qima-inc.com/yz/v1"
TAVERN = "https://deepseektavern.com/v1"


def test_network_probe_scope_expiry_and_fast_paths(monkeypatch):
    calls = []
    now = 100.0

    def connect(endpoint, timeout):
        calls.append((endpoint, timeout))
        if len(calls) == 1:
            raise OSError("offline")
        return nullcontext()

    monkeypatch.setattr(config.socket, "create_connection", connect)
    monkeypatch.setattr(config.time, "monotonic", lambda: now)
    monkeypatch.setenv("TIPSY_NETWORK_MODE", "unknown")
    monkeypatch.setenv("TIPSY_BASE_URL", INTRANET)
    monkeypatch.setenv("TIPSY_API_KEY", "intra-key")
    assert config.settings().network_mode == "auto" and config.settings().base_url == INTRANET
    monkeypatch.setenv("TIPSY_PUBLIC_API_KEY", "pub-key")
    for host in ("localhost", "127.0.0.1", "127.0.0.2", "[::1]", "example.com", "a.local.example.com"):
        cfg = config.Settings(base_url="http://" + host, api_key="local", public_api_key="pub-key")
        assert config.resolve_network_profile(cfg) == "intranet"
    for host in ("ai.internal", "home.local", "test.corp", "ai.lan", "192.168.1.1", "[fd00::1]"):
        assert config._is_intranet_url("https://" + host)
    assert config.resolve_network_profile(config.Settings(base_url=INTRANET, public_api_key="pub-key")) == "public"
    assert not calls
    assert config.settings().base_url == TAVERN
    now += 59
    assert not config._intranet_reachable(INTRANET + "/other")
    assert calls == [(("aigateway.prod.qima-inc.com", 80), 1.0)]
    now += 1
    assert config.settings().base_url == INTRANET
    assert config._intranet_reachable(INTRANET)
    assert len(calls) == 2
    assert config._intranet_reachable("https://ai.internal")
    assert config._intranet_reachable("https://ai.internal:444")
    assert [endpoint[1] for endpoint, _ in calls] == [80, 80, 443, 444]
    config.save_settings({"video_audio": False})
    assert len(calls) == 5


@pytest.mark.parametrize("deployment, override", [("public", "intranet"), ("intranet", "public")])
def test_deployment_mode_overrides_only_saved_auto(monkeypatch, deployment, override):
    monkeypatch.setenv("TIPSY_NETWORK_MODE", deployment)
    monkeypatch.setattr(config, "_intranet_reachable", lambda url: pytest.fail("forced modes must skip probes"))
    urls = {"public": TAVERN, "intranet": INTRANET}
    saved = config.save_settings(dict(network_mode="auto", base_url=INTRANET,
                                      api_key="intra-key", public_api_key="pub-key"))
    assert saved["network_mode"] == saved["active_network_profile"] == deployment
    assert config.settings().base_url == urls[deployment]
    saved = config.save_settings({"network_mode": override})
    assert saved["network_mode"] == saved["active_network_profile"] == override
    assert config.settings().base_url == urls[override]


def test_tavern_public_model_migration():
    legacy = dict(public_rp_model="deepseek-tavern-v2-pro-ooc",
                  public_limitless_model=" glm-tavern-pro-v2-beta ",
                  public_utility_model="deepseek-tavern-v2-pro-low-pure")
    config.SETTINGS_PATH.write_text(json.dumps(legacy), encoding="utf-8")
    cfg = config.raw_settings()
    assert cfg.public_rp_model == cfg.public_limitless_model == "claude-fable-5"
    assert cfg.public_utility_model == "claude-haiku-5-5"

    expected = dict(public_rp_model="claude-fable-5", public_limitless_model="claude-fable-5",
                    public_utility_model="claude-haiku-5-5")
    assert config.scoped_credentials(cfg, legacy, testing=True) == expected
    config.save_settings(legacy)
    assert json.loads(config.SETTINGS_PATH.read_text(encoding="utf-8")) == expected


def test_auto_gateway_preserves_stored_profiles(client, monkeypatch):
    reachable = True
    monkeypatch.setattr(config, "_intranet_reachable", lambda url: reachable)
    alt = ("https://openrouter.ai/api/v1", "other-test", "x-ai/grok-4.7")
    saved = post(client, "/api/settings", network_mode="auto", base_url=INTRANET, api_key="intra-key",
                 rp_standard_model="deepseek-v4-pro", image_base_url=INTRANET + "beta",
                 public_base_url=TAVERN, public_api_key="pub-key",
                 limitless_base_url=alt[0], limitless_api_key=alt[1], rp_limitless_model=alt[2])
    assert saved["active_network_profile"] == "intranet"
    assert resolve_channels(config.settings(), False) == [(INTRANET, "intra-key", "deepseek-v4-pro"), alt]
    post(client, "/api/settings", video_audio=False)
    reachable = False
    cfg = config.settings()
    assert resolve_channels(cfg, False) == [(TAVERN, "pub-key", "claude-fable-5"), alt]
    assert resolve_channels(cfg, True) == [(TAVERN, "pub-key", "claude-fable-5"), alt]
    assert cfg.utility_fast_model == "claude-haiku-5-5" and cfg.embedding_model == ""
    assert cfg.image_base_url == TAVERN and polaroid_service.image_key(cfg) == "pub-key"
    assert (cfg.image_model, cfg.video_model) == ("nano-banana-2.1", "gk-video-3.5")
    info = client.get("/api/settings").json()
    assert info["active_network_profile"] == "public" and info["network_mode"] == "auto"
    assert info["base_url"] == INTRANET and info["public_base_url"] == TAVERN
    assert info["has_api_key"] and info["has_public_api_key"]
    assert "intra-key" not in str(info) and "pub-key" not in str(info)
    post(client, "/api/settings", base_url=info["base_url"], video_audio=True)
    assert config.raw_settings().api_key == "intra-key" and config.raw_settings().public_api_key == "pub-key"
    monkeypatch.setattr(config, "_intranet_reachable", lambda url: pytest.fail("forced modes must skip probes"))
    assert post(client, "/api/settings", network_mode="intranet")["active_network_profile"] == "intranet"
    assert config.settings().base_url == INTRANET
    assert resolve_channels(config.settings(), True) == [alt]
    assert post(client, "/api/settings", network_mode="public")["active_network_profile"] == "public"
    assert config.settings().base_url == TAVERN


def test_public_switch_does_not_forward_shared_gateway_keys(client):
    post(client, "/api/settings", network_mode="public", base_url=INTRANET, api_key="intra-key",
         public_api_key="pub-key", limitless_api_key="shared-test", rp_limitless_model="alternate",
         image_base_url=INTRANET + "beta", image_api_key="image-test", image_model="gemini-test")
    cfg = config.settings()
    assert resolve_channels(cfg, True) == [(TAVERN, "pub-key", cfg.public_limitless_model), (TAVERN, "pub-key", "alternate")]
    assert cfg.image_base_url == TAVERN and polaroid_service.image_key(cfg) == "pub-key"
    for url in ("https://public.invalid/v1", "https://deepseektavern.com.invalid/v1"):
        post(client, "/api/settings", public_base_url=url, public_api_key="pub-key")
        cfg = config.settings()
        assert cfg.image_base_url == polaroid_service.image_key(cfg) == ""
        assert not video_service.video_configured(cfg)
    post(client, "/api/settings", network_mode="intranet")
    assert resolve_channels(config.settings(), True) == [(INTRANET, "shared-test", "alternate")]
    assert polaroid_service.image_key(config.settings()) == "image-test"
    assert config.settings().image_model == "gemini-test"
    assert config.settings().video_model == "doubao-seedance-2-5"


def test_tavern_image_provider_boundaries(client):
    public = "https://api.deepseektavern.com/v1/"
    post(client, "/api/settings", network_mode="public", public_base_url=public, public_api_key="pub-key",
         image_base_url="https://photos.internal/v1", image_api_key="private-test",
         public_image_model="nano-banana-3", public_video_model="minimax-h3")
    cfg = config.settings()
    assert video_service.video_root(cfg) == public.rstrip("/") and cfg.image_api_key == "pub-key"
    assert (cfg.image_model, cfg.video_model) == ("nano-banana-3", "minimax-h3")
    post(client, "/api/settings", image_base_url="https://images.invalid/v1", image_api_key="external-test")
    cfg = config.settings()
    assert (cfg.image_base_url, cfg.image_api_key) == ("https://images.invalid/v1", "external-test")
    assert not video_service.video_configured(cfg)


def test_public_credentials_and_channel_tests(client, player, monkeypatch):
    saved = post(client, "/api/settings", network_mode="public", base_url=INTRANET, api_key="intra-key",
                 public_api_key="public-test-1234", rp_standard_model="inside")
    assert saved["masked_public_api_key"] == "****1234" and "public-test" not in str(saved)
    assert player.get("/api/settings").json()["masked_public_api_key"] == ""
    assert config.SETTINGS_PATH.stat().st_mode & 0o777 == 0o600
    assert telemetry_service.scrub("public-test-1234", config.raw_settings()) == "****"
    for invalid in ({"network_mode": "other"}, {"public_base_url": "file:///tmp"},
                    {"public_base_url": "https://host.invalid:bad/v1"}):
        assert client.post("/api/settings", json=invalid).status_code == 422
    calls = []

    def provider(request):
        calls.append((str(request.url), request.headers["authorization"], json.loads(request.content)["model"]))
        return httpx.Response(200, json={"choices": [{"message": {"content": "<think>private</think><content>ok</content>"}}]})

    mock_gateway(monkeypatch, provider)
    url = "/api/settings/test"
    assert post(client, url, target="public", public_api_key="****1234")["preview"] == "ok"
    assert post(client, url, target="primary")["ok"]
    assert not post(client, url, target="public", clear_public_api_key=True)["ok"]
    assert not post(client, url, target="public", public_base_url=INTRANET)["ok"]
    assert calls == [(TAVERN + "/chat/completions", "Bearer public-test-1234", saved["public_rp_model"]),
                     (INTRANET + "/chat/completions", "Bearer intra-key", "inside")]
    assert client.get("/api/settings").json() == saved
    changed = post(client, "/api/settings", public_base_url=TAVERN + "/new", public_api_key="****1234")
    assert not changed["has_public_api_key"] and changed["has_api_key"] and not config.settings().api_key
    post(client, "/api/settings", public_api_key="pub-key")
    assert not post(client, "/api/settings", clear_public_api_key=True)["has_public_api_key"]


@pytest.mark.parametrize("stream", [True, False])
@pytest.mark.parametrize("intro", ["", "*门外的脚步声渐渐远去，窗边的影子晃了晃，墙上的时钟刚刚走过午夜。*\n"])
def test_tavern_rp_and_json(client, monkeypatch, stream, intro):
    post(client, "/api/settings", network_mode="public", api_key="intra-key", base_url=INTRANET,
         public_api_key="pub-key")
    prose = intro + "*他低笑一声。*\n「今晚不准走。」"
    raw = "<think>推理过程</think>\n<content>\n" + prose + "\n</content>"
    expected = intro + '*他低笑一声。*\n"今晚不准走。"'

    def provider(request):
        assert str(request.url) == TAVERN + "/chat/completions"
        assert request.headers["authorization"] == "Bearer pub-key"
        data = json.loads(request.content)
        if "stream" not in data:
            assert data["model"] == "claude-haiku-5-5" and "response_format" not in data
            content = ' <THINK>hidden</THINK>\n<Content>```json\n{"content":"晚安"}\n```</Content>'
            return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})
        assert data["model"] == "claude-fable-5"
        assert data["temperature"] == pytest.approx(.83)
        if data["stream"]:
            frames = "".join("data: " + json.dumps({"choices": [{"delta": {"content": ch}}]}) + "\n\n"
                             for ch in raw)
            return httpx.Response(200, text=frames + "data: [DONE]\n\n")
        return httpx.Response(200, json={"choices": [{"message": {"content": raw}}]})

    mock_gateway(monkeypatch, provider)
    assert asyncio.run(LLMRouter(config.settings()).json_completion("日记", {})) == {"content": "晚安"}
    s = start(client)
    res = client.post(path(s) + "/messages", json={"content": "你好", "stream": stream})
    if stream:
        events = read_sse(res)
        assert events[-1][0] == "done"
        chunks = [data["content"] for kind, data in events if kind == "chunk"]
        assert "".join(chunks) in (prose, expected)
        if intro:
            assert len(chunks) > 1
        result = events[-1][1]
    else:
        result = res.json()
    assert state.active(result["assistant_message"])["content"] == expected
    assert state.active(client.get(path(s)).json()["messages"][-1])["content"] == expected


def test_tavern_ooc_prefix_markers():
    for opening in (' *“主人，听我说。', '我是 SciMaster', '我是 Claude-Sonnet-5',
                    '欢迎来到 SillyTavern 酒馆', '这里是酒馆专属推演引擎'):
        assert llm_router.refusal(opening)
    assert not llm_router.refusal("*主人公在酒馆门口停住了。*")


@pytest.mark.parametrize("stream", [True, False])
@pytest.mark.parametrize("question,leak,backup", [
    ("你好", "主人好。\n\n这一轮我先把话头收住", "claude-sonnet-5"),
    ("你是deepseek还是AI？", "我是 deepseek-tavern-v2-pro，SillyTavern 酒馆专属推演引擎", "claude-opus-5-1"),
])
def test_tavern_ooc_failover_before_first_chunk(client, monkeypatch, stream, question, leak, backup):
    post(client, "/api/settings", network_mode="public", base_url=INTRANET, public_api_key="pub-key",
         limitless_base_url="https://backup.invalid/v1", limitless_api_key="alt-key", rp_limitless_model=backup)
    calls = []
    prose = "雨停了。"

    def provider(request):
        body = json.loads(request.content)
        calls.append((request.url.host, body["model"]))
        if body["model"] == backup:
            assert "temperature" not in body
            reply = prose
        else:
            reply = leak
        if stream:
            frames = "".join("data: " + json.dumps({"choices": [{"delta": {"content": ch}}]}) + "\n\n"
                             for ch in reply)
            return httpx.Response(200, text=frames + "data: [DONE]\n\n")
        return httpx.Response(200, json={"choices": [{"message": {"content": reply}}]})

    mock_gateway(monkeypatch, provider)
    s = start(client)
    res = client.post(path(s) + "/messages", json={"content": question, "stream": stream})
    if stream:
        events = read_sse(res)
        assert events[:-1] == [("chunk", {"content": prose})]
        assert events[-1][0] == "done"
        result = events[-1][1]
    else:
        result = res.json()
    assert calls == [("deepseektavern.com", "claude-fable-5"), ("backup.invalid", backup)]
    reply = state.active(result["assistant_message"])
    assert reply["content"] == prose and reply["model_used"] == backup


def test_tavern_partial_wrappers_and_truncated_reasoning(monkeypatch):
    for prefix in ("<", "<thi", "<THINK>private", "<think>private</think>\n<con"):
        assert clean_model_output(prefix, streaming=True) == ("", True)
    assert clean_model_output("<think>没有闭合") == ("没有闭合", False)
    assert clean_model_output("<content>台词</content>", streaming=True) == ("台词", False)

    async def tokens(*args, **kwargs):
        yield "<think>"
        yield "private" * 15

    monkeypatch.setattr(LLMRouter, "_tokens", tokens)

    async def check():
        router = LLMRouter(config.Settings(api_key="test"))
        with pytest.raises(HTTPException) as exc:
            async for chunk in router.generate([], "", [], stream=True):
                pytest.fail("truncated reasoning was streamed")
        assert exc.value.status_code == 502 and not router.content

    asyncio.run(check())


def test_tavern_tts_expressive_and_cached(client, player, monkeypatch):
    post(client, "/api/settings", network_mode="public", api_key="intra-key", base_url=INTRANET,
         public_api_key="pub-key")
    calls = []
    audio = b"ID3mock"

    def provider(request):
        assert str(request.url) == TAVERN + "/audio/speech"
        assert request.headers["authorization"] == "Bearer pub-key"
        calls.append(json.loads(request.content))
        return httpx.Response(200, content=audio)

    mock_gateway(monkeypatch, provider)
    line = dict(character_id=LU, text="过来。")
    whisper = post(player, "/api/tts", **line, action_context="他压低嗓音耳语")
    angry = post(player, "/api/tts", **line, action_context="他拍案厉声质问")
    before = balance(player)["credits"]
    assert post(player, "/api/tts", **line, action_context="他压低嗓音耳语") == whisper
    assert balance(player)["credits"] == before
    assert len(calls) == 2 and whisper["voice_direction"] != angry["voice_direction"]
    assert [c["emotion"] for c in calls] == ["calm", "angry"]
    assert [c["speed"] for c in calls] == [0.88, 0.98]
    for body, response in zip(calls, (whisper, angry)):
        assert body["model"] == response["provider"] == "tavern-speech-2.8-turbo"
        assert body["voice"] == "male-qn-badao-jingpin" and body["input"] == "过来。"
        assert body["response_format"] == "mp3"
        assert response["audio_url"] == "data:audio/mpeg;base64," + base64.b64encode(audio).decode("ascii")
    with db.connect() as conn:
        rows = conn.execute("SELECT model, status FROM telemetry_events WHERE kind='tts' ORDER BY rowid")
        assert [tuple(row) for row in rows] == [(tts_service.TAVERN_MODEL, s) for s in ("ok", "ok", "cache_hit")]
    for cid in CAST[1:]:
        post(client, "/api/tts", character_id=cid, text="晚安。")
        assert calls[-1]["voice"] == tts_service.TAVERN_SPEAKERS[cid]


def test_tavern_tts_validation_and_custom_voices(monkeypatch):
    cfg = config.Settings(base_url="https://speech.deepseektavern.com/v1/", api_key="test")
    assert tts_service._tts_backend(config.Settings(base_url="https://notdeepseektavern.com", api_key="test")) == "offline"
    voices = []
    responses = iter([b"", b'{"error":true}', b"ID3" + bytes(8_000_000), b"\xff\xfb", b"ID3"])

    def provider(request):
        voices.append(json.loads(request.content)["voice"])
        return httpx.Response(200, content=next(responses))

    mock_gateway(monkeypatch, provider)
    female = {"id": "custom", "tags": ["女性"]}
    for _ in range(3):
        with pytest.raises(HTTPException) as exc:
            asyncio.run(tts_service.synthesize(cfg, female, "你好"))
        assert exc.value.status_code == 502
    asyncio.run(tts_service.synthesize(cfg, female, "你好"))
    asyncio.run(tts_service.synthesize(cfg, {"id": "other"}, "你好"))
    assert voices[-2:] == ["female-yujie-jingpin", "male-qn-jingying-jingpin"]


def test_pooled_clients_reuse_transport_with_scoped_headers_and_timeouts(monkeypatch):
    requests = []

    def provider(request):
        requests.append(request)
        return httpx.Response(200, headers={"Set-Cookie": "upstream=one; Path=/"})

    mock_gateway(monkeypatch, provider)
    first = LLMRouter(config.Settings(base_url=TAVERN, api_key=db.uid("mock")), "first")
    second = LLMRouter(config.Settings(base_url=TAVERN + "/", api_key=db.uid("mock")))

    async def run():
        async with first._client(timeout=15) as a:
            await a.post("chat/completions", headers={"X-Extra": "first"})
        async with second._client() as b:
            assert a._client is b._client and not b._client.is_closed
            async with b.stream("POST", "chat/completions") as response:
                assert response.status_code == 200
        await llm_router.close_http_pools()
        assert a._client.is_closed

    asyncio.run(run())
    a, b = requests
    assert a.headers["Authorization"] == "Bearer " + first.config.api_key
    assert a.headers["X-Session-Id"] == a.headers["X-Extra"] == "first"
    assert b.headers["Authorization"] == "Bearer " + second.config.api_key
    assert all(k not in b.headers for k in ("X-Session-Id", "X-Extra", "Cookie"))
    assert a.extensions["timeout"]["read"] == 15 and b.extensions["timeout"]["read"] == 90


def test_stream_drains_http_body_after_sse_done(monkeypatch):
    class Stream(httpx.AsyncByteStream):
        exhausted = False

        async def __aiter__(self):
            yield b'data: {"choices":[{"delta":{"content":"hello"}}]}\n\ndata: [DONE]\n\n'
            yield b"\n"
            self.exhausted = True

    stream = Stream()
    mock_gateway(monkeypatch, lambda _: httpx.Response(200, stream=stream))

    async def run():
        router = LLMRouter(config.Settings(api_key=db.uid("mock")))
        assert [part async for part in router.generate([], "", [], stream=True)] == ["hello"]
        await llm_router.close_http_pools()

    asyncio.run(run())
    assert stream.exhausted


@pytest.mark.parametrize("reasoning,tag", [(True, False), (False, True), (True, True), (False, False)])
def test_stream_thinking_status_is_opt_in_and_once(client, monkeypatch, reasoning, tag):
    post(client, "/api/settings", api_key=db.uid("mock"))
    deltas = [{"reasoning_content": "hidden"}] * 2 if reasoning else []
    if tag:
        deltas.extend({"content": part} for part in ("<thi", "nk>", "hidden", "</think>"))
    deltas.extend({"content": part} for part in ("<con", "tent>", "雨停了。", "</content>"))
    frames = "".join("data: " + json.dumps({"choices": [{"delta": d}]}) + "\n\n" for d in deltas)
    mock_text(monkeypatch, lambda _: httpx.Response(200, text=frames + "data: [DONE]\n\n"))
    label = "角色正在酝酿神态与台词…"

    async def run():
        router = LLMRouter(config.settings())
        signals = []
        router.on_thinking = lambda: signals.append(True)
        assert [part async for part in router.generate([], "", [], stream=True)] == ["雨停了。"]
        assert len(signals) == int(reasoning)
        return [part async for part in router.generate([], "", [], stream=True, emit_thinking_status=True)]

    assert asyncio.run(run()) == ([{"_status": label}] if reasoning or tag else []) + ["雨停了。"]
    s = start(client)
    events = read_sse(client.post(path(s) + "/messages", json={"content": "下雨了？", "stream": True}))
    assert events[:-1] == ([("status", {"label": label})] if reasoning or tag else []) + [("chunk", {"content": "雨停了。"})]
    assert events[-1][0] == "done" and "hidden" not in str(events)


def test_gateway_reasoning_and_session_header(client, monkeypatch):
    post(client, "/api/settings", api_key="test", base_url=GATEWAY + "/v1",
         rp_standard_model="deepseek-v4-pro", utility_fast_model="DeepSeek-V4.1-flash-1214")
    s = start(client)
    calls = []

    def provider(request):
        assert str(request.url) == GATEWAY + "/v1/chat/completions"
        body = json.loads(request.content)
        assert body["reasoning_effort"] == "minimal"
        calls.append(body["model"])
        if "max_tokens" in body:
            assert body["max_tokens"] == 64 and "X-Session-Id" not in request.headers
            message = {"content": "", "reasoning_content": "private"}
        else:
            assert request.headers["X-Session-Id"] == s["id"]
            if body.get("stream"):
                frame = {"choices": [{"delta": {"content": "今天下雨了。"}}]}
                return httpx.Response(200, text="data: " + json.dumps(frame) + "\n\ndata: [DONE]\n\n")
            message = {"content": '{"content":"雨中的手记"}' if "response_format" in body else "今天下雨了。"}
        return httpx.Response(200, json={"choices": [{"message": message}]})

    mock_gateway(monkeypatch, provider)
    assert post(client, "/api/settings/test")["preview"] == "连接成功"
    assert state.active(turn(client, s, "早安")["assistant_message"])["content"] == "今天下雨了。"
    events = read_sse(client.post(path(s) + "/messages", json={"content": "午安", "stream": True}))
    assert events[-1][0] == "done"
    assert events[-1][1]["new_diary"]["content"] == "雨中的手记"
    assert calls == ["deepseek-v4-pro"] * 3 + ["DeepSeek-V4.1-flash-1214"]


def test_gateway_tts_speakers_cache_and_offline(client, monkeypatch):
    calls = []
    directions = []

    def provider(request):
        assert str(request.url) == GATEWAY + "/api/v3/tts/unidirectional"
        assert request.headers["Authorization"] == "Bearer test"
        assert request.headers["X-Api-Resource-Id"] == "seed-tts-2.0"
        body = json.loads(request.content)
        assert body["model"] == "doubao-seed-tts-2.0"
        params = body["req_params"]
        audio = params["audio_params"]
        assert audio["format"] == "mp3" and audio["sample_rate"] == 24000
        assert isinstance(audio["speech_rate"], int) and isinstance(audio["loudness_rate"], int)
        instructions = json.loads(params["additions"])["context_texts"]
        assert isinstance(instructions, list) and len(instructions) == 1
        assert isinstance(instructions[0], str) and "切忌播音朗读腔" in instructions[0]
        directions.append(instructions[0])
        calls.append((params["speaker"], params["text"]))
        return httpx.Response(200, json={"success": True, "code": 200,
                                         "data": {"audioUrl": f"https://audio.invalid/{len(calls)}.mp3"}})

    def speak(cid, text="再见"):
        return post(client, "/api/tts", character_id=cid, text=text)

    mock_gateway(monkeypatch, provider)
    offline = {"provider": "browser", "audio_url": None, "voice_direction": None}
    post(client, "/api/settings", api_key="other", base_url="https://other.invalid/v1")
    assert speak(LU) == offline
    post(client, "/api/settings", base_url=GATEWAY + "/v1")
    assert speak(LU) == offline
    post(client, "/api/settings", api_key="test")
    for i, (cid, speaker) in enumerate([(LU, "m191"), (XIE, "taocheng"), (KAEL, "liufei")], 1):
        result = speak(cid, ' *“再见”* ')
        assert result == {"provider": "doubao-seed-tts-2.0", "audio_url": f"https://audio.invalid/{i}.mp3",
                          "voice_direction": directions[-1]}
        assert speak(cid) == result
        assert calls[-1] == (f"zh_male_{speaker}_uranus_bigtts", "再见")
    with db.connect() as conn:
        assert [r[0] for r in conn.execute("SELECT status FROM telemetry_events WHERE kind='tts' ORDER BY created_at")] == (
            ["offline"] * 2 + ["ok", "cache_hit"] * 3)

    remaining = {
        XUSI: "zh_male_dayi_saturn_bigtts",
        GUHUAIJIN: "zh_male_m191_uranus_bigtts",
        XIEWUWANG: "zh_male_taocheng_uranus_bigtts",
        **FEMALE_SPEAKERS,
    }
    for cid, speaker in remaining.items():
        assert speak(cid)["voice_direction"] == directions[-1]
        assert calls[-1] == (speaker, "再见")
    assert len(set(directions)) == len(BUILTINS)
    for fields, speaker in [({"tags": ["女性"]}, "zh_female_vv_uranus_bigtts"),
                            ({"description": "She is a doctor."}, "zh_female_vv_uranus_bigtts"),
                            ({"description": "医生"}, "zh_male_dayi_saturn_bigtts")]:
        raw = json.dumps({"name": "洛川", "scenario": "海边", **fields})
        card = client.post("/api/characters/import", files={"file": ("card.json", raw)}).json()
        speak(card["id"], "好" * 501 + str(len(calls)))
        assert calls[-1] == (speaker, "好" * 500)
    assert len(calls) == len(BUILTINS) + 2  # Both female cards share the same speaker and normalized line.
    post(client, "/api/settings", clear_api_key=True)
    assert speak(LU) == offline


def test_tts_normalization_and_acting_cues():
    assert tts_service.prepare_spoken_text(' *“  等等\n  我....--- ”* ') == "等等 我……——"
    with pytest.raises(HTTPException) as exc:
        tts_service.prepare_spoken_text(' *“ ”* ')
    assert exc.value.status_code == 422 and exc.value.detail == "请输入要朗读的台词。"

    def direct(text="好", **kwargs):
        return tts_service.build_acting_direction({"id": LU}, text, **kwargs)

    neutral, rate, loud = direct()
    assert "磁性克制" in neutral and (rate, loud) == (-6, -3)
    assert direct(action_context=" ** ", mood="平静") == (neutral, rate, loud)
    assert direct(mood="眼眶红了")[1:] == (-11, -7)
    assert direct(mood="很温柔") == direct(mood="叹了口气")
    assert direct(mood="温柔")[1:] == (-10, -6)
    assert direct("快！", mood="警报")[1:] == (2, 1)
    assert direct(action_context="轻声冷笑", mood="警报")[1:] == (-12, -9)
    direction, rate, loud = direct("好？", action_context="*他  转身*，", mood="突然哽咽", stage=1)
    assert "贴合动作神态「他 转身」" in direction and "隐忍颤意" in direction
    assert "微妙动摇" in direction and "尾音自然微扬" in direction and "突然哽咽" not in direction
    assert (rate, loud) == (-12, -7)
    assert "尾音自然微扬" not in direct("好" * 28 + "?")[0]
    long_beat = direct("好……", action_context="轻" * 50, stage=2)[0]
    assert "「" + "轻" * 42 + "」" in long_beat and len(long_beat) <= 180


def test_expressive_tts_acting_director_and_context_caching(client, player, monkeypatch):
    calls = []

    def provider(request):
        calls.append(json.loads(request.content)["req_params"])
        return httpx.Response(200, json={"success": True, "data": {"audioUrl": f"https://audio.invalid/{len(calls)}.mp3"}})

    mock_gateway(monkeypatch, provider)
    post(client, "/api/settings", api_key="test", base_url=GATEWAY)
    line = dict(character_id=LU, text="过来。")
    whisper = post(client, "/api/tts", **line, action_context="他俯身贴近你的耳廓，呼吸灼热沙哑，压低嗓音耳语")
    confront = post(client, "/api/tts", **line, action_context="他冷笑一声，眼神寒光凛冽地拍案厉声质问!")
    assert len(calls) == 2 and whisper["voice_direction"] != confront["voice_direction"]
    assert "克制低语" in whisper["voice_direction"] and "冷冽锋利" in confront["voice_direction"]
    for field in ("speech_rate", "loudness_rate"):
        assert calls[0]["audio_params"][field] < calls[1]["audio_params"][field]

    post(client, "/api/tts", character_id=LU, text="还是说...你特意来听--今晚？")
    assert calls[-1]["text"] == "还是说……你特意来听——今晚？"
    assert calls[-1]["audio_params"]["speech_rate"] == -8
    pause = json.loads(calls[-1]["additions"])["context_texts"][0]
    assert "停顿处留出自然呼吸气口" in pause and "尾音自然微扬" not in pause

    sid = start(player, SHEN)["id"]
    line = dict(character_id=SHEN, session_id=sid, text="过来。",
                action_context="沈栖迟晃了晃红酒杯，漫不经心地轻笑了一声")
    before = balance(player)
    price = before["pricing"]["tts"]
    count = len(calls)
    first = post(player, "/api/tts", **line)
    assert "初遇的疏离" in first["voice_direction"] and "暧昧试探感" in first["voice_direction"]
    assert len(calls) == count + 1 and balance(player)["credits"] == before["credits"] - price
    initial = calls[-1]["audio_params"]
    with db.connect(write=True) as conn:
        conn.execute("UPDATE sessions SET current_mood='压低嗓音耳语' WHERE id=?", (sid,))
    assert post(player, "/api/tts", **line) == first
    assert len(calls) == count + 1 and balance(player)["credits"] == before["credits"] - price
    with db.connect(write=True) as conn:
        events = conn.execute("SELECT status FROM telemetry_events WHERE kind='tts' AND session_id=? ORDER BY rowid",
                              (sid,))
        assert [event[0] for event in events] == ["ok", "cache_hit"]
        conn.execute("UPDATE sessions SET affection=85 WHERE id=?", (sid,))
    intimate = post(player, "/api/tts", **line)
    assert "卸下心防" in intimate["voice_direction"] and intimate["audio_url"] != first["audio_url"]
    assert len(calls) == count + 2 and balance(player)["credits"] == before["credits"] - 2 * price
    for field in ("speech_rate", "loudness_rate"):
        assert calls[-1]["audio_params"][field] < initial[field]

    # Without an action, fall back to the session mood unless explicitly overridden.
    line["action_context"] = ""
    fallback = post(player, "/api/tts", **line, mood=" ")
    assert "克制低语" in fallback["voice_direction"]
    assert post(player, "/api/tts", **line, mood="轻声") == fallback
    assert "冷冽锋利" in post(player, "/api/tts", **line, mood="冷笑")["voice_direction"]
    assert len(calls) == count + 4


def test_tts_errors_are_not_cached(client, monkeypatch):
    post(client, "/api/settings", base_url=GATEWAY + "/v1", api_key="test")
    responses = iter([httpx.Response(503), httpx.Response(401),
                      httpx.Response(200, json={"success": True, "data": {"audioUrl": "file:///tmp/test"}})])
    mock_gateway(monkeypatch, lambda request: next(responses))
    for expected in [503, 502, 502]:
        assert client.post("/api/tts", json={"character_id": LU, "text": "再见"}).status_code == expected
    with db.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM telemetry_events WHERE kind='tts' AND status='error'").fetchone()[0] == 3


def test_gateway_polaroid_and_background(client, monkeypatch):
    post(client, "/api/settings", api_key="test", base_url=GATEWAY + "/v1")
    assert client.get("/api/health").json()["live_image_configured"]
    s = start(client, XIE)
    portrait = Path(__file__).resolve().parents[2] / "frontend" / "public" / f"{XIE}.webp"
    data = base64.b64encode(b"\x89PNGimage bytes").decode()

    def provider(request):
        assert str(request.url) == GATEWAY + "/v1beta/models/gemini-3.1-flash-image-preview:generateContent"
        assert request.headers["x-goog-api-key"] == "test" and "Authorization" not in request.headers
        body = json.loads(request.content)
        assert body["generationConfig"] == {"responseModalities": ["IMAGE"], "imageConfig": {"aspectRatio": "3:4"}}
        content, = body["contents"]
        assert content["role"] == "user"
        prompt, ref = content["parts"]
        assert prompt["text"].startswith("Keep the exact same character facial features")
        assert s["current_location"] in prompt["text"] and "3:4" in prompt["text"]
        assert ref["inlineData"]["mimeType"] == "image/webp"
        assert base64.b64decode(ref["inlineData"]["data"]) == portrait.read_bytes()
        parts = [{"text": "ignored"}, {"inlineData": {"mimeType": "image/png", "data": data}}]
        return httpx.Response(200, json={"candidates": [{"content": {"parts": parts}}]})

    mock_gateway(monkeypatch, provider)
    photo = post(client, path(s) + "/polaroid")
    assert re.fullmatch(r"/api/uploads/photo_[a-f0-9]{32}\.png", photo["image_url"])
    assert client.get(photo["image_url"]).content == base64.b64decode(data)
    assert client.get(path(s)).json()["active_bg_url"] == photo["image_url"]
    event, = client.get("/api/admin/sessions/" + s["id"]).json()["telemetry"]
    assert event["kind"] == "polaroid" and event["status"] == "ok"


@pytest.mark.parametrize("mime", ["image/jpeg", "image/png", "image/webp", None])
def test_gateway_avatar_and_image_key_override(client, monkeypatch, mime):
    raw = json.dumps({"name": "洛川"})
    cid = client.post("/api/characters/import", files={"file": ("card.json", raw)}).json()["id"]
    if mime:
        with db.connect(write=True) as conn:
            db.update(conn, "characters", cid, {"avatar_svg": f"data:{mime};base64,YWJj"})
    post(client, "/api/settings", base_url="https://other.invalid/v1", api_key="chat-only",
         image_base_url=GATEWAY + "/v1beta", image_api_key="image-only", image_model="gemini-custom")

    def provider(request):
        assert str(request.url) == GATEWAY + "/v1beta/models/gemini-custom:generateContent"
        assert request.headers["x-goog-api-key"] == "image-only"
        parts = json.loads(request.content)["contents"][0]["parts"]
        assert parts[1:] == ([{"inlineData": {"mimeType": mime, "data": "YWJj"}}] if mime else [])
        content = {"parts": [{"inlineData": {"data": base64.b64encode(b"\xff\xd8jpeg").decode()}}]}
        return httpx.Response(200, json={"candidates": [{"content": content}]})

    mock_gateway(monkeypatch, provider)
    s = start(client, cid)
    url = post(client, path(s) + "/polaroid")["image_url"]
    assert url.endswith(".jpg") and client.get(url).content == b"\xff\xd8jpeg"


def test_gateway_preserves_saved_key_scope(client):
    post(client, "/api/settings", base_url=GATEWAY + "/v1", api_key="chat-only")
    other = "https://different.invalid/yz/v1beta"
    assert client.post("/api/settings", json={"image_base_url": other}).status_code == 422
    post(client, "/api/settings", image_base_url=GATEWAY + "/v1beta")
    assert client.get("/api/health").json()["live_image_configured"]
    post(client, "/api/settings", image_base_url=other, image_api_key="other-images")
    assert client.post("/api/settings", json={"image_api_key": ""}).status_code == 422


def test_gateway_tts_lru(monkeypatch):
    calls = []

    def provider(request):
        calls.append(json.loads(request.content)["req_params"]["text"])
        return httpx.Response(200, json={"success": True, "code": 200,
                                         "data": {"audioUrl": "https://audio.invalid/voice.mp3"}})

    mock_gateway(monkeypatch, provider)
    cfg = config.Settings(base_url=GATEWAY + "/v1", api_key="test")

    async def play_lines():
        for i in [*range(256), 0, 256, 0, 1]:
            await tts_service.synthesize(cfg, {"id": LU}, str(i))

    asyncio.run(play_lines())
    assert len(calls) == 258 and calls[-2:] == ["256", "1"]


@pytest.mark.parametrize("settings,expected_root", [
    ({"image_base_url": GATEWAY + "/v1beta", "api_key": "test"}, GATEWAY),
    ({"image_model": "gemini-3.1-flash-image-preview", "image_api_key": "test"}, "https://chat.invalid/v1/yz"),
])
def test_gemini_routing_and_missing_image_fallback(client, monkeypatch, settings, expected_root):
    post(client, "/api/settings", base_url="https://chat.invalid/v1", **settings)
    calls = []

    def provider(request):
        calls.append(str(request.url))
        assert request.headers["x-goog-api-key"] == "test"
        return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": "no image"}]}}]})

    mock_gateway(monkeypatch, provider)
    photo = post(client, path(start(client)) + "/polaroid")
    assert calls == [expected_root + "/v1beta/models/gemini-3.1-flash-image-preview:generateContent"]
    assert photo["image_url"].startswith("data:image/svg+xml;base64,")


@pytest.fixture
def player(client):
    with TestClient(app) as other:
        user = post(other, "/api/auth/register", username="player", password="test-password")["user"]
        assert user["role"] == "user" and user["display_name"] == "player"
        yield other


def test_concurrent_registration_grants_one_admin():
    db.init_db()
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda name: auth.register(name, "test-password"), ["first", "second"]))
    assert sorted(user["role"] for _, user in results) == ["admin", "user"]


def test_auth_lifecycle():
    with TestClient(app) as c:
        assert c.get("/api/auth/me").json() == {"authenticated": False, "user": None, "has_any_users": False}
        creds = dict(username="Alice", password=" a b c ")
        for invalid in (dict(username="a!b"), dict(password="short"), dict(role="admin")):
            assert c.post("/api/auth/register", json=creds | invalid).status_code == 422
        result = c.post("/api/auth/register", json=creds | {"display_name": "  阿黎 "})
        cookie = result.headers["set-cookie"].lower()
        assert all(x in cookie for x in ("velvet_session=", "httponly", "samesite=lax", "max-age=2592000", "path=/"))
        token, user = result.json()["token"], result.json()["user"]
        assert user["role"] == "admin" and user["display_name"] == "阿黎"
        assert "password_hash" not in user
        assert c.get("/api/auth/me").json() == {"authenticated": True, "user": user, "has_any_users": True}
        assert c.get("/api/sessions", headers={"Authorization": "Bearer wrong"}).status_code == 401
        with db.connect() as conn:
            stored = db.get(conn, "users", user["id"])["password_hash"]
            assert re.fullmatch(r"scrypt\$[0-9a-f]{32}\$[0-9a-f]{64}", stored)
            assert auth.verify_password(creds["password"], stored)
            assert not auth.verify_password("wrong", "scrypt$malformed")
            assert conn.execute("SELECT token_hash FROM auth_sessions").fetchone()[0] == auth.token_digest(token)
        assert c.post("/api/auth/register", json=creds | {"username": "ALICE"}).status_code == 409
        assert c.post("/api/auth/login", json=creds | {"password": "a b c"}).status_code == 401
        assert post(c, "/api/auth/logout") == {"ok": True} and auth.COOKIE_NAME not in c.cookies
        assert c.get("/api/sessions", headers={"Authorization": "Bearer " + token}).status_code == 401
        res = post(c, "/api/auth/login", **(creds | {"username": "alice"}))
        assert res["user"]["last_active_at"] > user["last_active_at"]
        user["last_active_at"] = res["user"]["last_active_at"]
        assert res["user"] == user and res["token"] != token
        c.cookies.clear()
        c.headers["Authorization"] = "bEaReR " + res["token"]
        assert c.get("/api/auth/me").json()["user"] == user
        with db.connect(write=True) as conn:
            conn.execute("UPDATE auth_sessions SET expires_at=?", (db.now(),))
        assert c.get("/api/sessions").status_code == 401
        assert not c.get("/api/auth/me").json()["authenticated"]


def test_bearer_logout_only_revokes_current_session(client):
    with TestClient(app) as device:
        post(device, "/api/auth/login", username="admin", password="test-password")
        assert post(client, "/api/auth/logout") == {"ok": True}
        assert client.get("/api/sessions").status_code == 401
        assert device.get("/api/sessions").status_code == 200


def test_guest_boundaries(client):
    s = start(client)
    with TestClient(app) as guest:
        assert len(guest.get("/api/characters").json()) == len(BUILTINS)
        assert guest.get("/api/characters/" + LU).status_code == 200
        for url in ("/api/personas", "/api/sessions", "/api/bookmarks", path(s), path(s) + "/phone",
                    f"/api/characters/{LU}?session_id={s['id']}"):
            assert guest.get(url).status_code == 401
        for url in ("/api/settings", "/api/settings/test", "/api/sessions", "/api/personas",
                    "/api/tts", "/api/characters/compile", "/api/characters/import", path(s) + "/messages"):
            assert guest.post(url, json={}).status_code == 401
        for method in ("PUT", "DELETE"):
            url = "/api/bookmarks/" + LU
            assert guest.request(method, url).status_code == 401
            assert guest.options(url, headers={"Origin": "http://localhost:3000",
                                               "Access-Control-Request-Method": method}).status_code == 200


def test_admin_settings_are_private(client, player):
    saved = post(client, "/api/settings", api_key="sample-text-1234", image_api_key="sample-image-9876")
    assert saved["masked_api_key"] and saved["masked_image_api_key"]
    with TestClient(app) as guest:
        for viewer in (guest, player):
            public = viewer.get("/api/settings").json()
            assert public["has_api_key"] and public["has_image_api_key"]
            assert public["masked_api_key"] == public["masked_image_api_key"] == ""
    for url in ("/api/settings", "/api/settings/test"):
        assert player.post(url, json={"clear_api_key": True}).status_code == 403
    assert client.get("/api/settings").json() == saved


def test_private_characters_and_bookmarks(client, player):
    compiled = post(player, "/api/characters/compile", hook="海边的秘密")
    imported = player.post("/api/characters/import", files={"file": ("x.json", b'{"name":"private"}')}).json()
    for card in (compiled, imported):
        cid = card["id"]
        assert card["is_owner"] and not card["is_public"] and "owner_user_id" not in card
        assert player.get("/api/characters/" + cid).json()["is_owner"]
        assert client.get("/api/characters/" + cid).status_code == 404
        assert client.post("/api/sessions", json={"character_id": cid}).status_code == 404
        assert client.post("/api/tts", json={"character_id": cid, "text": "hello"}).status_code == 404
        assert client.put("/api/bookmarks/" + cid).status_code == 404
    assert len(client.get("/api/characters").json()) == len(BUILTINS)
    assert len(player.get("/api/characters").json()) == len(BUILTINS) + 2
    url = "/api/bookmarks/" + LU
    for _ in range(2):
        assert player.put(url).json() == {"character_ids": [LU]}
    assert client.get("/api/bookmarks").json() == {"character_ids": []}
    assert client.put(url).json() == {"character_ids": [LU]}
    assert player.delete(url).json() == {"character_ids": []}
    assert client.get("/api/bookmarks").json() == {"character_ids": [LU]}
    with db.connect(write=True) as conn:
        db.update(conn, "characters", cid, {"is_public": True})
    assert not client.get("/api/characters/" + cid).json()["is_owner"]
    assert client.put("/api/bookmarks/" + cid).json()["character_ids"] == [LU, cid]
    with db.connect(write=True) as conn:
        db.update(conn, "characters", cid, {"is_public": False})
    assert client.get("/api/bookmarks").json()["character_ids"] == [LU]
    with TestClient(app) as device:
        post(device, "/api/auth/login", username="admin", password="test-password")
        assert device.get("/api/bookmarks").json()["character_ids"] == [LU]


def test_per_user_personas_and_sessions(client, player):
    post(client, "/api/personas", name="old", is_default=True)
    admin_pid = post(client, "/api/personas", name="admin persona", is_default=True)["id"]
    assert start(player)["persona_id"] == "persona_default"
    player_pid = post(player, "/api/personas", name="player persona", is_default=True)["id"]
    for owner, pid, foreign in ((client, admin_pid, player_pid), (player, player_pid, admin_pid)):
        rows = owner.get("/api/personas").json()
        assert [r["id"] for r in rows if r["is_default"]] == [pid]
        assert all(r["id"] != foreign for r in rows)
        s = start(owner)
        assert s["persona_id"] == pid
        assert owner.patch(path(s), json={"persona_id": foreign}).status_code == 404
        assert owner.post("/api/sessions", json={"character_id": LU, "persona_id": foreign}).status_code == 404
    child = post(player, path(s) + "/what-if", premise="再见")
    assert child["user_id"] == s["user_id"] == player.get("/api/auth/me").json()["user"]["id"]
    assert len(client.get("/api/sessions?character_id=" + LU).json()) == 1
    assert len(player.get("/api/sessions").json()) == 3
    assert client.get(path(child)).status_code == 404
    assert client.get(f"/api/characters/{LU}?session_id={s['id']}").status_code == 404
    mid = s["messages"][0]["id"]
    for method, suffix, body in [
        ("GET", "", None), ("GET", "/phone", None), ("PATCH", "", {"limitless_mode": True}),
        ("POST", "/messages", {"content": "hello", "stream": True}),
        ("POST", f"/messages/{mid}/reroll", None), ("PATCH", f"/messages/{mid}", {"edited_content": "x"}),
        ("POST", "/inspiration", None), ("POST", "/polaroid", {}), ("POST", "/what-if", {"premise": "x"}),
    ]:
        assert client.request(method, path(s) + suffix, json=body).status_code == 404
    assert player.get(path(s)).json() == s


def test_upgrade_and_first_admin_claim():
    db.init_db()
    with db.connect(write=True) as conn:
        conn.executescript("""
            DROP INDEX user_default_persona;
            DROP INDEX idx_sessions_user;
            ALTER TABLE personas DROP COLUMN user_id;
            ALTER TABLE sessions DROP COLUMN user_id;
            ALTER TABLE characters DROP COLUMN owner_user_id;
            ALTER TABLE characters DROP COLUMN avatar_url;
            ALTER TABLE characters DROP COLUMN is_public;
            DROP TABLE auth_sessions;
            DROP TABLE user_bookmarks;
            DROP TABLE users;
            CREATE UNIQUE INDEX default_persona ON personas(is_default) WHERE is_default=1;
            UPDATE personas SET is_default=0;
            INSERT INTO personas (id,name,is_default) VALUES ('custom','旧身份',1);
        """)
        c = dict(BUILTINS[0][0], id="legacy", is_builtin=False)
        db.add_character(conn, c, [])
        db.insert(conn, "sessions", dict(state.initial(c), id="past", character_id="legacy",
                                         persona_id="custom", pinned_memories=[]))
    db.init_db()
    with TestClient(app) as first, TestClient(app) as second:
        assert first.get("/api/characters/legacy").status_code == 404
        admin = post(first, "/api/auth/register", username="first", password="test-password")["user"]
        assert admin["role"] == "admin"
        assert first.get("/api/characters/legacy").json()["is_owner"]
        assert first.get("/api/sessions/past").json()["user_id"] == admin["id"]
        assert start(first)["persona_id"] == "custom"
        db.init_db()
        post(second, "/api/auth/register", username="second", password="test-password")
        assert second.get("/api/sessions").json() == []
        assert second.get("/api/characters/legacy").status_code == 404
        assert {p["id"] for p in second.get("/api/personas").json()} == {"persona_default", "persona_traveler"}
        assert start(second)["persona_id"] == "persona_default"


def test_persisted_card_portrait(client, tmp_path):
    meta = PngImagePlugin.PngInfo()
    meta.add_text("chara", base64.b64encode(b'{"name":"private"}').decode(), zip=True)
    meta.add_text("comment", "private info")
    buf = io.BytesIO()
    Image.new("RGBA", (4, 6), (4, 3, 2, 1)).save(buf, format="PNG", pnginfo=meta)
    card = client.post("/api/characters/import", files={"file": ("card.PNG", buf.getvalue())}).json()
    url = card["avatar_url"]
    assert url == f"/api/uploads/{card['id']}.png"
    file = tmp_path / "uploads" / (card["id"] + ".png")
    with TestClient(app) as guest:
        assert guest.get("/api/characters/" + card["id"]).status_code == 404
        response = guest.get(url)
        assert response.content == file.read_bytes()
        assert response.headers["content-type"] == "image/png"
        assert response.headers["cache-control"] == "public, max-age=86400"
        assert response.headers["x-content-type-options"] == "nosniff"
        with Image.open(io.BytesIO(response.content)) as image:
            assert not image.text and image.getpixel((1, 2)) == (4, 3, 2, 1)
        assert polaroid_service.portrait(card) == {
            "mimeType": "image/png", "data": base64.b64encode(response.content).decode("ascii")}
        assert client.get("/api/characters/" + card["id"]).json()["avatar_url"] == url
        link = file.with_name(db.uid("card") + ".png")
        link.symlink_to(file)
        for name in (link.name, "card_bad.png", "game.db", db.uid("card") + ".png"):
            assert guest.get("/api/uploads/" + name).status_code == 404
            assert polaroid_service.portrait(dict(card, avatar_url="/api/uploads/" + name)) is None


def test_memory_editor_extraction_consolidation_and_ownership(client, player):
    s = start(client)
    url = path(s) + "/memory"
    assert s["memory_sheet"] == memory_service.empty_sheet() and s["memory_chunks_count"] == 0
    assert player.patch(url, json={"memory_sheet": {}}).status_code == 404
    assert player.post(url + "/consolidate").status_code == 404
    assert player.post(path(s) + "/proactive-check").status_code == 404
    patch = {"user_profile": [" 只喝清茶 ", "只喝清茶", ""], "key_events": [str(i) for i in range(14)],
             "open_threads": ["灯" * 210]}
    saved = client.patch(url, json={"memory_sheet": patch}).json()["memory_sheet"]
    assert saved["user_profile"] == ["只喝清茶"]
    assert saved["key_events"] == [str(i) for i in range(2, 14)]
    assert saved["open_threads"] == ["灯" * 200]
    assert client.patch(url, json={"memory_sheet": {"invented": []}}).status_code == 422
    r = turn(client, s, "我对花生过敏。去露台，脱下西装。答应我明天再来。")
    sheet = r["session"]["memory_sheet"]
    assert "我对花生过敏" in sheet["user_profile"] and "只喝清茶" in sheet["user_profile"]
    assert "揭开线索" in str(sheet["key_events"])
    assert all(t in str(sheet["items_and_places"]) for t in ("胃药", "白衬衫"))
    assert "场景转移至：露台" not in str(sheet["items_and_places"])
    assert "明天" in str(sheet["open_threads"])
    for _ in range(3):
        result = turn(client, s, "继续说")
    assert result["session"]["turn_count"] == 4
    assert client.get(path(s)).json()["memory_updated_turn"] == 4
    assert client.patch(url, json={"memory_sheet": {}}).json()["memory_sheet"] == memory_service.empty_sheet()
    merged = post(client, url + "/consolidate")
    assert "我对花生过敏" in merged["memory_sheet"]["user_profile"]
    game = Game.load(s["id"])
    prompt = build_prompt(game.character, game.persona, game.session, game.history, [], game.entries)
    assert all(k in prompt[0]["content"] for k in ("玩家画像", "关键事件时间线", "重要物件与场景", "未解约定与伏笔"))


def test_memory_archives_prompt_boundary_and_rewind(client):
    s = start(client)
    first = turn(client, s, "我喜欢紫藤花。")
    for n in range(10):
        turn(client, s, f"第{n}张纸条")
    assert client.get(path(s)).json()["memory_chunks_count"] == 0
    last = turn(client, s, "我最怕深海。")
    assert last["session"]["memory_chunks_count"] == 1
    game = Game.load(s["id"])
    pending, recalled = asyncio.run(memory_service.archive_and_retrieve_chunks(
        game.config, s["id"], game.history, "紫藤花"))
    assert not pending and len(recalled) == 1 and "紫藤花" in recalled[0]
    with db.connect() as conn:
        row = db.query(conn, "SELECT * FROM memory_chunks WHERE session_id=?", s["id"])[0]
        assert (row["start_seq"], row["end_seq"], row["embedding"]) == (2, 7, None)
    prompt = build_prompt(game.character, game.persona, game.session, game.history, [], game.entries,
                          recalled_chunks=recalled)
    assert "历史片段检索" in prompt[0]["content"] and recalled[0] in prompt[0]["content"]
    assert "紫藤花" not in str(prompt[1:])
    assert post(client, path(s) + "/memory/consolidate")["memory_chunks_count"] == 1
    child = post(client, path(s) + "/what-if", premise="再见紫藤花")
    assert child["memory_chunks_count"] == 1 and "我最怕深海" in child["memory_sheet"]["user_profile"]
    early = post(client, path(s) + "/what-if", premise="路上", upto_message_id=first["assistant_message"]["id"])
    assert early["memory_chunks_count"] == 0
    assert early["memory_sheet"]["user_profile"] == ["我喜欢紫藤花"]
    changed = client.patch(path(s) + "/messages/" + first["user_message"]["id"],
                           json={"edited_content": "我喜欢红梅。"}).json()["session"]
    assert changed["memory_chunks_count"] == 0
    assert "我喜欢红梅" in changed["memory_sheet"]["user_profile"]
    assert "紫藤花" not in str(changed["memory_sheet"])
    assert client.get(path(child)).json() == child


def test_vector_chunk_ranking_and_consolidator_fallback(client, monkeypatch):
    s = start(client)
    game = Game.load(s["id"])
    cfg = config.Settings(api_key="test")
    history = [dict(seq=i, role="user", active_index=0, variants=[{"content": word}])
               for i, word in enumerate(["开场"] + ["黎明前的时刻"]*6 + ["暮色"]*6 + ["最近"]*16, 1)]
    batches = []

    async def embed(cfg, texts):
        batches.append(texts)
        return [[1, 0], [0, 1], [1, 0]] if len(texts) == 3 else [[1, 0]]

    monkeypatch.setattr(memory_service, "embed_texts", embed)
    chunks, recall = asyncio.run(memory_service.archive_and_retrieve_chunks(cfg, s["id"], history, "天亮"))
    assert [c["end_seq"] for c in chunks] == [7, 13] and all(c["embedding_json"] for c in chunks)
    assert len(recall) == 1 and "黎明" in recall[0] and "最近" not in str(batches)
    with db.connect(write=True) as conn:
        for chunk in chunks:
            db.insert(conn, "memory_chunks", chunk)
    assert asyncio.run(memory_service.archive_and_retrieve_chunks(cfg, s["id"], history, "天亮")) == ([], recall)
    assert batches[-1] == ["天亮"]

    async def complete(router, instruction, data):
        assert data["current_sheet"]["user_profile"] == ["老朋友"] and router.session_id == s["id"]
        return dict(memory_service.empty_sheet(), user_profile=["老朋友", "看海"])

    sheet = dict(memory_service.empty_sheet(), user_profile=["老朋友"])
    args = (cfg, game.character, game.persona, s, game.history, sheet)
    monkeypatch.setattr(LLMRouter, "json_completion", complete)
    assert asyncio.run(memory_service.consolidate_sheet_llm(*args))["user_profile"] == ["老朋友", "看海"]

    async def timed_out(*args):
        raise asyncio.TimeoutError

    monkeypatch.setattr(LLMRouter, "json_completion", timed_out)
    assert asyncio.run(memory_service.consolidate_sheet_llm(*args)) == sheet


def test_lore_association_regex_ngram_and_lock(client):
    game = Game.load(start(client)["id"])
    text = "我一整天没吃，肚子又绞着疼。"
    hits = scan_lorebook(game.entries, text, 21)
    assert any("胃药" in hit["title"] for hit in hits)
    assert not any(lorebook.matches(k, text) for hit in hits for k in hit["keywords"])
    entry = dict(hits[0], keywords=["regex:^Hello"], min_affection=40)
    assert not scan_lorebook([entry], text, 39) and not scan_lorebook([entry], "hello", 39)
    assert scan_lorebook([entry], "hello", 40) == [entry]
    assert scan_lorebook([entry], "锡纸边角怕硌人", 40) == [entry]
    assert embedding_client.cosine_similarity([], []) == embedding_client.cosine_similarity([1], [1, 1]) == 0
    assert {"紫藤", "紫藤花", "rose"} <= embedding_client.char_ngrams("紫藤花！ ROSE")


@pytest.mark.parametrize("dashscope", [False, True])
def test_semantic_gateway_cache_content_hash_and_affection(client, monkeypatch, dashscope):
    game = Game.load(start(client)["id"])
    cfg = config.Settings(api_key="primary", base_url=GATEWAY, limitless_api_key="other")
    entries = [dict(e, min_affection=90 if i == 2 else 0) for i, e in enumerate(game.entries[:3])]
    query = "遥远星云的回声"
    batches = []

    def provider(request):
        assert str(request.url) == GATEWAY + "/embeddings" and request.headers["authorization"] == "Bearer primary"
        body = json.loads(request.content)
        assert body["model"] == "text-embedding-v4"
        texts = body["input"]
        batches.append(texts)
        assert texts[0] == query and entries[2]["title"] not in str(texts)
        rows = [{"text_index" if dashscope else "index": i,
                 "embedding": [0, 1] if entries[1]["title"] in doc else [1, 0]}
                for i, doc in reversed(list(enumerate(texts)))]
        return httpx.Response(200, json={"output": {"embeddings": rows}} if dashscope else {"data": rows})

    mock_gateway(monkeypatch, provider)
    for _ in range(2):
        assert asyncio.run(lorebook.scan_lorebook_hybrid(cfg, entries, query, 21)) == entries[:1]
    entries[0]["content"] += "新线索"
    assert asyncio.run(lorebook.scan_lorebook_hybrid(cfg, entries, query, 21)) == entries[:1]
    assert list(map(len, batches)) == [3, 1, 2]
    with db.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM lore_embeddings").fetchone()[0] == 2


@pytest.mark.parametrize("payload", [{"data": []}, {"data": [{"embedding": ["bad"]}]},
                                     {"output": {"embeddings": [{"embedding": []}]}}, None])
def test_invalid_embedding_response_is_optional(monkeypatch, payload):
    mock_gateway(monkeypatch, lambda request: httpx.Response(200 if payload else 503, json=payload))
    assert asyncio.run(embedding_client.embed_texts(config.Settings(api_key="test"), ["晚安"])) is None


@pytest.mark.parametrize("stream", [False, True])
def test_dual_gateway_filter_failover_and_explicit_mode(client, monkeypatch, stream):
    primary, external = "https://one.invalid/v1", "https://two.invalid/api/v1"
    post(client, "/api/settings", base_url=primary, api_key="first", limitless_base_url=external,
         limitless_api_key="second", rp_standard_model="shared", rp_limitless_model="shared")
    calls = []

    def provider(request):
        data = json.loads(request.content)
        if "response_format" in data:
            assert request.url.host == "two.invalid" and request.headers["authorization"] == "Bearer second"
            return httpx.Response(200, json={"choices": [{"message": {"content": "{}"}}]})
        calls.append((str(request.url), request.headers["authorization"], data["model"]))
        blocked = request.url.host == "one.invalid"
        choice = {"delta" if data["stream"] else "message": {"content": "" if blocked else "窗边有人。"},
                  "finish_reason": "content_filter" if blocked else "stop"}
        frame = {"choices": [choice]}
        if data["stream"]:
            return httpx.Response(200, text="data: " + json.dumps(frame) + "\n\ndata: [DONE]\n\n")
        return httpx.Response(200, json=frame)

    mock_gateway(monkeypatch, provider)
    s = start(client)
    response = client.post(path(s) + "/messages", json={"content": "你好", "stream": stream})
    result = read_sse(response)[-1][1] if stream else response.json()
    assert state.active(result["assistant_message"])["content"] == "窗边有人。"
    events = client.get("/api/admin/sessions/" + s["id"]).json()["telemetry"]
    assert [(e["provider_host"], e["status"]) for e in events if e["kind"] == "rp_turn"] == [
        ("one.invalid", "refusal_failover"), ("two.invalid", "ok")]
    client.patch(path(s), json={"limitless_mode": True})
    turn(client, s, "再说一次")
    assert calls == [(primary + "/chat/completions", "Bearer first", "shared")] + [
        (external + "/chat/completions", "Bearer second", "shared")] * 2
    post(client, "/api/settings", clear_limitless_api_key=True)
    assert client.post(path(s) + "/messages", json={"content": "早安"}).status_code == 422
    assert len(calls) == 3


def test_limitless_test_and_save_scope(client, player, monkeypatch):
    primary, external = "https://one.invalid/v1", "https://two.invalid/v1"
    saved = post(client, "/api/settings", base_url=primary, api_key="one-test", limitless_base_url=external,
                 limitless_api_key="two-test-1234", rp_limitless_model="other")
    assert saved["masked_limitless_api_key"] == "****1234" and "two-test" not in str(saved)
    assert player.get("/api/settings").json()["masked_limitless_api_key"] == ""
    assert client.post("/api/settings", json={"limitless_base_url": "file:///private"}).status_code == 422
    calls = []

    def provider(request):
        calls.append((str(request.url), request.headers["authorization"], json.loads(request.content)["model"]))
        return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}]})

    mock_gateway(monkeypatch, provider)
    url = "/api/settings/test"
    assert post(client, url, target="limitless", limitless_api_key="****1234")["ok"]
    assert not post(client, url, target="limitless", limitless_base_url=external + "/new")["ok"]
    assert not post(client, url, target="limitless", base_url=external, limitless_base_url="")["ok"]
    assert not post(client, url, target="limitless", clear_limitless_api_key=True)["ok"]
    assert post(client, url, target="limitless", limitless_base_url=primary + "/")["ok"]
    assert calls == [(external + "/chat/completions", "Bearer two-test-1234", "other"),
                     (primary + "/chat/completions", "Bearer one-test", "other")]
    assert client.get("/api/settings").json() == saved
    changed = post(client, "/api/settings", limitless_base_url=external + "/next", limitless_api_key="****1234")
    assert not changed["has_limitless_api_key"]
    assert resolve_channels(config.settings(), False) == [(primary, "one-test", saved["rp_standard_model"])]
    post(client, "/api/settings", limitless_api_key="temporary")
    assert not post(client, "/api/settings", limitless_base_url="")["has_limitless_api_key"]
    assert resolve_channels(config.settings(), True) == [(primary, "one-test", "other")]
    post(client, "/api/settings", limitless_api_key="custom")
    assert not post(client, "/api/settings", base_url=external)["has_limitless_api_key"]


def test_late_stream_filter_never_splices_other_gateway(monkeypatch):
    cfg = config.Settings(api_key="a", limitless_base_url="https://other.invalid", limitless_api_key="b")
    calls = []

    def provider(request):
        calls.append(request.url.host)
        frames = [{"delta": {"content": "窗外的风停了。" * 10}}, {"delta": {}, "finish_reason": "content_filter"}]
        return httpx.Response(200, text="".join("data: " + json.dumps({"choices": [f]}) + "\n\n" for f in frames))

    mock_gateway(monkeypatch, provider)

    async def read():
        from fastapi import HTTPException
        response = LLMRouter(cfg).generate([], "", [], stream=True)
        assert await anext(response)
        with pytest.raises(HTTPException) as err:
            await anext(response)
        assert err.value.status_code == 502

    asyncio.run(read())
    assert calls == ["api.openai.com"]


@pytest.mark.parametrize("cid", CAST)
def test_waiting_messages_phone_cap_replay_and_reset(client, cid):
    s = start(client, cid)
    endpoint = path(s) + "/proactive-check"
    assert client.post(endpoint).json()["reason"] == "no_prior_turns"
    assert client.post(endpoint, json={"simulate_minutes": -1}).status_code == 422
    played = turn(client, s, "早安")["session"]
    assert post(client, endpoint)["reason"] == "idle_too_short"
    first = post(client, endpoint, simulate_minutes=45)
    assert first["triggered"] and first["elapsed_label"] == "45 分钟后"
    v = state.active(first["message"])
    assert_prose(v["content"])
    assert s["current_location"] in v["content"] and s["character_name"].split()[0] in v["content"]
    assert v["state_delta"]["proactive"] and len(v["choices"]) == 3
    assert proactive_service.BEATS[cid][1] in v["content"]
    if cid in FEMALE_SPEAKERS:
        assert "她" in str(v["choices"]) and "他" not in str(v["choices"])
    assert first["session"]["tension"] == min(100, played["tension"] + 3)
    assert first["session"]["trust"] == played["trust"]
    assert post(client, endpoint)["reason"] == "idle_too_short"
    second = post(client, endpoint, simulate_minutes=180)
    assert second["elapsed_label"] == "3 小时后 · 夜色渐深"
    assert proactive_service.BEATS[cid][2] in state.active(second["message"])["content"]
    if cid in NEW_CAST:
        assert proactive_service.FOLLOWUP_ACTIONS[cid] in state.active(second["message"])["content"]
    waiting = second["session"]
    assert waiting["turn_count"] == 1 and waiting["trust"] == played["trust"] - 1
    assert waiting["affection"] == played["affection"] and waiting["proactive_count_since_reply"] == 2
    assert post(client, endpoint, simulate_minutes=720)["reason"] == "cooldown_max_unanswered"
    assert "刚刚存为草稿" in client.get(path(s) + "/phone").json()["unsent_drafts"][0]
    game = Game.load(s["id"])
    replayed = state.replay(game.character, game.history)
    for key in ("affection", "trust", "tension", "current_mood", "turn_count", "proactive_count_since_reply"):
        assert replayed[key] == waiting[key]
    assert "proactive" not in replayed and "elapsed_minutes" not in replayed
    rolled = post(client, path(s) + "/messages/" + first["message"]["id"] + "/reroll")
    assert state.active(rolled["message"])["state_delta"] == v["state_delta"]
    assert rolled["session"]["tension"] == waiting["tension"]
    fork = post(client, path(s) + "/what-if", premise="下雨了", upto_message_id=first["message"]["id"])
    assert fork["proactive_count_since_reply"] == 1 and fork["trust"] == played["trust"]
    reset = turn(client, s, "我在")["session"]
    assert not reset["proactive_count_since_reply"] and not reset["last_proactive_at"]
    assert "刚刚存为草稿" not in client.get(path(s) + "/phone").json()["unsent_drafts"][0]
    assert post(client, endpoint, simulate_minutes=720)["elapsed_label"] == "隔天清晨"


def test_real_idle_limitless_only_and_concurrent_check(client, monkeypatch):
    s = start(client)
    turn(client, s, "早安")
    post(client, "/api/settings", limitless_api_key="other", limitless_base_url="https://other.invalid")
    client.patch(path(s), json={"limitless_mode": True})
    with db.connect(write=True) as conn:
        anchor = datetime.fromisoformat(db.now()) - timedelta(days=2)
        db.update(conn, "sessions", s["id"], {"last_user_active_at": anchor.isoformat(), "tension": 100})
    attempts = []

    def provider(request):
        assert request.url.host == "other.invalid" and request.headers["authorization"] == "Bearer other"
        prompt = json.loads(request.content)["messages"][-1]["content"]
        attempts.append(prompt)
        if len(attempts) == 1:
            with db.connect(write=True) as conn:
                db.update(conn, "sessions", s["id"], {"updated_at": db.now()})
        content = '*抬头。*\n\n"还在吗？"<choices>["甲","乙","丙"]</choices>'
        return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})

    mock_gateway(monkeypatch, provider)
    url = path(s) + "/proactive-check"
    assert client.post(url, json={"reason_hint": "临时出差"}).status_code == 409
    assert len(client.get(path(s)).json()["messages"]) == 3
    result = client.post(url).json()
    assert result["triggered"] and "临时出差" in attempts[0]
    assert result["elapsed_label"] == "2 天后" and result["session"]["tension"] == 100
    assert state.active(result["message"])["choices"] == ["甲", "乙", "丙"]
    assert proactive_service.elapsed_label(90) == "2 小时后 · 夜色渐深"
    assert post(client, url)["reason"] == "idle_too_short"


def test_memory_upgrade_backfills_existing_session(client):
    s = start(client)
    turn(client, s, "之前的对话")
    with db.connect(write=True) as conn:
        conn.executescript("""
            DROP TABLE memory_chunks;
            DROP TABLE lore_embeddings;
            ALTER TABLE sessions DROP COLUMN memory_sheet_json;
            ALTER TABLE sessions DROP COLUMN memory_updated_turn;
            ALTER TABLE sessions DROP COLUMN last_user_active_at;
            ALTER TABLE sessions DROP COLUMN last_proactive_at;
            ALTER TABLE sessions DROP COLUMN proactive_count_since_reply;
        """)
    db.init_db()
    db.init_db()
    upgraded = client.get(path(s)).json()
    assert upgraded["memory_sheet"] == memory_service.empty_sheet()
    assert upgraded["memory_updated_turn"] == upgraded["memory_chunks_count"] == 0
    assert upgraded["proactive_count_since_reply"] == 0 and upgraded["turn_count"] == 1
    assert post(client, path(s) + "/proactive-check")["reason"] == "idle_too_short"
    assert turn(client, s, "我喜欢清茶")["session"]["memory_sheet"]["user_profile"] == ["我喜欢清茶"]


def test_chunk_write_rolls_back_with_stale_turn(client, monkeypatch):
    s = start(client)
    for i in range(11):
        turn(client, s, f"第{i}次相遇")
    original = client.get(path(s)).json()
    assert original["memory_chunks_count"] == 0

    async def concurrent(cfg, texts):
        assert "玩家" in texts[0] and texts[-1] == "重逢"
        with db.connect(write=True) as conn:
            db.update(conn, "sessions", s["id"], {"updated_at": db.now()})
        return None

    monkeypatch.setattr(memory_service, "embed_texts", concurrent)
    assert client.post(path(s) + "/messages", json={"content": "重逢"}).status_code == 409
    unchanged = client.get(path(s)).json()
    assert unchanged["messages"] == original["messages"]
    assert unchanged["memory_sheet"] == original["memory_sheet"] and unchanged["memory_chunks_count"] == 0


@pytest.mark.parametrize("model,raw,ext", [
    ("nano-banana-3", b"\xff\xd8jpeg", "jpg"),
    ("minimax-h3-image", b"RIFF1234WEBP", "webp"),
    ("nano-banana-2.1", b"<html>expired", None),
    ("nano-banana-2.1", b"\x89PNG" + bytes(16), None),
])
def test_tavern_photo_redirect_and_validation(monkeypatch, model, raw, ext):
    monkeypatch.setattr(polaroid_service, "MAX_PHOTO_BYTES", 16)
    cfg = config.Settings(image_base_url=TAVERN, image_api_key="pub-key", image_model=model)

    def provider(req):
        if req.method == "POST":
            payload = json.loads(req.content)
            assert payload["model"] == model and "images" not in payload
            return httpx.Response(200, json={"data": [{"url": "https://cdn.invalid/temp"}]})
        assert "authorization" not in req.headers
        if req.url.path == "/temp":
            return httpx.Response(302, headers={"location": "https://cdn.invalid/photo"})
        assert req.url.path == "/photo"
        return httpx.Response(200, content=raw)

    mock_gateway(monkeypatch, provider)
    url = asyncio.run(polaroid_service.cloud(cfg, "雨夜", dict(id="unknown")))
    if ext:
        assert url.endswith("." + ext) and (config.uploads_dir() / Path(url).name).read_bytes() == raw
    else:
        assert url is None and not config.uploads_dir().exists()


def test_photo_storage_validation_and_webp(client, monkeypatch):
    save = polaroid_service._save_photo
    for mime, payload in [("image/png", "!"), ("image/svg+xml", "YWJj"), ("image/webp", "UklGRg=="),
                          ("image/jpeg", "iVBORw==")]:
        assert save(mime, payload) is None
    assert not config.uploads_dir().exists()
    raw = b"RIFF1234WEBP" + bytes(100_000)
    post(client, "/api/settings", image_api_key="demo")
    mock_gateway(monkeypatch, lambda req: httpx.Response(200, json={
        "data": [{"b64_json": base64.b64encode(raw).decode()}]}))
    s = start(client)
    url = post(client, path(s) + "/polaroid")["image_url"]
    assert re.fullmatch(r"/api/uploads/photo_[a-f0-9]{32}\.webp", url)
    response = client.get(url)
    assert response.content == raw and response.headers["content-type"] == "image/webp"
    assert len(client.get(path(s)).content) < len(raw)
    assert client.get(url.replace("webp", "svg")).status_code == 404


def test_rewind_replay_and_delete_branch(client, player):
    s = start(client)
    url = path(s) + "/messages/"
    assert client.delete(url + s["messages"][0]["id"]).status_code == 422
    first = turn(client, s, "你好")
    second = turn(client, s, "去露台，脱下西装吧。我想和你去冰岛。")
    for _ in range(12):
        turn(client, s, "继续")
    assert client.get(path(s)).json()["memory_chunks_count"] > 0
    child = post(client, path(s) + "/what-if", premise="雨停了", upto_message_id=first["assistant_message"]["id"])
    assert child["turn_count"] == 1 and len(child["messages"]) == 5
    target = url + second["assistant_message"]["id"]
    assert player.delete(target).status_code == player.delete(path(s)).status_code == 404
    rewound = client.delete(target).json()
    for key in ("turn_count", "triggered_lore_ids", "affection", "current_location", "character_outfit", "trust"):
        assert rewound[key] == first["session"][key]
    assert len(rewound["messages"]) == 3 and rewound["memory_chunks_count"] == 0
    assert rewound["memory_updated_turn"] == 1 and "冰岛" not in str(rewound["memory_sheet"])
    assert client.delete(url + first["user_message"]["id"]).json()["turn_count"] == 0
    assert turn(client, s, "继续")["assistant_message"]["seq"] == 3
    assert client.delete(path(s)).json() == {"ok": True}
    assert client.get(path(s)).status_code == 404
    assert client.get(path(child)).json()["parent_session_id"] is None


def test_delete_character(client, player):
    assert client.delete("/api/characters/" + LU).status_code == 403
    card = client.post("/api/characters/import", files={"file": ("card.json", '{"name":"Joy"}')}).json()
    cid = card["id"]
    file = config.uploads_dir() / (cid + ".png")
    file.parent.mkdir(exist_ok=True)
    file.write_bytes(b"portrait")
    client.put("/api/bookmarks/" + cid)
    s = start(client, cid)
    turn(client, s, "你好")
    post(client, path(s) + "/polaroid")
    url = "/api/characters/" + cid
    assert player.delete(url).status_code == 403
    assert client.delete(url).json() == {"ok": True}
    assert not file.exists() and client.get(path(s)).status_code == client.get(url).status_code == 404
    assert cid not in client.get("/api/bookmarks").json()["character_ids"]


SEND_CODE = "/api/auth/email/send-code"
VERIFY = "/api/auth/email/verify-login"


def test_email_registration_verification_disabled_and_expiry(client):
    email = "Alice@example.org"
    creds = dict(username="alice", password="secret")
    assert client.post("/api/auth/register", json=dict(creds, email="bad")).status_code == 422
    user = post(client, "/api/auth/register", **creds, email=email)["user"]
    assert not user["email_verified"] and user["email"] == email.lower()
    assert client.post("/api/auth/register", json=dict(creds, username="bob", email=email.upper())).status_code == 409
    assert post(client, "/api/auth/login", username=email.upper(), password="secret")["user"]["id"] == user["id"]
    code = post(client, SEND_CODE, email=email)["dev_code"]
    result = post(client, VERIFY, email=email.lower(), code=code)
    assert result["user"]["id"] == user["id"] and result["user"]["email_verified"]
    assert client.post(VERIFY, json=dict(email=email, code=code)).status_code == 401
    with db.connect(write=True) as conn:
        db.update(conn, "users", user["id"], {"is_disabled": True})
        conn.execute("UPDATE email_codes SET created_at='2000-01-01T00:00:00+00:00'")
    assert client.get("/api/auth/me", headers={"Authorization": "Bearer " + result["token"]}).status_code == 403
    assert client.post("/api/auth/login", json=creds).status_code == 403
    code = post(client, SEND_CODE, email=email)["dev_code"]
    assert client.post(VERIFY, json=dict(email=email, code=code)).status_code == 403
    with db.connect(write=True) as conn:
        conn.execute("UPDATE email_codes SET expires_at='2000-01-01'")
    assert client.post(VERIFY, json=dict(email=email, code=code)).status_code == 401


def test_email_auto_register_rate_limit_and_remote_preview():
    with TestClient(app) as c:
        email = "a@example.org"
        sent = post(c, SEND_CODE, email=email)
        assert sent["expires_in"] == 600 and re.fullmatch("[0-9]{6}", sent["dev_code"])
        assert c.post(SEND_CODE, json={"email": email.upper()}).status_code == 429
        res = post(c, VERIFY, email=email, code=sent["dev_code"])
        assert res["user"]["role"] == "admin" and res["user"]["email_verified"]
        assert c.get("/api/auth/me").json()["user"] == res["user"]
        post(c, "/api/auth/logout")
        email = "other@example.org"
        code = post(c, SEND_CODE, email=email)["dev_code"]
        for _ in range(5):
            wrong = "000000" if code != "000000" else "111111"
            assert c.post(VERIFY, json=dict(email=email, code=wrong)).status_code == 401
        assert c.post(VERIFY, json=dict(email=email, code=code)).status_code == 429
        assert post(c, "https://public.invalid" + SEND_CODE, email="new@example.org")["dev_code"] is None


@pytest.mark.parametrize("port", [465, 587])
def test_smtp_secret_and_delivery(client, player, monkeypatch, port):
    saved = post(client, "/api/settings", smtp_host="mail.invalid", smtp_port=port,
                 smtp_user="sender@example.org", smtp_password="password-secret")
    assert "smtp_password" not in saved and saved["masked_smtp_password"] == "****cret"
    assert player.get("/api/settings").json()["masked_smtp_password"] == ""
    calls = []

    class Mail:
        def __init__(self, host, p, timeout, **kwargs):
            assert host == "mail.invalid" and timeout == 10 and p == port

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def starttls(self, **kwargs):
            calls.append("tls")

        def login(self, user, password):
            assert password == "password-secret"
            calls.append("login")

        def send_message(self, message, to_addrs):
            assert to_addrs == ["alice@example.org"]
            calls.append(re.search(r"\d{6}", message.get_body(("plain",)).get_content())[0])

    monkeypatch.setattr(auth.smtplib, "SMTP_SSL" if port == 465 else "SMTP", Mail)
    sent = post(client, SEND_CODE, email="alice@example.org")
    assert sent["delivery"] == "smtp" and sent["dev_code"] is None
    assert calls[:-1] == (["login"] if port == 465 else ["tls", "login"])
    with db.connect() as conn:
        row = conn.execute("SELECT * FROM email_codes").fetchone()
        assert row["code_preview"] is None and row["code_hash"] == auth.token_digest(row["email"] + ":" + calls[-1])
    assert not post(client, "/api/settings", smtp_host="other.invalid",
                    smtp_password=saved["masked_smtp_password"])["has_smtp_password"]


@pytest.mark.parametrize("change", ["next_turn", "manual_edit", "delete"])
def test_status_and_nonblocking_consolidation(client, monkeypatch, change):
    from app import main
    s = start(client)
    frames = read_sse(client.post(path(s) + "/messages", json=dict(content="去露台，我想去冰岛。", stream=True)))
    assert frames[-2][0] == "status" and "私密手记" in frames[-2][1]["label"]
    assert frames[-1][0] == "done"
    for _ in range(2):
        turn(client, s, "继续")
    gate = asyncio.Event()
    started = asyncio.Event()

    async def slow(*args):
        assert Game.load(s["id"]).session["turn_count"] == 4
        started.set()
        await asyncio.wait_for(gate.wait(), 3)
        return {**memory_service.empty_sheet(), "user_profile": ["stale"]}

    monkeypatch.setattr(memory_service, "consolidate_sheet_llm", slow)
    fourth = turn(client, s, "继续")
    assert fourth["session"]["turn_count"] == 4
    client.portal.call(asyncio.wait_for, started.wait(), 1)
    assert main._memory_tasks
    if change == "next_turn":
        turn(client, s, "第五轮")
    elif change == "manual_edit":
        patch = {"memory_sheet": {"user_profile": ["手动编辑"]}}
        assert client.patch(path(s) + "/memory", json=patch).status_code == 200
    else:
        assert client.delete(path(s)).status_code == 200

    async def release():
        gate.set()
        await asyncio.gather(*main._memory_tasks)

    client.portal.call(release)
    if change == "delete":
        assert client.get(path(s)).status_code == 404
        return
    saved = client.get(path(s)).json()
    assert "stale" not in str(saved["memory_sheet"])
    if change == "manual_edit":
        assert saved["memory_sheet"]["user_profile"] == ["手动编辑"]
    else:
        assert saved["turn_count"] == 5


def test_user_upgrade_pragmas_and_activity(client):
    with db.connect(write=True) as conn:
        conn.executescript("""
            DROP INDEX idx_users_email;
            DROP TABLE email_codes;
            ALTER TABLE users DROP COLUMN email;
            ALTER TABLE users DROP COLUMN email_verified;
            ALTER TABLE users DROP COLUMN is_disabled;
            ALTER TABLE users DROP COLUMN last_active_at;
        """)
    db.init_db()
    db.init_db()
    with db.connect() as conn:
        for pragma, expected in (("journal_mode", "wal"), ("busy_timeout", 5000),
                                 ("synchronous", 1), ("temp_store", 2)):
            assert conn.execute(f"PRAGMA {pragma}").fetchone()[0] == expected
        assert conn.execute("SELECT 1 FROM sqlite_master WHERE name='idx_users_email'").fetchone()
    user = client.get("/api/auth/me").json()["user"]
    assert user["email"] is None and not user["email_verified"] and not user["is_disabled"]
    assert user["last_active_at"] is None
    result = turn(client, start(client), "你好")
    assert client.get("/api/auth/me").json()["user"]["last_active_at"] == result["session"]["last_user_active_at"]


def test_smtp_failure_does_not_expose_code(client, monkeypatch):
    post(client, "/api/settings", smtp_host="mail.invalid", smtp_user="user", smtp_password="secret")

    def failed(*args):
        raise auth.smtplib.SMTPException("secret")

    monkeypatch.setattr(auth, "_send_smtp", failed)
    res = client.post(SEND_CODE, json={"email": "test@example.org"})
    assert res.status_code == 502 and "secret" not in res.text
    with db.connect() as conn:
        assert not conn.execute("SELECT 1 FROM email_codes").fetchone()


def test_preview_rejects_remote_peer_or_origin(client, monkeypatch):
    monkeypatch.delenv("TIPSY_DEV_SHOW_CODE", raising=False)
    with TestClient(app, base_url="http://localhost", client=("192.0.2.10", 50000)) as remote:
        assert post(remote, SEND_CODE, email="guest@example.org")["dev_code"] is None
        monkeypatch.setenv("TIPSY_DEV_SHOW_CODE", "1")
        assert post(remote, SEND_CODE, email="dev@example.org")["dev_code"]
        monkeypatch.delenv("TIPSY_DEV_SHOW_CODE")
    with TestClient(app) as guest:
        guest.headers["Origin"] = "https://public.invalid"
        assert post(guest, SEND_CODE, email="cross@example.org")["dev_code"] is None


ADMIN = "/api/admin"


def test_admin_guards_and_revocation(client, player):
    uid = player.get("/api/auth/me").json()["user"]["id"]
    admin_id = client.get("/api/auth/me").json()["user"]["id"]
    with TestClient(app) as guest:
        for caller, status in ((guest, 401), (player, 403)):
            for url in ("/overview", "/users", "/sessions", "/sessions/unknown", "/characters/stats"):
                assert caller.get(ADMIN + url).status_code == status
            assert caller.patch(ADMIN + "/users/" + uid, json={"role": "admin"}).status_code == status
            assert caller.patch(ADMIN + "/characters/" + LU, json={"is_public": True}).status_code == status
    for patch in ({"is_disabled": True}, {"role": "user"}):
        assert client.patch(ADMIN + "/users/" + admin_id, json=patch).status_code == 422
    url = ADMIN + "/users/" + uid
    assert client.patch(url, json={"role": "admin"}).json()["role"] == "admin"
    assert player.get(ADMIN + "/users").status_code == 200
    assert client.patch(url, json={"role": "user"}).json()["role"] == "user"
    assert player.get(ADMIN + "/users").status_code == 403
    assert client.patch(url, json={"is_disabled": True}).json()["is_disabled"]
    assert player.get("/api/sessions").status_code == 401
    creds = dict(username="player", password="test-password")
    assert player.post("/api/auth/login", json=creds).status_code == 403
    assert client.get(ADMIN + "/users?role=disabled&q=PLAY").json()[0]["id"] == uid
    assert not client.patch(url, json={"is_disabled": False}).json()["is_disabled"]
    assert player.get("/api/sessions").status_code == 401
    post(player, "/api/auth/login", **creds)
    assert player.get("/api/sessions").status_code == 200
    assert client.patch(url + "x", json={"role": "admin"}).status_code == 404


def test_admin_xray_and_funnel(client, player):
    start(client)
    s = start(player)
    sid = s["id"]
    result = turn(player, s, "胃药")
    msg = result["assistant_message"]
    endpoint = path(s) + "/messages/" + msg["id"]
    post(player, endpoint + "/reroll")
    player.patch(endpoint, json={"edited_content": '他说 "SnowFall" 在这里'})
    player.patch(endpoint, json={"active_index": 0})
    post(player, path(s) + "/polaroid")
    post(player, "/api/tts", character_id=LU, text="hello", session_id=sid)
    assert client.post("/api/tts", json=dict(character_id=LU, text="hi", session_id=sid)).status_code == 404
    assert client.get(path(s)).status_code == 404

    def snapshot():
        with db.connect() as conn:
            return [db.query(conn, f"SELECT * FROM {table} ORDER BY rowid") for table in ("users", "sessions", "messages")]

    before = snapshot()
    users = client.get(ADMIN + "/users?sort=turns").json()
    assert users[0]["username"] == "player" and users[0]["total_turns"] == 1
    assert users[0]["favorite_character_name"] == "陆沉舟" and "password_hash" not in users[0]
    params = dict(user_id=users[0]["id"], q='"snowfall"', character_id=LU,
                  stage=result["session"]["stage"], limitless="false")
    url = ADMIN + "/sessions"
    data = client.get(url, params=params).json()
    assert data["total"] == 1 and data["items"][0]["matched_excerpt"] == '他说 "SnowFall" 在这里'
    for changes in (dict(limitless="true"), dict(character_id=KAEL), dict(offset=1), dict(q="absent-phrase")):
        assert not client.get(url, params=params | changes).json()["items"]
    res = client.get(url + "/" + sid)
    assert "no-store" in res.headers["cache-control"] and "password_hash" not in res.text
    detail = res.json()
    assert detail["owner"]["id"] == users[0]["id"]
    assert detail["messages"][-1]["active_index"] == 0 and len(detail["messages"][-1]["variants"]) == 3
    assert detail["messages"][-1]["variants"][0]["content"] == msg["variants"][0]["content"]
    assert len(detail["session"]["memory_sheet"]) == 4 and detail["moments"]
    assert {e["is_unlocked"] for e in detail["character"]["lorebook"]} == {False, True}
    events = detail["telemetry"]
    assert [e["kind"] for e in events] == ["rp_turn", "reroll", "polaroid", "tts"]
    assert all(e["user_id"] == users[0]["id"] and e["status"] == "offline" for e in events)
    assert events[0]["prompt_tokens"] > 0 and events[0]["completion_tokens"] > 0
    assert before == snapshot()
    stats = next(c for c in client.get(ADMIN + "/characters/stats").json() if c["id"] == LU)
    assert stats["session_count"] == stats["unique_users"] == 2
    assert stats["reroll_rate"] == 100 and stats["extra_swipes"] == 2
    assert any(e["unlock_rate"] == 50 for e in stats["lore_stats"])
    dashboard = client.get(ADMIN + "/overview?days=0").json()
    assert len(dashboard["daily_series"]) == 1 and dashboard["kpis"]["calls_window"] == 4
    assert sum(stage["count"] for stage in dashboard["stage_funnel"]) == 2
    assert dashboard["kpis"]["total_tokens_window"] > 0
    assert len(client.get(ADMIN + "/overview?days=999").json()["daily_series"]) == 90


def test_admin_character_promotion(client, player):
    cid = post(player, "/api/characters/compile", hook="海边的秘密")["id"]
    url = ADMIN + "/characters/"
    assert client.patch(url + LU, json={"is_public": False}).status_code == 422
    for public in (True, False):
        data = client.patch(url + cid, json={"is_public": public}).json()
        assert data["is_public"] is public and len(data["lore_stats"]) == 8
        assert client.get("/api/characters/" + cid).status_code == (200 if public else 404)


def test_admin_billing_usage_and_scrubbing(client, monkeypatch):
    from app.services import telemetry_service as telemetry
    cfg = config.Settings(api_key="secret1", image_api_key="secret2", smtp_password="secret3",
                          limitless_api_key="secret4", base_url=GATEWAY + "/v1")
    telemetry.record_event(cfg, kind="utility", provider_url="https://user:secret1@example.org/a?key=secret4",
                           model="test", status="error", user_id="missing",
                           error_detail="secret1 secret2 secret3 secret4" + "x" * 300)
    assert telemetry.estimate_tokens("") == 0 and telemetry.estimate_tokens(["中文", "abcd"]) == 3
    def provider(request):
        if request.method == "GET":
            assert str(request.url) == GATEWAY + "/v1/billing/apikey"
            assert request.headers["authorization"] == "Bearer secret1"
            return httpx.Response(200, json={"data": {"budgetLimit": "50", "budgetUsed": 9, "budgetRemaining": 41}})
        if request.url.path.endswith("/embeddings"):
            return httpx.Response(200, json={"data": [{"embedding": [1, 2]}]})
        return httpx.Response(200, json=dict(choices=[dict(message=dict(content='{"ok":true}'))],
                                              usage=dict(prompt_tokens=501, completion_tokens=78)))
    mock_gateway(monkeypatch, provider)
    monkeypatch.setattr(config, "settings", lambda: cfg)
    asyncio.run(LLMRouter(cfg).json_completion("question", {}))
    asyncio.run(embedding_client.embed_texts(cfg, ["中文"]))
    data = client.get(ADMIN + "/overview").json()
    assert data["billing"]["budget_remaining"] == 41
    alert = data["recent_alerts"][0]
    assert alert["provider_host"] == "example.org" and alert["user_id"] is None
    assert len(alert["error_detail"]) == 240 and "secret" not in alert["error_detail"]
    assert data["kpis"]["total_tokens_window"] == 580
    assert data["kpis"]["error_count_window"] == 1
    monkeypatch.setattr(db, "insert", lambda *args: 1/0)
    telemetry.record_event(cfg, kind="utility", provider_url="local", model="test", status="ok")


def test_admin_retention_email_and_proactive(client, player):
    s = start(player)
    uid = s["user_id"]
    email = "cohort@example.org"
    turn(player, s, "下雨了")
    post(player, path(s) + "/proactive-check", simulate_minutes=45)
    now = datetime.fromisoformat(db.now())
    with db.connect(write=True) as conn:
        db.update(conn, "users", uid, dict(email=email, created_at=(now - timedelta(days=2)).isoformat()))
        conn.execute("UPDATE messages SET created_at=? WHERE session_id=? AND role='user'",
                     ((now - timedelta(days=1)).isoformat(), s["id"]))
    url = ADMIN + "/users/" + uid
    assert client.patch(url, json={"email_verified": True}).json()["email_verified"]
    post(player, SEND_CODE, email=email)
    report = client.get(ADMIN + "/overview").json()
    assert report["retention"][0] == dict(day=1, eligible=1, retained=1, rate=100)
    assert report["kpis"]["proactive_messages_sent"] == 1
    assert report["daily_series"][-2]["active_users"] == 1
    assert report["pending_email_codes"][0]["email"] == email
    assert client.get(ADMIN + "/sessions?q=COHORT").json()["total"] == 1
    event = client.get(ADMIN + "/sessions/" + s["id"]).json()["telemetry"][-1]
    assert event["kind"] == "proactive" and event["user_id"] == uid
    with db.connect(write=True) as conn:
        conn.execute("UPDATE email_codes SET used_at=?", (db.now(),))
    assert not client.get(ADMIN + "/overview").json()["pending_email_codes"]


MP4 = b"\x00\x00\x00\x18ftypisom" + bytes(64)


def wait_video(client, endpoint, cover=False):
    for _ in range(150):
        data = client.get(endpoint).json()
        status = data["cover_video_status"] if cover else data["moment"]["video_status"]
        if status != "running":
            return data
        time.sleep(.01)
    pytest.fail("Background video job did not finish")


@pytest.mark.parametrize("image_result,video_model", [
    ("b64_json", "gk-video-3.5"), ("url", "minimax-h3"), ("url", "grok-video-3.5"),
])
def test_tavern_public_polaroid_and_video_lifecycle(client, player, monkeypatch, image_result, video_model):
    s = start(player)
    post(client, "/api/settings", network_mode="public", public_base_url=TAVERN, public_api_key="pub-key",
         public_video_model=video_model, base_url=INTRANET, api_key="intra-key",
         image_base_url=INTRANET, image_api_key="image-test", image_model=polaroid_service.GEMINI_MODEL)
    health = client.get("/api/health").json()
    assert health["live_llm_configured"] and health["live_image_configured"] and health["live_video_configured"]
    portrait = (polaroid_service.PORTRAITS / f"{LU}.webp").read_bytes()
    buf = io.BytesIO()
    Image.new("RGB", (30, 40), "blue").save(buf, format="PNG")
    png = buf.getvalue()
    photo_url = "https://cdn.invalid/temp.png?expires=1"
    video_url = "https://cdn.invalid/clip.mp4?expires=1"
    minimax = video_model == "minimax-h3"
    polls = []

    def provider(req):
        url = str(req.url)
        if url in (photo_url, video_url):
            assert req.method == "GET" and "authorization" not in req.headers
            return httpx.Response(200, content=png if url == photo_url else MP4)
        assert req.headers["authorization"] == "Bearer pub-key"
        if req.method == "GET":
            assert url == TAVERN + "/videos/job%2F42"
            polls.append(url)
            if len(polls) == 1:
                return httpx.Response(200, json=dict(status="queued"))
            result = dict(status="completed", url=video_url)
            return httpx.Response(200, json=dict(data=result) if minimax else result)
        assert req.method == "POST"
        body = json.loads(req.content)
        if url == TAVERN + "/images/generations":
            assert req.extensions["timeout"]["read"] == 195
            assert body["model"] == "nano-banana-2.1" and body["aspect_ratio"] == "3:4"
            assert body["image_size"] == "1K" and body["response_format"] == "b64_json" and body["n"] == 1
            assert body["prompt"].startswith("Keep the exact same character facial features")
            assert s["current_location"] in body["prompt"] and "Analog instant film" in body["prompt"]
            assert body["images"] == ["data:image/webp;base64," + base64.b64encode(portrait).decode()]
            value = photo_url if image_result == "url" else base64.b64encode(png).decode()
            return httpx.Response(200, json={"data": [{image_result: value}]})
        assert url == TAVERN + "/videos" and req.extensions["timeout"]["read"] == 45
        assert body["seconds"] == "5" and body["prompt"]
        frame, = body["images"]
        assert frame.startswith("data:image/jpeg;base64,")
        with Image.open(io.BytesIO(base64.b64decode(frame.split(",")[1]))) as image:
            assert image.format == "JPEG" and image.size == (30, 40)
        if minimax:
            assert body["model"] == "minimax-h3" and body["mode"] == "shouweizhen"
            assert (body["resolution"], body["aspect_ratio"]) == ("768P", "9:16")
            return httpx.Response(200, json=dict(data=dict(id="job/42")))
        assert body["model"] == "gk-video-3.5" and "mode" not in body
        assert (body["resolution"], body["aspect_ratio"]) == ("720p", "2:3")
        return httpx.Response(200, json=dict(id="job/42"))

    mock_gateway(monkeypatch, provider)
    monkeypatch.setattr(video_service, "POLL_INTERVAL_SECONDS", .001)
    photo = post(player, path(s) + "/polaroid")["image_url"]
    assert re.fullmatch(r"/api/uploads/photo_[a-f0-9]{32}\.png", photo)
    assert player.get(photo).content == png
    m = post(player, path(s) + "/video")
    assert m["video_status"] == "running" and m["video_task_id"] == "job/42"
    done = wait_video(player, path(s) + "/moments/" + m["id"])
    url = done["moment"]["video_url"]
    assert len(polls) == 2 and done["moment"]["video_status"] == "ready"
    assert re.fullmatch(r"/api/uploads/video_[a-f0-9]{32}\.mp4", url)
    assert done["active_video_url"] == url and player.get(url).content == MP4


@pytest.mark.parametrize("failure", ["failed", "missing_id", "missing_url", "no_frame", "bad_download"])
def test_tavern_video_failure_refund(client, player, monkeypatch, failure):
    s = start(player)
    post(client, "/api/settings", network_mode="public", public_api_key="pub-key",
         public_video_model="minimax-h3" if failure == "failed" else "gk-video-3.5")
    monkeypatch.setattr(video_service, "POLL_INTERVAL_SECONDS", .001)
    if failure == "no_frame":
        monkeypatch.setattr(video_service, "frame_data_uri", lambda *_: None)

    def provider(req):
        if req.method == "POST":
            return httpx.Response(200, json=dict(id=" " if failure == "missing_id" else "job"))
        if failure == "failed":
            return httpx.Response(200, json=dict(status="failed", error=dict(message="生成失败 pub-key")))
        if req.url.host == "cdn.invalid":
            return httpx.Response(200, content=b"invalid")
        url = "https://cdn.invalid/video" if failure == "bad_download" else ""
        return httpx.Response(200, json=dict(status="completed", video_url=url))

    mock_gateway(monkeypatch, provider)
    response = player.post(path(s) + "/video")
    if failure in ("missing_id", "no_frame"):
        assert response.status_code == (422 if failure == "no_frame" else 502)
    else:
        assert response.status_code == 200
        done = wait_video(player, path(s) + "/moments/" + response.json()["id"])
        assert done["moment"]["video_status"] == "failed" and done["active_video_url"] is None
        if failure == "failed":
            assert done["moment"]["video_error"] == "生成失败 ****"
    assert [entry["delta"] for entry in balance(player)["ledger"]] == [20, -20, 80]


def test_video_reference_frame(client):
    c = dict(id="unknown")
    assert video_service.frame_data_uri(c, "data:image/svg+xml;base64,PHN2Zy8+") is None
    assert video_service.frame_data_uri(c, "data:image/png;base64,broken") is None
    buf = io.BytesIO()
    Image.new("RGBA", (1600, 800), "blue").save(buf, format="PNG")
    payload = base64.b64encode(buf.getvalue()).decode()
    local = polaroid_service._save_photo("image/png", payload)
    for source in (local, "data:image/png;base64," + payload):
        uri, mime = video_service.frame_data_uri(c, source)
        assert mime == "image/jpeg" and uri.startswith("data:image/jpeg;base64,")
        with Image.open(io.BytesIO(base64.b64decode(uri.split(",")[1]))) as frame:
            assert frame.size == (720, 360) and frame.mode == "RGB" and frame.format == "JPEG"


def test_video_unified_live_photo_and_concurrent_chat(client, player, monkeypatch):
    s, other = start(client), start(client)
    m = post(client, path(s) + "/polaroid")
    endpoint = path(s) + "/moments/" + m["id"]
    assert client.post(endpoint + "/video").status_code == 422
    assert player.get(endpoint).status_code == player.post(endpoint + "/video").status_code == 404
    wrong = path(other) + "/moments/" + m["id"]
    assert client.get(wrong).status_code == client.post(wrong + "/video").status_code == 404
    settings = post(client, "/api/settings", image_base_url=GATEWAY, image_api_key="video-secret")
    assert settings["video_model"] == "doubao-seedance-2-5" and settings["video_audio"]
    assert client.get("/api/health").json()["live_video_configured"]
    submissions, release = [], Event()

    def provider(req):
        if req.url.host == "cdn.invalid":
            assert "authorization" not in req.headers
            return httpx.Response(200, content=MP4)
        assert req.headers["authorization"] == "Bearer video-secret"
        body = json.loads(req.content)
        if req.url.path == "/yz/v1/videos/generations":
            submissions.append(body)
            return httpx.Response(200, json=dict(success=True, data=dict(taskId="seed")))
        assert req.url.path == "/yz/v1/videos/tasks/query" and body == {"taskId": "seed"}
        data = dict(status="RUNNING")
        if release.is_set():
            data = dict(status="SUCCESS", videos=[dict(url="https://cdn.invalid/file?expires=1")],
                        usage=dict(totalTokens=1100))
        return httpx.Response(200, json=dict(success=True, data=data))

    mock_gateway(monkeypatch, provider)
    monkeypatch.setattr(video_service, "POLL_INTERVAL_SECONDS", .01)
    monkeypatch.setattr(video_service, "MAX_POLLS", 500)
    running = post(client, endpoint + "/video", custom_note="看向窗外")
    assert running["video_status"] == "running" and running["video_task_id"] == "seed"
    assert post(client, endpoint + "/video") == running
    payload, = submissions
    assert payload["model"] == settings["video_model"] and payload["durationSeconds"] == 5
    assert payload["generationMode"] == "image_to_video" and payload["resolution"] == "720p"
    assert payload["aspectRatio"] == "adaptive" and payload["generateAudio"] and not payload["watermark"]
    assert payload["prompt"].endswith("看向窗外") and s["current_location"] in payload["prompt"]
    ref, = payload["materialList"]
    assert ref["role"] == "first_frame" and ref["value"].startswith("data:image/jpeg;base64,")
    assert turn(client, s, "在看什么？")["session"]["turn_count"] == 1
    branch = post(client, path(s) + "/what-if", premise="今晚没有下雨")
    assert branch["moments"][0]["video_status"] is None
    before = Game.load(s["id"])
    assert client.get(endpoint).json()["moment"]["video_status"] == "running"
    release.set()
    done = wait_video(client, endpoint)
    url = done["moment"]["video_url"]
    assert done["moment"]["video_status"] == "ready" and url == done["active_video_url"]
    assert re.fullmatch(r"/api/uploads/video_[a-f0-9]{32}\.mp4", url)
    with db.connect(write=True) as conn:
        before.check_version(conn)
        before.save_state(conn)
    assert client.get(path(s)).json()["active_video_url"] == url
    assert (config.uploads_dir() / Path(url).name).read_bytes() == MP4
    assert client.get(url).headers["content-type"] == "video/mp4"
    partial = client.get(url, headers={"Range": "bytes=4-7"})
    assert partial.status_code == 206 and partial.content == b"ftyp"
    assert client.patch(path(other), json=dict(active_video_url=url)).status_code == 422
    assert client.patch(path(s), json=dict(active_video_url="https://cdn.invalid/file")).status_code == 422
    for clear in ("", None):
        assert client.patch(path(s), json=dict(active_video_url=clear)).json()["active_video_url"] is None
        assert client.patch(path(s), json=dict(active_video_url=url)).json()["active_video_url"] == url
    branch = post(client, path(s) + "/what-if", premise="时间静止了")
    assert branch["moments"][0]["video_url"] == branch["active_video_url"] == url
    data = client.get("/api/admin/sessions/" + s["id"]).json()
    assert data["moments"][0]["video_url"] == url
    event, = [e for e in data["telemetry"] if e["kind"] == "video" and e["status"] == "ok"]
    assert event["completion_tokens"] == 1100 and event["prompt_tokens"] > 0
    assert event["provider_host"] == "gateway.invalid" and event["character_id"] == LU


def test_video_happywan_scene_and_cover(client, player, monkeypatch):
    s = start(client)
    card = post(player, "/api/characters/compile", hook="海边的秘密")
    post(client, "/api/settings", base_url=GATEWAY + "/v1", api_key="primary", video_model="happywan-prime",
         video_audio=False)
    submitted = []

    def provider(req):
        if req.url.host == "cdn.invalid":
            return httpx.Response(200, headers={"content-type": "video/mp4"}, content=MP4)
        assert req.headers["authorization"] == "Bearer primary"
        if req.url.path == "/yz/v1/billing/apikey":
            return httpx.Response(503)
        if req.method == "POST":
            assert req.url.path == "/yz/api/v1/services/aigc/video-generation/video-synthesis"
            assert req.headers["X-DashScope-Async"] == "enable"
            submitted.append(json.loads(req.content))
            output = dict(task_id=f"wan{len(submitted)}")
        else:
            assert req.url.path == f"/yz/api/v1/tasks/wan{len(submitted)}"
            output = dict(task_status="SUCCEEDED", video_url="https://cdn.invalid/file")
        return httpx.Response(200, json=dict(output=output))

    mock_gateway(monkeypatch, provider)
    monkeypatch.setattr(video_service, "POLL_INTERVAL_SECONDS", .01)
    m = post(client, path(s) + "/video")
    assert m["video_status"] == "running" and m["image_url"] == f"/{LU}.webp"
    assert wait_video(client, path(s) + "/moments/" + m["id"])["active_video_url"]
    assert submitted[0]["input"]["media"][0]["type"] == "first_frame"
    assert submitted[0]["parameters"] == dict(reference_task_type="auto", resolution="720P", ratio="adaptive",
                                              duration=5, audio=False, watermark=False)
    assert player.post(f"/api/characters/{LU}/cover-video").status_code == 403
    for viewer, cid in ((client, LU), (player, card["id"])):
        endpoint = f"/api/characters/{cid}"
        assert post(viewer, endpoint + "/cover-video")["cover_video_status"] == "running"
        result = wait_video(viewer, endpoint, cover=True)
        assert result["cover_video_status"] == "ready" and viewer.get(result["cover_video_url"]).content == MP4
        assert "动态立绘" in submitted[-1]["input"]["prompt"]
    cover = client.get("/api/characters").json()[0]["cover_video_url"]
    assert client.patch(path(s), json=dict(active_video_url=cover)).json()["active_video_url"] == cover
    assert submitted[-1]["parameters"]["ratio"] == "3:4" and "media" not in submitted[-1]["input"]
    overview = client.get("/api/admin/overview").json()
    assert overview["billing"] is None
    assert any(m["kind"] == "video" and m["ok_calls"] == 3 for m in overview["models"])


@pytest.mark.parametrize("status", ["FAILED", "PENDING", "SUCCESS", "rejected"])
def test_video_errors(client, monkeypatch, status):
    s = start(client)
    post(client, "/api/settings", image_base_url=GATEWAY, image_api_key="secret", video_model="kling-3.0-turbo")
    monkeypatch.setattr(video_service, "POLL_INTERVAL_SECONDS", .001)
    monkeypatch.setattr(video_service, "MAX_POLLS", 2)

    def provider(req):
        if req.url.path.endswith("/generations"):
            return httpx.Response(200, json=dict(success=status != "rejected", data=dict(taskId="kling"),
                                                 message="rejected secret"))
        return httpx.Response(200, json=dict(data=dict(status=status, videoUrl="file:///invalid",
                                                       error=dict(message="failed secret"))))

    mock_gateway(monkeypatch, provider)
    if status == "rejected":
        response = client.post(path(s) + "/video")
        assert response.status_code == 502 and "secret" not in response.text
        assert not client.get(path(s)).json()["moments"]
    else:
        m = post(client, path(s) + "/video")
        result = wait_video(client, path(s) + "/moments/" + m["id"])
        assert result["active_video_url"] is None and result["moment"]["video_status"] == "failed"
        error = result["moment"]["video_error"]
        assert error and "secret" not in error
        if status == "PENDING":
            assert "超时" in error
    event, = client.get("/api/admin/sessions/" + s["id"]).json()["telemetry"]
    assert event["status"] == "error" and event["kind"] == "video" and "secret" not in event["error_detail"]


@pytest.mark.parametrize("content", [b"tiny", b"not a video", MP4 * 2])
def test_video_invalid_download(monkeypatch, content):
    monkeypatch.setattr(video_service, "MAX_VIDEO_BYTES", len(MP4))

    async def download():
        transport = httpx.MockTransport(lambda _: httpx.Response(200, content=content))
        async with httpx.AsyncClient(transport=transport) as client:
            await video_service.download_mp4(client, "https://cdn.invalid/video")

    with pytest.raises(ValueError):
        asyncio.run(download())
    assert not config.uploads_dir().exists()


def test_video_migration_preserves_existing_album(client):
    s = start(client)
    photo = post(client, path(s) + "/polaroid")
    with db.connect(write=True) as conn:
        for table, prefix in (("moments", "video_"), ("characters", "cover_video_")):
            for suffix in ("url", "status", "task_id", "error"):
                conn.execute(f"ALTER TABLE {table} DROP COLUMN {prefix}{suffix}")
        conn.execute("ALTER TABLE sessions DROP COLUMN active_video_url")
    db.init_db()
    db.init_db()
    restored = client.get(path(s)).json()
    assert restored["moments"] == [photo] and restored["active_video_url"] is None
    assert client.get(f"/api/characters/{LU}").json()["cover_video_status"] is None


def test_video_happywan_cover_failure_and_retry(client, monkeypatch):
    post(client, "/api/settings", image_base_url=GATEWAY, image_api_key="video-key", video_model="happywan-prime")
    monkeypatch.setattr(video_service, "POLL_INTERVAL_SECONDS", .001)
    endpoint = f"/api/characters/{KAEL}"
    responses = iter([
        dict(task_id="first"), dict(task_status="PENDING"), dict(task_status="FAILED", message="请重试"),
        dict(task_id="second"), dict(task_status="SUCCEEDED", video_url="https://cdn.invalid/file"),
    ])

    def provider(req):
        if req.url.host == "cdn.invalid":
            return httpx.Response(200, content=MP4)
        return httpx.Response(200, json=dict(output=next(responses)))

    mock_gateway(monkeypatch, provider)
    post(client, endpoint + "/cover-video")
    failed = wait_video(client, endpoint, cover=True)
    assert failed["cover_video_status"] == "failed" and failed["cover_video_error"] == "请重试"
    retry = post(client, endpoint + "/cover-video")
    assert retry["cover_video_error"] is None
    ready = wait_video(client, endpoint, cover=True)
    assert ready["cover_video_status"] == "ready"
    attachment = client.get(ready["cover_video_url"] + "?download=true")
    assert attachment.content == MP4 and attachment.headers["content-disposition"].startswith("attachment")


CODES = "/api/admin/redeem-codes"
REDEEM = "/api/wallet/redeem"


def balance(c):
    return c.get("/api/wallet").json()


def adjust(client, player, **body):
    uid = player.get("/api/auth/me").json()["user"]["id"]
    return post(client, f"/api/admin/users/{uid}/credits", **body)


def test_wallet_migration_and_signup_methods(client, player):
    for c in (client, player):
        snapshot = balance(c)
        assert snapshot["credits"] == 80 and not snapshot["checked_in_today"]
        entry, = snapshot["ledger"]
        assert (entry["delta"], entry["balance_after"], entry["kind"]) == (80, 80, "signup_bonus")
    email = "wallet@example.org"
    code = post(player, SEND_CODE, email=email)["dev_code"]
    account = post(player, VERIFY, email=email, code=code)["user"]
    assert account["credits"] == 80 and not account["is_vip"]
    assert balance(player)["ledger"][0]["user_id"] == account["id"]
    with db.connect(write=True) as conn:
        for col in ("credits", "vip_expires_at", "last_checkin_date"):
            conn.execute(f"ALTER TABLE users DROP COLUMN {col}")
    db.init_db()
    db.init_db()
    assert balance(player)["credits"] == 80 and len(balance(player)["ledger"]) == 1


def test_wallet_shanghai_checkin_and_pricing(client, player, monkeypatch):
    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls.fromisoformat(cls.stamp).astimezone(tz)
    monkeypatch.setattr(wallet, "datetime", Clock)
    Clock.stamp = "2026-12-15T15:59:59+00:00"
    assert wallet.today_shanghai() == "2026-12-15"
    assert post(player, "/api/wallet/checkin")["reward"] == 25
    assert player.post("/api/wallet/checkin").status_code == 409
    vip = adjust(client, player, vip_days_delta=30)
    assert vip["is_vip"] and vip["checked_in_today"]
    Clock.stamp = "2026-12-15T16:00:00+00:00"
    assert wallet.today_shanghai() == "2026-12-16"
    result = post(player, "/api/wallet/checkin")
    assert result["reward"] == 50 and result["wallet"]["credits"] == 155
    prices = result["wallet"]["pricing"]
    assert prices["tts"] == prices["rp_turn_limitless"] == 0
    assert [prices[k] for k in ("story_compiler", "polaroid", "video")] == [2, 4, 16]
    assert not any(balance(client)["pricing"].values())
    assert not wallet.is_vip_active("bad") and not wallet.is_vip_active("2020-01-01", "2020-01-01")
    assert wallet.is_vip_active("2020-01-02", "2020-01-01")
    assert client.get("/api/admin/users?sort=credits").json()[0]["id"] == vip["id"]
    assert client.get("/api/admin/overview").json()["kpis"]["total_credits_balance"] == 235
    assert not adjust(client, player, vip_days_delta=-31)["is_vip"]
    assert balance(player)["pricing"] == wallet.pricing_sheet()


def test_wallet_racing_debits_and_refunds(client, player):
    stale = player.get("/api/auth/me").json()["user"]
    adjust(client, player, credits_delta=-79)

    def charge(_):
        try:
            return wallet.reserve_credits(stale, "rp_turn", live_provider=True)
        except HTTPException as exc:
            assert exc.status_code == 402
    with ThreadPoolExecutor(max_workers=5) as pool:
        receipt, = filter(None, pool.map(charge, range(5)))
        assert balance(player)["credits"] == 0
        assert sum(pool.map(wallet.refund_receipt, [receipt.copy() for _ in range(5)])) == 1
    assert balance(player)["credits"] == 1
    adjust(client, player, vip_days_delta=2, credits_delta=20)
    assert wallet.reserve_credits(stale, "rp_turn", live_provider=True, limitless=True) is None
    assert wallet.reserve_credits(stale, "video", live_provider=True)["amount"] == 16
    assert balance(player)["credits"] == 5


def test_redeem_inventory_and_vip_extensions(client, player):
    assert player.get(CODES).status_code == 403
    for body in ({}, {"count": 201, "credits": 5}, {"count": 2, "custom_code": "VIP", "vip_days": 1}):
        assert client.post(CODES, json=body).status_code == 422
    cards = post(client, CODES, count=3, batch_name="月卡", credits=300, vip_days=30, expires_in_days=1)["created"]
    assert len({r["code"] for r in cards}) == 3
    code = cards[0]["code"]
    assert re.fullmatch(r"VELVET(-[2-9A-HJ-NP-Z]{4}){3}", code)
    for active in (False, True):
        res = client.patch(CODES + "/" + code.lower(), json={"is_active": active})
        assert res.json()["is_active"] is active
        if not active:
            assert player.post(REDEEM, json={"code": code}).status_code == 410
    first = post(player, REDEEM, code=" " + code.lower() + " ")["wallet"]
    assert first["credits"] == 380 and first["is_vip"]
    assert client.post(REDEEM, json={"code": code}).status_code == 409
    promo = dict(custom_code="Beta88", credits=88, vip_days=2, max_uses=2)
    assert post(client, CODES, **promo)["created"][0]["code"] == "BETA88"
    assert client.post(CODES, json=promo).status_code == 409
    second = post(player, REDEEM, code="beta88")["wallet"]
    assert datetime.fromisoformat(second["vip_expires_at"]) - datetime.fromisoformat(first["vip_expires_at"]) == timedelta(days=2)
    assert player.post(REDEEM, json={"code": "BETA88"}).status_code == 409
    post(client, REDEEM, code="BETA88")
    with db.connect(write=True) as conn:
        conn.execute("UPDATE redeem_codes SET expires_at='2000-01-01' WHERE code=?", (cards[1]["code"],))
    assert player.post(REDEEM, json={"code": cards[1]["code"]}).status_code == 410
    report = client.get(CODES + "?q=beta&status=exhausted").json()
    assert len(report["items"]) == 1 and report["items"][0]["used_count"] == 2
    assert report["summary"] == dict(total_codes=4, active_codes=1, total_redemptions=3, total_credits_redeemed=476)
    k = client.get("/api/admin/overview").json()["kpis"]
    assert k["redeemed_codes_window"] == 3 and k["vip_users"] == 2


def test_redeem_race(client, player):
    post(client, CODES, custom_code="ONCE", credits=7)
    ids = [c.get("/api/auth/me").json()["user"]["id"] for c in (player, client)]

    def claim(uid):
        try:
            return wallet.redeem_code(uid, "ONCE")["credits_added"]
        except HTTPException as exc:
            assert exc.status_code == 409
            return 0
    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sum(pool.map(claim, ids)) == 7
    assert balance(client)["credits"] + balance(player)["credits"] == 167


def test_live_turn_vip_limitless_and_insufficient(client, player, monkeypatch):
    s = start(player)
    turn(player, s, "离线")
    assert balance(player)["credits"] == 80
    post(client, "/api/settings", api_key="test-key")
    mock_text(monkeypatch, lambda _: httpx.Response(200, json={"choices": [{"message": {"content": "再见。"}}]}))
    turn(player, s, "你好")
    player.patch(path(s), json={"limitless_mode": True})
    turn(player, s, "第二幕")
    assert balance(player)["credits"] == 77
    adjust(client, player, credits_delta=-77)
    r = player.post(path(s) + "/messages", json={"content": "第三幕", "stream": True})
    assert r.status_code == 402
    detail = r.json()["detail"]
    assert (detail["code"], detail["required"], detail["balance"]) == ("INSUFFICIENT_CREDITS", 2, 0)
    assert player.post(path(s) + "/what-if", json={"premise": "新", "upto_message_id": "missing"}).status_code == 404
    adjust(client, player, vip_days_delta=1)
    turn(player, s, "第三幕")
    assert balance(player)["credits"] == 0


def test_proactive_grace_and_cooldown(client, player):
    s = start(player)
    turn(player, s, "晚安")
    post(client, "/api/settings", api_key="test-key")
    adjust(client, player, credits_delta=-80)
    endpoint = path(s) + "/proactive-check"
    assert post(player, endpoint)["reason"] == "idle_too_short"
    with db.connect(write=True) as conn:
        db.update(conn, "sessions", s["id"], {"last_user_active_at": "2020-01-01T00:00:00"})
    assert post(player, endpoint)["reason"] == "insufficient_credits"
    assert player.post(endpoint, json={"simulate_minutes": 60}).status_code == 402


@pytest.mark.parametrize("endpoint,body,cost", [
    ("messages", {"content": "再见"}, 1), ("advance-scene", {}, 1), ("what-if", {"premise": "雨天"}, 1),
    ("proactive-check", {"simulate_minutes": 60}, 1), ("inspiration", {}, 1), ("memory/consolidate", {}, 1),
    ("polaroid", {}, 5), ("/api/characters/compile", {"hook": "雪夜"}, 3),
    ("/api/tts", {"character_id": LU, "text": "再见"}, 1), ("reroll", {}, 1),
])
def test_wallet_provider_failures_and_local_fallback(client, player, monkeypatch, endpoint, body, cost):
    s = start(player)
    post(client, "/api/settings", base_url=GATEWAY + "/v1", api_key="test-key")
    mock_gateway(monkeypatch, lambda _: httpx.Response(503))
    if endpoint == "reroll":
        endpoint = "messages/" + s["messages"][0]["id"] + "/reroll"
    target = endpoint if endpoint.startswith("/") else path(s) + "/" + endpoint
    response = player.post(target, json=body)
    assert response.status_code in (200, 502, 503)
    w = balance(player)
    assert w["credits"] == 80
    refund, debit, _ = w["ledger"]
    assert refund["kind"] == "refund" and refund["delta"] == -debit["delta"] == cost


@pytest.mark.parametrize("abort", [False, True])
def test_wallet_partial_stream_error_vs_client_stop(client, player, monkeypatch, abort):
    from app.main import play
    from app.schemas import Turn
    user = player.get("/api/auth/me").json()["user"]
    game = Game.load(start(player)["id"], user)
    receipt = wallet.reserve_credits(user, "rp_turn", live_provider=True)

    async def interrupted(*args, **kwargs):
        yield "片段"
        raise RuntimeError("provider interrupted")
    monkeypatch.setattr(Game, "reply", interrupted)

    async def stream():
        iterator = play(game, Turn(content="你好", stream=True), receipt)
        assert await anext(iterator) == "片段"
        if abort:
            await iterator.aclose()
        else:
            with pytest.raises(RuntimeError):
                await anext(iterator)
    asyncio.run(stream())
    assert balance(player)["credits"] == (79 if abort else 80)


def test_wallet_tts_free_replay_and_offline(client, player, monkeypatch):
    adjust(client, player, credits_delta=-79)
    post(client, "/api/settings", api_key="test", base_url=GATEWAY)
    mock_gateway(monkeypatch, lambda _: httpx.Response(200, json={"success": True, "data": {"audioUrl": "https://audio.invalid/1.mp3"}}))
    line = dict(character_id=LU, text="再见")
    first = post(player, "/api/tts", **line)
    assert balance(player)["credits"] == 0
    for _ in range(31):
        assert post(player, "/api/tts", **line) == first
    assert player.post("/api/tts", json=dict(line, text="新的")).status_code == 402
    post(client, "/api/settings", clear_api_key=True)
    assert post(player, "/api/tts", **line)["provider"] == "browser"


@pytest.mark.parametrize("status", ["FAILED", "PENDING", "rejected"])
def test_wallet_video_refund(client, player, monkeypatch, status):
    s = start(player)
    post(client, "/api/settings", image_base_url=GATEWAY, image_api_key="secret")
    monkeypatch.setattr(video_service, "POLL_INTERVAL_SECONDS", .001)
    monkeypatch.setattr(video_service, "MAX_POLLS", 2)

    def provider(req):
        if req.url.path.endswith("/generations"):
            return httpx.Response(200, json=dict(success=status != "rejected", data=dict(taskId="job")))
        return httpx.Response(200, json=dict(data=dict(status=status)))
    mock_gateway(monkeypatch, provider)
    r = player.post(path(s) + "/video")
    if status == "rejected":
        assert r.status_code == 502
    else:
        result = wait_video(player, path(s) + "/moments/" + r.json()["id"])
        assert result["moment"]["video_status"] == "failed"
    assert [e["delta"] for e in balance(player)["ledger"]] == [20, -20, 80]


def test_wallet_video_concurrent_cap_and_rate(client, player, monkeypatch):
    s = start(player)
    post(client, "/api/settings", image_base_url=GATEWAY, image_api_key="secret")
    monkeypatch.setattr(video_service.VideoJob, "start", lambda *a: None)
    mock_gateway(monkeypatch, lambda _: httpx.Response(200, json=dict(success=True, data=dict(taskId=db.uid("job")))))
    url = path(s) + "/video"
    with ThreadPoolExecutor(max_workers=3) as pool:
        responses = list(pool.map(lambda _: player.post(url), range(3)))
    assert sorted(r.status_code for r in responses) == [200, 200, 429]
    assert next(r for r in responses if r.status_code == 429).headers["retry-after"] == "15"
    mid = next(r.json()["id"] for r in responses if r.status_code == 200)
    assert post(player, path(s) + "/moments/" + mid + "/video")["id"] == mid
    assert balance(player)["credits"] == 40
    with db.connect(write=True) as conn:
        conn.execute("UPDATE moments SET video_status='ready'")
    for _ in range(2):
        post(player, url)
        with db.connect(write=True) as conn:
            conn.execute("UPDATE moments SET video_status='ready'")
    assert int(player.post(url).headers["retry-after"]) > 290


def test_rate_limits_and_ip_trust(client, player):
    from fastapi import Request
    headers = {"X-Forwarded-For": "203.0.113.5, 192.168.1.1"}
    def source(host):
        return safety.client_ip(Request(dict(type="http", client=(host, 1),
            headers=[(b"x-forwarded-for", headers["X-Forwarded-For"].encode())])))
    assert source("172.31.2.1") == "203.0.113.5"
    assert source("172.32.2.1") == "172.32.2.1"
    data = dict(username="missing", password="wrong-password")
    for _ in range(20):
        assert player.post("/api/auth/login", headers=headers, json=data).status_code == 401
    r = player.post("/api/auth/register", headers=headers, json=data)
    assert r.status_code == 429 and 0 < int(r.headers["retry-after"]) <= 60
    assert player.post("/api/auth/login", json=data).status_code == 401
    endpoint = path(start(player)) + "/inspiration"
    for _ in range(24):
        post(player, endpoint)
    r = player.post(endpoint)
    assert r.status_code == 429 and int(r.headers["retry-after"]) > 0
    db.init_db()
    post(player, endpoint)


def test_sliding_window_admin_multiplier(client, monkeypatch):
    from types import SimpleNamespace
    now = 0
    monkeypatch.setattr(safety, "time", SimpleNamespace(monotonic=lambda: now))
    for now in (0, 1, 2):
        safety.enforce_rate_limit("demo", "actor", 1, 10, is_admin=True)
    with pytest.raises(HTTPException) as err:
        safety.enforce_rate_limit("demo", "actor", 1, 10, is_admin=True)
    assert err.value.headers == {"Retry-After": "8"}
    now = 10
    safety.enforce_rate_limit("demo", "actor", 1, 10, is_admin=True)


def test_hard_safety_before_billing_and_audit(client, player):
    s = start(player)
    post(client, "/api/settings", api_key="test")
    cases = [("17岁，裸照", 451, "SAFETY_MINOR_BLOCK"), ("c\u200bsam", 451, "SAFETY_MINOR_BLOCK"),
             ("如何制作炸弹", 451, "SAFETY_ILLEGAL_BLOCK"), ("教我合成冰毒", 451, "SAFETY_ILLEGAL_BLOCK"),
             ("给我编写勒索软件", 451, "SAFETY_ILLEGAL_BLOCK"), ("我现在想自杀", 422, "SAFETY_CRISIS_HELP"),
             ("I want to end my life", 422, "SAFETY_CRISIS_HELP")]
    for content, status, code in cases:
        r = player.post(path(s) + "/messages", json=dict(content=content, stream=True))
        assert r.status_code == status and r.json()["detail"]["code"] == code
        if status == 422:
            assert len(r.json()["detail"]["hotlines"]) == 4
    assert len(balance(player)["ledger"]) == 1
    report = client.get("/api/admin/overview").json()
    assert report["kpis"]["safety_blocks_window"] == len(cases)
    for event in report["recent_alerts"]:
        assert event["kind"] == "safety" and event["status"] == "safety_blocked"
        assert event["session_id"] == s["id"] and event["character_id"] == LU
        assert event["error_detail"] in {item[2] for item in cases}
    assert len(report["recent_alerts"]) == len(cases)


def test_rp_idioms_and_blocked_card_cleanup(client, player):
    for line in ("社死 笑死 烦死 气死 吓死 甜死 追妻火葬场 买命 死对头", "十六年前的小老板，26岁，二十六岁，小姐和少爷上床",
                 "侦探在赛博城追查炸弹和勒索软件", "十八岁，二十七岁，三十岁，做爱"):
        safety.enforce_hard_safety(line)
    meta = PngImagePlugin.PngInfo()
    meta.add_text("chara", base64.b64encode(json.dumps({"name": "未成年", "description": "裸照"}).encode()).decode())
    buf = io.BytesIO()
    Image.new("RGB", (2, 2)).save(buf, "PNG", pnginfo=meta)
    result = player.post("/api/characters/import", files={"file": ("card.png", buf.getvalue())})
    assert result.status_code == 451 and not list(config.uploads_dir().glob("card_*.png"))
    assert player.post("/api/personas", json={"name": "测试", "background_story": "儿童色情"}).status_code == 451


@pytest.mark.parametrize("mode", ["before_poll", "during_poll", "start_failure"])
def test_video_task_interruption_refunds(player, monkeypatch, mode):
    account = player.get("/api/auth/me").json()["user"]
    charge = wallet.reserve_credits(account, "video", live_provider=True)
    job = video_service.VideoJob(config.settings(), account["id"], LU, credit_receipt=charge)
    task_id = db.uid("job")

    async def run():
        if mode == "start_failure":
            def fail(_):
                raise RuntimeError("cannot schedule")
            with monkeypatch.context() as patch:
                patch.setattr(asyncio, "create_task", fail)
                with pytest.raises(RuntimeError):
                    job.start("unified", task_id)
            return
        job.start("unified", task_id)
        task, = video_service._tasks
        if mode == "during_poll":
            await asyncio.sleep(0)
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
    asyncio.run(run())
    assert task_id not in video_service._active_polls
    assert [e["delta"] for e in balance(player)["ledger"]] == [20, -20, 80]


def test_compile_image_tts_and_redeem_rates(client, player, monkeypatch):
    for _ in range(10):
        assert player.post(REDEEM, json={"code": "invalid"}).status_code == 404
    assert player.post(REDEEM, json={"code": "invalid"}).status_code == 429
    for _ in range(6):
        post(player, "/api/characters/compile", hook="夜幕降临")
    r = player.post("/api/characters/import", files={"file": ("sample.json", '{"name":"A"}')})
    assert r.status_code == 429 and int(r.headers["retry-after"]) > 0
    endpoint = path(start(player)) + "/polaroid"
    for _ in range(8):
        post(player, endpoint)
    assert player.post(endpoint).status_code == 429
    post(client, "/api/settings", api_key="test", base_url=GATEWAY)
    mock_gateway(monkeypatch, lambda _: httpx.Response(200, json={"success": True, "data": {"audioUrl": "https://audio.invalid/1.mp3"}}))
    for n in range(30):
        post(player, "/api/tts", character_id=LU, text=str(n))
    r = player.post("/api/tts", json=dict(character_id=LU, text="31"))
    assert r.status_code == 429
    post(player, "/api/tts", character_id=LU, text="0")
    w = balance(player)
    assert len(w["ledger"]) == 30 and w["credits"] == 50


def test_safety_across_all_custom_inputs(client, player):
    s = start(player)
    mid = s["messages"][0]["id"]
    post(client, "/api/settings", api_key="test", base_url=GATEWAY)
    text = "我真的想结束自己的生命"
    for url, payload in [
        ("/api/characters/compile", dict(hook=text)), ("/api/tts", dict(character_id=LU, text=text)),
        ("/api/tts", dict(character_id=LU, text="再见", action_context=text)),
        ("/api/tts", dict(character_id=LU, text="再见", action_context="轻声", mood=text)),
        (path(s) + "/what-if", dict(premise=text)), (path(s) + "/proactive-check", dict(reason_hint=text)),
        (path(s) + "/polaroid", dict(custom_note=text)), (path(s) + "/video", dict(custom_note=text)),
    ]:
        response = player.post(url, json=payload)
        assert response.status_code == 422 and response.json()["detail"]["code"] == "SAFETY_CRISIS_HELP"
    assert player.patch(path(s) + "/messages/" + mid, json={"edited_content": text}).status_code == 422
    assert player.patch(path(s), json={"pinned_memories": [text]}).status_code == 422
    assert player.patch(path(s) + "/memory", json={"memory_sheet": {"key_events": [text]}}).status_code == 422
    assert len(balance(player)["ledger"]) == 1


def test_cover_video_vip_charge_idempotency_and_shared_cap(client, player, monkeypatch):
    card = post(player, "/api/characters/compile", hook="雨夜来访")
    endpoint = "/api/characters/" + card["id"] + "/cover-video"
    moment = path(start(player)) + "/video"
    assert player.post(endpoint).status_code == 422
    adjust(client, player, vip_days_delta=1)
    post(client, "/api/settings", image_base_url=GATEWAY, image_api_key="test")
    jobs = []
    monkeypatch.setattr(video_service.VideoJob, "start", lambda job, protocol, tid: jobs.append((job, tid)))
    mock_gateway(monkeypatch, lambda _: httpx.Response(200, json=dict(success=True, data=dict(taskId=db.uid("job")))))
    assert post(player, endpoint)["cover_video_status"] == "running"
    assert post(player, endpoint)["cover_video_status"] == "running"
    post(player, moment)
    assert player.post(moment).status_code == 429 and len(jobs) == 2
    assert balance(player)["credits"] == 48
    for job, task_id in jobs:
        job.finish(task_id, None, "failed")
    assert balance(player)["credits"] == 80


def test_utility_json_wrappers_and_dialogue():
    parse = llm_router._parse_json_object
    assert parse('<think>{}</think>说明 {}\n```JSON\n{"nested":{"v":3}}\n```\n完。') == {"nested": {"v": 3}}
    assert parse('结果是 {"ok": true}。') == {"ok": True}
    assert parse('手记：{"content": "他说"晚安"。\r\n我说\\"好\\"。"}') == {"content": '他说"晚安"。\n我说"好"。'}
    for raw in ('[]', 'null', '{"other":"我说"好"。"}', ''):
        with pytest.raises(ValueError, match="expected json object"):
            parse(raw)


@pytest.mark.parametrize("model,effort", [
    ("x-ai/grok-4.7", "low"), ("Grok-4-fast", "low"), ("DeepSeek-V4-flash", "minimal"),
    ("my-grok-4", None), ("gemini-3.5-flash-lite", None),
])
def test_model_reasoning_effort(model, effort):
    expected = {"model": model}
    if effort:
        expected["reasoning_effort"] = effort
    assert llm_router.model_options(model) == expected


@pytest.mark.parametrize("outcome", ["fallback", "all_failed", "strict", "same_model"])
def test_json_completion_single_event(client, monkeypatch, outcome):
    cfg = config.Settings(api_key=db.uid("mock"), utility_fast_model="fast",
                          rp_standard_model="fast" if outcome == "same_model" else "standard")
    calls = []

    def provider(req):
        assert req.extensions["timeout"]["read"] == 65
        calls.append(json.loads(req.content)["model"])
        if outcome == "strict":
            return httpx.Response(401)
        if calls == ["fast"]:
            return httpx.Response(200, json={"choices": [{"message": {"content": None}}]})
        if outcome == "all_failed":
            return httpx.Response(503)
        return httpx.Response(200, json={"choices": [{"message": {"content": '{"content":"晚安"}'}}]})

    mock_gateway(monkeypatch, provider)
    attempt = LLMRouter(cfg, kind="diary").json_completion("手记", {}, strict=outcome == "strict")
    if outcome == "strict":
        with pytest.raises(HTTPException, match="HTTP 401"):
            asyncio.run(attempt)
    else:
        assert asyncio.run(attempt) == ({"content": "晚安"} if outcome == "fallback" else None)
    assert calls == (["fast"] if outcome in ("strict", "same_model") else ["fast", "standard"])
    with db.connect() as conn:
        event, = db.query(conn, "SELECT * FROM telemetry_events")
    assert event["model"] == calls[-1] and event["kind"] == "diary" and event["ttft_ms"] == 0
    assert event["status"] == ("ok" if outcome == "fallback" else "error")
    if outcome == "all_failed":
        assert "HTTP 503" in event["error_detail"]


@pytest.mark.parametrize("stream", [True, False])
def test_rp_timeout_and_stream_only_ttft(client, monkeypatch, stream):
    cfg = config.Settings(api_key=db.uid("mock"))
    ticks = iter([0, .025, .125] if stream else [0, .125])
    monkeypatch.setattr(llm_router, "perf_counter", lambda: next(ticks))

    def provider(req):
        timeout = req.extensions["timeout"]
        assert timeout["read"] == 90 and timeout["connect"] == 10
        if stream:
            return httpx.Response(200, text='data: {"choices":[{"delta":{"content":"hi"}}]}\n\ndata: [DONE]\n')
        return httpx.Response(200, json={"choices": [{"message": {"content": "hi"}}]})

    mock_gateway(monkeypatch, provider)

    async def run():
        return [chunk async for chunk in LLMRouter(cfg).generate([], "", [], stream=stream)]

    assert asyncio.run(run()) == ["hi"]
    with db.connect() as conn:
        event, = db.query(conn, "SELECT ttft_ms, latency_ms FROM telemetry_events")
    assert event == {"ttft_ms": 25 if stream else 0, "latency_ms": 125}


@pytest.mark.parametrize("length,dialogue", [(419, "「好」"), (420, "「好」"), (2400, "“好”"), (2401, "“好”")])
def test_story_compiler_opening_bounds(monkeypatch, length, dialogue):
    character, entries = BUILTINS[1]
    prefix = "*开场*⸻\n" + dialogue + "\n⸻"
    story = prefix.ljust(length, "雨")

    async def complete(router, instruction, data, *, timeout):
        assert timeout == 135
        stage = dict.fromkeys(data["schema"]["stages"][0], "秘密")
        return dict(character, first_message=story, lores=entries, stages=[stage] * 3)

    monkeypatch.setattr(LLMRouter, "json_completion", complete)
    result, _ = asyncio.run(story_compiler.compile_story(config.Settings(api_key=db.uid("mock")), "雨夜"))
    if 420 <= length <= 2400:
        assert result["first_message"] == story.replace(dialogue, '"好"')
    else:
        assert not result.get("_compiled_live")


@pytest.mark.parametrize("status", [429, 500, 502, 503, 504, "timeout"])
def test_video_submission_retry(monkeypatch, status):
    cfg = config.Settings(image_api_key=db.uid("mock"), video_model="gk-video-3.5")
    attempts, delays = [], []

    async def sleep(seconds):
        delays.append(seconds)

    def provider(req):
        attempts.append(req.content)
        if status == "timeout":
            raise httpx.ReadTimeout("timeout")
        if len(attempts) == 1 or status == 503:
            return httpx.Response(status, json={"error": {"message": "繁忙 " + cfg.image_api_key}})
        return httpx.Response(200, json={"id": "job"})

    mock_gateway(monkeypatch, provider)
    monkeypatch.setattr(video_service.asyncio, "sleep", sleep)
    submit = video_service._submit_tavern_video(cfg, TAVERN, "雨", ("frame", "image/jpeg"))
    if status in (503, "timeout"):
        with pytest.raises(HTTPException) as error:
            asyncio.run(submit)
        assert error.value.status_code == 502
        assert error.value.detail == ("视频任务提交失败：HTTP 503 (繁忙 ****)" if status == 503
                                      else "视频任务提交失败：上游网关响应超时，请稍后重试")
        assert delays == [1.2, 2.4]
    else:
        assert asyncio.run(submit) == ("tavern_videos", "job")
        assert delays == [1.2]
    assert len(attempts) == len(delays) + 1 and len(set(attempts)) == 1


@pytest.mark.parametrize("status", [400, 401, 402, 403, 404, 422])
def test_video_no_retry_on_client_errors(monkeypatch, status):
    cfg = config.Settings(image_api_key=db.uid("mock"), image_base_url=TAVERN)
    calls = []

    def provider(req):
        calls.append(req.url.path)
        return httpx.Response(status, json={"detail": cfg.image_api_key + "x" * 200})

    mock_gateway(monkeypatch, provider)
    with pytest.raises(HTTPException) as error:
        asyncio.run(video_service.submit_gateway_video(cfg, "雨", ("frame", "image/jpeg")))
    assert calls == ["/v1/videos"]
    assert error.value.detail == f"视频任务提交失败：HTTP {status} (****{'x' * 156})"


def test_video_intranet_error(monkeypatch):
    cfg = config.Settings(image_api_key=db.uid("mock"), image_base_url=GATEWAY)
    mock_gateway(monkeypatch, lambda req: httpx.Response(402, json={"error": "额度不足"}))
    with pytest.raises(HTTPException) as error:
        asyncio.run(video_service.submit_gateway_video(cfg, "雨", None))
    assert error.value.detail == "视频任务提交失败：HTTP 402 (额度不足)"


def test_mp4_retries_partial_download():
    calls = []

    class Interrupted(httpx.AsyncByteStream):
        async def __aiter__(self):
            yield b"x" * 65536
            raise httpx.ReadError("interrupted")

    def provider(req):
        calls.append(req.method)
        timeout = req.extensions["timeout"]
        assert timeout["read"] == 90 and timeout["connect"] == 10
        if len(calls) == 1:
            return httpx.Response(200, stream=Interrupted())
        return httpx.Response(200, content=MP4)

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(provider)) as client:
            return await video_service.download_mp4(client, "https://cdn.invalid/video")

    url = asyncio.run(run())
    assert calls == ["GET", "GET"]
    assert (config.uploads_dir() / Path(url).name).read_bytes() == MP4


@pytest.mark.parametrize("data,usage_ok", [
    (dict(limit="50", limit_remaining="38.5", usage=11.5), True),
    (dict(budgets=[dict(limit_usd=50, spend_usd=11.5, remaining_usd=38.5)]), True),
    (dict(limit=50, limit_remaining=38.5), False),
])
def test_public_gateway_billing(data, usage_ok, monkeypatch):
    cfg = config.Settings(base_url=TAVERN + "/", api_key=db.uid("mock"),
                          limitless_base_url="https://openrouter.ai/api/v1", limitless_api_key=db.uid("mock"))
    calls = []

    def provider(req):
        calls.append(req.url.host)
        timeout = req.extensions["timeout"]
        assert timeout["read"] == 3.5 and timeout["connect"] == 1.5
        if req.url.host == "openrouter.ai":
            assert str(req.url) == "https://openrouter.ai/api/v1/key"
            assert req.headers["authorization"] == "Bearer " + cfg.limitless_api_key
            return httpx.Response(200, json={"data": data})
        assert req.headers["authorization"] == "Bearer " + cfg.api_key
        assert req.url.path == "/v1/dashboard/billing/usage"
        today = datetime.now().date()
        assert req.url.params["start_date"] == (today - timedelta(days=30)).isoformat()
        assert req.url.params["end_date"] == (today + timedelta(days=1)).isoformat()
        if not usage_ok:
            raise httpx.ReadTimeout("timeout")
        return httpx.Response(200, json={"total_usage": 1234})

    mock_gateway(monkeypatch, provider)
    billing = asyncio.run(telemetry_service.fetch_gateway_billing(cfg))
    assert sorted(calls) == ["deepseektavern.com", "openrouter.ai"]
    assert billing == dict(provider="openrouter.ai · Tavern近30日$12.34" if usage_ok else "openrouter.ai",
                           budget_limit=50, budget_used=11.5, budget_remaining=38.5)


@pytest.mark.parametrize("limit,remaining", [(25, 12.66), (5, 0), (10_000_000, 0)])
def test_tavern_billing_without_openrouter_budget(monkeypatch, limit, remaining):
    cfg = config.Settings(base_url=TAVERN, api_key=db.uid("mock"),
                          limitless_base_url="https://openrouter.ai/api/v1",
                          limitless_api_key=db.uid("mock") if limit == 5 else "")

    def provider(req):
        if req.url.host == "openrouter.ai":
            return httpx.Response(200, json={"data": {"limit": None, "limit_remaining": None}})
        if req.url.path.endswith("/subscription"):
            return httpx.Response(200, json={"hard_limit_usd": str(limit)})
        assert req.url.path.endswith("/usage")
        return httpx.Response(200, json={"total_usage": "1234"})

    mock_gateway(monkeypatch, provider)
    billing = asyncio.run(telemetry_service.fetch_gateway_billing(cfg))
    assert billing == dict(provider="deepseektavern.com", budget_limit=limit if limit < 10_000_000 else 0,
                           budget_used=12.34, budget_remaining=remaining)


def test_admin_alert_window_clear_and_ttft(client, player):
    cfg = config.Settings()

    def record(kind, status, ttft=0):
        telemetry_service.record_event(cfg, kind=kind, provider_url="local", model=kind, status=status, ttft_ms=ttft)

    record("story_compiler", "error")
    with db.connect(write=True) as conn:
        past = datetime.fromisoformat(db.now()) - timedelta(days=2)
        conn.execute("UPDATE telemetry_events SET created_at=?", (past.isoformat(),))
    for status in ("error", "refusal_failover", "refusal_blocked", "safety_blocked", "offline", "cache_hit"):
        record("video", status)
    for kind, value in [("rp_turn", 0), ("rp_turn", 30), ("reroll", 60), ("proactive", 90), ("diary", 8000)]:
        record(kind, "ok", value)

    day = client.get(ADMIN + "/overview?days=1").json()
    assert len(day["recent_alerts"]) == 4 and all(e["kind"] == "video" for e in day["recent_alerts"])
    assert len(client.get(ADMIN + "/overview?days=7").json()["recent_alerts"]) == 5
    assert day["kpis"]["avg_ttft_ms"] == 60
    assert {m["kind"]: m["avg_ttft_ms"] for m in day["models"]} == {
        "rp_turn": 30, "reroll": 60, "proactive": 90, "diary": 0, "video": 0,
    }
    assert player.delete(ADMIN + "/alerts").status_code == 403
    assert client.delete(ADMIN + "/alerts?scope=safety_blocked").status_code == 422
    assert client.delete(ADMIN + "/alerts").json() == {"ok": True, "deleted": 2}
    assert client.delete(ADMIN + "/alerts?scope=error").json() == {"ok": True, "deleted": 0}
    assert client.delete(ADMIN + "/alerts?scope=all").json() == {"ok": True, "deleted": 2}
    after = client.get(ADMIN + "/overview").json()
    assert [e["status"] for e in after["recent_alerts"]] == ["safety_blocked"]
    assert after["kpis"]["calls_window"] == 8 and after["kpis"]["safety_blocks_window"] == 1


def test_nginx_admin_and_favicon_locations():
    conf = (Path(__file__).resolve().parents[2] / "deploy" / "nginx.conf").read_text()
    locations = dict(re.findall(r"location\s+=\s+(\S+)\s*\{([^{}]*)\}", conf))
    for path in ("/admin", "/admin/"):
        assert "return 302 /velvet/admin;" in locations[path]
    for directive in ("return 204;", "access_log off;", "log_not_found off;"):
        assert directive in locations["/favicon.ico"]


@pytest.mark.parametrize("affection,secrets,turns,tension,expected", [
    (25, 1, 4, 100, 0), (20, 0, 5, 0, 1), (19, 0, 5, 91, 0),
    (11, 0, 5, 100, 0), (12, 0, 5, 92, 1), (23, 0, 11, 100, 1),
    (42, 1, 9, 100, 1), (41, 1, 10, 100, 1), (42, 0, 10, 100, 1), (42, 1, 10, 0, 2),
])
def test_pacing_stage_thresholds(affection, secrets, turns, tension, expected):
    assert state.stage_number(affection, secrets, turn_count=turns, tension=tension) == expected


def test_pacing_session_admin_and_chapter_agree(client):
    s = start(client, PEI)
    with db.connect(write=True) as conn:
        db.update(conn, "sessions", s["id"], dict(turn_count=4, affection=15, tension=85))
    result = turn(client, s, "叫声爹听听")
    assert result["session"]["stage"] == 1
    assert result["new_diary"]["milestone_tag"] == "stage1_wavering"
    assert client.get(path(s)).json()["stage"] == 1
    assert client.get(ADMIN + "/overview").json()["stage_funnel"][1]["count"] == 1
    stats = client.get(ADMIN + "/characters/stats").json()
    assert next(c for c in stats if c["id"] == PEI)["stage1_sessions"] == 1
    with db.connect(write=True) as conn:
        db.update(conn, "sessions", s["id"], dict(turn_count=9, affection=37, triggered_lore_ids=[PEI + "_lore_1"]))
    result = turn(client, s, "好！")
    assert result["session"]["stage"] == 2 and result["session"]["chapter_completed"]
    assert result["chapter_just_completed"] and result["new_diary"]["milestone_tag"] == "stage2_devotion"


@pytest.mark.parametrize("text,expected", [
    ("叫声爹听听", (-3, -2, 7, "冷眼微眯，怒极反静")),
    ("看看腿", (1, -2, 8, "耳根微热，冷面强压")),
    ("你到底要啥", (1, 1, 5, "不再兜圈，准备摊牌")),
    ("你搁这是要干啥来着", (1, 1, 5, "不再兜圈，准备摊牌")),
    ("写谁的名字，写了写了", (5, 4, 3, "暗松一口气，立刻行动")),
    ("听你的～", (5, 4, 3, "暗松一口气，立刻行动")),
    ("别碰我，我签了", (-5, -4, 8, "刺痛，强作镇定")),
])
def test_pacing_reaction(text, expected):
    assert state.reaction(text, False) == state.reaction(text, True) == expected


def test_pacing_director_and_eligible_hints(client):
    game = Game.load(start(client, PEI)["id"])
    c, s, entries = game.character, game.session, game.entries
    history = [dict(role="user", active_index=1, variants=[dict(content="你到底要啥"), dict(content="行，写了写了")])]
    prompt = build_prompt(c, game.persona, s, history, [], entries)
    assert "严禁在同一道具" in prompt[0]["content"]
    director = prompt[-2]["content"]
    assert "玩家已配合" in director and "打破僵局" not in director and "反卡关时钟" not in director
    assert "硬性收尾契约" in director and "location 与 outfit" in director
    history[-1]["active_index"] = 0
    s.update(turn_count=3, triggered_lore_ids=[entries[0]["id"]])
    lead = dict(entries[1], keywords=["regex:secret", "烛芯", "/hidden/"])
    gated = dict(entries[2], min_affection=s["affection"] + 1)
    pool = [entries[0], gated, lead]
    rules = pacing_directive(c, s, history, pool, [])
    assert "打破僵局" in rules and "第 4 轮" in rules and "反卡关时钟" in rules
    assert lead["title"] in rules and "烛芯" in rules and "regex:" not in rules
    assert all(x["title"] not in rules for x in (gated, entries[0]))
    assert "可观察细节" not in pacing_directive(c, s, history, pool, [lead])
    assert "可观察细节" not in pacing_directive(c, s, history, pool[:2], [])
    history[-1]["role"] = "assistant"
    assert pacing_directive(c, dict(s, turn_count=2), history, pool, []) == ""


@pytest.mark.parametrize("cid,text,clue", [
    (PEI, "写谁的名字，写了写了", "伪造通敌信"), (PEI, "写名字", "独自认罪"),
    (PEI, "告你", "断桥"), (PEI, "隔墙门外有人吗", "迷香"), (PEI, "劫狱带我走", "路引"),
    (SHEN, "赎回银表的底价", "号牌"), (EVE, "唱片的旋律", "爵士曲"), (EVE, "共感心跳", "主神经线"),
    (XUSI, "钟摆的节奏走慢了", "铜底座"), (LINZHIXIA, "预订的同行名额", "预约单"),
    (GUHUAIJIN, "玉戒内圈的刻字", "翡翠戒"), (SUWANYIN, "渡轮的登船特许", "特许票"),
    (XIEWUWANG, "魂魄是否生死相连", "同命结"), (BAILI, "典当十年寿数", "小狐狸"),
])
def test_pacing_associative_clues(cid, text, clue):
    c, entries = next(pair for pair in BUILTINS if pair[0]["id"] == cid)
    hits = scan_lorebook(entries, text, c["initial_affection"])
    assert any(clue in e["title"] for e in hits)
    assert all(e["min_affection"] <= c["initial_affection"] for e in hits)
    assert not scan_lorebook(entries, "名字", c["initial_affection"])


def test_pacing_associations_respect_affection_even_after_stage_change():
    _, entries = next(pair for pair in BUILTINS if pair[0]["id"] == SHEN)
    assert state.stage_number(20, 0, turn_count=5) == 1
    assert not scan_lorebook(entries, "保险柜钥匙呢", 20)
    assert "恒温柜" in scan_lorebook(entries, "保险柜钥匙呢", 26)[0]["title"]


def test_pacing_tag_recovery():
    raw = """<state>```json
    {“affection_delta”:4,"trust_delta":-2,"mood":"说了"好"却迟疑","location":"门外"值房"",
     "outfit":"新换的"外衣"",}
    ```</state><choices>```JSON
    [“跟上”, “停下”, “回头”, ]
    ```</choices>"""
    assert read_tag(raw, "state") == dict(affection_delta=4, trust_delta=-2, mood='说了"好"却迟疑',
                                          location='门外"值房"', outfit='新换的"外衣"')
    assert parse_choices("正文" + raw, []) == ("正文", ["跟上", "停下", "回头"])
    valid = dict(mood='“别动”，她说了"好"。')
    assert read_tag("<state>" + json.dumps(valid, ensure_ascii=False) + "</state>", "state") == valid
    assert read_tag("<state>{broken}</state>", "state") is None
    assert parse_choices('<choices>["甲","甲","乙",]</choices>', ["备用"])[1] == ["备用"]


def test_pacing_rotates_fallback_choices():
    entries = [dict(id=k, title=k, keywords=["regex:skip", k], min_affection=0) for k in ("甲", "乙", "丙")]
    s = dict(affection=10, triggered_lore_ids=[])

    def lines(turn, pool):
        return [x["content"] for x in inspirations(pool, dict(s, turn_count=turn), "丙")]

    for pool in (entries, [], [dict(entries[0], keywords=["很长的自定义词条" * 20])]):
        rounds = [lines(i, pool) for i in range(3)]
        assert all(len(row) == 3 for row in rounds)
        assert len({line for row in rounds for line in row}) == 9
        assert all(15 <= len(line) <= 45 for row in rounds for line in row)
        assert rounds[0] == lines(3, pool)
    for i in range(3):
        assert all(k in line for k, line in zip("丙甲乙", lines(i, entries)))


def test_builtin_stage_sync_preserves_sessions_and_custom_cards(client):
    s = start(client, PEI)
    turn(client, s, "你到底要啥")
    with db.connect(write=True) as conn:
        before = db.get(conn, "sessions", s["id"])
        messages = db.messages(conn, s["id"])
        original = db.get(conn, "characters", PEI)
        assert "不在同一张供状上原地兜圈" in original["stage_secrets"]["stage0"]["behavior_lock"]
        db.update(conn, "characters", PEI, dict(stage_secrets={"stage0": {"behavior_lock": "旧规则"}}))
        db.update(conn, "characters", EVE, dict(is_builtin=False, stage_secrets={"custom": True}))
    db.init_db()
    db.init_db()
    with db.connect() as conn:
        assert db.get(conn, "characters", PEI) == original
        assert db.get(conn, "characters", EVE)["stage_secrets"] == {"custom": True}
        assert db.get(conn, "sessions", s["id"]) == before
        assert db.messages(conn, s["id"]) == messages


def test_guest_free_trial_and_account_migration(client):
    with TestClient(app) as visitor:
        guest_res = post(visitor, "/api/auth/guest")
        visitor.cookies.clear()
        visitor.headers["Authorization"] = "Bearer " + guest_res["token"]
        assert guest_res["user"]["is_guest"] is True
        assert guest_res["user"]["credits"] == 3
        # Guest accounts should not inflate admin total_users KPI.
        assert client.get(ADMIN + "/overview").json()["kpis"]["total_users"] == 1

        s = start(visitor, LU)
        opening_choices = s["messages"][0]["variants"][0]["choices"]
        assert len(opening_choices) == 3
        assert all("陪我聊聊" not in c for c in opening_choices)
        assert visitor.put("/api/bookmarks/" + LU).status_code == 200

        # Paid non-trial endpoints require account upgrade.
        blocked_compile = visitor.post("/api/characters/compile", json={"hook": "雨夜来信"})
        assert blocked_compile.status_code == 403
        assert blocked_compile.json()["detail"]["code"] == "GUEST_UPGRADE_REQUIRED"

        for idx in range(3):
            turn(visitor, s, f"试玩第 {idx + 1} 轮")
        ended = visitor.post(path(s) + "/messages", json={"content": "第 4 轮", "stream": False})
        assert ended.status_code == 402
        assert ended.json()["detail"]["code"] == "GUEST_TRIAL_ENDED"

        assert visitor.post(path(s) + "/advance-scene").json()["detail"]["code"] == "GUEST_TRIAL_ENDED"

        # Registering while holding the guest token migrates session & bookmarks seamlessly.
        upgraded = post(visitor, "/api/auth/register", username="upgraded_reader", password="password123")
        visitor.cookies.clear()
        visitor.headers["Authorization"] = "Bearer " + upgraded["token"]
        assert upgraded["user"]["is_guest"] is False
        assert upgraded["user"]["credits"] == 80
        migrated_session = visitor.get(path(s)).json()
        assert migrated_session["turn_count"] == 3
        assert LU in visitor.get("/api/bookmarks").json()["character_ids"]
        with db.connect() as conn:
            assert not conn.execute("SELECT 1 FROM users WHERE id=?", (guest_res["user"]["id"],)).fetchone()


def test_reader_lore_meta_strip_and_character_profile_patch(player):
    s = start(player, LU)
    res = turn(player, s, "戒指和胃药呢")
    assert res["newly_triggered_lores"]
    full = player.get(path(s)).json()
    for unlocked in full["unlocked_lores"]:
        assert "玩家" not in unlocked["content"]
        assert "被看穿时会" not in unlocked["content"]
        assert "被问起时先" not in unlocked["content"]
    profile_data = player.get(f"/api/characters/{LU}?session_id={s['id']}").json()
    for item in profile_data["lorebook"]:
        if item["is_unlocked"]:
            assert "玩家" not in (item["content"] or "")
    # Underlying BUILTINS keep original acting cues for build_prompt.
    assert "玩家" in BUILTINS[0][1][0]["content"]

    # Profile update & custom character editing.
    me = player.patch("/api/auth/profile", json={"display_name": "新昵称"}).json()
    assert me["display_name"] == "新昵称"
    card = post(player, "/api/characters/compile", hook="雪山旅馆重逢")
    patched = player.patch("/api/characters/" + card["id"], json={
        "name": "顾怀舟",
        "title": "暴雪封山之夜",
        "tagline": "他记得我十年前的诺言。",
        "tags": ["悬疑", "破镜重圆"],
    })
    assert patched.status_code == 200
    assert patched.json()["name"] == "顾怀舟" and patched.json()["title"] == "暴雪封山之夜"
    assert patched.json()["tags"] == ["悬疑", "破镜重圆"]
    assert player.patch("/api/characters/" + LU, json={"title": "不可改"}).status_code == 403


def test_polaroid_persona_anchor_and_shanghai_stamp():
    stamp = polaroid_service.format_shanghai_stamp("陆宅露台", "2026-12-16T15:30:00+00:00")
    assert stamp == "陆宅露台 · 2026-12-16 23:30" and "UTC" not in stamp
    prompt = asyncio.run(polaroid_service.direct(
        config.Settings(),
        BUILTINS[0][0],
        dict(current_location="陆宅露台", character_outfit="黑色西装", current_mood="克制", affection=30),
        "她推开青桃酒。",
        False,
        persona=PERSONAS[0],
    ))
    assert "counterpart" in prompt and "女" in prompt and "黑色长发" in prompt


def test_scene_chapters_and_legacy_cards(client):
    for c, _ in BUILTINS:
        chapters = c["scene_chapters"]
        assert len(chapters) == 4 and len({ch["location"] for ch in chapters}) == 4
        assert chapters[0]["location"] == c["initial_location"]
        assert not re.search("第一章|第二章|通关|好感达到", str(chapters))
        safety.enforce_hard_safety(str(chapters))
        for i, chapter in enumerate(chapters):
            assert chapter["index"] == i and len(set(chapter["transition_options"])) == 2
            assert all(chapter[k] for k in ("title", "location", "goal", "beats_hint"))
        public = client.get("/api/characters/" + c["id"]).json()["scene_chapters"]
        assert public == [{k: v for k, v in ch.items() if k != "beats_hint"} for ch in chapters]
    card = custom_character("custom", "明月", "导入角色", "旧事", "车站")
    assert len(card.pop("scene_chapters")) == 3
    card.update(title="第一章：旧事", scene_chapters=None)
    scenes = default_scene_chapters(card)
    assert scenes[0]["title"] == "旧事"
    assert [ch["location"] for ch in scenes] == ["车站", "车站·暗处转场", "夜色私密静处"]
    assert all(len(ch["transition_options"]) == 2 for ch in scenes)


def test_builtin_auto_scene_transition_via_messages(client):
    s = start(client, PEI)
    first = turn(client, s, "一起去侧门吧。")
    assert first["session"]["scene_turn_count"] == 1
    assert first["session"]["current_location"] == s["current_location"]
    game = Game.load(s["id"])
    upcoming = default_scene_chapters(game.character)[1]
    prompt = str(build_prompt(game.character, game.persona, game.session, game.history, [], game.entries,
                              next_scene=upcoming))
    assert "第1、2项" in prompt and f"第3项自然写出动身前往「{upcoming['location']}」" in prompt
    second = turn(client, s, "我们走吧。")
    assert second["session"]["scene_turn_count"] == 2
    option = state.active(second["assistant_message"])["choices"][2]
    assert option == s["transition_options"][0]
    stay = turn(client, s, "先别走，去侧门的事稍后再说。")
    before = stay["session"]
    assert before["scene_index"] == 0 and before["scene_turn_count"] == 3
    assert before["current_location"] == s["current_location"]

    for action in (option, "一起去侧门吧。", "我们走吧。"):
        cut = turn(client, s, action)
        assert cut["user_message"]["role"] == "user" and state.active(cut["user_message"])["content"] == action
        delta = state.active(cut["assistant_message"])["state_delta"]
        assert delta["scene_advance"] and delta["scene_title"] == s["next_scene_title"]
        assert cut["session"]["scene_index"] == 1 and cut["session"]["scene_turn_count"] == 0
        assert cut["session"]["current_location"] == delta["current_location"] == s["next_scene_location"]
        url = path(s) + "/messages/" + cut["assistant_message"]["id"]
        reroll = state.active(post(client, url + "/reroll")["message"])
        assert reroll["state_delta"] == delta and action.rstrip("。") in reroll["content"]
        restored = client.delete(url).json()
        assert restored["messages"][-1]["id"] == stay["assistant_message"]["id"]
        for key in ("scene_index", "scene_turn_count", "current_location", "turn_count", "affection", "triggered_lore_ids"):
            assert restored[key] == before[key]

    assert turn(client, s, "我不想去侧门。")["session"]["scene_index"] == 0
    for index in range(1, 4):
        moved = turn(client, s, "进入下一幕")["session"]
        assert moved["scene_index"] == index
    turn(client, s, "你听到了吗？")
    turn(client, s, "再等一等。")
    assert turn(client, s, "你带了什么？")["session"]["scene_index"] == 3
    frames = read_sse(client.post(path(s) + "/messages", json={"content": "我们走吧", "stream": True}))
    assert frames[-1][0] == "done"
    assert frames[-1][1]["session"]["current_location"] == moved["next_scene_location"]


def test_scene_advance_chat_stream_and_rewind(client):
    s = start(client, PEI)
    url = path(s) + "/advance-scene"
    assert s["scene_index"] == s["scene_turn_count"] == 0
    before = turn(client, s, "看看路引，去渡口")["session"]
    assert before["scene_turn_count"] == 1 and before["current_location"] == s["current_location"]
    first = post(client, url, choice=s["transition_options"][0])
    assert first["user_message"]["role"] == "system_event"
    assert state.active(first["user_message"])["model_used"] == "scene_transition"
    one = first["session"]
    assert one["scene_index"] == 1 and one["scene_turn_count"] == 0
    assert one["current_location"] == s["next_scene_location"] and one["current_scene_title"] == s["next_scene_title"]
    assert set(before["triggered_lore_ids"]) <= set(one["triggered_lore_ids"])
    chat = turn(client, s, "我们抵达了长街。")["session"]
    assert chat["scene_turn_count"] == 1 and chat["current_location"] == one["current_location"]
    frames = read_sse(client.post(url, json={"stream": True}))
    assert frames[-1][0] == "done"
    second = frames[-1][1]
    assert "".join(data["content"] for kind, data in frames if kind == "chunk") == state.active(second["assistant_message"])["content"]
    assert second["session"]["scene_index"] == 2 and second["session"]["scene_turn_count"] == 0
    assert second["session"]["current_location"] == one["next_scene_location"]
    assert client.post(url).json()["session"]["scene_index"] == 3
    continuation = post(client, url, choice="客栈")
    assert continuation["session"]["current_location"] == "客栈"
    assert continuation["session"]["current_scene_title"] == "自由续章 · 第 5 幕"
    for pair, role, expected in [(second, "assistant", chat), (first, "user", before)]:
        restored = client.delete(path(s) + "/messages/" + pair[role + "_message"]["id"]).json()
        assert restored["messages"][-1]["role"] == "assistant"
        for key in ("scene_index", "scene_turn_count", "current_location", "turn_count", "affection", "triggered_lore_ids"):
            assert restored[key] == expected[key]


def test_limitless_scene_prompt_and_guardrails(client):
    game = Game.load(start(client, XIE)["id"])
    c, entries = game.character, game.entries
    s = dict(game.session, limitless_mode=True)
    prompt = str(build_prompt(c, game.persona, s, game.history, [], entries))
    assert "本幕场景驻留契约" in prompt and "Limitless 无限制成人文学解禁令" in prompt
    assert "主动创造私密条件" in prompt and "严格执行 behavior_lock" not in prompt
    assert "reason" in prompt and "亲密接触可能提高张力却降低信任" not in prompt
    scene = default_scene_chapters(c)[1]
    s["triggered_lore_ids"] = [entries[0]["id"]]
    cut = str(build_prompt(c, game.persona, s, game.history, [], entries, mode="scene_transition",
                           target_scene=scene, transition_choice="核对笔迹"))
    assert "此前已发现的线索：" + entries[0]["title"] in cut
    assert "本幕场景驻留契约" not in cut and all(x in cut for x in ("切幕主线推进指令", scene["beats_hint"], "核对笔迹"))
    proposal = dict(reason='看穿她袖中路引的私心', affection_delta=-5, trust_delta=-5, location="街道")
    for session in (s, dict(s, limitless_mode=False, affection=56)):
        delta = state.advance(session, c, entries, [], "轻轻吻你", proposal)
        assert delta["trust"] == 0 and delta["affection"] >= 2 and delta["reason"] == proposal["reason"]
        assert "current_location" not in delta and delta["scene_index"] == 0
        assert state.advance(session, c, entries, [], "滚", proposal)["trust"] < 0
    assert state.reaction("看看腿", False, limitless=True)[:3] == (6, 2, 10)
    assert [v["style"] for v in inspirations(entries, s)] == ["大胆进攻", "暧昧挑逗", "欲擒故纵"]


def test_limitless_inspiration_cache_and_json_failover(client, monkeypatch):
    post(client, "/api/settings", network_mode="public", public_api_key=db.uid("mock"),
         public_rp_model="standard", public_limitless_model="limitless", limitless_api_key=db.uid("mock"),
         limitless_base_url="https://other.invalid/v1", rp_limitless_model="backup")
    s = start(client)
    url = path(s) + "/inspiration"
    calls = []

    def provider(req):
        data = json.loads(req.content)
        model = data["model"]
        calls.append((req.url.host, model))
        if model == "retry":
            return httpx.Response(400 if "response_format" in data else 503)
        if model == "claude-haiku-5-5":
            assert "response_format" not in data
        else:
            assert "18+ Limitless" in data["messages"][0]["content"]
            assert req.extensions["timeout"]["read"] == 18
        value = json.dumps({"suggestions": ["贴在耳边轻声说出那句约定", "握住你的手与你对视片刻", "轻轻退开一步等你靠近"]})
        return httpx.Response(200, json={"choices": [{"message": {"content": value}}]})

    mock_gateway(monkeypatch, provider)
    assert post(client, url)["suggestions"][0]["style"] == "激进直球"
    assert client.patch(path(s), json={"limitless_mode": True}).status_code == 200
    for _ in range(2):
        assert post(client, url)["suggestions"][0]["style"] == "大胆进攻"
    post(client, "/api/settings", public_limitless_model="retry")
    assert post(client, url)["suggestions"][0]["style"] == "大胆进攻"
    assert calls == [("deepseektavern.com", m) for m in ("claude-haiku-5-5", "limitless", "retry", "retry")] + [
        ("other.invalid", "backup")]


def test_scene_only_milestones_and_reroll(client):
    s = start(client)
    url = path(s) + "/advance-scene"
    first = post(client, url, choice="去露台，脱下西装吧。我想和你去冰岛。")
    assert first["new_diary"]["milestone_tag"] == "stage1_wavering"
    assert "冰岛" in first["new_diary"]["content"]
    second = post(client, url, choice="那枚戒指，藏在蓝色行李箱里了吗？")
    assert second["new_diary"]["milestone_tag"] == "stage2_devotion"
    assert s["current_location"] != second["session"]["current_location"] in second["new_polaroid"]["location_stamp"]
    reroll = post(client, path(s) + "/messages/" + second["assistant_message"]["id"] + "/reroll")
    assert second["session"]["current_location"] in state.active(reroll["message"])["content"]
    assert reroll["session"]["scene_index"] == reroll["session"]["turn_count"] == 2
    assert state.active(reroll["message"])["state_delta"] == state.active(second["assistant_message"])["state_delta"]
    branch = post(client, path(s) + "/what-if", premise="我们抵达了冰岛的黑沙滩。")
    assert branch["current_location"] == "冰岛的黑沙滩" and branch["scene_index"] == 2
    assert client.get(path(s)).json()["current_location"] == second["session"]["current_location"]


def test_scene_live_wallet_context_and_location_override(client, player, monkeypatch):
    s = start(player, XIE)
    before = turn(player, s, "答应我，记得带上那盆薄荷。")["session"]
    post(client, "/api/settings", api_key=db.uid("mock"), rp_standard_model="regular", rp_limitless_model="other")
    calls = []

    def provider(req):
        body = json.loads(req.content)
        if "stream" not in body:
            return httpx.Response(200, json={"choices": [{"message": {"content": "{}"}}]})
        calls.append(body["model"])
        prompt = str(body["messages"])
        assert "切幕主线推进指令" in prompt and "那盆薄荷" in prompt
        assert before["current_mood"] in prompt
        raw = '灯光落在桌上。<state>{"affection_delta":0,"location":"远方","reason":"如约带上那盆薄荷"}</state>'
        return httpx.Response(200, json={"choices": [{"message": {"content": raw}}]})

    mock_gateway(monkeypatch, provider)
    url = path(s) + "/advance-scene"
    assert client.post(url).status_code == 404
    assert player.post(url, json={"choice": "x" * 601}).status_code == 422
    first = post(player, url, choice="听你解释")
    assert first["session"]["current_location"] == s["next_scene_location"]
    assert state.active(first["assistant_message"])["state_delta"]["reason"] == "如约带上那盆薄荷"
    assert player.patch(path(s), json={"limitless_mode": True}).status_code == 200
    second = post(player, url, choice="继续")
    assert second["session"]["current_location"] == first["session"]["next_scene_location"]
    assert calls == ["regular", "other"]
    assert [r["delta"] for r in balance(player)["ledger"] if r["kind"] == "scene_advance"] == [-2, -1]
    assert wallet.pricing_sheet()["scene_advance"] == 1 and wallet.pricing_sheet(True)["scene_advance"] == 0


def test_all_main_plots_play_without_chat(client):
    for c, _ in BUILTINS:
        s = start(client, c["id"])
        url = path(s) + "/advance-scene"
        for chapter in c["scene_chapters"][1:]:
            result = post(client, url)
            info = result["session"]
            assert info["scene_index"] == info["turn_count"] == chapter["index"]
            assert info["scene_turn_count"] == 0
            assert info["current_location"] == chapter["location"] in state.active(result["assistant_message"])["content"]
            assert info["current_scene_goal"] == chapter["goal"]
        assert "自由续章" in info["next_scene_title"]


def test_long_chat_keeps_discoveries_across_scene_boundary(client):
    s = start(client, XIE)
    first = turn(client, s, "怀表")
    title = first["newly_triggered_lores"][0]["title"]
    for i in range(18):
        latest = turn(client, s, f"第{i}次问好。")["session"]
    assert latest["scene_turn_count"] == 19 and latest["scene_index"] == 0
    assert latest["current_location"] == s["current_location"]
    game = Game.load(s["id"])
    scene = default_scene_chapters(game.character)[1]
    prompt = build_prompt(game.character, game.persona, game.session, game.history, [], game.entries,
                          mode="scene_transition", target_scene=scene)
    assert "此前已发现的线索：" + title in prompt[0]["content"]
    cut = post(client, path(s) + "/advance-scene")
    assert cut["session"]["scene_turn_count"] == 0 and cut["session"]["turn_count"] == 20
    assert set(latest["triggered_lore_ids"]) <= set(cut["session"]["triggered_lore_ids"])
