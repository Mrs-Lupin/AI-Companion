import { useCallback, useMemo, useState, useEffect, useRef, useLayoutEffect } from "react";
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
  Copy,
} from "lucide-react";
import { api, reason } from "@/lib/api";
import { active, type Message, type Session } from "@/lib/types";
import { Loading } from "./UI";

export type Voice = ReturnType<typeof useVoice>;
const whisperCue = /耳廓|耳畔|耳边|贴近|俯身|凑近|压低|低语|耳语|气音|气息|呼吸灼热|呼吸凌乱|喉结|沙哑|低哑|呢喃|轻声|…|\.{3,}/;

let sharedAudioCtx: AudioContext | null = null;

function prepareAudio() {
  // Unlock the context during the click, before waiting for TTS.
  try {
    if (!sharedAudioCtx || sharedAudioCtx.state === "closed") sharedAudioCtx = new AudioContext();
    if (sharedAudioCtx.state === "suspended") void sharedAudioCtx.resume().catch(() => {});
    return sharedAudioCtx;
  } catch {
    return null;
  }
}

const vocalBins = [1, 2, 3, 4, 5, 6, 7, 8, 10, 12, 14, 16];

function resetMeter(el: HTMLElement | null) {
  if (!el) return;
  el.style.setProperty("--voice-energy", "0");
  vocalBins.forEach((_, i) => el.style.setProperty("--b" + i, "0.16"));
}

function animateMeter(stage: { current: HTMLElement | null }, text: string, analyser?: AnalyserNode) {
  const bins = new Uint8Array(analyser?.frequencyBinCount ?? 0);
  const start = performance.now();
  let frame: number;
  function tick(now: number) {
    const el = stage.current;
    if (el) {
      const t = (now - start) / 1000;
      analyser?.getByteFrequencyData(bins);
      const pause = /[，。！？、；：…,.!?]/.test(text[Math.floor(t * 4.5) % text.length]);
      const cadence = pause ? 0.06 : 0.6 + 0.25 * Math.sin(t * 24) + 0.14 * Math.sin(t * 11);
      let energy = 0;
      for (let i = 0; i < vocalBins.length; i++) {
        const bin = vocalBins[i];
        // Emphasize lower formants while retaining some treble detail.
        const level = analyser
          ? Math.min(1, (bins[bin] * 0.8 + bins[bin + 1] * 0.2) / 255 * (i < 5 ? 1.15 : 1))
          : cadence * (0.72 + 0.28 * Math.sin(i * 1.7 + t * 14)) * (1 - i * 0.035);
        energy += level;
        el.style.setProperty("--b" + i, (0.14 + 0.86 * level).toFixed(3));
      }
      el.style.setProperty("--voice-energy", (energy / vocalBins.length).toFixed(3));
    }
    frame = requestAnimationFrame(tick);
  }
  frame = requestAnimationFrame(tick);
  return () => cancelAnimationFrame(frame);
}

function playRecording(
  url: string,
  context: AudioContext | null,
  signal: AbortSignal,
  started: (analyser?: AnalyserNode) => void,
  finish: (error?: string) => void,
) {
  function attempt(ctx: AudioContext | null) {
    const cors = ctx && /^https?:/i.test(url);
    const audio = cors ? new Audio() : new Audio(url);
    let source: MediaElementAudioSourceNode | undefined;
    let analyser: AnalyserNode | undefined;
    let playing = false;
    let disposed = false;
    function release() {
      disposed = true;
      signal.removeEventListener("abort", release);
      audio.onplaying = audio.onended = audio.onerror = null;
      audio.pause();
      try {
        source?.disconnect();
        analyser?.disconnect();
      } catch {
        // A failed graph may already be disconnected. Still release the media.
      }
      audio.removeAttribute("src");
      audio.load();
    }
    function failed() {
      // A failed CORS request can fire both an error event and a rejected play promise.
      if (disposed) return;
      if (ctx && !playing) {
        release();
        attempt(null);
      } else {
        finish("音频播放失败，请检查浏览器播放权限或重试。");
      }
    }
    signal.addEventListener("abort", release, { once: true });
    audio.onended = () => finish();
    audio.onerror = failed;
    audio.onplaying = () => {
      if (playing || disposed) return;
      if (ctx && ctx.state !== "running") return failed();
      playing = true;
      started(analyser);
    };
    try {
      if (cors) {
        audio.crossOrigin = "anonymous";
        audio.src = url;
      }
      if (ctx) {
        analyser = ctx.createAnalyser();
        analyser.fftSize = 64;
        analyser.smoothingTimeConstant = 0.76;
        source = ctx.createMediaElementSource(audio);
        source.connect(analyser);
        analyser.connect(ctx.destination);
      }
      void audio.play().catch(failed);
    } catch {
      failed();
    }
  }
  // A non-CORS media source would silently output zeros through Web Audio.
  attempt(context?.state === "running" && /^(data:|https?:)/i.test(url) ? context : null);
}

export function useVoice(characterId: string, sessionId?: string, mood?: string) {
  const [playing, setPlaying] = useState("");
  const [direction, setDirection] = useState("");
  const [loading, setLoading] = useState("");
  const [spokenText, setSpokenText] = useState("");
  const [warning, setWarning] = useState("");
  const current = useRef<AbortController | null>(null);
  const stage = useRef<HTMLElement | null>(null);
  const registerStage = useCallback((el: HTMLElement | null) => {
    resetMeter(stage.current);
    stage.current = el;
    resetMeter(el);
  }, []);
  useEffect(() => () => current.current?.abort(), []);

  function stop() {
    current.current?.abort();
    current.current = null;
    setPlaying("");
    setDirection("");
    setLoading("");
    setSpokenText("");
    setWarning("");
    resetMeter(stage.current);
  }

  async function speak(id: string, text: string, actionContext?: string) {
    stop();
    text = text.trim();
    if (!text || playing === id || loading === id) return;

    const context = prepareAudio();
    const controller = new AbortController();
    const { signal } = controller;
    current.current = controller;
    setLoading(id);
    setSpokenText(text);
    function finish(error = "") {
      if (current.current !== controller || signal.aborted) return;
      stop();
      setWarning(error);
    }

    try {
      const result = await api.tts(text, characterId, signal, {
        session_id: sessionId,
        action_context: actionContext,
        mood,
      });
      if (signal.aborted) return;
      setDirection(result.voice_direction || "");
      function started(analyser?: AnalyserNode) {
        if (signal.aborted) return;
        setLoading("");
        setPlaying(id);
        signal.addEventListener("abort", animateMeter(stage, text, analyser), { once: true });
      }
      if (result.provider === "browser") {
        const synth = window.speechSynthesis;
        if (!synth || !window.SpeechSynthesisUtterance) {
          finish("此浏览器不支持语音播放。");
          return;
        }
        const line = new SpeechSynthesisUtterance(text);
        const zh = synth.getVoices().filter((v) => /^zh[-_]CN/i.test(v.lang));
        const female = [
          "char_shenqichi", "char_peijinxue", "char_eve", "char_linzhixia", "char_suwanyin", "char_baili",
        ].includes(characterId);
        const preferred = female
          ? /Xiaoxiao|Xiaoyi|Ting-Ting|Tingting|Meijia|\bFemale\b/i
          : /Yunxi|Yunjian|Kangkang|\bMale\b/i;
        line.lang = "zh-CN";
        line.pitch = female ? 1.03 : 0.87;
        line.rate = whisperCue.test(actionContext || "") ? 0.88 : 0.94;
        line.voice = zh.find((v) => preferred.test(v.name)) ?? zh[0] ?? null;
        const cancel = () => {
          line.onstart = line.onend = line.onerror = null;
          synth.cancel();
        };
        function complete(error?: string) {
          signal.removeEventListener("abort", cancel);
          finish(error);
        }
        line.onstart = () => started();
        line.onend = () => complete();
        line.onerror = () => complete("无法朗读，请检查系统中文语音包。");
        signal.addEventListener("abort", cancel, { once: true });
        synth.speak(line);
      } else if (result.audio_url) {
        playRecording(result.audio_url, context, signal, started, finish);
      } else {
        finish("音频加载失败，请重试。");
      }
    } catch (e) {
      if (!signal.aborted) finish(e instanceof DOMException ? "无法播放音频，请检查浏览器播放权限。" : reason(e));
    }
  }
  return { playing, loading, spokenText, direction, speak, stop, warning, registerStage };
}

export function parseProse(content: string) {
  return content
    .split(/(⸻|\*[^*\n]+\*|"[^"\n]+"|“[^”\n]+”|「[^」\n]+」|\n+)/g)
    .map((t) => t.trim())
    .filter(Boolean)
    .map((text) => {
      if (text === "⸻") return { type: "break", text };
      if (text.length > 2 && text.startsWith("*") && text.endsWith("*"))
        return { type: "action", text: text.slice(1, -1) };
      if (
        text.length > 2 &&
        ((text.startsWith('"') && text.endsWith('"')) ||
          (text.startsWith("“") && text.endsWith("”")) ||
          (text.startsWith("「") && text.endsWith("」")))
      )
        return { type: "speech", text: text.slice(1, -1) };
      return { type: "plain", text };
    });
}

export function extractActionCue(blocks: ReturnType<typeof parseProse>, speechIndex: number): string {
  const segments: string[] = [];
  for (let i = speechIndex - 1; i >= 0; i--) {
    const { type, text } = blocks[i];
    if (type === "break") break;
    if ((type === "action" || type === "plain") && text.trim()) {
      segments.push(text);
      break;
    }
  }
  const next = blocks[speechIndex + 1];
  // Leave the next line's setup to that line unless this one has no preceding beat.
  const setsUpNextLine = blocks[speechIndex + 2]?.type === "speech";
  if (next?.type === "action" && next.text.trim() && (!setsUpNextLine || !segments.length)) {
    segments.push(next.text);
  }
  return segments.join(" ").replace(/\s+/g, " ").trim().slice(0, 240);
}

const PREV_BYSTANDER_RE =
  /席[上间][^。！？]*哄笑|宾客[^。！？]*(?:议论|哄笑|起哄)|有人[^。！？]*(?:问|说|笑|起哄|议论|插嘴|搭腔)|最后一名书吏|书吏[^。！？]*(?:退到|迟疑|低声|禀)|侍者[^。！？]*(?:躬身|提醒|低声|问)|拍卖师[^。！？]*(?:报|问|喊|提醒)|司仪[^。！？]*(?:宣布|笑|高声)|你(?:回了|回道|开口|低声说|只说|发去|写下)/;
const NEXT_BYSTANDER_RE =
  /^(?:电子(?:女声|音|合成音)|广播(?:声|里)?|扩音器里|机械音|系统提示音|人群里有人|哄笑声里)/;
const RESPECTFUL_BYSTANDER_OPEN_RE = /^(?:沈总|陆总|谢长官|裴大人)，您/;

export function isBystanderSpeech(blocks: ReturnType<typeof parseProse>, speechIndex: number): boolean {
  const current = blocks[speechIndex];
  if (!current || current.type !== "speech") return false;
  if (RESPECTFUL_BYSTANDER_OPEN_RE.test(current.text.trim())) return true;
  const prev = blocks[speechIndex - 1];
  if (prev && (prev.type === "action" || prev.type === "plain")) {
    const sentences = prev.text.split(/[。！？]/).map((s) => s.trim()).filter(Boolean);
    const tail = sentences.at(-1) || prev.text;
    if (PREV_BYSTANDER_RE.test(tail) || PREV_BYSTANDER_RE.test(prev.text.slice(-42))) return true;
  }
  const next = blocks[speechIndex + 1];
  if (next && (next.type === "action" || next.type === "plain")) {
    const head = next.text.split(/[。！？]/)[0]?.trim() || "";
    if (NEXT_BYSTANDER_RE.test(head)) return true;
  }
  return false;
}

function PlayerBubble({ content }: { content: string }) {
  const [copied, setCopied] = useState(false);
  const segments = content.split(/(\*[^*\n]+\*)/g).filter(Boolean);
  return (
    <div className="mine-row">
      <button
        type="button"
        className="icon mine-copy"
        title={copied ? "已复制" : "复制台词"}
        aria-label="复制台词"
        onClick={() => {
          void navigator.clipboard?.writeText(content).then(() => {
            setCopied(true);
            setTimeout(() => setCopied(false), 1500);
          }).catch(() => {});
        }}
      >
        {copied ? <Check size={13} /> : <Copy size={13} />}
      </button>
      <p className="mine">
        {segments.map((seg, i) =>
          seg.length > 2 && seg.startsWith("*") && seg.endsWith("*") ? (
            <em key={i} className="mine-action">
              {seg.slice(1, -1)}
            </em>
          ) : (
            seg
          ),
        )}
      </p>
    </div>
  );
}

function Prose({ content, prefix, voice }: { content: string; prefix: string; voice: Voice }) {
  const blocks = parseProse(content);
  return (
    <div className="prose">
      {blocks.map(({ type, text }, i) => {
        const id = prefix + "-" + i;
        const playing = voice.playing === id;
        const loading = voice.loading === id;
        if (type === "break")
          return (
            <div className="break" key={i}>
              <Diamond size={12} />
            </div>
          );
        if (type === "speech") {
          const bystander = isBystanderSpeech(blocks, i);
          const cue = extractActionCue(blocks, i);
          const stopTitle = voice.direction ? "停止朗读 · " + voice.direction : "停止朗读";
          return (
            <div className={"spoken" + (bystander ? " bystander" : "")} key={i}>
              {!bystander && (
                <button
                  className="wave"
                  title={loading ? "取消加载" : playing ? stopTitle : "朗读台词"}
                  aria-busy={loading}
                  aria-pressed={playing}
                  onClick={() => voice.speak(id, text, cue)}
                >
                  {loading ? <Loading /> : playing ? <Square size={13} fill="currentColor" /> : <AudioLines size={16} />}
                </button>
              )}
              “{text}”
            </div>
          );
        }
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
type StoryProps = Actions & {
  session: Session;
  pending: string;
  partial: string;
  statusLabel: string;
  inSceneChat?: boolean;
  onEnterSceneChat?: () => void;
  firstTitle?: string;
  initialLocation?: string;
};

function groupScenes(messages: Message[]) {
  const groups: { marker?: Message; turns: Message[] }[] = [{ turns: [] }];
  for (const m of messages) {
    if (m.role === "system_event" && (active(m).state_delta?.scene_advance || active(m).content.startsWith("【第"))) {
      groups.push({ marker: m, turns: [] });
    } else {
      groups.at(-1)!.turns.push(m);
    }
  }
  return groups;
}

export function Story({ voice, ...props }: StoryProps & { voice?: Voice }) {
  return voice ? <StoryStream {...props} voice={voice} /> : <StandaloneStory {...props} />;
}

function StandaloneStory(props: StoryProps) {
  const s = props.session;
  const voice = useVoice(s.character_id, s.id, s.current_mood);
  return <StoryStream {...props} voice={voice} />;
}

function ChatRecord({ count, children }: { count: number; children: () => React.ReactNode }) {
  const [open, setOpen] = useState(false);
  return (
    <details onToggle={(event) => setOpen(event.currentTarget.open)}>
      <summary>💬 本幕内已自由对话 {count} 轮 · {open ? "收起记录" : "点击展开记录"}</summary>
      {open && children()}
    </details>
  );
}

function StoryStream({
  session: s,
  pending,
  partial,
  statusLabel,
  voice,
  inSceneChat = true,
  onEnterSceneChat,
  firstTitle,
  initialLocation,
  ...actions
}: StoryProps & { voice: Voice }) {
  const area = useRef<HTMLDivElement>(null);
  const follow = useRef(true);
  const scenes = useMemo(() => groupScenes(s.messages), [s.messages]);
  const current = scenes.at(-1)!;
  const last = s.messages.at(-1)!;
  const messages = s.scene_play_mode && !onEnterSceneChat ? s.messages.slice(-1) : current.turns;
  function renderMessage(m: Message) {
    if (m.role === "assistant") return <Assistant key={m.id} m={m} {...actions} voice={voice} />;
    if (m.role === "user") return <PlayerBubble key={m.id} content={active(m).content} />;
    return <p key={m.id} className="event">{active(m).content}</p>;
  }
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
        {inSceneChat ? (
          <>
            {onEnterSceneChat && (
              <p className="scene-lock">💬 场景驻留闲聊 · 当前锁定在「{s.current_location}」，对话不会跳出本幕场景</p>
            )}
            {messages.map(renderMessage)}
          </>
        ) : scenes.map((group) => {
          const [opening, ...rest] = group.turns;
          const count = rest.filter((m) => m.role === "user").length;
          return (
            <section key={group.marker?.id ?? "opening"} className="scene-chapter">
              <h3 className="scene-chapter-banner">
                {group.marker ? active(group.marker).content : "第一幕 · " + (firstTitle || s.title) + "｜" + (initialLocation || s.current_location)}
              </h3>
              {opening && renderMessage(opening)}
              {count ? (
                <div className="scene-chat-fold">
                  <ChatRecord key={group === current ? "current" : "past"} count={count}>
                    {() => rest.map(renderMessage)}
                  </ChatRecord>
                  {group === current && <button disabled={actions.busy} onClick={onEnterSceneChat}>继续在此幕闲聊 →</button>}
                </div>
              ) : rest.map(renderMessage)}
            </section>
          );
        })}
        {pending && (
          <>
            {inSceneChat ? <PlayerBubble content={pending} /> : <p className="scene-chapter-banner">{pending}</p>}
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
