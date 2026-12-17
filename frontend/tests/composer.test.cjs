const { test } = require("node:test");
const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const path = require("node:path");
const { JSDOM } = require("jsdom");
const { createJiti } = require("jiti");
const React = require("react");

const choices = ["追问密信的来历", "收起纸笔，走近门边", "听听门外的脚步声"];

function setup(t) {
  const { window } = new JSDOM("<main></main>");
  const { document } = window;
  Object.assign(globalThis, { window, self: window, document, IS_REACT_ACT_ENVIRONMENT: true });
  globalThis.navigator ??= window.navigator;
  const jiti = createJiti(__filename, { jsx: { runtime: "automatic" }, alias: { "@": path.resolve(__dirname, "../src") } });
  const root = require("react-dom/client").createRoot(document.querySelector("main"));
  t.after(() => {
    React.act(() => root.unmount());
    window.close();
  });
  const click = (selector) => React.act(async () => document.querySelector(selector).click());
  return { window, document, root, jiti, click };
}

function mount(t) {
  const { window, document, root, jiti, click } = setup(t);
  const { Composer } = jiti("../src/components/Composer.tsx");
  const sent = [];
  let finish;
  function Player({ scene, options, busy }) {
    const [pending, setPending] = React.useState(false);
    return React.createElement(Composer, {
      s: { scene_play_mode: scene, pinned_memories: [], messages: [{ active_index: 0, variants: [{ choices: options }] }] },
      busy: busy || pending,
      pending,
      stop: () => finish(false),
      send: (content) => {
        sent.push(content);
        setPending(true);
        return new Promise((resolve) => {
          finish = (ok) => {
            setPending(false);
            resolve(ok);
          };
        });
      },
    });
  }
  const render = (scene = false, options = choices, busy = false) =>
    React.act(() => root.render(React.createElement(Player, { scene, options, busy })));
  render();
  const input = document.querySelector("textarea");
  const type = (value) => React.act(() => {
    Object.getOwnPropertyDescriptor(window.HTMLTextAreaElement.prototype, "value").set.call(input, value);
    input.dispatchEvent(new window.Event("input", { bubbles: true }));
  });
  const enter = () => React.act(async () => {
    input.dispatchEvent(new window.KeyboardEvent("keydown", { key: "Enter", bubbles: true }));
  });
  return { input, sent, type, enter, click, render, document, resolve: (ok) => React.act(async () => finish(ok)) };
}

test("Enter and Send clear before completion, restore on failure or Stop, and stay empty on success", async (t) => {
  const { input, sent, type, enter, click, document, resolve } = mount(t);
  type("  写了写了  ");
  assert.equal(document.querySelector(".chat-choices"), null);
  await enter();
  assert.deepEqual(sent, ["写了写了"]);
  assert.equal(input.value, "");
  assert.equal(input.readOnly, true);
  assert.equal(input.placeholder, "正在演绎…");
  assert.equal(document.querySelector(".chat-choices"), null);
  await resolve(false);
  assert.equal(input.value, "写了写了");
  assert.equal(input.readOnly, false);
  await click(".send");
  assert.equal(input.value, "");
  await click('[title="停止生成"]');
  assert.equal(input.value, "写了写了");
  await click(".send");
  await resolve(true);
  assert.equal(input.value, "");
  assert.equal(document.querySelectorAll(".chat-choice").length, 3);
});

test("chat pills recover failures and respect drafts even with the legacy layout flag", async (t) => {
  const { input, sent, type, render, click, document, resolve } = mount(t);
  render(false, []);
  assert.equal(document.querySelector(".chat-choices"), null);
  render(false, choices, true);
  assert.ok(document.querySelector(".chat-choice").disabled);
  render();
  assert.deepEqual([...document.querySelectorAll(".chat-choice")].map((b) => b.title), choices);
  await click(".chat-choice:nth-child(2)");
  assert.deepEqual(sent, [choices[1]]);
  assert.equal(document.querySelector(".chat-choices"), null);
  await resolve(false);
  assert.equal(input.value, choices[1]);
  type("自己的草稿");
  render(true);
  assert.equal(input.value, "自己的草稿");
  assert.equal(input.placeholder, "输入台词或行动，Shift + Enter 换行");
  assert.equal(document.querySelector(".chat-choices"), null);
  assert.equal(document.querySelector(".choices"), null);
  type("");
  await click(".chat-choice");
  assert.equal(document.querySelector(".chat-choices"), null);
  await resolve(false);
  assert.equal(input.value, choices[0]);
  assert.deepEqual(sent, [choices[1], choices[0]]);
});

async function mountStage(t, { desktop = false, affection = 20, scene = false } = {}) {
  const { window, document, root, jiti, click } = setup(t);
  window.matchMedia = () => ({ matches: desktop, addEventListener() {}, removeEventListener() {} });
  const { AppRouterContext } = require("next/dist/shared/lib/app-router-context.shared-runtime");
  const Stage = jiti("../src/components/Stage.tsx").default;
  const { api } = jiti("../src/lib/api.ts");
  const message = (seq, role, content) => ({
    id: String(seq), seq, role, active_index: 0, variants: [{ content, choices }],
  });
  const opening = message(1, "assistant", "你想问什么？");
  const saved = { id: "s", character_id: "c", messages: [opening], turn_count: 0, scene_play_mode: scene,
    current_location: "诏狱", current_mood: "克制", stage_label: "初遇", unlocked_secret_count: 0, scene_index: 0, scene_turn_count: 0, next_scene_title: "风雪",
    transition_options: ["走侧门", "接路引"], affection, trust: 10, triggered_lore_ids: [],
    pinned_memories: [], diaries: [], moments: [] };
  t.mock.method(api, "authMe", async () => ({ authenticated: true, user: { id: "player" } }));
  t.mock.method(api, "settings", async () => ({}));
  t.mock.method(api, "profile", async () => ({ id: "c", name: "裴烬雪", title: "红烛", initial_location: "诏狱",
    synopsis: "红烛照亮书信", chapter_clue: "留意印泥", secret_count: 0, is_owner: true, lorebook: [], avatar_svg: "" }));
  t.mock.method(api, "session", async () => structuredClone(saved));
  const turn = t.mock.method(api, "turn", (_id, _text, _chunk, signal) =>
    new Promise((_, reject) => signal.addEventListener("abort", () => reject(signal.reason))));
  await React.act(async () => root.render(React.createElement(AppRouterContext.Provider, { value: {} },
    React.createElement(Stage, { id: saved.id }))));
  return { window, document, click, api, turn, saved, message, input: document.querySelector("textarea") };
}

test("Stage restores a stopped turn only when the server has not committed it", async (t) => {
  const { click, saved, message, input, document } = await mountStage(t);
  await click(".chat-choice");
  await click('[title="停止生成"]');
  assert.equal(input.value, choices[0]);
  await click(".send");
  assert.equal(input.value, "");
  saved.turn_count = 1;
  saved.messages = [...saved.messages, message(2, "user", choices[0]), message(3, "assistant", "看印泥。")];
  await click('[title="停止生成"]');
  assert.equal(input.value, "");
  assert.equal(document.querySelector(".mine").textContent, choices[0]);
});

test("Stage keeps writing and sending enabled while the bulb loads and refreshes", async (t) => {
  const { window, click, api, input, document, turn } = await mountStage(t);
  let resolve;
  const inspire = t.mock.method(api, "inspire", () => new Promise((done) => { resolve = done; }));
  const finish = (content) => React.act(async () => resolve({ suggestions: [{ style: "试探", content }] }));
  const bulb = document.querySelector(".bulb");
  await click(".bulb");
  assert.deepEqual(inspire.mock.calls[0].arguments, ["s", false]);
  assert.ok(bulb.disabled && bulb.querySelector(".animate-spin"));
  assert.equal(input.readOnly, false);
  React.act(() => {
    Object.getOwnPropertyDescriptor(window.HTMLTextAreaElement.prototype, "value").set.call(input, "草稿");
    input.dispatchEvent(new window.Event("input", { bubbles: true }));
  });
  assert.equal(document.querySelector(".send").disabled, false);
  await finish("第一条");
  assert.equal(bulb.disabled, false);
  const refresh = document.querySelector(".ideas h3 button");
  assert.equal(refresh.textContent.trim(), "换一批");
  await React.act(async () => refresh.click());
  assert.deepEqual(inspire.mock.calls[1].arguments, ["s", true]);
  assert.ok(refresh.disabled && refresh.querySelector(".animate-spin"));
  await finish("新灵感");
  assert.equal(document.querySelector(".ideas p").textContent, "新灵感");
  assert.equal(input.value, "草稿");
  await click(".bulb");
  assert.equal(document.querySelector(".ideas"), null);
  assert.equal(inspire.mock.callCount(), 2);
  await click(".bulb");
  await click(".send");
  const [, text, append, , status] = turn.mock.calls[0].arguments;
  assert.equal(text, "草稿");
  await finish("过期灵感");
  assert.equal(document.querySelector(".ideas"), null);
  React.act(() => status("角色正在酝酿神态与台词…"));
  assert.equal(document.querySelector(".progress").textContent, "角色正在酝酿神态与台词…");
  React.act(() => append("他抬起头。"));
  assert.equal(document.querySelector(".progress").textContent, "正在演绎");
  await click('[title="停止生成"]');
});

test("Story suppresses bystander TTS buttons and formats player *action* segments cleanly", async (t) => {
  const { document, root, jiti } = setup(t);
  const { parseProse, isBystanderSpeech, Story } = jiti("../src/components/Story.tsx");
  const sample = [
    "*席上顿时响起一阵善意的哄笑。*",
    '"真配。"',
    "*有人偏要转过来问。*",
    '"沈知微，你说呢？"',
    "*陆沉舟侧过脸，目光落在你手指上。*",
    '"今晚，我要跟谁订婚？"',
    '"黑曜石集团特别悬赏。九千万信用点。"',
    "*电子女声甜得像融化的糖。*",
    '"沈总，您方才已经是最高价了。"',
  ].join("\n\n");
  const blocks = parseProse(sample);
  const speeches = blocks
    .map((b, idx) => (b.type === "speech" ? { text: b.text, bystander: isBystanderSpeech(blocks, idx) } : null))
    .filter(Boolean);
  assert.deepEqual(speeches, [
    { text: "真配。", bystander: true },
    { text: "沈知微，你说呢？", bystander: true },
    { text: "今晚，我要跟谁订婚？", bystander: false },
    { text: "黑曜石集团特别悬赏。九千万信用点。", bystander: true },
    { text: "沈总，您方才已经是最高价了。", bystander: true },
  ]);

  const noop = async () => true;
  const session = {
    id: "s1",
    character_id: "char_luchenzhou",
    current_mood: "克制",
    scene_play_mode: false,
    messages: [
      { id: "m1", seq: 1, role: "assistant", active_index: 0, variants: [{ content: sample, choices: [] }] },
      { id: "m2", seq: 2, role: "user", active_index: 0, variants: [{ content: "*推开酒杯* 我不喝青桃酒。", choices: [] }] },
    ],
  };
  await React.act(async () =>
    root.render(
      React.createElement(Story, {
        session,
        pending: "",
        partial: "",
        statusLabel: "",
        busy: false,
        edit: noop,
        pin() {},
        branch() {},
        rewind() {},
      }),
    ),
  );
  // Only the lead character's line gets a .wave TTS button!
  assert.equal(document.querySelectorAll(".spoken").length, 5);
  assert.equal(document.querySelectorAll(".spoken .wave").length, 1);
  // Player action asterisks are stripped and rendered inside <em class="mine-action">.
  const actionEm = document.querySelector(".mine .mine-action");
  assert.ok(actionEm);
  assert.equal(actionEm.textContent, "推开酒杯");
  assert.equal(document.querySelector(".mine").textContent, "推开酒杯 我不喝青桃酒。");
});

test("Stage opens directly to the story with no layout switches in either menu", async (t) => {
  const { click, document, input } = await mountStage(t);
  assert.equal(document.querySelector(".compliance").textContent, "虚构剧情 · 所有角色均设定为 18 周岁以上成年人");
  assert.ok(input && !input.readOnly);
  assert.equal(document.querySelectorAll(".chat-choice").length, 3);
  assert.equal(document.querySelector(".scene-director-bar, .scene-director-console, .scene-lock, .quick, .summary"), null);
  assert.doesNotMatch(document.body.textContent, /切入下一幕|留在本幕自由聊天|退出闲聊|上帝视角前史|红烛照亮书信/);
  assert.match(document.querySelector(".identity").textContent, /诏狱/);
  assert.ok(document.querySelector('[aria-label="Limitless"]'));
  await click('[aria-label="剧场菜单"]');
  const menu = document.querySelector(".stage-menu").textContent;
  for (const label of ["角色档案 & 故事书", "私密手记", "切换故事线", "模型与图像 API 设置"]) {
    assert.ok(menu.includes(label));
  }
  assert.doesNotMatch(menu, /切换全屏沉浸模式|切换标准剧场布局/);
  await click('[aria-label="剧场菜单"]');
  assert.equal(document.querySelector(".stage-menu"), null);
  await click('[title="更多功能"]');
  assert.deepEqual([...document.querySelectorAll(".more button span")].map((el) => el.textContent), [
    "小手机", "拍立得", "动态影像", "私密手记", "回忆相册", "玩家角色卡", "已置顶记忆",
    "如果 · 分支", "记忆档案", "时光流逝", "开启新局",
  ]);
  await click('[title="更多功能"]');
  assert.equal(document.querySelector(".more"), null);
  assert.equal(document.querySelector("textarea"), input);
});

test("Legacy sessions keep the split stage, full history and chat pills across collapse and reveal", async (t) => {
  const { click, document, saved, message, turn, input } = await mountStage(t, { desktop: true, scene: true });
  assert.ok(document.querySelector(".stage-body > aside + section.chat"));
  assert.equal(document.querySelector(".stage.scene, .scene-actor, .choices, .reveal"), null);
  assert.equal(document.querySelectorAll(".chat-choices .chat-choice").length, 3);
  turn.mock.mockImplementationOnce(async () => ({
    session: { ...saved, turn_count: 1 }, newly_triggered_lores: [],
    user_message: message(2, "user", choices[0]), assistant_message: message(3, "assistant", "看印泥。"),
  }));
  await click(".chat-choice");
  assert.match(document.querySelector(".scroll").textContent, /你想问什么？.*追问密信的来历.*看印泥。/);

  await click('[title="收起舞台"]');
  assert.equal(document.querySelector("aside"), null);
  assert.equal(document.querySelector(".stage-nav > .identity + .reveal").textContent, "显示舞台");
  assert.ok(document.querySelector(".collapsed .stage-body > section.chat:only-child"));
  const css = readFileSync(path.resolve(__dirname, "../src/app/stage.css"), "utf8");
  assert.match(css, /^\.chat\s*\{[^}]*\bwidth:\s*100%/m);
  assert.doesNotMatch(css, /\.chat\s*\{[^}]*max-width:\s*60%/);
  await click('.stage-nav [title="显示舞台"]');
  assert.ok(document.querySelector(".stage-body > aside + section.chat"));
  assert.equal(document.querySelector(".reveal"), null);
  assert.equal(document.querySelector("textarea"), input);
});

test("Desktop portrait keeps the synopsis, two meters and video generation in the dossier", async (t) => {
  const { click, document } = await mountStage(t, { desktop: true });
  assert.ok(document.querySelector('[aria-label="剧场菜单"]'));
  assert.match(document.querySelector(".stage-hud").textContent, /裴烬雪初遇.*20.*克制.*诏狱/);
  assert.equal(document.querySelector('.stage-presence svg.lucide-smile[width="14"] + span.truncate').textContent, "克制");
  assert.equal(document.querySelector('.stage-presence svg.lucide-map-pin[width="14"] + span.truncate').textContent, "诏狱");
  assert.equal(document.querySelector('.identity .nav-location svg.lucide-map-pin[width="12"] + span.truncate').textContent, "诏狱");
  assert.equal(document.querySelector(".stage-telemetry"), null);
  assert.doesNotMatch(document.body.textContent, /羁绊评判标准|戏剧张力|解锁秘密|生成动态封面|红烛照亮书信/);
  await click(".stage-switch");
  const profile = document.querySelector(".profile-info");
  assert.match(profile.textContent, /故事前史.*红烛照亮书信.*留意印泥.*生成动态封面.*好感度.*信任度.*过往秘密 · 故事书/);
  assert.equal(profile.querySelectorAll(".stats > div").length, 2);
  assert.doesNotMatch(profile.textContent, /羁绊评判标准|戏剧张力/);
  await click(".stage-switch");
  assert.ok(document.querySelector(".stage-hud"));
});

test("Poster keeps category and owner actions while the cover opens the preview", async (t) => {
  const { window, document, root, jiti, click } = setup(t);
  window.HTMLDialogElement.prototype.showModal = function () { this.open = true; };
  window.HTMLDialogElement.prototype.close = function () { this.open = false; };
  const { AppRouterContext } = require("next/dist/shared/lib/app-router-context.shared-runtime");
  const Discover = jiti("../src/app/page.tsx").default;
  const { api } = jiti("../src/lib/api.ts");
  const card = { id: "c", name: "裴烬雪", category: "古风", tags: [], is_owner: true, is_builtin: false, avatar_svg: "" };
  t.mock.method(api, "authMe", async () => ({ authenticated: false }));
  t.mock.method(api, "settings", async () => ({}));
  t.mock.method(api, "characters", async () => [card]);
  let finishPreview;
  const preview = t.mock.method(api, "previewCharacter", () => new Promise((resolve) => { finishPreview = resolve; }));
  await React.act(async () => root.render(React.createElement(AppRouterContext.Provider, { value: {} },
    React.createElement(Discover))));
  const poster = document.querySelector(".poster");
  assert.doesNotMatch(poster.textContent, /预览序幕/);
  assert.equal(poster.querySelector('.poster-top svg.lucide-book-open[width="15"] + b.truncate').textContent, card.category);
  assert.deepEqual([...poster.querySelectorAll(".poster-top > .ml-auto button")].map((b) => b.getAttribute("aria-label")),
    ["编辑角色 裴烬雪", "删除角色 裴烬雪", "收藏 裴烬雪"]);
  await click('.cover-hit[aria-label="预览 裴烬雪"]');
  assert.deepEqual(preview.mock.calls[0].arguments, [card.id]);
  assert.ok(poster.querySelector('.poster-top [aria-label="加载中"]'));
  await React.act(async () => finishPreview({ ...card, first_message: "你想问什么？" }));
  assert.equal(poster.querySelector('.poster-top [aria-label="加载中"]'), null);
  assert.match(document.querySelector("dialog[open]").textContent, /预览序幕 · 裴烬雪.*你想问什么？/);
});

test("Stage keeps a continuous stream, marks automatic cuts and only toasts affection and location", async (t) => {
  const { window, click, document, saved, message, turn } = await mountStage(t);
  const action = "一起去侧门吧";
  const reply = message(3, "assistant", "拿好路引。");
  reply.variants[0].choices = [...choices.slice(0, 2), action];
  reply.variants[0].state_delta = { reason: "看穿她袖中路引的私心" };
  const chat = { ...saved, scene_turn_count: 2, turn_count: 2, affection: 26, trust: 13 };
  turn.mock.mockImplementationOnce(async () => ({
    session: chat, newly_triggered_lores: [], user_message: message(2, "user", choices[0]), assistant_message: reply,
  }));
  await click(".chat-choice");
  assert.equal(document.querySelector(".toast").textContent.trim(), "好感 +6 · 看穿她袖中路引的私心");
  assert.equal(document.querySelector(".scene-cut-divider"), null);
  const next = message(5, "assistant", "门外大雪。");
  next.variants[0].state_delta = { scene_advance: true, current_location: "侧门" };
  turn.mock.mockImplementationOnce(async () => ({
    session: { ...chat, scene_index: 1, scene_turn_count: 0, current_location: "侧门", trust: 17 },
    newly_triggered_lores: [], user_message: message(4, "user", action), assistant_message: next,
  }));
  await click(".chat-choice:nth-child(3)");
  assert.equal(turn.mock.calls[1].arguments[1], action);
  assert.equal(document.querySelector(".toast").textContent.trim(), "✦ 场景切换至「侧门」");
  assert.match(document.querySelector(".scroll").textContent, /拿好路引.*一起去侧门吧.*✦ 场景转换 · 侧门.*门外大雪/);
  assert.equal(document.querySelectorAll(".scene-cut-divider").length, 1);
  assert.equal(document.querySelector(".scene-chat-fold, [title=上一版本], [title=下一版本], .message-menu"), null);
  const more = 'article:last-child [title="更多消息操作"]';
  await click(more);
  assert.deepEqual([...document.querySelectorAll(".message-menu button")].map((b) => b.title),
    ["改写台词", "置顶记忆", "从此处分支", "回退此轮"]);
  React.act(() => document.body.dispatchEvent(new window.Event("pointerdown", { bubbles: true })));
  assert.equal(document.querySelector(".message-menu"), null);
  await click(more);
  await click('[title="改写台词"]');
  assert.equal(document.querySelector(".message-menu"), null);
  assert.equal(document.querySelector('[aria-label="改写台词"]').value, "门外大雪。");
});

test("Legacy markers do not duplicate dividers and only multiple variants show navigation", async (t) => {
  const { click, document, saved, message, turn } = await mountStage(t, { affection: 100 });
  const reply = message(3, "assistant", "雪停了。");
  reply.variants[0].state_delta = { scene_advance: true, reason: "守住两人之间的承诺" };
  reply.variants.push({ ...reply.variants[0], content: "雪又落下。" });
  turn.mock.mockImplementation(async () => ({
    session: { ...saved, scene_index: 1, current_location: "侧门", trust: 11 },
    newly_triggered_lores: [], user_message: message(2, "system_event", "【第 2 幕 · 风雪】"), assistant_message: reply,
  }));
  await click(".chat-choice");
  assert.deepEqual([...document.querySelectorAll(".scene-cut-divider")].map((p) => p.textContent), ["✦ 第 2 幕 · 风雪"]);
  assert.equal(document.querySelectorAll('[title="上一版本"]').length, 1);
  assert.match(document.querySelector(".toast").textContent, /好感度已满 · 守住两人之间的承诺/);
  assert.doesNotMatch(document.querySelector(".toast").textContent, /信任|MAX/);
});

test("Trust-only changes do not trigger a score notification", async (t) => {
  const { click, document, saved, message, turn } = await mountStage(t);
  turn.mock.mockImplementation(async () => ({
    session: { ...saved, trust: 12 }, newly_triggered_lores: [],
    user_message: message(2, "user", choices[0]), assistant_message: message(3, "assistant", "雪停了。"),
  }));
  await click(".chat-choice");
  assert.equal(document.querySelector(".toast"), null);
});
