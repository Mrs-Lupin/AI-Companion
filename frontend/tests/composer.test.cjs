const { test } = require("node:test");
const assert = require("node:assert/strict");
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

test("chat pills send once and recover failures without overwriting ScenePlay drafts", async (t) => {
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
  assert.equal(document.querySelector(".chat-choices"), null);
  assert.equal(document.querySelectorAll(".choices .option").length, 3);
  await click(".choices .option");
  assert.equal(document.querySelector(".choices"), null);
  await resolve(false);
  assert.equal(input.value, "自己的草稿");
  assert.deepEqual(sent, [choices[1], choices[0]]);
});

async function mountStage(t, chat = true, affection = 20) {
  const { window, document, root, jiti, click } = setup(t);
  window.matchMedia = () => ({ matches: false, addEventListener() {}, removeEventListener() {} });
  const { AppRouterContext } = require("next/dist/shared/lib/app-router-context.shared-runtime");
  const Stage = jiti("../src/components/Stage.tsx").default;
  const { api } = jiti("../src/lib/api.ts");
  const message = (seq, role, content) => ({
    id: String(seq), seq, role, active_index: 0, variants: [{ content, choices }],
  });
  const opening = message(1, "assistant", "你想问什么？");
  const saved = { id: "s", character_id: "c", messages: [opening], turn_count: 0,
    current_location: "诏狱", scene_index: 0, scene_turn_count: 0, next_scene_title: "风雪",
    transition_options: ["走侧门", "接路引"], affection, trust: 10, triggered_lore_ids: [],
    pinned_memories: [], diaries: [], moments: [] };
  t.mock.method(api, "authMe", async () => ({ authenticated: true, user: { id: "player" } }));
  t.mock.method(api, "settings", async () => ({}));
  t.mock.method(api, "profile", async () => ({ id: "c", name: "裴烬雪", title: "红烛", initial_location: "诏狱", lorebook: [], avatar_svg: "" }));
  t.mock.method(api, "session", async () => structuredClone(saved));
  const turn = t.mock.method(api, "turn", (_id, _text, _chunk, signal) =>
    new Promise((_, reject) => signal.addEventListener("abort", () => reject(signal.reason))));
  await React.act(async () => root.render(React.createElement(AppRouterContext.Provider, { value: {} },
    React.createElement(Stage, { id: saved.id }))));
  if (chat) await click(".scene-stay");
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

test("Stage folds chat, locks the current scene and transitions with the selected choice", async (t) => {
  const { window, click, document, api, saved, message, turn } = await mountStage(t, false);
  assert.equal(document.querySelector(".compliance").textContent, "虚构剧情 · 所有角色均设定为 18 周岁以上成年人");
  assert.equal(document.querySelector("textarea"), null);
  assert.match(document.querySelector(".scene-stay").textContent, /留在本幕自由聊天/);
  await click(".scene-stay");
  assert.ok(document.querySelector("textarea"));
  assert.match(document.querySelector(".scene-lock").textContent, /诏狱/);
  const chat = { ...saved, scene_turn_count: 1, turn_count: 1, affection: 26, trust: 13 };
  const reply = message(3, "assistant", "拿好路引。");
  reply.variants[0].state_delta = { reason: "看穿她袖中路引的私心" };
  turn.mock.mockImplementation(async () => ({
    session: chat, newly_triggered_lores: [], user_message: message(2, "user", choices[0]), assistant_message: reply,
  }));
  await click(".chat-choice");
  assert.match(document.querySelector(".toast").textContent, /好感 \+6 · 信任 \+3（看穿她袖中路引的私心）/);
  await click(".scene-exit");
  assert.equal(document.querySelector("textarea"), null);
  assert.equal(document.querySelector(".scene-chat-fold details").open, false);
  await click(".scene-chat-fold summary");
  await React.act(async () => document.querySelector(".scene-chat-fold details").dispatchEvent(new window.Event("toggle")));
  assert.equal(document.querySelector(".scene-chat-fold details").open, true);
  assert.equal(document.querySelector(".scene-chat-fold .mine").textContent, choices[0]);
  const advance = t.mock.method(api, "advanceScene", async () => ({
    session: { ...chat, scene_index: 1, scene_turn_count: 0, current_scene_title: "风雪", current_location: "侧门" },
    newly_triggered_lores: [], user_message: message(4, "system_event", "【第 2 幕 · 风雪】"),
    assistant_message: message(5, "assistant", "门外大雪。"),
  }));
  await click(".scene-options button");
  assert.deepEqual(advance.mock.calls[0].arguments.slice(0, 2), ["s", "走侧门"]);
  assert.equal(document.querySelectorAll(".scene-chapter").length, 2);
  assert.match(document.querySelector(".toast").textContent, /已进入第 2 幕/);
  await click(".scene-modes button:nth-child(2)");
  assert.doesNotMatch(document.querySelector(".scroll").textContent, /拿好路引/);
  assert.match(document.querySelector(".scroll").textContent, /门外大雪/);
});

test("Direct scene advance at maximum affection still explains trust changes", async (t) => {
  const { click, document, api, saved, message } = await mountStage(t, false, 100);
  const reply = message(3, "assistant", "雪停了。");
  reply.variants[0].state_delta = { reason: "守住两人之间的承诺" };
  const advance = t.mock.method(api, "advanceScene", async () => ({
    session: { ...saved, scene_index: 1, current_scene_title: "风雪", current_location: "侧门", trust: 11 },
    newly_triggered_lores: [], user_message: message(2, "system_event", "【第 2 幕 · 风雪】"),
    assistant_message: reply,
  }));
  await click(".scene-transition.direct");
  assert.equal(advance.mock.calls[0].arguments[1], undefined);
  assert.match(document.querySelector(".toast").textContent, /好感度已满 \(100 MAX\) · 信任 \+1（守住两人之间的承诺）/);
});
