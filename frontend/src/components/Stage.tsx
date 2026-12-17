"use client";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useEffectEvent, useLayoutEffect, useRef, useState, useSyncExternalStore } from "react";
import {
  Activity,
  Film,
  Volume2,
  VolumeX,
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
  MoreHorizontal,
  Heart,
  Camera,
  X,
} from "lucide-react";
import { active } from "@/lib/types";
import { useWallet } from "./WalletModal";
import { api, assetUrl, walletDirty, ApiError, playUrl, reason, syncLegacyBookmarks, watchAccount } from "@/lib/api";
import type {
  AuthState,
  User,
  Session,
  Profile,
  Persona,
  Phone,
  SessionRow,
  Lore,
  SessionPatch,
  Suggestion,
  Settings,
} from "@/lib/types";
import { Loading, Modal, ConfirmModal, Portrait, Picture, HistoryList, safeImage, illustrated } from "./UI";
import { Dossier, StageVideo } from "./Profile";
import { Story, useVoice, type Edit } from "./Story";
import { Composer, type Tool } from "./Composer";
import { AuthModal, OfflineBanner, SettingsForm } from "./Creator";
import { MemoryArchive, TimeSkip, WhatIf, Personas, PhoneView, Photo, Notebook } from "./Extras";

const titles = {
  memory: "记忆档案",
  timeskip: "时光流逝 · 角色主动消息",
  settings: "模型与图像 API 设置",
  phone: "小手机",
  photo: "拍立得",
  developing: "正在冲印瞬间…",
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

function hasLiveModel(settings: Settings) {
  return settings.has_api_key || settings.has_public_api_key || settings.has_limitless_api_key;
}

function coverFields({ cover_video_url, cover_video_status, cover_video_error }: Profile) {
  return { cover_video_url, cover_video_status, cover_video_error };
}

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
        smtpConfigured={account.settings.smtp_configured}
        close={() => router.push("/")}
        onAuthenticated={() => {
          // Discovery retries a failed import from the retained local copy.
          void syncLegacyBookmarks().catch(() => {});
          retry();
        }}
      />
    );
  }
  return game && account?.auth.user ? (
    <Player
      key={game.s.id}
      initial={game}
      initialSettings={account.settings}
      initialUser={account.auth.user}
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

// Match the existing CSS breakpoint so a hidden aside never owns the decoder.
const desktopQuery = "(min-width: 831px)";
function watchDesktop(change: () => void) {
  const query = window.matchMedia(desktopQuery);
  query.addEventListener("change", change);
  return () => query.removeEventListener("change", change);
}

// Photo owns its controls. Preserve a manual pause across visibility changes.
function usePhotoVideo(src: string | undefined, covered: boolean) {
  const frame = useRef<HTMLDivElement>(null);
  const resume = useRef(true);
  useLayoutEffect(() => {
    const video = frame.current?.querySelector("video");
    if (!video || !src) return;
    if (!video.hasAttribute("src")) video.src = src;
    video.autoplay = false;
    resume.current = true;
    return () => {
      video.pause();
      video.removeAttribute("src");
      video.load();
    };
  }, [src]);
  useLayoutEffect(() => {
    const video = frame.current?.querySelector("video");
    if (!video || !src) return;
    const sync = () => {
      if (document.hidden || covered) {
        resume.current ||= !video.paused;
        video.pause();
      } else if (resume.current) {
        resume.current = false;
        void video.play().catch(() => {});
      }
    };
    sync();
    document.addEventListener("visibilitychange", sync);
    return () => document.removeEventListener("visibilitychange", sync);
  }, [src, covered]);
  return frame;
}

function SceneDirectorBar({ s, c, chatting, busy, enter, exit }: Game & {
  chatting: boolean; busy: boolean; enter: () => void; exit: () => void;
}) {
  const number = (s.scene_index ?? 0) + 1;
  const goal = s.current_scene_goal || c.chapter_goal;
  return (
    <header className="scene-director-bar" aria-label="主线幕景台">
      <div>
        <div className="scene-heading">
          <span>第 {number} / {Math.max(c.scene_chapters?.length || 4, number)} 幕</span>
          <strong>{s.current_scene_title || s.current_location}</strong>
          <span>📍 {s.current_location}</span>
        </div>
        <p className="truncate" title={goal}>{goal}</p>
      </div>
      <div className="scene-modes">
        <button disabled={busy} aria-pressed={!chatting} onClick={exit}>🎬 主线幕景</button>
        <button disabled={busy} aria-pressed={chatting} onClick={enter}>
          💬 本幕自由闲聊 <b>{s.scene_turn_count ?? 0}</b>
        </button>
        {chatting && <button disabled={busy} onClick={exit}>退出闲聊 · 推进下一幕 →</button>}
      </div>
    </header>
  );
}

function Player({
  initial,
  initialSettings,
  initialUser,
  retry,
}: {
  initial: Game;
  initialSettings: Settings;
  initialUser: User;
  retry: () => void;
}) {
  const router = useRouter();
  const wallet = useWallet(initialUser);
  const isAdmin = initialUser.role === "admin";
  const [{ s, c }, setGame] = useState(initial);
  const [audibleVideo, setAudibleVideo] = useState<string>();
  const [panel, setPanel] = useState<Panel>();
  const [settings, setSettings] = useState(initialSettings);
  const [collapsed, setCollapsed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState<{ messages: string[]; diary?: string }>();
  const [inSceneChat, setInSceneChat] = useState(false);
  const [transitionOpen, setTransitionOpen] = useState(false);
  function enterChat() {
    setTransitionOpen(false);
    setInSceneChat(true);
  }
  function exitChat() {
    setInSceneChat(false);
    setTransitionOpen(true);
  }
  const [pending, setPending] = useState("");
  const [statusLabel, setStatusLabel] = useState("");
  const [branchPoint, setBranchPoint] = useState<string>();
  const [partial, setPartial] = useState("");
  const [personas, setPersonas] = useState<Persona[]>([]);
  const [rows, setRows] = useState<SessionRow[]>([]);
  const [phone, setPhone] = useState<Phone>();
  const [photoId, setPhotoId] = useState<string>();
  const photo = s.moments.find((m) => m.id === photoId);
  const [lore, setLore] = useState<Lore>();
  const [memory, setMemory] = useState("");
  const [origin, setOrigin] = useState<Panel>();
  const [developing, setDeveloping] = useState<"snap" | "video">();
  const [rewindTarget, setRewindTarget] = useState<string>();
  const [upgradePrompt, setUpgradePrompt] = useState<string>();
  const [mobileNavOpen, setMobileNavOpen] = useState(false);
  const navMenuRef = useRef<HTMLDivElement>(null);
  const lock = useRef(false);
  const controller = useRef<AbortController | null>(null);
  const timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  const scene = s.scene_play_mode;
  const voice = useVoice(s.character_id, s.id, s.current_mood);
  const desktop = useSyncExternalStore(watchDesktop, () => window.matchMedia(desktopQuery).matches, () => true);
  const leftStageVisible = desktop && !scene && !collapsed;
  const modalOpen = Boolean(panel || wallet.dialogs || rewindTarget || upgradePrompt);
  const photoVideo = panel === "photo" ? safeImage(photo?.video_url || "") : undefined;
  const photoFrame = usePhotoVideo(photoVideo, Boolean(wallet.dialogs));
  const stageEl = useRef<HTMLElement>(null);
  const rafRef = useRef<number | null>(null);
  const pointer = useRef({ x: 0, y: 0 });
  function parallax(x = 0, y = 0) {
    pointer.current.x = x;
    pointer.current.y = y;
    if (rafRef.current !== null) return;
    rafRef.current = requestAnimationFrame(() => {
      rafRef.current = null;
      const style = stageEl.current?.style;
      const normalize = (value: number) => Math.max(-1, Math.min(1, value)).toFixed(3);
      style?.setProperty("--px", normalize(pointer.current.x));
      style?.setProperty("--py", normalize(pointer.current.y));
    });
  }

  const bg = safeImage(s.active_bg_url || "");
  const videoBg = safeImage(s.active_video_url || "");
  const videoMuted = !videoBg || audibleVideo !== videoBg;
  const toggleAudio = videoBg ? () => setAudibleVideo(videoMuted ? videoBg : undefined) : undefined;
  const backdrop = illustrated(c) ? assetUrl("/scene_" + c.id.slice(5) + ".webp") : undefined;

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
    const prevTitle = document.title;
    const subtitle = c.title && c.title !== c.name ? ` · ${c.title}` : "";
    document.title = `${c.name}${subtitle} | Velvet · 绮幕`;
    return () => {
      document.title = prevTitle;
    };
  }, [c.name, c.title]);

  useEffect(() => {
    const onGuestUpgrade = (e: Event) => {
      const detail = (e as CustomEvent<{ message?: string }>).detail;
      setUpgradePrompt(
        detail?.message || "免费试玩已结束，注册正式账号即可完整保留刚才的对话进度，并获赠 80 灵感水晶！",
      );
    };
    window.addEventListener("velvet:guest-upgrade", onGuestUpgrade);
    return () => window.removeEventListener("velvet:guest-upgrade", onGuestUpgrade);
  }, []);

  useEffect(() => {
    if (!mobileNavOpen) return;
    const onPointer = (e: PointerEvent) => {
      if (!navMenuRef.current?.contains(e.target as Node)) setMobileNavOpen(false);
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setMobileNavOpen(false);
    };
    document.addEventListener("pointerdown", onPointer);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("pointerdown", onPointer);
      document.removeEventListener("keydown", onKey);
    };
  }, [mobileNavOpen]);

  useEffect(() => {
    if (c.is_builtin || c.avatar_url || !(c.avatar_svg || "").trim().startsWith("<svg")) return;
    let stale = false;
    let ticks = 0;
    const interval = setInterval(() => {
      ticks += 1;
      api.profile(c.id, s.id).then((next) => {
        if (stale) return;
        if (next.avatar_url) {
          clearInterval(interval);
          setGame((prev) => ({ ...prev, c: { ...prev.c, avatar_url: next.avatar_url } }));
          notify(["✦ 角色专属立绘已绘制完成"]);
        } else if (ticks >= 8) {
          clearInterval(interval);
        }
      }).catch(() => {});
    }, 6000);
    return () => {
      stale = true;
      clearInterval(interval);
    };
  }, [c.id, c.is_builtin, c.avatar_url, c.avatar_svg, s.id]);

  useEffect(() => {
    try {
      const warning = sessionStorage.getItem("velvet-warning");
      if (warning) {
        sessionStorage.removeItem("velvet-warning");
        queueMicrotask(() => setError(warning));
      }
      const savedNotice = sessionStorage.getItem("velvet-notice");
      if (savedNotice) {
        sessionStorage.removeItem("velvet-notice");
        queueMicrotask(() => notify([savedNotice]));
      }
    } catch {}
    return () => {
      controller.current?.abort();
      clearTimeout(timer.current);
      if (rafRef.current !== null) cancelAnimationFrame(rafRef.current);
    };
  }, []);
  function notify(messages: string[], diary?: string) {
    clearTimeout(timer.current);
    setNotice({ messages, diary });
    timer.current = setTimeout(() => setNotice(undefined), diary ? 6000 : 3700);
  }
  // A chat or settings response can carry a snapshot taken before the poll finished.
  function applySnapshot(next: Game) {
    setGame((prev) => {
      const finished = prev.s.moments.filter((m) => m.video_status === "ready" || m.video_status === "failed");
      const moments = next.s.moments.map((m) =>
        m.video_status === "running" ? finished.find((item) => item.id === m.id) ?? m : m,
      );
      const active_video_url = prev.s.active_video_url !== s.active_video_url
        ? prev.s.active_video_url : next.s.active_video_url;
      return {
        s: { ...next.s, moments, active_video_url },
        c: next.c.cover_video_status === "running" && prev.c.cover_video_status !== "running"
          ? { ...next.c, ...coverFields(prev.c) } : next.c,
      };
    });
  }

  const runningIds = s.moments.filter((m) => m.video_status === "running").map((m) => m.id).join(",");
  const videoNotice = useEffectEvent((message: string) => notify([message]));
  useEffect(() => {
    if (!runningIds) return;
    let stale = false;
    const pending = new Set<string>();
    const interval = setInterval(() => {
      for (const mid of runningIds.split(",")) {
        if (pending.has(mid)) continue;
        pending.add(mid);
        api.getMoment(s.id, mid).then(({ moment, active_video_url }) => {
          if (stale || moment.video_status === "running") return;
          setGame((prev) => ({
            ...prev,
            s: {
              ...prev.s,
              moments: prev.s.moments.map((m) => m.id === mid ? moment : m),
              active_video_url: moment.video_status === "ready" ? active_video_url : prev.s.active_video_url,
            },
          }));
          if (moment.video_status === "ready") {
            videoNotice(active_video_url === moment.video_url
              ? "✦ 5 秒动态影像已冲印完成，已设为剧场动态背景" : "✦ 5 秒动态影像已生成");
          } else {
            walletDirty();
            videoNotice(moment.video_error || "动态影像生成失败");
          }
        }).catch(() => {
          // Retry transient read failures on the next tick.
        }).finally(() => pending.delete(mid));
      }
    }, 6000);
    return () => {
      stale = true;
      clearInterval(interval);
    };
  }, [s.id, runningIds]);

  useEffect(() => {
    if (c.cover_video_status !== "running") return;
    let stale = false;
    const interval = setInterval(() => {
      api.previewCharacter(c.id).then((next) => {
        if (stale || next.cover_video_status === "running") return;
        setGame((prev) => ({ ...prev, c: { ...prev.c, ...coverFields(next) } }));
        if (next.cover_video_status === "failed") walletDirty();
        videoNotice(next.cover_video_error || "✦ 动态封面已生成");
      }).catch(() => {});
    }, 6000);
    return () => {
      stale = true;
      clearInterval(interval);
    };
  }, [c.id, c.cover_video_status]);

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
      if (wallet.handle(e, silent)) setError("");
      else if (e instanceof ApiError && e.status === 401) retry();
      else if (!silent) setError(reason(e));
      return false;
    } finally {
      lock.current = false;
      setBusy(false);
    }
  }
  async function requestIdeas(refresh = false): Promise<Suggestion[] | undefined> {
    setError("");
    try {
      return (await api.inspire(s.id, refresh)).suggestions;
    } catch (e) {
      if (wallet.handle(e, false)) setError("");
      else if (e instanceof ApiError && e.status === 401) retry();
      else setError(reason(e));
      return undefined;
    }
  }
  function checkTime(minutes = 0, hint?: string) {
    const silent = minutes === 0;
    return run(async () => {
      const res = await api.proactiveCheck(s.id, minutes, hint);
      const msg = res.message;
      if (!res.triggered || !msg) {
        if (!silent) applySnapshot(await load(s.id));
        return;
      }
      if (msg.seq === s.messages.length + 1) {
        applySnapshot({ c, s: { ...s, ...res.session, messages: [...s.messages, msg] } });
      } else {
        applySnapshot(await load(s.id));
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

  function stop() {
    controller.current?.abort();
    setPending("");
    setPartial("");
    setStatusLabel("");
  }
  function send(text: string) {
    return playTurn(text, false);
  }
  function advanceScene(choice?: string) {
    return playTurn(choice || "", true);
  }
  async function playTurn(text: string, advancing: boolean) {
    let stopped = false;
    const ok = await run(async () => {
      const ctrl = new AbortController();
      controller.current = ctrl;
      setPending(text || "切换至下一幕场景");
      if (advancing) setStatusLabel("正在切换场景与铺陈下一幕…");
      setPartial("");
      try {
        const append = (chunk: string) => {
          setStatusLabel("");
          setPartial((v) => v + chunk);
        };
        const t = advancing
          ? await api.advanceScene(s.id, text || undefined, append, ctrl.signal, setStatusLabel)
          : await api.turn(s.id, text, append, ctrl.signal, setStatusLabel);
        const delta = t.session.affection - s.affection;
        const trust = t.session.trust - s.trust;
        const reason = active(t.assistant_message).state_delta?.reason;
        const signed = (value: number) => (value > 0 ? "+" : "") + value;
        const score = (s.affection >= 100 && delta === 0 ? "好感度已满 (100 MAX)" : "好感 " + signed(delta))
          + (trust ? " · 信任 " + signed(trust) : "")
          + (typeof reason === "string" && reason ? "（" + reason + "）" : "");
        if (advancing) {
          setInSceneChat(false);
          setTransitionOpen(false);
        }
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
        applySnapshot({ s: updated, c: profile });
        notify(
          [
            ...fresh.map((l) => "解锁隐藏线索：【" + l.title + "】"),
            ...(advancing ? ["✦ 已进入第 " + ((updated.scene_index ?? 0) + 1) + " 幕：【" + updated.current_scene_title + "】"] : []),
            score,
          ],
          t.new_diary?.title,
        );
      } catch (e) {
        // A late stop can race a committed done frame. Reconcile before allowing another send.
        const saved = await load(s.id);
        applySnapshot(saved);
        if (saved.s.turn_count > s.turn_count && (advancing
          ? saved.s.scene_index === (s.scene_index ?? 0) + 1
          : saved.s.messages.at(-2)?.variants[0]?.content === text)) {
          if (saved.s.diaries.length > s.diaries.length) notify([], saved.s.diaries.at(-1)?.title);
          return;
        }
        stopped = ctrl.signal.aborted;
        if (!stopped) throw e;
      } finally {
        controller.current = null;
        setStatusLabel("");
        setPending("");
        setPartial("");
      }
    });
    return ok && !stopped;
  }
  function rewind(mid: string) {
    setRewindTarget(mid);
  }
  function confirmRewind(mid: string) {
    setRewindTarget(undefined);
    void run(async () => {
      const next = await api.rewindMessage(s.id, mid);
      applySnapshot({ s: next, c: await api.profile(c.id, s.id) });
      notify(["已回退至第 " + next.turn_count + " 轮"]);
    });
  }
  function deleteSession(sid: string) {
    void run(async () => {
      await api.deleteSession(sid);
      if (sid === s.id) {
        router.replace("/");
        return;
      }
      setRows(await api.sessions(c.id));
      if (s.parent_session_id === sid) applySnapshot(await load(s.id));
    });
  }
  async function update(data: SessionPatch) {
    const next = await api.patch(s.id, data);
    applySnapshot({
      s: next,
      c: next.triggered_lore_ids.length === s.triggered_lore_ids.length ? c : await api.profile(c.id, s.id),
    });
  }
  const edit: Edit = (mid, patch) =>
    run(async () => {
      const result = await api.change(s.id, mid, patch);
      applySnapshot({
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
    if (tool === "snap" || tool === "video") {
      setDeveloping(tool);
      show("developing");
      void run(async () => {
        try {
          const m = tool === "video" ? await api.createVideoMoment(s.id) : await api.snap(s.id);
          setGame((prev) => ({
            ...prev,
            s: {
              ...prev.s,
              moments: [...prev.s.moments, m],
              active_bg_url: tool === "snap" ? m.image_url : prev.s.active_bg_url,
            },
          }));
          setDeveloping(undefined);
          setPhotoId(m.id);
          show("photo");
        } catch (e) {
          setDeveloping(undefined);
          show();
          throw e;
        }
      });
      return;
    }
    run(async () => {
      if (tool === "branch") setBranchPoint(undefined);
      if (tool === "memory") applySnapshot(await load(s.id));
      if (tool === "persona" || tool === "fresh") setPersonas(await api.personas());
      if (tool === "phone") setPhone(await api.phone(s.id));
      if (tool === "timelines") setRows(await api.sessions(c.id));
      show(tool);
    });
  }
  function generateCover() {
    void run(async () => {
      const next = await api.generateCoverVideo(c.id);
      setGame((prev) => ({ ...prev, c: { ...prev.c, ...coverFields(next) } }));
    });
  }
  function activateVideo(url: string) {
    void run(async () => {
      await update({ active_video_url: url });
      show();
    });
  }
  const totalLores = c.lorebook?.length ?? 0;
  const unlockedLores = c.lorebook?.filter((l) => l.is_unlocked).length ?? 0;
  const dossier = { s, c, inspect, busy, activateVideo, generateCover: isAdmin || c.is_owner ? generateCover : undefined };
  return (
    <main
      ref={stageEl}
      onPointerMove={(e) => {
        if (!leftStageVisible || modalOpen || e.pointerType === "touch") return;
        parallax(2 * e.clientX / window.innerWidth - 1, 2 * e.clientY / window.innerHeight - 1);
      }}
      onPointerLeave={() => parallax()}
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
      {videoBg && !leftStageVisible && !photoVideo && (
        <StageVideo key={videoBg} src={videoBg} muted={videoMuted} asleep={modalOpen} />
      )}
      <div className="vignette" />
      <div className="stage-inner">
        <header className="stage-nav">
          <button onClick={() => router.push("/")} className="icon shrink-0" title="返回探索">
            <ArrowLeft />
          </button>
          <button className="identity" title="角色档案与线索" onClick={() => show("profile")} disabled={busy}>
            <Portrait character={c} />
            <span className="truncate">{c.name}</span>
            {totalLores > 0 && (
              <small className="nav-clue min-[831px]:hidden">
                <KeyRound size={11} />
                {unlockedLores}/{totalLores}
              </small>
            )}
          </button>
          {c.title && c.title !== c.name && <span className="story-title truncate">{c.title}</span>}
          <div className="ml-auto flex shrink-0 items-center gap-2">
            {wallet.badge}
            <div className="flex items-center gap-2 max-sm:hidden!">
              {videoBg && (
                <>
                  {!leftStageVisible && (
                    <button className="icon" title="开关动态背景环境音" aria-pressed={!videoMuted} onClick={toggleAudio}>
                      {videoMuted ? <VolumeX /> : <Volume2 />}
                    </button>
                  )}
                  <button className="icon" title="切换回静态背景" aria-pressed={true} disabled={busy}
                    onClick={() => run(async () => {
                      await update({ active_video_url: "" });
                      setAudibleVideo(undefined);
                    })}>
                    <Film />
                  </button>
                </>
              )}
              {isAdmin && (
                <Link href="/admin" className="icon" title="运营后台" aria-label="运营后台"><Activity /></Link>
              )}
              {(isAdmin || !hasLiveModel(settings)) && (
                <button
                  className="icon"
                  title={titles.settings}
                  aria-label={titles.settings}
                  disabled={busy}
                  onClick={() => show("settings")}
                >
                  <Settings2 />
                </button>
              )}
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
                title="Limitless 无限制（每轮 2 水晶）"
                onClick={() => run(() => update({ limitless_mode: !s.limitless_mode }))}
              >
                <InfinityIcon /> <span>Limitless 无限制</span>
              </button>
            </div>
            <div ref={navMenuRef} className="relative sm:hidden">
              <button
                type="button"
                className="icon"
                title="剧场菜单"
                aria-label="剧场菜单"
                aria-expanded={mobileNavOpen}
                onClick={() => setMobileNavOpen((v) => !v)}
              >
                <MoreHorizontal />
              </button>
              {mobileNavOpen && (
                <div className="mobile-stage-menu">
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => {
                      setMobileNavOpen(false);
                      show("profile");
                    }}
                  >
                    <KeyRound size={15} />
                    角色档案 &amp; 故事书
                    {totalLores > 0 && <small className="ml-auto">{unlockedLores}/{totalLores}</small>}
                  </button>
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => {
                      setMobileNavOpen(false);
                      show("diary");
                    }}
                  >
                    <BookHeart size={15} className={s.diaries.length > 0 ? "text-amber-300" : ""} />
                    私密手记
                    <small className="ml-auto">{s.diaries.length} 篇</small>
                  </button>
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => {
                      setMobileNavOpen(false);
                      open("timelines");
                    }}
                  >
                    <GitBranch size={15} />
                    切换故事线
                    <small className="ml-auto">{s.parent_session_id ? "平行分支" : "主线"}</small>
                  </button>
                  <button
                    type="button"
                    disabled={busy}
                    aria-pressed={s.limitless_mode}
                    onClick={() => {
                      setMobileNavOpen(false);
                      void run(() => update({ limitless_mode: !s.limitless_mode }));
                    }}
                  >
                    <InfinityIcon size={15} />
                    Limitless 无限制
                    <small className="ml-auto">{s.limitless_mode ? "已开启" : "💎2/轮"}</small>
                  </button>
                  {(isAdmin || !hasLiveModel(settings)) && (
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => {
                        setMobileNavOpen(false);
                        show("settings");
                      }}
                    >
                      <Settings2 size={15} />
                      {titles.settings}
                    </button>
                  )}
                  {isAdmin && (
                    <Link href="/admin" onClick={() => setMobileNavOpen(false)}>
                      <Activity size={15} />
                      运营后台
                    </Link>
                  )}
                </div>
              )}
            </div>
          </div>
        </header>
        <div className="stage-body">
          {desktop && !scene &&
            (collapsed ? (
              <button title="显示舞台" className="reveal" onClick={() => setCollapsed(false)}>
                <PanelLeftOpen />
                显示舞台
              </button>
            ) : (
              <aside className="glass">
                <Dossier
                  {...dossier}
                  hide={() => setCollapsed(true)}
                  voice={voice}
                  modalOpen={modalOpen}
                  audible={!videoMuted}
                  toggleAudible={toggleAudio}
                  videoEnabled={!photoVideo}
                />
              </aside>
            ))}
          {scene && (
            <button
              type="button"
              className="scene-actor"
              title="查看角色档案与故事书"
              onClick={() => show("profile")}
            >
              <div className="scene-portrait-wrap">
                <Portrait character={c} className="scene-portrait" />
              </div>
              <div className="scene-hud">
                <strong>{c.name}</strong>
                <span>{s.stage_label || s.current_mood || "剧情演绎中"}</span>
                <span><Heart size={12} /> {s.affection ?? 0}</span>
                {totalLores > 0 && (
                  <span><KeyRound size={12} /> {unlockedLores}/{totalLores}</span>
                )}
              </div>
            </button>
          )}
          <section className="chat glass">
            <p className="compliance">虚构剧情 · 所有角色均设定为 18 周岁以上成年人</p>
            <SceneDirectorBar s={s} c={c} chatting={inSceneChat} busy={busy} enter={enterChat} exit={exitChat} />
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
              key={String(scene) + ":" + inSceneChat}
              inSceneChat={inSceneChat}
              onEnterSceneChat={enterChat}
              firstTitle={c.scene_chapters?.[0]?.title || c.title}
              initialLocation={c.initial_location}
              voice={voice}
              session={s}
              pending={pending}
              partial={partial}
              statusLabel={statusLabel}
              rewind={rewind}
              branch={(mid) => {
                setBranchPoint(mid);
                show("branch");
              }}
              busy={busy}
              edit={edit}
              pin={(text) => {
                setMemory(Array.from(text).slice(0, 500).join(""));
                show("pin");
              }}
            />
            {!hasLiveModel(settings) && (
              <OfflineBanner chat readOnly={!isAdmin} busy={busy} open={() => show("settings")} />
            )}
            <Composer
              key={s.id + ":" + (s.scene_index ?? 0)}
              inSceneChat={inSceneChat}
              transitionOpen={transitionOpen}
              onEnterChat={enterChat}
              onExitChat={exitChat}
              onAdvanceScene={advanceScene}
              s={s}
              busy={busy}
              pending={!!pending}
              send={send}
              stop={stop}
              open={open}
              toggle={() => run(() => update({ scene_play_mode: !scene }))}
              inspire={requestIdeas}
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
                notify([hasLiveModel(next) ? "模型配置已保存" : "已切换至离线演示"]);
              }}
            />
          )}
          {panel === "profile" && <Dossier {...dossier} videoEnabled={false} />}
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
                applySnapshot({ c, s: await api.saveMemory(s.id, draft) });
                show();
                notify(["记忆档案已保存"]);
              })}
              consolidate={() => run(async () => {
                applySnapshot({ c, s: await api.consolidateMemory(s.id) });
              })}
            />
          )}
          {panel === "timeskip" && <TimeSkip s={s} busy={busy} onTrigger={checkTime} />}
          {panel === "phone" && phone && <PhoneView phone={phone} />}
          {panel === "developing" && (
            <div role="status" className="stack items-center py-6 text-center">
              <div className="flex size-16 items-center justify-center rounded-2xl border border-violet-300/30 bg-violet-500/15 text-violet-200">
                {developing === "video" ? <Film size={28} className="motion-safe:animate-pulse" /> : <Camera size={28} className="motion-safe:animate-pulse" />}
              </div>
              <p className="text-base font-medium text-violet-100">
                {developing === "video" ? "✦ 正在定格首帧并送往暗房冲印动态影像…" : "✦ 拍立得相纸正在显影中…"}
              </p>
              <small className="max-w-xs leading-relaxed">
                正在结合当前剧情场景、角色神态与你的主角形象构图，约需 15～40 秒，请稍候。
              </small>
            </div>
          )}
          {panel === "photo" && photo && (
            <div ref={photoFrame}>
              <Photo moment={photo} busy={busy}
                animate={() => run(async () => {
                  const next = await api.animateMoment(s.id, photo.id);
                  setGame((prev) => ({
                    ...prev,
                    s: { ...prev.s, moments: prev.s.moments.map((m) => m.id === next.id ? next : m) },
                  }));
                })}
                activate={activateVideo}
              />
            </div>
          )}
          {panel === "branch" && (
            <WhatIf
              busy={busy}
              branch={(premise) =>
                run(async () => router.push(playUrl((await api.branch(s.id, premise, branchPoint)).id)))
              }
            />
          )}
          {panel === "timelines" && <HistoryList rows={rows} activeId={s.id} onDelete={deleteSession} />}
          {(panel === "diary" || panel === "album") && (
            <Notebook
              // Use still thumbnails. Selection resolves the original movie by id.
              s={{ ...s, moments: s.moments.map((m) => m.video_url ? {
                ...m, video_url: null, video_status: undefined, location_stamp: "动态影像 · " + m.location_stamp,
              } : m) }}
              album={panel === "album"}
              select={(m) => {
                setPhotoId(m.id);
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
      {rewindTarget && (
        <ConfirmModal
          title="回退剧情轮次"
          message="回退此轮会删除本轮及之后的对话，并按剩余剧情重建记忆。已收藏的手记与拍立得会保留，确定继续吗？"
          confirmLabel="确认回退"
          busy={busy}
          onConfirm={() => confirmRewind(rewindTarget)}
          close={() => setRewindTarget(undefined)}
        />
      )}
      {upgradePrompt && (
        <AuthModal
          hasAnyUsers={true}
          smtpConfigured={settings.smtp_configured}
          defaultMode="register"
          promptReason={upgradePrompt}
          close={() => setUpgradePrompt(undefined)}
          onAuthenticated={() => {
            setUpgradePrompt(undefined);
            void syncLegacyBookmarks().catch(() => {});
            retry();
          }}
        />
      )}
      {wallet.dialogs}
    </main>
  );
}
