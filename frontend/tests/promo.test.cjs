const { test } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const React = require("react");
const { JSDOM } = require("jsdom");
const { createJiti } = require("jiti");
const { AppRouterContext } = require("next/dist/shared/lib/app-router-context.shared-runtime");

process.env.NEXT_PUBLIC_BASE_PATH = "/velvet";
process.env.NEXT_PUBLIC_API_BASE_URL = "";
const jiti = createJiti(__filename, {
  jsx: { runtime: "automatic" }, alias: { "@": path.resolve(__dirname, "../src") },
});
const {
  PROMO_CHARACTERS: cast, PROMO_GENRES: genres, PROMO_MINI_STAGES: stages,
  filterPromoCharacters, pickRandomPromoCharacter, parseStageSegments,
} = jiti("../src/lib/promoData.ts");

test("all built-ins have real WebP pairs, four chapters, phone records and genre coverage", () => {
  const ids = "luchenzhou xielin kael shenqichi peijinxue eve xusi linzhixia guhuaijin suwanyin xiewuwang baili".split(" ");
  assert.deepEqual(cast.map((c) => c.id), ids.map((id) => "char_" + id));
  assert.equal(genres.length, 9);
  assert.deepEqual(filterPromoCharacters("全部"), cast);
  assert.deepEqual(filterPromoCharacters("不存在"), []);
  for (const genre of genres.slice(1)) {
    const filtered = filterPromoCharacters(genre);
    assert.ok(filtered.length && filtered.every((c) => c.category === genre));
  }
  for (const c of cast) {
    assert.ok(genres.slice(1).includes(c.category));
    assert.equal(c.portraitPath, "/" + c.id + ".webp");
    assert.equal(c.scenePath, c.portraitPath.replace("/char_", "/scene_"));
    for (const file of [c.portraitPath, c.scenePath]) {
      const bytes = fs.readFileSync(path.join(__dirname, "../public", file));
      assert.equal(bytes.toString("ascii", 0, 4), "RIFF");
      assert.equal(bytes.toString("ascii", 8, 12), "WEBP");
      assert.equal(bytes.readUInt32LE(4) + 8, bytes.length);
    }
    assert.equal(new Set(c.chapters).size, 4);
    assert.ok(c.teaser && c.tags.length && c.phoneSecret.unsentDraft && c.phoneSecret.secretNote);
    assert.ok(Object.values(c.phoneSecret.recentChat).every(Boolean));
    const draws = Array.from({ length: 11 }, (_, i) => pickRandomPromoCharacter(c.id, () => i / 11));
    assert.deepEqual(draws, cast.filter((other) => other !== c));
  }
  assert.equal(pickRandomPromoCharacter(undefined, () => 0), cast[0]);
  assert.equal(pickRandomPromoCharacter(undefined, () => 0.99999), cast.at(-1));
  assert.deepEqual(parseStageSegments("*推门。*“来了？”*她回眸。*"), [
    { kind: "action", text: "推门。" }, { kind: "speech", text: "“来了？”" }, { kind: "action", text: "她回眸。" },
  ]);
});

test("proxy keeps the original hall and preserves query strings on both promo aliases", () => {
  const conf = fs.readFileSync(path.join(__dirname, "../../deploy/nginx.conf"), "utf8");
  assert.match(conf, /location = \/\s*\{\s*return 302 \/velvet;\s*\}/);
  for (const route of ["/promo", "/promo/"]) {
    assert.ok(conf.replace(/\s+/g, " ").includes("location = " + route + " { return 302 /velvet/promo$is_args$args; }"));
  }
  assert.match(conf, /location \/velvet\s*\{\s*proxy_pass http:\/\/127\.0\.0\.1:3000;/);
});

async function mount(t) {
  const { window } = new JSDOM("<div id='root'></div>", { url: "https://velvet.invalid/velvet/promo" });
  const { document } = window;
  window.matchMedia = (query) => ({ matches: query.includes("reduced-motion") });
  const calls = [];
  const pushed = [];
  const responses = [];
  Object.assign(globalThis, {
    window, document, self: window, IS_REACT_ACT_ENVIRONMENT: true,
    fetch: async (url, options) => {
      calls.push({ url, ...options });
      const data = await responses.shift();
      if (!data) throw new Error("Unexpected request " + url);
      return data instanceof Response ? data : Response.json(data);
    },
  });
  globalThis.navigator ??= window.navigator;
  const { authToken } = jiti("../src/lib/api.ts");
  authToken.set(null);
  const PromoLanding = jiti("../src/components/PromoLanding.tsx").default;
  const root = require("react-dom/client").createRoot(document.getElementById("root"));
  t.after(() => {
    React.act(() => root.unmount());
    window.close();
  });
  const all = (selector) => Array.from(document.querySelectorAll(selector));
  const one = (selector) => document.querySelector(selector);
  const button = (label, parent = document) =>
    [...parent.querySelectorAll("button")].find((b) => b.textContent.trim() === label);
  const click = (el) => React.act(async () => (typeof el === "string" ? button(el) : el).click());
  await React.act(async () => root.render(React.createElement(AppRouterContext.Provider,
    { value: { push: (url) => pushed.push(url) } }, React.createElement(PromoLanding))));
  return { all, one, click, button, calls, responses, pushed, window };
}

test("local stage plays every branch in both modes, cuts to act two and resets the HUD", async (t) => {
  const { all, one, click, calls, window } = await mount(t);
  const tabs = all('[role="tab"]');
  assert.equal(tabs.length, 4);
  const panel = one('[role="tabpanel"]');
  function checkLine(text) {
    const line = one("[data-full-text]");
    assert.equal(line.dataset.fullText, text);
    assert.equal(line.textContent, text.replaceAll("*", ""));
    assert.ok(line.querySelector("em"));
  }
  await React.act(async () => tabs[0].dispatchEvent(new window.KeyboardEvent("keydown", { key: "ArrowLeft", bubbles: true })));
  assert.equal(document.activeElement, tabs[3]);
  for (const [i, stage] of stages.entries()) {
    await click(tabs[i]);
    assert.equal(tabs[i].getAttribute("aria-selected"), "true");
    const c = cast.find((item) => item.id === stage.characterId);
    assert.deepEqual([stage.act1.title, stage.act2.title], c.chapters.slice(0, 2));
    for (const mode of ["Standard", "Limitless"]) {
      const toggle = one(".vp-switch");
      if (mode === "Limitless") await click(toggle);
      assert.equal(toggle.getAttribute("aria-pressed"), String(mode === "Limitless"));
      checkLine(stage.act1["opening" + mode]);
      await click(one("[data-full-text]"));
      assert.equal(one("[data-full-text]").dataset.skip, "true");
      assert.equal(all(".vp-choice").length, 3);
      for (const [j, choice] of stage.choices.entries()) {
        await click(all(".vp-choice")[j]);
        checkLine(choice["reply" + mode]);
        for (const part of [choice.secretClue, choice.reason, "好感 " + (stage.baseAffection + choice.affectionDelta),
          "信任 " + (stage.baseTrust + choice.trustDelta)]) assert.ok(panel.textContent.includes(part), part);
        await click(toggle);
        checkLine(mode === "Standard" ? choice.replyLimitless : choice.replyStandard);
        await click(toggle);
      }
      await click("推进下一幕");
      assert.equal(all(".vp-choice").length, 0);
      checkLine(stage.act2["opening" + mode]);
      assert.ok(panel.textContent.includes(stage.act2.curtainNote));
      await click("回到第一幕重演");
      assert.ok(panel.textContent.includes("好感 " + stage.baseAffection));
      assert.equal(one(".vp-clue"), null);
      if (mode === "Limitless") await click(toggle);
    }
  }
  assert.deepEqual(calls, []);
});

test("filters the cast, reveals one phone at a time and respects reduced motion", async (t) => {
  const { all, one, click, button, window } = await mount(t);
  assert.equal(all("article").length, 12);
  assert.ok(all("img").every((im) => im.alt && im.getAttribute("src").startsWith("/velvet/")));
  const move = () => one("article").dispatchEvent(new window.MouseEvent("pointermove", { bubbles: true, clientX: 32 }));
  move();
  assert.equal(one("article").style.getPropertyValue("--light-x"), "");
  window.matchMedia = () => ({ matches: false });
  move();
  assert.equal(one("article").style.getPropertyValue("--light-x"), "32px");
  for (const [i, c] of cast.entries()) {
    const card = all("article")[i];
    const toggle = button("潜入手机秘密", card);
    await click(toggle);
    assert.equal(toggle.getAttribute("aria-expanded"), "true");
    assert.equal(all(".vp-phone").length, 1);
    const { unsentDraft, secretNote, recentChat } = c.phoneSecret;
    for (const text of [unsentDraft, secretNote, recentChat.sender, recentChat.text, recentChat.time, ...c.chapters])
      assert.ok(card.textContent.includes(text));
  }
  await click("收起手机秘密");
  assert.equal(one(".vp-phone"), null);
  for (const [i, genre] of genres.entries()) {
    await click(all(".vp-genre")[i]);
    assert.deepEqual(all("article h3").map((el) => el.textContent), filterPromoCharacters(genre).map((c) => c.name));
  }
  assert.equal(one("footer").textContent, "虚构剧情 · 所有角色均设定为 18 周岁以上成年人");
});

test("guest login precedes creation, forwards the guest token, and blocks parallel launches", async (t) => {
  const { all, one, click, calls, responses, pushed } = await mount(t);
  await click(all('[role="tab"]')[2]);
  const pending = Promise.withResolvers();
  responses.push(pending.promise, { token: "guest" }, { id: "new/session" });
  await click("与当前主角免注册开局");
  assert.equal(one(".vp-actions button").getAttribute("aria-busy"), "true");
  await click("立即试玩");
  assert.equal(calls.length, 1);
  await React.act(async () => pending.resolve({ authenticated: false }));
  assert.deepEqual(calls.map((c) => c.method + " " + c.url),
    ["GET /velvet/api/auth/me", "POST /velvet/api/auth/guest", "POST /velvet/api/sessions"]);
  assert.equal(calls[2].headers.Authorization, "Bearer guest");
  assert.deepEqual(JSON.parse(calls[2].body), { character_id: "char_eve" });
  assert.deepEqual(pushed, ["/play/new%2Fsession"]);
});

test("signed-in visitors resume a match or create for another lead, and launch errors are dismissible", async (t) => {
  const { all, one, click, button, calls, responses, pushed } = await mount(t);
  const auth = { authenticated: true };
  const rows = [{ id: "old", character_id: cast[1].id }, { id: "match", character_id: cast[0].id }];
  responses.push(auth, rows, auth, rows, { id: "created" }, Response.json({ detail: "试用暂不可用" }, { status: 503 }));
  await click("接着这段正式入戏");
  assert.deepEqual(pushed, ["/play/match"]);
  assert.equal(calls.length, 2);
  await click(button("立即试玩", all("article")[3]));
  assert.equal(calls.length, 5);
  assert.deepEqual(JSON.parse(calls[4].body), { character_id: cast[3].id });
  assert.deepEqual(pushed, ["/play/match", "/play/created"]);
  await click("立即试玩");
  assert.match(one('[role="alert"]').textContent, /试用暂不可用.*进入游戏大厅/);
  assert.equal(one('[role="alert"] a').getAttribute("href"), "/");
  await click(one('[aria-label="关闭错误提示"]'));
  assert.equal(one('[role="alert"]'), null);
  assert.equal(button("立即试玩").disabled, false);
});

test("roulette never repeats the last lead, reveals the right whisper and launches that lead", async (t) => {
  const { one, click, calls, responses, pushed } = await mount(t);
  const result = one("#destiny-cta");
  let last;
  for (let i = 0; i < 6; i++) {
    await click("随机抽选今夜对手戏");
    const winner = cast.find((c) => result.textContent.includes(c.title));
    assert.ok(winner && winner !== last);
    assert.ok(result.textContent.includes(winner.phoneSecret.unsentDraft));
    last = winner;
  }
  responses.push({ authenticated: true }, [], { id: "destiny" });
  await click("与 TA 开启试玩");
  assert.equal(JSON.parse(calls[2].body).character_id, last.id);
  assert.deepEqual(pushed, ["/play/destiny"]);
});

test("animated roulette locks the draw and only allows launching after the final frame", async (t) => {
  const { window, click, button, one } = await mount(t);
  window.matchMedia = () => ({ matches: false });
  let tick;
  window.setInterval = (fn) => { tick = fn; return 1; };
  window.clearInterval = () => { tick = null; };
  const draw = button("随机抽选今夜对手戏");
  await click(draw);
  const portraits = new Set();
  for (let i = 0; tick && i < 20; i++) {
    assert.equal(draw.disabled, true);
    assert.equal(button("与 TA 开启试玩"), undefined);
    await React.act(async () => tick());
    portraits.add(one("#destiny-cta .vp-portrait").src);
  }
  assert.ok(portraits.size > 1);
  assert.equal(draw.disabled, false);
  assert.ok(button("与 TA 开启试玩"));
});
