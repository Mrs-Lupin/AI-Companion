"""Run from the repository root. No credentials, real provider calls or developer DB required."""
import asyncio
import base64
import io
import json
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path
from xml.etree import ElementTree

import httpx
import pytest
from fastapi.testclient import TestClient
from PIL import Image, PngImagePlugin

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import auth, config, db
from app.core import embedding_client, lorebook
from app.core.llm_router import LLMRouter, resolve_channels
from app.core.lorebook import scan_lorebook
from app.core.prompt_engine import build_prompt, parse_choices
from app.main import Game, app
from app.seed_data import BUILTINS
from app.services import state_machine as state
from app.services import memory_service, polaroid_service, proactive_service, tts_service

LU, XIE, KAEL = "char_luchenzhou", "char_xielin", "char_kael"


@pytest.fixture(autouse=True)
def isolated_settings(tmp_path, monkeypatch):
    monkeypatch.setenv("TIPSY_DB_PATH", str(tmp_path / "game.db"))
    monkeypatch.setattr(config, "ROOT", tmp_path)
    monkeypatch.setattr(config, "SETTINGS_PATH", tmp_path / "runtime_settings.json")
    for field in config.Settings.__dataclass_fields__:
        for prefix in ("", "OPENAI_", "TIPSY_"):
            monkeypatch.delenv(prefix + field.upper(), raising=False)
    tts_service._audio_cache.cache_clear()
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
    assert [c["id"] for c in cards] == [LU, XIE, KAEL]
    assert [c["title"] for c in cards] == ["晚宴上的刺眼钻戒", "零号禁区审讯室", "霓虹雨夜的危险契约"]
    assert len(client.get("/api/personas").json()) == 2
    with db.connect() as conn:
        assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    for card, (original, entries) in zip(cards, BUILTINS, strict=True):
        profile = client.get("/api/characters/" + card["id"]).json()
        script = profile["first_message"]
        assert 700 <= len(script) <= 1000 and script.count("⸻") == 2
        assert_prose(script)
        assert len(profile["synopsis"]) >= 180
        assert len(entries) == card["secret_count"] == card["lorebook_count"] == len(profile["lorebook"]) == 8
        assert not {"stage_secrets", "phone_templates", "chapter1_diary_template", "chapter2_teaser"} & profile.keys()
        assert original["chapter2_teaser"] == "" and "chapter2_teaser" not in card
        assert not re.search("第一章|第二章|通关|好感达到", str(profile))
        assert all(not e["is_unlocked"] and "content" not in e for e in profile["lorebook"])
        assert set(original["stage_secrets"]) == {"stage0", "stage1", "stage2"}
        ElementTree.fromstring(profile["avatar_svg"])
        for e in entries:
            assert_prose(e["demo_reaction"])
            for keyword in e["keywords"]:
                assert e in scan_lorebook(entries, keyword, e["min_affection"])
                assert e not in scan_lorebook(entries, keyword, e["min_affection"] - 1)


def test_settings_health_cors(client):
    assert client.get("/api/health").json() == dict(ok=True, live_llm_configured=False, live_image_configured=False)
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
                                             (XIE, "这是谁的怀表？", "旧怀表"), (KAEL, "看看冰箱", "草莓罐头")])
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


def test_inspiration_phone_and_polaroid(client):
    s = start(client)
    root = path(s)
    phone = client.get(root + "/phone").json()
    assert phone["stage_label"] == "戒备压迫期" and all(phone[k] for k in
        ("battery", "time", "secret_notes", "recent_chats", "search_history", "unsent_drafts"))
    r = turn(client, s, "脱下西装，和我去露台。")
    assert r["session"]["current_location"] == "露台" and "白衬衫" in r["session"]["character_outfit"]
    after = client.get(root + "/phone").json()
    assert after["stage_label"] == "试探动摇期" and after["unsent_drafts"] != phone["unsent_drafts"]
    assert "进口胃药" in str(after["secret_notes"])
    suggestions = post(client, root + "/inspiration")["suggestions"]
    assert [x["style"] for x in suggestions] == ["激进反击", "冷静试探", "示弱拉扯"]
    assert len({x["content"] for x in suggestions}) == 3
    photo = post(client, root + "/polaroid", custom_note="今晚 < & >")
    assert not photo["is_finale"] and "露台" in photo["location_stamp"]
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
    assert major["session"]["current_location"] == "冰岛的黑沙滩"
    assert "冰岛的黑沙滩" in major["new_polaroid"]["location_stamp"]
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
    assert len(client.get("/api/characters").json()) == 3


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
    def build(router, base_url=None, api_key=None):
        return httpx.AsyncClient(transport=httpx.MockTransport(responder),
                                 base_url="https://example.invalid/v1/",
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
    assert data["current_location"] == "走廊" and "露出手腕" in data["outfit"]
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
        assert "".join(data["content"] for _, data in events[:-1]) == prose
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
    first = "窗外雨声渐密。" * 4
    assert len(first) == 28
    seen = []

    async def tokens(*args, **channel):
        for part in [first[:10], first[10:], "他", "说", "话", "时，", "1 < 2。", "\n<", "sta",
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
        assert "".join(data["content"] for _, data in events[:-1]) == prose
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
    assert saved["current_mood"] == meta["mood"] and saved["current_location"] == meta["location"]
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
        assert len(data["history"]) == 3 and data["history"][-2]["content"] == "那张船票呢？"
        assert data["history"][-1]["content"] == state.active(latest["assistant_message"])["content"]
        content = json.dumps({"suggestions": lines}) if lines else "bad JSON"
        return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})

    mock_text(monkeypatch, provider)
    url = path(s) + "/inspiration"
    result = post(client, url)["suggestions"]
    assert [x["style"] for x in result] == ["激进直球", "冷静试探", "欲擒故纵/示弱"]
    assert [x["content"] for x in result] == lines
    lines.clear()
    post(client, "/api/settings", rp_standard_model="fast")
    assert post(client, url)["suggestions"][0]["style"] == "激进反击"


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

    def provider(request):
        assert str(request.url) == GATEWAY + "/api/v3/tts/unidirectional"
        assert request.headers["Authorization"] == "Bearer test"
        assert request.headers["X-Api-Resource-Id"] == "seed-tts-2.0"
        body = json.loads(request.content)
        assert body["model"] == "doubao-seed-tts-2.0"
        params = body["req_params"]
        assert params["audio_params"] == {"format": "mp3", "sample_rate": 24000}
        calls.append((params["speaker"], params["text"]))
        return httpx.Response(200, json={"success": True, "code": 200,
                                         "data": {"audioUrl": f"https://audio.invalid/{len(calls)}.mp3"}})

    def speak(cid, text="再见"):
        return post(client, "/api/tts", character_id=cid, text=text)

    mock_gateway(monkeypatch, provider)
    offline = {"provider": "browser", "audio_url": None}
    post(client, "/api/settings", api_key="other", base_url="https://other.invalid/v1")
    assert speak(LU) == offline
    post(client, "/api/settings", base_url=GATEWAY + "/v1")
    assert speak(LU) == offline
    post(client, "/api/settings", api_key="test")
    for i, (cid, speaker) in enumerate([(LU, "m191"), (XIE, "taocheng"), (KAEL, "liufei")], 1):
        result = speak(cid, ' *“再见”* ')
        assert result == {"provider": "doubao-seed-tts-2.0", "audio_url": f"https://audio.invalid/{i}.mp3"}
        assert speak(cid) == result
        assert calls[-1] == (f"zh_male_{speaker}_uranus_bigtts", "再见")

    for fields, speaker in [({"tags": ["女性"]}, "zh_female_vv_uranus_bigtts"),
                            ({"description": "She is a doctor."}, "zh_female_vv_uranus_bigtts"),
                            ({"description": "医生"}, "zh_male_dayi_saturn_bigtts")]:
        raw = json.dumps({"name": "洛川", "scenario": "海边", **fields})
        card = client.post("/api/characters/import", files={"file": ("card.json", raw)}).json()
        speak(card["id"], "好" * 501 + str(len(calls)))
        assert calls[-1] == (speaker, "好" * 500)
    assert len(calls) == 5  # Both female cards share the same speaker and normalized line.
    post(client, "/api/settings", clear_api_key=True)
    assert speak(LU) == offline


def test_tts_errors_are_not_cached(client, monkeypatch):
    post(client, "/api/settings", base_url=GATEWAY + "/v1", api_key="test")
    responses = iter([httpx.Response(503), httpx.Response(401),
                      httpx.Response(200, json={"success": True, "data": {"audioUrl": "file:///tmp/test"}})])
    mock_gateway(monkeypatch, lambda request: next(responses))
    for expected in [503, 502, 502]:
        assert client.post("/api/tts", json={"character_id": LU, "text": "再见"}).status_code == expected


def test_gateway_polaroid_and_background(client, monkeypatch):
    post(client, "/api/settings", api_key="test", base_url=GATEWAY + "/v1")
    assert client.get("/api/health").json()["live_image_configured"]
    s = start(client, XIE)
    portrait = Path(__file__).resolve().parents[2] / "frontend" / "public" / f"{XIE}.webp"
    data = base64.b64encode(b"image bytes").decode()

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
    assert photo["image_url"] == "data:image/png;base64," + data
    assert client.get(path(s)).json()["active_bg_url"] == photo["image_url"]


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
        content = {"parts": [{"inlineData": {"data": "eHl6"}}]}
        return httpx.Response(200, json={"candidates": [{"content": content}]})

    mock_gateway(monkeypatch, provider)
    s = start(client, cid)
    assert post(client, path(s) + "/polaroid")["image_url"] == "data:image/jpeg;base64,eHl6"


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
        assert len(guest.get("/api/characters").json()) == 3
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
    assert len(client.get("/api/characters").json()) == 3
    assert len(player.get("/api/characters").json()) == 5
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
    assert all(t in str(sheet["items_and_places"]) for t in ("胃药", "露台", "白衬衫"))
    assert "明天" in str(sheet["open_threads"])
    for _ in range(3):
        result = turn(client, s, "继续说")
    assert result["session"]["memory_updated_turn"] == 4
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
            assert request.url.host == "one.invalid" and request.headers["authorization"] == "Bearer first"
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


@pytest.mark.parametrize("cid", [LU, XIE, KAEL])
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
    assert first["session"]["tension"] == min(100, played["tension"] + 3)
    assert first["session"]["trust"] == played["trust"]
    assert post(client, endpoint)["reason"] == "idle_too_short"
    second = post(client, endpoint, simulate_minutes=180)
    assert second["elapsed_label"] == "3 小时后 · 夜色渐深"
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
