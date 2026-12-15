"use client";
import { useRouter } from "next/navigation";
import { useEffect, useEffectEvent, useRef, useState } from "react";
import {
  ArrowLeft,
  ChevronDown,
  GitBranch,
  BookHeart,
  Infinity as InfinityIcon,
  PanelLeftOpen,
  Eye,
  Trash2,
  Pin,
  KeyRound,
  Settings2,
  X,
} from "lucide-react";
import { api, ApiError, playUrl, reason, syncLegacyBookmarks, watchAccount } from "@/lib/api";
import type {
  AuthState,
  Session,
  Profile,
  Persona,
  Phone,
  SessionRow,
  Lore,
  Moment,
  SessionPatch,
  Suggestion,
  Settings,
} from "@/lib/types";
import { Loading, Modal, Portrait, Picture, HistoryList, safeImage, illustrated } from "./UI";
import { Dossier } from "./Profile";
import { Story, type Edit } from "./Story";
import { Composer, type Tool } from "./Composer";
import { AuthModal, OfflineBanner, SettingsForm } from "./Creator";
import { MemoryArchive, TimeSkip, WhatIf, Personas, PhoneView, Photo, Notebook } from "./Extras";

const titles = {
  memory: "记忆档案",
  timeskip: "时光流逝 · 角色主动消息",
  settings: "模型与图像 API 设置",
  phone: "小手机",
  photo: "拍立得",
  branch: "如果 · 平行世界",
  diary: "羁绊里程碑 · 私密手记",
  album: "羁绊里程碑 · 回忆相册",
  fresh: "开启新局",
  persona: "玩家角色卡",
  pins: "已置顶记忆",
  pin: "置顶记忆",
  timelines: "切换故事线",
  lore: "过往秘密 · 故事书",
  profile: "角色档案",
};
type Panel = keyof typeof titles;
type Game = { s: Session; c: Profile };

async function load(id: string): Promise<Game> {
  const s = await api.session(id);
  return { s, c: await api.profile(s.character_id, id) };
}
export default function Stage({ id }: { id: string }) {
  const router = useRouter();
  const [game, setGame] = useState<Game>();
  const [account, setAccount] = useState<{ auth: AuthState; settings: Settings }>();
  const [error, setError] = useState("");
  const [attempt, setAttempt] = useState(0);
  useEffect(watchAccount, []);
  useEffect(() => {
    let stale = false;
    async function openSession() {
      const [auth, settings] = await Promise.all([api.authMe(), api.settings()]);
      if (stale) return;
      setAccount({ auth, settings });
      if (!auth.authenticated) return;
      const current = await load(id);
      if (!stale) setGame(current);
    }
    openSession().catch((e) => {
      if (stale) return;
      if (e instanceof ApiError && e.status === 401) {
        setAccount((old) => old && { ...old, auth: { ...old.auth, authenticated: false, user: null } });
      } else {
        setError(reason(e));
      }
    });
    return () => {
      stale = true;
    };
  }, [id, attempt]);

  function retry() {
    setError("");
    setAccount(undefined);
    setGame(undefined);
    setAttempt((n) => n + 1);
  }
  if (account && !account.auth.authenticated) {
    return (
      <AuthModal
        hasAnyUsers={account.auth.has_any_users}
        close={() => router.push("/")}
        onAuthenticated={() => {
          // Discovery retries a failed import from the retained local copy.
          void syncLegacyBookmarks().catch(() => {});
          retry();
        }}
      />
    );
  }
  return game && account ? (
    <Player
      key={game.s.id}
      initial={game}
      initialSettings={account.settings}
      isAdmin={account.auth.user?.role === "admin"}
      retry={retry}
    />
  ) : (
    <main className="empty min-h-dvh">
      {error ? (
        <>
          <p role="alert">{error}</p>
          <button onClick={() => router.push("/")} className="secondary">
            返回探索
          </button>
        </>
      ) : (
        <Loading />
      )}
    </main>
  );
}

function Player({
  initial,
  initialSettings,
  isAdmin,
  retry,
}: {
  initial: Game;
  initialSettings: Settings;
  isAdmin: boolean;
  retry: () => void;
}) {
  const router = useRouter();
  const [{ s, c }, setGame] = useState(initial);
  const [panel, setPanel] = useState<Panel>();
  const [settings, setSettings] = useState(initialSettings);
  const [collapsed, setCollapsed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState<{ messages: string[]; diary?: string }>();
  const [pending, setPending] = useState("");
  const [partial, setPartial] = useState("");
  const [personas, setPersonas] = useState<Persona[]>([]);
  const [rows, setRows] = useState<SessionRow[]>([]);
  const [phone, setPhone] = useState<Phone>();
  const [photo, setPhoto] = useState<Moment>();
  const [lore, setLore] = useState<Lore>();
  const [memory, setMemory] = useState("");
  const [origin, setOrigin] = useState<Panel>();
  const lock = useRef(false);
  const controller = useRef<AbortController | null>(null);
  const timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  const scene = s.scene_play_mode;
  const bg = safeImage(s.active_bg_url || "");
  const backdrop = illustrated(c) ? "/scene_" + c.id.slice(5) + ".webp" : undefined;

  useEffect(() => {
    let stale = false;
    const refresh = () =>
      Promise.all([api.authMe(), api.settings()])
        .then(([auth, next]) => {
          if (stale) return;
          if (!auth.authenticated) retry();
          else setSettings(next);
        })
        .catch((e) => {
          if (!stale) setError(reason(e));
        });
    window.addEventListener("focus", refresh);
    return () => {
      stale = true;
      window.removeEventListener("focus", refresh);
    };
  }, [retry]);

  useEffect(() => {
    try {
      const warning = sessionStorage.getItem("velvet-warning");
      if (warning) {
        sessionStorage.removeItem("velvet-warning");
        queueMicrotask(() => setError(warning));
      }
    } catch {}
    return () => {
      controller.current?.abort();
      clearTimeout(timer.current);
    };
  }, []);
  function notify(messages: string[], diary?: string) {
    clearTimeout(timer.current);
    setNotice({ messages, diary });
    timer.current = setTimeout(() => setNotice(undefined), diary ? 6000 : 3700);
  }
  function show(next?: Panel, parent?: Panel) {
    setError("");
    if (next === "diary") setNotice(undefined);
    setPanel(next);
    setOrigin(parent);
  }
  function close() {
    show(origin);
  }
  async function run(task: () => Promise<void>, silent = false) {
    if (lock.current) return false;
    lock.current = true;
    setBusy(true);
    if (!silent) setError("");
    try {
      await task();
      return true;
    } catch (e) {
      if (e instanceof ApiError && e.status === 401) retry();
      else if (!silent) setError(reason(e));
      return false;
    } finally {
      lock.current = false;
      setBusy(false);
    }
  }
  function checkTime(minutes = 0, hint?: string) {
    const silent = minutes === 0;
    return run(async () => {
      const res = await api.proactiveCheck(s.id, minutes, hint);
      const msg = res.message;
      if (!res.triggered || !msg) {
        if (!silent) setGame(await load(s.id));
        return;
      }
      if (msg.seq === s.messages.length + 1) {
        setGame({ c, s: { ...s, ...res.session, messages: [...s.messages, msg] } });
      } else {
        setGame(await load(s.id));
      }
      if (!silent) show();
      notify(["✦ " + res.elapsed_label + "，" + c.name + " 主动发来了新动向"]);
    }, silent);
  }
  const checkOnReturn = useEffectEvent(() => {
    if (!busy && !lock.current && s.turn_count >= 1 && s.proactive_count_since_reply < 2) {
      void checkTime();
    }
  });
  useEffect(() => {
    let mounted = true;
    const onFocus = () => {
      if (mounted) checkOnReturn();
    };
    queueMicrotask(onFocus);
    window.addEventListener("focus", onFocus);
    return () => {
      mounted = false;
      window.removeEventListener("focus", onFocus);
    };
  }, []);

  async function send(text: string) {
    return run(async () => {
      const ctrl = new AbortController();
      controller.current = ctrl;
      setPending(text);
      setPartial("");
      try {
        const t = await api.turn(s.id, text, (chunk) => setPartial((v) => v + chunk), ctrl.signal);
        const delta = t.session.affection - s.affection;
        // A done frame contains SessionInfo, not the nested collections of a full session.
        const ids = new Set(t.session.triggered_lore_ids);
        const fresh = t.newly_triggered_lores.filter((hit) =>
          c.lorebook.some((l) => l.id === hit.id && l.is_secret_flag),
        );
        const updated: Session = {
          ...s,
          ...t.session,
          messages: [...s.messages, t.user_message, t.assistant_message],
          diaries: t.new_diary ? [...s.diaries, t.new_diary] : s.diaries,
          moments: t.new_polaroid ? [...s.moments, t.new_polaroid] : s.moments,
        };
        // A single turn can reveal both entries. The legacy turn API returns the latest.
        if (t.new_polaroid && !s.diaries.length) {
          updated.diaries = (await api.session(s.id)).diaries;
        }
        const profile = t.newly_triggered_lores.length ? await api.profile(c.id, s.id) : c;
        updated.unlocked_lores = profile.lorebook
          .filter((l) => ids.has(l.id))
          .map(({ id, title, category, content }) => ({ id, title, category, content: content || "" }));
        setGame({ s: updated, c: profile });
        notify(
          [
            ...fresh.map((l) => "解锁隐藏线索：【" + l.title + "】"),
            "好感度 " + (delta > 0 ? "+" : "") + delta,
          ],
          t.new_diary?.title,
        );
      } catch (e) {
        if (ctrl.signal.aborted) return;
        const saved = await load(s.id);
        setGame(saved);
        if (saved.s.turn_count > s.turn_count && saved.s.messages.at(-2)?.variants[0]?.content === text) {
          if (saved.s.diaries.length > s.diaries.length) notify([], saved.s.diaries.at(-1)?.title);
          return;
        }
        throw e;
      } finally {
        controller.current = null;
        setPending("");
        setPartial("");
      }
    });
  }
  async function update(data: SessionPatch) {
    const next = await api.patch(s.id, data);
    setGame({
      s: next,
      c: next.triggered_lore_ids.length === s.triggered_lore_ids.length ? c : await api.profile(c.id, s.id),
    });
  }
  const edit: Edit = (mid, patch) =>
    run(async () => {
      const result = await api.change(s.id, mid, patch);
      setGame({
        c,
        s: {
          ...s,
          ...result.session,
          messages: s.messages.map((m) => (m.id === mid ? result.message : m)),
        },
      });
    });
  function inspect(l: Lore) {
    setLore(l);
    show("lore", panel);
  }
  async function choose(id: string) {
    if (panel === "fresh") {
      router.push(playUrl((await api.create(c.id, id)).id));
      return;
    }
    await update({ persona_id: id });
    show();
  }
  function open(tool: Tool | "timelines") {
    run(async () => {
      if (tool === "snap") {
        const m = await api.snap(s.id);
        setGame({ c, s: { ...s, moments: [...s.moments, m], active_bg_url: m.image_url } });
        setPhoto(m);
        show("photo");
        return;
      }
      if (tool === "persona" || tool === "fresh") setPersonas(await api.personas());
      if (tool === "phone") setPhone(await api.phone(s.id));
      if (tool === "timelines") setRows(await api.sessions(c.id));
      show(tool);
    });
  }
  const dossier = { s, c, inspect };
  return (
    <main
      className={"stage" + (scene ? " scene" : "") + (collapsed ? " collapsed" : "")}
      style={{ background: c.scene_bg_css }}
    >
      {backdrop && <Picture src={backdrop} className="backdrop" alt="" />}
      {bg && (
        <Picture
          key={bg}
          className={"backdrop active-bg " + (bg.startsWith("data:image/svg+xml") ? "illustration" : "")}
          src={bg}
          alt=""
        />
      )}
      <div className="vignette" />
      <div className="stage-inner">
        <header className="stage-nav">
          <button onClick={() => router.push("/")} className="icon" title="返回探索">
            <ArrowLeft />
          </button>
          <button className="identity" title="角色档案" onClick={() => show("profile")} disabled={busy}>
            <Portrait character={c} />
            <span className="truncate">{c.name}</span>
          </button>
          <span className="story-title truncate">{c.title}</span>
          <div className="ml-auto flex items-center gap-2">
            <button
              className="icon"
              title={titles.settings}
              aria-label={titles.settings}
              disabled={busy}
              onClick={() => show("settings")}
            >
              <Settings2 />
            </button>
            {s.diaries.length > 0 && (
              <button
                className="gold"
                title={notice?.diary ? "羁绊里程碑 · 新私密手记" : "查看私密手记"}
                onClick={() => show("diary")}
              >
                <BookHeart />
                <span>{notice?.diary ? "私密手记已更新" : "私密手记"}</span>
              </button>
            )}
            <button className="branch" disabled={busy} onClick={() => open("timelines")} title="切换故事线">
              <GitBranch />
              {s.parent_session_id ? "平行分支" : "主线"}
              <ChevronDown size={14} />
            </button>
            <button
              disabled={busy}
              className="limit"
              aria-pressed={s.limitless_mode}
              title="Limitless 无限制"
              onClick={() => run(() => update({ limitless_mode: !s.limitless_mode }))}
            >
              <InfinityIcon /> <span>Limitless 无限制</span>
            </button>
          </div>
        </header>
        <div className="stage-body">
          {!scene &&
            (collapsed ? (
              <button title="退出全屏场景" className="reveal" onClick={() => setCollapsed(false)}>
                <PanelLeftOpen />
                显示档案
              </button>
            ) : (
              <aside className="glass">
                <Dossier {...dossier} hide={() => setCollapsed(true)} />
              </aside>
            ))}
          <section className="chat glass">
            <p className="compliance">虚构剧情 · 所有角色均设定为 18 周岁以上成年人 · 本地存档未加密</p>
            <details className="summary">
              <summary>
                <Eye />
                上帝视角前史 &amp; 人物暗线观察
                <ChevronDown className="ml-auto" />
              </summary>
              <div>
                <p>{c.synopsis}</p>
                <p>
                  <KeyRound />
                  {c.chapter_clue}
                </p>
              </div>
            </details>
            <Story
              key={String(scene)}
              session={s}
              pending={pending}
              partial={partial}
              busy={busy}
              edit={edit}
              pin={(text) => {
                setMemory(Array.from(text).slice(0, 500).join(""));
                show("pin");
              }}
            />
            {!settings.has_api_key && !settings.has_limitless_api_key && (
              <OfflineBanner chat readOnly={!isAdmin} busy={busy} open={() => show("settings")} />
            )}
            <Composer
              s={s}
              busy={busy}
              pending={!!pending}
              send={send}
              open={open}
              toggle={() => run(() => update({ scene_play_mode: !scene }))}
              inspire={async () => {
                let list: Suggestion[] | undefined;
                await run(async () => {
                  list = (await api.inspire(s.id)).suggestions;
                });
                return list;
              }}
            />
          </section>
        </div>
      </div>
      {!panel && error && (
        <div className="toast error" role="alert">
          {error}
          <button className="icon" aria-label="关闭提示" onClick={() => setError("")}>
            <X />
          </button>
        </div>
      )}
      {!panel && !error && notice && (
        <div className="toast" role="status">
          {notice.diary && (
            <p>
              已解锁《{notice.diary}》
              <button
                className="pointer-events-auto ml-2 underline underline-offset-4"
                onClick={() => show("diary")}
              >
                查看手记
              </button>
            </p>
          )}
          {notice.messages.map((line, i) => (
            <p key={i}>{line}</p>
          ))}
        </div>
      )}
      {panel && (
        <Modal
          key={panel}
          title={titles[panel]}
          busy={busy && panel !== "diary" && panel !== "album" && panel !== "photo"}
          error={error}
          close={close}
          kind={panel === "album" || panel === "diary" ? "drawer" : panel}
        >
          {panel === "settings" && settings && (
            <SettingsForm
              isAdmin={isAdmin}
              settings={settings}
              busy={busy}
              run={run}
              saved={(next) => {
                setSettings(next);
                show();
                notify([next.has_api_key || next.has_limitless_api_key ? "模型配置已保存" : "已切换至离线演示"]);
              }}
            />
          )}
          {panel === "profile" && <Dossier {...dossier} />}
          {panel === "lore" && lore && (
            <div className="journal">
              {lore.is_unlocked ? (
                <>
                  <h3>
                    <KeyRound />
                    {lore.title}
                  </h3>
                  <p>{lore.content}</p>
                </>
              ) : (
                <>
                  <h3>线索尚未解锁</h3>
                  <p>
                    {lore.min_affection > s.affection
                      ? "好感度达到 " + lore.min_affection + " 后，再试探这个秘密。"
                      : c.chapter_clue}
                  </p>
                </>
              )}
            </div>
          )}
          {panel === "memory" && (
            <MemoryArchive
              key={JSON.stringify(s.memory_sheet)}
              s={s}
              busy={busy}
              save={(draft) => run(async () => {
                setGame({ c, s: await api.saveMemory(s.id, draft) });
                show();
                notify(["记忆档案已保存"]);
              })}
              consolidate={() => run(async () => {
                setGame({ c, s: await api.consolidateMemory(s.id) });
              })}
            />
          )}
          {panel === "timeskip" && <TimeSkip s={s} busy={busy} onTrigger={checkTime} />}
          {panel === "phone" && phone && <PhoneView phone={phone} />}
          {panel === "photo" && photo && <Photo moment={photo} />}
          {panel === "branch" && (
            <WhatIf
              busy={busy}
              branch={(premise) =>
                run(async () => router.push(playUrl((await api.branch(s.id, premise)).id)))
              }
            />
          )}
          {panel === "timelines" && <HistoryList rows={rows} activeId={s.id} />}
          {(panel === "diary" || panel === "album") && (
            <Notebook
              s={s}
              album={panel === "album"}
              select={(m) => {
                setPhoto(m);
                show("photo", "album");
              }}
            />
          )}
          {(panel === "fresh" || panel === "persona") && (
            <Personas
              s={s}
              items={personas}
              fresh={panel === "fresh"}
              busy={busy}
              choose={(id) => run(() => choose(id))}
              create={(data) =>
                run(async () => {
                  const p = await api.createPersona(data);
                  setPersonas([p, ...personas]);
                  await choose(p.id);
                })
              }
            />
          )}
          {panel === "pin" && (
            <div className="stack">
              <textarea
                aria-label="记忆摘录"
                rows={7}
                maxLength={500}
                value={memory}
                onChange={(e) => setMemory(e.target.value)}
              />
              <small>
                默认摘录前 500 字，可编辑 · {memory.length} / 500 · 已置顶 {s.pinned_memories.length} / 20
              </small>
              <button
                className="primary"
                disabled={busy || !memory.trim() || s.pinned_memories.length >= 20}
                onClick={() =>
                  run(async () => {
                    await update({ pinned_memories: [...s.pinned_memories, memory.trim()] });
                    show();
                    notify(["记忆已置顶"]);
                  })
                }
              >
                <Pin />
                保存记忆
              </button>
            </div>
          )}
          {panel === "pins" && (
            <div className="stack">
              {!s.pinned_memories.length && (
                <p className="muted">点击回复下方的置顶按钮，让角色记住重要片段。</p>
              )}
              {s.pinned_memories.map((m, i) => (
                <div className="entry flex gap-3 items-start" key={i}>
                  <p className="flex-1 whitespace-pre-wrap">{m}</p>
                  <button
                    className="icon"
                    title="取消置顶"
                    disabled={busy}
                    onClick={() =>
                      run(() => update({ pinned_memories: s.pinned_memories.filter((_, j) => i !== j) }))
                    }
                  >
                    <Trash2 />
                  </button>
                </div>
              ))}
            </div>
          )}
        </Modal>
      )}
    </main>
  );
}
