import { useState, useRef, useLayoutEffect, useEffect } from "react";
import {
  Lightbulb,
  RefreshCw,
  Brain,
  Clock,
  ContactRound,
  Pin,
  BookHeart,
  Clapperboard,
  MessagesSquare,
  Plus,
  ArrowUp,
  Square,
  Camera,
  Film,
  GitBranch,
  Smartphone,
  Images,
  RotateCcw,
  X,
} from "lucide-react";
import type { Session, Suggestion } from "@/lib/types";
import { active } from "@/lib/types";
import { Loading } from "./UI";

const features = [
  ["phone", "小手机", Smartphone, ""],
  ["snap", "拍立得", Camera, "💎5"],
  ["video", "动态影像", Film, "💎20"],
  ["branch", "如果", GitBranch, "💎1"],
  ["diary", "私密手记", BookHeart, ""],
  ["album", "回忆相册", Images, ""],
  ["memory", "记忆档案", Brain, ""],
  ["timeskip", "时光流逝", Clock, "💎1"],
  ["fresh", "开启新局", RotateCcw, ""],
] as const;
export type Tool = (typeof features)[number][0] | "persona" | "pins";
interface Props {
  inSceneChat?: boolean;
  transitionOpen?: boolean;
  onEnterChat?: () => void;
  onExitChat?: () => void;
  onAdvanceScene?: (choice?: string) => Promise<boolean> | void;
  s: Session;
  busy: boolean;
  pending: boolean;
  stop: () => void;
  open: (name: Tool) => void;
  toggle: () => void;
  inspire: (refresh?: boolean) => Promise<Suggestion[] | undefined>;
  send: (content: string) => Promise<boolean>;
}
export function Composer({
  s, busy, pending, stop, open, toggle, inspire, send,
  inSceneChat = true, transitionOpen, onEnterChat, onExitChat, onAdvanceScene,
}: Props) {
  const [more, setMore] = useState(false);
  const [batch, setBatch] = useState<{ turn: string; ideas: Suggestion[]; inspiring: boolean }>();
  const [input, setInput] = useState("");
  const textarea = useRef<HTMLTextAreaElement>(null);
  const footer = useRef<HTMLElement>(null);
  const scene = s.scene_play_mode;
  const last = s.messages.at(-1)!;
  const choices = active(last).choices;
  const turn = last.id + ":" + last.active_index + ":" + s.limitless_mode + ":" + inSceneChat;
  if (batch && batch.turn !== turn) setBatch(undefined);
  const ideas = batch?.ideas ?? [];
  const inspiring = batch?.inspiring ?? false;
  function dismissIdeas() {
    setBatch(undefined);
  }
  async function loadIdeas(refresh: boolean) {
    const request = { turn, ideas, inspiring: true };
    setBatch(request);
    const next = await inspire(refresh);
    // A late refresh must not reopen a dismissed popup or overwrite a new turn.
    setBatch((current) => current === request ? { turn, ideas: next ?? ideas, inspiring: false } : current);
  }
  useLayoutEffect(() => {
    const el = textarea.current;
    if (!el) {
      if (transitionOpen) footer.current?.querySelector<HTMLButtonElement>(".scene-transition")?.focus();
      return;
    }
    el.style.height = "auto";
    el.style.height = el.scrollHeight + "px";
  }, [input, inSceneChat, transitionOpen]);
  useEffect(() => {
    function outside(e: PointerEvent) {
      if (!footer.current?.contains(e.target as Node)) {
        setMore(false);
        dismissIdeas();
      }
    }
    function escape(e: KeyboardEvent) {
      if (e.key === "Escape") {
        setMore(false);
        dismissIdeas();
      }
    }
    document.addEventListener("pointerdown", outside);
    document.addEventListener("keydown", escape);
    return () => {
      document.removeEventListener("pointerdown", outside);
      document.removeEventListener("keydown", escape);
    };
  }, []);
  async function submit(content: string, custom = false) {
    const trimmed = content.trim();
    if (busy || !trimmed) return;
    setMore(false);
    dismissIdeas();
    if (custom) setInput("");
    const ok = await send(trimmed);
    if (!ok) setInput((draft) => draft || trimmed);
    textarea.current?.focus();
  }
  return (
    <footer ref={footer} className="console">
      {!inSceneChat && (
        <div className="scene-director-console" aria-label="切换至下一幕场景">
          {pending ? (
            <button className="scene-transition" onClick={stop} title="停止生成"><Square /> 停止生成</button>
          ) : (
            <>
              <div className="scene-next">
                <strong>🎬 推动下一步主线 → 切入《{s.next_scene_title || "自由新幕"}》</strong>
                <span>📍 {s.next_scene_location || "下一场景"}</span>
              </div>
              <div className="scene-options">
                {s.transition_options?.map((choice, i) => (
                  <button className="scene-transition" key={i} disabled={busy} onClick={() => onAdvanceScene?.(choice)}>
                    <b>0{i + 1}</b> {choice}
                  </button>
                ))}
                <button className="scene-transition direct" disabled={busy} onClick={() => onAdvanceScene?.()}>
                  直接切入下一幕 →
                </button>
              </div>
              <button className="scene-stay" disabled={busy} onClick={onEnterChat}>
                💬 留在本幕自由聊天 <small>在「{s.current_location}」内自由对话 / 调情 / 探索线索</small>
              </button>
            </>
          )}
        </div>
      )}
      {inSceneChat && scene && !pending && (
        <div className="choices">
          {choices.map((choice, i) => (
            <button className="option" key={i} disabled={busy} onClick={() => submit(choice)}>
              <b>0{i + 1}</b>
              {choice}
            </button>
          ))}
        </div>
      )}
      {inSceneChat && !scene && !pending && !input.trim() && choices.length > 0 && (
        <div className="chat-choices" aria-label="剧情推进选项">
          {choices.map((choice, i) => (
            <button
              type="button"
              className="chat-choice"
              key={i}
              disabled={busy}
              title={choice}
              onClick={() => submit(choice)}
            >
              <span>✦</span>
              <span className="truncate">{choice}</span>
            </button>
          ))}
        </div>
      )}
      {inSceneChat && onExitChat && (
        <button className="scene-exit" disabled={busy} onClick={onExitChat}>← 退出闲聊 · 去切下一幕</button>
      )}
      <div className="quick">
        <button disabled={busy} onClick={() => open("persona")} title="玩家角色卡">
          <ContactRound />
          角色卡
        </button>
        <button disabled={busy} onClick={() => open("pins")} title="已置顶记忆">
          <Pin />
          已置顶 {s.pinned_memories.length || ""}
        </button>
        {inSceneChat && <button
          disabled={busy}
          onClick={toggle}
          title={scene ? "沉浸聊天模式" : "ScenePlay 全屏剧场模式"}
        >
          {scene ? <MessagesSquare /> : <Clapperboard />}
          {scene ? "沉浸聊天" : "ScenePlay"}
        </button>}
        <button disabled={busy} onClick={() => open("diary")} title="羁绊手账">
          <BookHeart />
          羁绊手账
        </button>
        {!inSceneChat && (
          <button disabled={busy} aria-expanded={more} onClick={() => setMore(!more)}>更多功能 <Plus /></button>
        )}
      </div>
      {inSceneChat && <div className="compose">
        <button
          className="icon bulb"
          title="接戏灵感"
          disabled={busy || pending || inspiring}
          aria-busy={inspiring}
          aria-expanded={!!ideas.length}
          onClick={() => {
            setMore(false);
            if (ideas.length) dismissIdeas();
            else void loadIdeas(false);
          }}
        >
          {inspiring ? <Loading /> : <Lightbulb />}
        </button>
        <div className="input">
          <textarea
            ref={textarea}
            rows={1}
            maxLength={8000}
            readOnly={pending}
            aria-label="你的行动或台词"
            value={input}
            placeholder={
              pending ? "正在演绎…" : scene ? "也可以自由行动…" : "输入台词或行动，Shift + Enter 换行"
            }
            onChange={(e) => setInput(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing && e.keyCode !== 229) {
                e.preventDefault();
                submit(input, true);
              }
            }}
          />
          <button
            className="icon"
            title="更多功能"
            aria-expanded={more}
            disabled={busy}
            onClick={() => {
              dismissIdeas();
              setMore(!more);
            }}
          >
            {more ? <X /> : <Plus />}
          </button>
          <button
            className="icon send"
            disabled={!pending && (busy || !input.trim())}
            title={pending ? "停止生成" : "发送"}
            aria-label={pending ? "停止生成" : "发送"}
            onClick={pending ? stop : () => submit(input, true)}
          >
            {pending ? <Square size={15} fill="currentColor" /> : busy ? <Loading /> : <ArrowUp />}
          </button>
        </div>
      </div>}
      {more && (
        <div className="more pop">
          {features.map(([id, label, Icon, cost]) => (
            <button
              key={id}
              onClick={() => {
                setMore(false);
                open(id);
              }}
            >
              <Icon />
              <span>{label}</span>
              {cost && <small className="cost-tag">{cost}</small>}
            </button>
          ))}
        </div>
      )}
      {!!ideas.length && (
        <div className="ideas pop stack">
          <h3>
            接戏灵感
            <button className="ml-auto gap-1 px-2 py-1 text-xs" disabled={inspiring} onClick={() => void loadIdeas(true)}>
              <RefreshCw size={14} className={inspiring ? "animate-spin" : ""} /> 换一批
            </button>
            <button className="icon" title="关闭灵感" onClick={dismissIdeas}>
              <X />
            </button>
          </h3>
          {ideas.map((i) => (
            <button
              className="option"
              key={i.style}
              onClick={() => {
                setInput(i.content);
                dismissIdeas();
                textarea.current?.focus();
              }}
            >
              <b>{i.style}</b>
              <p>{i.content}</p>
            </button>
          ))}
        </div>
      )}
    </footer>
  );
}
