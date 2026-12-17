// After installing frontend dependencies, run npm install and npm test in this test directory.
const { test } = require("node:test");
const assert = require("node:assert/strict");
const path = require("node:path");
const { JSDOM } = require("jsdom");
const { createJiti } = require("jiti");
const React = require("react");
const { AppRouterContext } = require("next/dist/shared/lib/app-router-context.shared-runtime");

test("admin billing, telemetry, alert clearing and public gateway settings", async (t) => {
  const dom = new JSDOM("<main></main>", { url: "https://velvet.invalid/velvet/admin" });
  const { window } = dom;
  const { document } = window;
  Object.assign(globalThis, { window, self: window, document, FormData: window.FormData, IS_REACT_ACT_ENVIRONMENT: true });
  globalThis.navigator ??= window.navigator;
  window.HTMLDialogElement.prototype.showModal = function () { this.open = true; };
  window.HTMLDialogElement.prototype.close = function () { this.open = false; };
  process.env.NEXT_PUBLIC_BASE_PATH = "/velvet";
  process.env.NEXT_PUBLIC_API_BASE_URL = "";
  const jiti = createJiti(__filename, { jsx: { runtime: "automatic" }, alias: { "@": path.resolve(__dirname, "../src") } });
  const AdminConsole = jiti("../src/components/AdminConsole.tsx").default;
  const root = require("react-dom/client").createRoot(document.querySelector("main"));
  t.after(() => {
    React.act(() => root.unmount());
    window.close();
  });
  const settings = {
    network_mode: "public", active_network_profile: "public",
    base_url: "https://example.invalid/v1", image_base_url: "https://example.invalid/v1",
    public_base_url: "https://deepseektavern.com/v1", limitless_base_url: "",
    public_rp_model: "rp", public_limitless_model: "old", public_utility_model: "previous", public_image_model: "image", public_video_model: "video",
    rp_standard_model: "rp", rp_limitless_model: "limitless", utility_fast_model: "utility",
    image_model: "image", video_model: "video", embedding_model: "embedding", smtp_host: "", smtp_port: 465,
  };
  const model = { model: "demo", calls: 1, total_tokens: 10, avg_latency_ms: 500, avg_ttft_ms: 120 };
  const alert = { model: "demo", latency_ms: 500, created_at: "2026-01-01T12:00:00Z" };
  let cleared = false;
  let saved;
  globalThis.fetch = async (url, { method, body }) => {
    const { pathname, search } = new URL(url, window.location.href);
    const json = Response.json;
    if (pathname === "/velvet/api/auth/me") return json({ authenticated: true, user: { id: "admin", role: "admin" } });
    if (pathname === "/velvet/api/settings") {
      if (method === "POST") saved = JSON.parse(body);
      return json(settings);
    }
    if (pathname === "/velvet/api/admin/alerts" && search === "?scope=error" && method === "DELETE") {
      cleared = true;
      return json({ ok: true, deleted: 1 });
    }
    if (pathname === "/velvet/api/admin/overview") return json({
      kpis: { total_users: 1, total_sessions: 0, total_turns: 0, total_tokens_window: 10,
              calls_window: 1, total_credits_balance: 0, avg_ttft_ms: 120 },
      daily_series: [{ date: "2026-01-01", messages: 0, calls: 1, active_users: 1 }],
      retention: [], stage_funnel: [], pending_email_codes: [],
      billing: saved
        ? { provider: "deepseektavern.com", budget_used: 3, budget_limit: 0, budget_remaining: 0 }
        : { provider: "openrouter.ai", budget_used: 3, budget_limit: 10, budget_remaining: 7 },
      models: [{ ...model, kind: "video" }, { ...model, kind: "rp_turn" }, { ...model, kind: "reroll", avg_ttft_ms: 0 }],
      recent_alerts: [
        ...(cleared ? [] : [{ ...alert, id: "1", kind: "video", status: "error", error_detail: "视频失败" }]),
        { ...alert, id: "2", kind: "rp_turn", status: "safety_blocked", session_id: "s" },
      ],
    });
    throw new Error("Unexpected request " + url);
  };
  const button = (name) => [...document.querySelectorAll("button")].find((b) => b.textContent.trim() === name);
  // useReport schedules its request on the next timer tick.
  const flushReport = () => React.act(async () => { await new Promise((resolve) => setTimeout(resolve, 0)); });
  const click = (name) => React.act(async () => button(name).click());
  await React.act(async () => root.render(React.createElement(AppRouterContext.Provider, { value: {} },
    React.createElement(AdminConsole))));
  await flushReport();
  assert.match(document.body.textContent, /openrouter.ai网关额度剩余 \$7.00 \/ \$10.00/);
  assert.deepEqual([...document.querySelectorAll("tbody td:nth-child(6)")].map((td) => td.textContent),
    ["—", "120 ms", "—"]);
  const detail = [...document.querySelectorAll("span")].find((el) => el.textContent === "视频失败");
  assert.equal(detail.closest("button"), null);
  assert.match(detail.parentElement.textContent, /系统.*500 ms/);
  assert.equal(detail.parentElement.querySelector("button"), null);
  assert.ok(button("定位会话"));
  globalThis.confirm = () => false;
  await click("清空报错记录");
  assert.equal(cleared, false);
  globalThis.confirm = () => true;
  await click("清空报错记录");
  await flushReport();
  assert.equal(cleared, true);
  assert.equal(button("清空报错记录"), undefined);
  assert.match(document.body.textContent, /安全红线拦截/);
  await click("模型网关");
  assert.ok(document.querySelector('dialog[open][aria-label="模型与网关设置"]'));
  await click("填入 DeepSeek Tavern 公网预设");
  const rp = document.querySelector('[name="public_rp_model"]');
  assert.equal(rp.value, "deepseek-tavern-v2-pro-ooc");
  const unlimited = document.querySelector('[name="public_limitless_model"]');
  assert.equal(unlimited.value, rp.value);
  assert.deepEqual(Array.from(unlimited.list.options, (o) => o.value),
    ["deepseek-tavern-v2-pro-ooc", "deepseek-tavern-v2-pro-low-pure", "claude-fable-5-1-low", "grok-4.6"]);
  assert.deepEqual(Array.from(rp.list.options, (o) => o.value),
    ["deepseek-tavern-v2-pro-ooc", "deepseek-v4-pro", "deepseek-tavern-v2-pro-low-pure",
      "glm-tavern-pro-v2-beta", "claude-fable-5-1-low"]);
  const input = document.querySelector('[name="public_utility_model"]');
  assert.equal(input.value, "claude-haiku-5-5");
  assert.deepEqual(Array.from(input.list.options, (o) => o.value),
    ["claude-haiku-5-5", "deepseek-tavern-v2-pro-ooc", "deepseek-tavern-v2-pro-low-pure", "claude-fable-5-1-low",
      "gemini-3.1-flash-lite", "gemini-3.5-flash-lite", "gemini-3.8-flash", "deepseek-v4-flash"]);
  await click("保存配置");
  await flushReport();
  assert.equal(saved.public_rp_model, "deepseek-tavern-v2-pro-ooc");
  assert.equal(saved.public_limitless_model, saved.public_rp_model);
  assert.equal(saved.public_utility_model, "claude-haiku-5-5");
  assert.equal(document.querySelector("dialog"), null);
  assert.match(document.body.textContent, /deepseektavern.com · 近30日已用 \$3.00/);
});
