import { useLayoutEffect, useRef, useState } from "react";
import {
  Volume2,
  VolumeX,
  Pause,
  Play,
  Square,
  Heart,
  Film,
  MapPin,
  Shirt,
  Smile,
  LockKeyhole,
  KeyRound,
  ShieldCheck,
  Zap,
  PanelLeftClose,
  BookKey,
} from "lucide-react";
import type { Session, Profile, Lore } from "@/lib/types";
import { Portrait, safeImage } from "./UI";
import type { Voice } from "./Story";

// Both the actor and the full-screen scene use the same decoder lifecycle.
type StageVideoProps = {
  src: string;
  muted: boolean;
  asleep: boolean;
  actor?: boolean;
};

export function StageVideo(props: StageVideoProps) {
  // React may insert a new subtree before deleting the old one. Wait until
  // all removals (including an open photo) have committed, before first paint.
  const [host, setHost] = useState<HTMLDivElement | null>(null);
  return <div className="contents" ref={setHost}>{host && <VideoLoop {...props} />}</div>;
}

function VideoLoop({ src, muted, asleep, actor = false }: StageVideoProps) {
  const videoRef = useRef<HTMLVideoElement>(null);
  const [videoReady, setVideoReady] = useState(false);
  useLayoutEffect(() => {
    const video = videoRef.current!;
    video.src = src;
    return () => {
      video.pause();
      video.removeAttribute("src");
      video.load();
    };
  }, [src]);
  useLayoutEffect(() => {
    const video = videoRef.current!;
    function sync() {
      if (document.hidden || asleep) video.pause();
      else void video.play().catch(() => {
        if (!video.paused || document.hidden || asleep) return;
        setVideoReady(false);
      });
    }
    sync();
    document.addEventListener("visibilitychange", sync);
    return () => document.removeEventListener("visibilitychange", sync);
  }, [asleep, muted, src]);
  return (
    <video
      ref={videoRef}
      className={actor ? "actor-video" + (videoReady ? " ready" : "") : "backdrop active-bg object-cover"}
      preload="none"
      muted={muted}
      loop
      playsInline
      aria-hidden
      onPlaying={() => setVideoReady(true)}
      onError={() => setVideoReady(false)}
    />
  );
}

function ScoringGuide() {
  const [open, setOpen] = useState(false);
  return (
    <div className="scoring-guide">
      <button aria-expanded={open} onClick={() => setOpen(!open)}>? 羁绊评判标准</button>
      {open && (
        <div>
          <p><b>上升 +2 ~ +10</b>　看穿口是心非、危机护短、默契配合或亲密升温。首次触碰隐藏线索额外 +2 ~ +4。</p>
          <p><b>下降 -1 ~ -8</b>　敷衍欺骗、恶语驱赶，或未开 Limitless 时初遇强行冒犯。</p>
          <p>张力随冲突或暧昧升高，放松时回落。</p>
          <p>好感 ≥ 26 或发现 2 条秘密，进入试探动摇期并解锁手记。好感 ≥ 55 或发现 3 条秘密，进入卸防倾心期，解锁手记与纪念拍立得。持续互动也可能提前解锁。</p>
        </div>
      )}
    </div>
  );
}

export function Dossier({
  s,
  c,
  hide,
  inspect,
  generateCover,
  activateVideo,
  busy,
  voice,
  modalOpen = false,
  audible = false,
  toggleAudible,
  videoEnabled = true,
}: {
  voice?: Voice;
  modalOpen?: boolean;
  audible?: boolean;
  toggleAudible?: () => void;
  videoEnabled?: boolean;
  busy: boolean;
  generateCover?: () => void;
  activateVideo: (url: string) => void;
  s: Session;
  c: Profile;
  hide?: () => void;
  inspect: (l: Lore) => void;
}) {
  const [view, setView] = useState<"stage" | "dossier">(hide ? "stage" : "dossier");
  const [motionPaused, setMotionPaused] = useState(false);
  const readyMomentVideo = s.moments.findLast((m) => m.video_status === "ready" && m.video_url)?.video_url;
  const stageVideo = safeImage(s.active_video_url || c.cover_video_url || readyMomentVideo || "");
  const rendering = c.cover_video_status === "running";
  const count = s.unlocked_secret_count + "/" + c.secret_count;
  const stats = [
    [Heart, "好感度", s.affection, "好感"],
    [ShieldCheck, "信任度", s.trust, "信任"],
    [Zap, "戏剧张力", s.tension, "张力"],
  ] as const;
  const isStage = view === "stage";
  return (
    <div
      ref={voice?.registerStage}
      className={`dossier live-stage mode-${view}${voice?.playing ? " is-speaking" : ""}${voice?.loading ? " is-voicing" : ""}`}
      data-id={c.id}
      data-stage={s.stage}
      data-tension={s.tension >= 65 ? "high" : "normal"}
    >
      <div className="parallax-aura" aria-hidden />
      <div className="parallax-actor">
        <div className="actor-frame">
          <Portrait character={c} className="actor-img" animated={false} />
          {videoEnabled && stageVideo && !motionPaused && (
            <StageVideo key={stageVideo} src={stageVideo} actor muted={!audible} asleep={modalOpen} />
          )}
        </div>
      </div>
      <div className="parallax-motes" aria-hidden>
        {Array.from({ length: 6 }, (_, i) => <i key={i} />)}
      </div>
      <div className="stage-top-bar">
        <div className="stage-switch">
          <button aria-pressed={isStage} onClick={() => setView("stage")}>✦ 立绘舞台</button>
          <button aria-pressed={!isStage} onClick={() => setView("dossier")}>
            线索档案 <span>{count}</span>
          </button>
        </div>
        {stageVideo && videoEnabled ? (
          <>
            <button
              title={motionPaused ? "恢复微动态呼吸视频" : "暂停动态视频（切换静态呼吸）"}
              aria-pressed={!motionPaused}
              onClick={() => setMotionPaused(!motionPaused)}
            >
              {motionPaused ? <Play /> : <Pause />}
              {motionPaused ? "静态" : "动态"}
            </button>
            {s.active_video_url && toggleAudible && (
              <button title="开关动态背景环境音" aria-pressed={audible} disabled={motionPaused} onClick={toggleAudible}>
                {audible ? <Volume2 /> : <VolumeX />}
              </button>
            )}
          </>
        ) : !stageVideo && generateCover && isStage && (
          <button onClick={generateCover} disabled={busy || rendering}>
            {rendering ? "动态渲染中…" : "✦ 动态立绘"}
          </button>
        )}
        {hide && <button onClick={hide} title="收起舞台"><PanelLeftClose /></button>}
      </div>
      {isStage ? (
        <div className="stage-hud">
          {voice && (voice.playing || voice.loading) ? (
            <>
              <div className="voice-heading">
                <span className="voice-dot" />
                <span className="truncate">{c.name}</span>
                {voice.loading ? "· 正在酝酿声线…" : "· 正在开口"}
                <div className="voice-spectrum" aria-hidden>
                  {Array.from({ length: 12 }, (_, i) => (
                    <i key={i} style={{ ["--bar" as string]: `var(--b${i}, 0.18)` }} />
                  ))}
                </div>
                <button onClick={voice.stop}><Square size={11} fill="currentColor" />停止</button>
              </div>
              <p className="spoken-caption">“{voice.spokenText}”</p>
            </>
          ) : (
            <>
              <div className="stage-title">
                <h2 className="truncate">{c.name}</h2>
                <span className="stage-label">{s.stage_label}</span>
                {s.limitless_mode && <span className="limit-tag">Limitless</span>}
              </div>
              <div className="stage-presence">
                <Smile /><span className="truncate" title={s.current_mood}>{s.current_mood}</span>
                <MapPin /><span className="truncate" title={s.current_location}>{s.current_location}</span>
              </div>
              <div className="stage-telemetry">
                {stats.map(([, label, value, shortLabel]) => (
                  <div key={label}>
                    {shortLabel} <b>{value}</b>
                    <div><i style={{ width: Math.abs(value) + "%" }} /></div>
                  </div>
                ))}
                <button onClick={() => setView("dossier")}>解锁秘密 {count}</button>
              </div>
              <ScoringGuide />
              {c.cover_video_error && !stageVideo && generateCover && <small role="alert">{c.cover_video_error}</small>}
            </>
          )}
        </div>
      ) : (
        <div className="profile-info">
          <div className="flex gap-3 items-center">
            <h2 className="truncate">{c.name}</h2>
            <span className="stage-label">{s.stage_label}</span>
          </div>
          {c.cover_video_url && s.active_video_url !== c.cover_video_url && (
            <button className="mt-2 text-xs text-violet-200" disabled={busy}
              onClick={() => activateVideo(c.cover_video_url!)}>
              <Film size={14} />将动态封面设为剧场背景
            </button>
          )}
          {generateCover && (
            <div className="mt-2 text-xs text-violet-200">
              <button disabled={busy || c.cover_video_status === "running"} onClick={generateCover}>
                <Film size={14} />
                {c.cover_video_status === "running" ? "动态封面渲染中…" : c.cover_video_url ? "重新生成动态封面" : "生成动态封面"}
              </button>
              {c.cover_video_error && <p role="alert">{c.cover_video_error}</p>}
            </div>
          )}
          <div className="pills">
            <span>
              <Smile />
              {s.current_mood}
            </span>
            <span>
              <MapPin />
              {s.current_location}
            </span>
            <span>
              <Shirt />
              {s.character_outfit}
            </span>
          </div>
          <ScoringGuide />
          <div className="stats">
            {stats.map(([Icon, label, value]) => (
              <div key={label}>
                <span>
                  <Icon />
                  {label}
                  <b>{value}</b>
                </span>
                <div>
                  <i style={{ width: Math.abs(value) + "%" }} />
                </div>
              </div>
            ))}
          </div>
          <h3>
            <BookKey /> 过往秘密 · 故事书{" "}
            <small className="ml-auto">
              隐藏线索 {s.unlocked_secret_count} / {c.secret_count}
            </small>
          </h3>
          {c.lorebook.length ? (
            <div className="matrix">
              {c.lorebook.map((l, i) => (
                <button
                  key={l.id}
                  className={l.is_unlocked ? "gold" : ""}
                  title={l.is_unlocked ? l.title : "未解锁的线索 " + (i + 1)}
                  onClick={() => inspect(l)}
                >
                  {l.is_unlocked ? <KeyRound /> : <LockKeyhole />}
                  {String(i + 1).padStart(2, "0")}
                </button>
              ))}
            </div>
          ) : (
            <small>此角色卡未附带故事书。</small>
          )}
        </div>
      )}
    </div>
  );
}
