import { useState, useEffect, useRef, useLayoutEffect } from "react";
import {
  AudioLines,
  GitBranch,
  Undo2,
  Square,
  ChevronLeft,
  ChevronRight,
  RefreshCw,
  PencilLine,
  Pin,
  ArrowDown,
  Diamond,
  Check,
} from "lucide-react";
import { api, reason } from "@/lib/api";
import { active, type Message, type Session } from "@/lib/types";
import { Loading } from "./UI";

type Voice = ReturnType<typeof useVoice>;
function useVoice(characterId: string) {
  const [playing, setPlaying] = useState("");
  const [loading, setLoading] = useState("");
  const [warning, setWarning] = useState("");
  const current = useRef<AbortController | null>(null);
  useEffect(() => () => current.current?.abort(), []);

  async function speak(id: string, text: string) {
    current.current?.abort();
    current.current = null;
    setPlaying("");
    setLoading("");
    setWarning("");
    if (playing === id || loading === id) return;

    const controller = new AbortController();
    const { signal } = controller;
    current.current = controller;
    setLoading(id);
    function finish(error = "") {
      if (signal.aborted || current.current !== controller) return;
      current.current = null;
      setLoading("");
      setPlaying("");
      setWarning(error);
    }

    try {
      const result = await api.tts(text, characterId, signal);
      if (signal.aborted) return;
      if (result.provider === "browser") {
        const synth = window.speechSynthesis;
        if (!synth || !window.SpeechSynthesisUtterance) {
          finish("此浏览器不支持语音播放。");
          return;
        }
        const line = new SpeechSynthesisUtterance(text);
        const zh = synth.getVoices().filter((v) => /^zh[-_]CN/i.test(v.lang));
        line.lang = "zh-CN";
        line.pitch = 0.87;
        line.rate = 0.94;
        line.voice = zh.find((v) => /Yunxi|Yunjian|Kangkang|\bMale\b/i.test(v.name)) ?? zh[0] ?? null;
        line.onend = () => finish();
        line.onerror = () => finish("无法朗读，请检查系统中文语音包。");
        signal.addEventListener("abort", () => synth.cancel(), { once: true });
        synth.speak(line);
      } else {
        const audio = new Audio(result.audio_url);
        audio.onended = () => finish();
        audio.onerror = () => finish("音频加载失败，请重试。");
        signal.addEventListener("abort", () => {
          audio.pause();
          audio.removeAttribute("src");
          audio.load();
        }, { once: true });
        await audio.play();
      }
      if (current.current === controller) {
        setLoading("");
        setPlaying(id);
      }
    } catch (e) {
      if (!signal.aborted) finish(e instanceof DOMException ? "无法播放音频，请检查浏览器播放权限。" : reason(e));
    }
  }
  return { playing, loading, speak, warning };
}

export function parseProse(content: string) {
  return content
    .split(/(⸻|\*[^*\n]+\*|"[^"\n]+"|“[^”\n]+”|\n+)/g)
    .map((t) => t.trim())
    .filter(Boolean)
    .map((text) => {
      if (text === "⸻") return { type: "break", text };
      if (text.length > 2 && text.startsWith("*") && text.endsWith("*"))
        return { type: "action", text: text.slice(1, -1) };
      if (
        text.length > 2 &&
        ((text.startsWith('"') && text.endsWith('"')) || (text.startsWith("“") && text.endsWith("”")))
      )
        return { type: "speech", text: text.slice(1, -1) };
      return { type: "plain", text };
    });
}
function Prose({ content, prefix, voice }: { content: string; prefix: string; voice: Voice }) {
  return (
    <div className="prose">
      {parseProse(content).map(({ type, text }, i) => {
        const id = prefix + "-" + i;
        const playing = voice.playing === id;
        const loading = voice.loading === id;
        if (type === "break")
          return (
            <div className="break" key={i}>
              <Diamond size={12} />
            </div>
          );
        if (type === "speech")
          return (
            <div className="spoken" key={i}>
              <button
                className="wave"
                title={loading ? "取消加载" : playing ? "停止朗读" : "朗读台词"}
                aria-busy={loading}
                aria-pressed={playing}
                onClick={() => voice.speak(id, text)}
              >
                {loading ? <Loading /> : playing ? <Square size={13} fill="currentColor" /> : <AudioLines size={16} />}
              </button>
              “{text}”
            </div>
          );
        return (
          <p key={i} className={type}>
            {text}
          </p>
        );
      })}
    </div>
  );
}
export type Edit = (
  mid: string,
  data?: { active_index: number } | { edited_content: string },
) => Promise<boolean>;
type Actions = {
  busy: boolean;
  edit: Edit;
  pin: (text: string) => void;
  branch: (mid: string) => void;
  rewind: (mid: string) => void;
};
function Assistant({ m, voice, busy, edit, pin, branch, rewind }: { m: Message; voice: Voice } & Actions) {
  const [draft, setDraft] = useState<string>();
  const index = m.active_index;
  if (draft !== undefined)
    return (
      <div className="stack">
        <textarea
          aria-label="改写台词"
          maxLength={8000}
          rows={7}
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
        />
        <div className="flex justify-end gap-2">
          <button disabled={busy} onClick={() => setDraft(undefined)}>
            取消
          </button>
          <button
            className="secondary"
            disabled={busy || !draft.trim() || draft.length > 8000}
            onClick={async () => {
              if (await edit(m.id, { edited_content: draft })) setDraft(undefined);
            }}
          >
            <Check />
            保存改写
          </button>
        </div>
      </div>
    );
  return (
    <article>
      {active(m).state_delta?.proactive === true && (
        <p className="mb-3 text-xs tracking-wider text-violet-200/80">✦ 角色主动发来动向</p>
      )}
      <Prose content={active(m).content} prefix={m.id + "-" + index} voice={voice} />
      <div className="message-actions">
        <button
          title="上一版本"
          disabled={busy || index === 0}
          onClick={() => edit(m.id, { active_index: index - 1 })}
        >
          <ChevronLeft />
        </button>
        <span>
          {index + 1} / {m.variants.length}
        </span>
        <button
          title="下一版本"
          disabled={busy || index === m.variants.length - 1}
          onClick={() => edit(m.id, { active_index: index + 1 })}
        >
          <ChevronRight />
        </button>
        <button title="重刷演绎" disabled={busy} onClick={() => edit(m.id)}>
          <RefreshCw />
          重刷
        </button>
        <button title="改写台词" disabled={busy} onClick={() => setDraft(active(m).content)}>
          <PencilLine />
          改写
        </button>
        <button title="置顶记忆" disabled={busy} onClick={() => pin(active(m).content)}>
          <Pin />
          置顶
        </button>
        <button title="从此处分支" disabled={busy} onClick={() => branch(m.id)}>
          <GitBranch /> 分支
        </button>
        {m.seq > 1 && (
          <button title="回退此轮" disabled={busy} onClick={() => rewind(m.id)}>
            <Undo2 /> 回退
          </button>
        )}
      </div>
    </article>
  );
}
export function Story({
  session: s,
  pending,
  partial,
  statusLabel,
  ...actions
}: { session: Session; pending: string; partial: string; statusLabel: string } & Actions) {
  const voice = useVoice(s.character_id);
  const area = useRef<HTMLDivElement>(null);
  const follow = useRef(true);
  const scene = s.scene_play_mode;
  const messages = scene ? s.messages.slice(-1) : s.messages;
  const last = messages.at(-1)!;
  const [showJump, setShowJump] = useState(false);
  useEffect(() => {
    const el = area.current!;
    const measure = () => setShowJump(el.scrollHeight - el.scrollTop - el.clientHeight > 65);
    if (typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(measure);
    observer.observe(el);
    return () => observer.disconnect();
  }, []);
  useLayoutEffect(() => {
    const el = area.current!;
    if (!pending && last.seq === 1) return;
    if (follow.current) el.scrollTop = el.scrollHeight;
  }, [partial, pending, statusLabel, last.id, last.seq]);
  useLayoutEffect(() => {
    if (pending) {
      follow.current = true;
      area.current!.scrollTop = area.current!.scrollHeight;
    }
  }, [pending]);
  return (
    <div className="stream">
      <div
        className="scroll"
        tabIndex={0}
        ref={area}
        onScroll={(e) => {
          const el = e.currentTarget;
          follow.current = el.scrollHeight - el.scrollTop - el.clientHeight < 65;
          setShowJump(!follow.current);
        }}
      >
        {messages.map((m) =>
          m.role === "assistant" ? (
            <Assistant key={m.id} m={m} {...actions} voice={voice} />
          ) : (
            <p key={m.id} className={m.role === "user" ? "mine" : "event"}>
              {active(m).content}
            </p>
          ),
        )}
        {pending && (
          <>
            <p className="mine">{pending}</p>
            <Prose content={partial} prefix="pending" voice={voice} />
            <p className="progress" role="status">
              <Loading />
              {statusLabel || "正在演绎"}
            </p>
          </>
        )}
      </div>
      {voice.warning && <small role="alert">{voice.warning}</small>}
      {showJump && (
        <button
          className="icon jump"
          title="跳到最新"
          onClick={() => area.current?.scrollTo({ top: area.current.scrollHeight, behavior: "smooth" })}
        >
          <ArrowDown />
        </button>
      )}
    </div>
  );
}
