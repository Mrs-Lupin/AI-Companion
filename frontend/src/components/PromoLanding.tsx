"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState, type PointerEvent } from "react";
import {
  ArrowRight, ArrowUpRight, Building2, Castle, ChevronRight, Clapperboard, Cpu, Dices, Feather,
  Flame, Heart, KeyRound, LayoutGrid, LoaderCircle, Mail, MessageCircle, Moon, Music, NotebookPen,
  Play, RotateCcw, ShieldCheck, Smartphone, Sparkles, Swords, X,
} from "lucide-react";
import { Logo, Picture } from "@/components/UI";
import { api, assetUrl, playUrl, reason } from "@/lib/api";
import {
  PROMO_CHARACTERS, PROMO_GENRES, PROMO_MINI_STAGES, filterPromoCharacters,
  parseStageSegments, pickRandomPromoCharacter, type PromoCharacter, type PromoChoice,
} from "@/lib/promoData";

const stages = PROMO_MINI_STAGES.map((script) => ({
  ...script, character: PROMO_CHARACTERS.find((c) => c.id === script.characterId)!,
}));
const genreIcons = {
  全部: LayoutGrid, 都市豪门: Building2, 奇幻军校: Castle, 赛博废土: Cpu, 古风权谋: Swords,
  校园青春: Music, 民国谍影: Feather, 东方仙侠: Moon, 怪谈悬疑: Flame,
};
const reducedMotion = () => window.matchMedia?.("(prefers-reduced-motion: reduce)")?.matches;
const signed = (score: number) => score > 0 ? `+${score}` : String(score);

type Launcher = {
  launchingId: string | null;
  launchCharacter: (id: string) => void;
};

function TrialButton({ launcher, id, children, variant = "primary" }: {
  launcher: Launcher; id: string; children: string; variant?: "primary" | "small";
}) {
  const busy = launcher.launchingId === id;
  return (
    <button className={variant === "primary" ? "vp-primary" : "vp-small"}
      disabled={!!launcher.launchingId} aria-busy={busy} onClick={() => launcher.launchCharacter(id)}>
      {busy ? <LoaderCircle size={17} className="animate-spin" /> : <Play size={15} fill="currentColor" />}
      {children}
    </button>
  );
}

function Artwork({ character }: { character: PromoCharacter }) {
  return (
    <div className="vp-art absolute inset-0 pointer-events-none">
      <Picture src={assetUrl(character.scenePath)} alt={`${character.title}的场景`}
        className="absolute inset-0 h-full w-full object-cover" />
      <Picture src={assetUrl(character.portraitPath)} alt={`${character.name}的角色立绘`}
        className="vp-portrait absolute right-0 top-0 h-full object-cover" />
    </div>
  );
}

// Keep the full line in the accessibility tree and reserve its space throughout the reveal.
function StageLine({ text }: { text: string }) {
  const [skipped, setSkipped] = useState(false);
  const parts = parseStageSegments(text);
  return (
    <button className="vp-line" data-full-text={text} data-skip={skipped}
      aria-label={parts.map((p) => p.text).join("")} onClick={() => setSkipped(true)}>
      {parts.map(({ kind, text: part }, i) => {
        const Tag = kind === "action" ? "em" : "span";
        const start = parts.slice(0, i).reduce((length, segment) => length + segment.text.length, 0);
        return (
          <Tag key={i} aria-hidden="true">
            {Array.from(part, (letter, j) => (
              <span key={j} style={{ animationDelay: `${Math.round(((start + j) * 240) / text.length)}ms` }}>{letter}</span>
            ))}
          </Tag>
        );
      })}
    </button>
  );
}

function MiniStage({ launcher, index, select }: {
  launcher: Launcher; index: number; select: (index: number) => void;
}) {
  const [limitless, setLimitless] = useState(false);
  const [second, setSecond] = useState(false);
  const [choice, setChoice] = useState<PromoChoice | null>(null);
  const stage = stages[index];
  const scene = second ? stage.act2 : stage.act1;
  const line = choice && !second
    ? limitless ? choice.replyLimitless : choice.replyStandard
    : limitless ? scene.openingLimitless : scene.openingStandard;

  function changeTab(next: number) {
    if (index === next) return;
    setChoice(null);
    setSecond(false);
    select(next);
  }

  return (
    <div className="vp-stage min-w-0 lg:col-span-7" data-limitless={limitless}>
      <div role="tablist" aria-label="选择试戏主角" className="grid grid-cols-4 gap-1 p-2">
        {stages.map(({ character: c }, i) => (
          <button key={c.id} role="tab" id={`tab-${c.id}`} aria-label={c.name} aria-controls="vp-panel"
            aria-selected={i === index} tabIndex={i === index ? 0 : -1} onClick={() => changeTab(i)}
            onKeyDown={(event) => {
              const next = { ArrowRight: (i + 1) % stages.length, ArrowLeft: (i + stages.length - 1) % stages.length,
                Home: 0, End: stages.length - 1 }[event.key];
              if (next === undefined) return;
              event.preventDefault();
              changeTab(next);
              document.getElementById(`tab-${stages[next].characterId}`)?.focus();
            }}>
            <Picture src={assetUrl(c.portraitPath)} alt={`${c.name}头像`} className="size-8 rounded-full object-cover object-[50%_24%]" />
            {c.name}
          </button>
        ))}
      </div>
      <div role="tabpanel" id="vp-panel" aria-labelledby={`tab-${stage.characterId}`}>
        <div className="vp-frame relative flex flex-col justify-between gap-10 px-4 pt-4 sm:px-6 sm:pt-5">
          <Artwork key={scene.title} character={stage.character} />
          <div className="relative flex items-start justify-between gap-2">
            <div className="flex flex-col items-start gap-2">
              <span className="vp-hud text-[#ffe3b8]">{scene.actLabel} · {scene.location}</span>
              <div className="flex flex-wrap gap-2 tabular-nums" aria-live="polite">
                <span className="vp-hud"><Heart size={14} color="#ff8aa8" fill="#ff8aa8" />好感 {stage.baseAffection + (choice?.affectionDelta ?? 0)}</span>
                <span className="vp-hud"><ShieldCheck size={15} color="#c6acff" />信任 {stage.baseTrust + (choice?.trustDelta ?? 0)}</span>
              </div>
              {choice && (
                <span key={choice.id} role="status" className="vp-hud vp-enter">
                  好感 {signed(choice.affectionDelta)} · 信任 {signed(choice.trustDelta)}（{choice.reason}）
                </span>
              )}
            </div>
            <button className="vp-switch shrink-0" aria-pressed={limitless} onClick={() => setLimitless(!limitless)}>
              <Flame size={15} />Limitless 无界张力<span />
            </button>
          </div>
          <div className="relative" aria-live="polite" aria-atomic="true">
            <h2 className="vp-serif mb-2 text-[22px] sm:text-[26px]">{scene.title}</h2>
            <StageLine key={line} text={line} />
            {choice && <p className="vp-clue vp-enter" key={choice.id}><KeyRound size={15} />暗线线索 · {choice.secretClue}</p>}
          </div>
        </div>
        <div className="px-4 pb-5 pt-4 sm:px-6">
          {second ? (
            <p className="vp-enter flex min-h-20 items-center gap-3 rounded-xl bg-white/5 p-4 text-[#ffdfb3]">
              <Clapperboard size={20} />{stage.act2.curtainNote}
            </p>
          ) : (
            <div className="grid gap-2" role="group" aria-label="选择你的回应">
              {stage.choices.map((item) => (
                <button className="vp-choice" key={item.id} aria-pressed={choice === item} onClick={() => setChoice(item)}>
                  <span>{item.strategyTag}</span>{item.playerLine}<ChevronRight size={16} className="ml-auto" />
                </button>
              ))}
            </div>
          )}
          <div className="mt-4 grid grid-cols-[1fr_1.3fr] gap-2 sm:gap-3">
            <button className="vp-outline" onClick={() => {
              if (second) setChoice(null);
              setSecond(!second);
            }}>
              {second ? <RotateCcw size={16} /> : <Clapperboard size={17} />}
              {second ? "回到第一幕重演" : "推进下一幕"}
            </button>
            <TrialButton launcher={launcher} id={stage.characterId}>接着这段正式入戏</TrialButton>
          </div>
        </div>
      </div>
    </div>
  );
}

function PhonePeek({ character }: { character: PromoCharacter }) {
  const { unsentDraft, secretNote, recentChat } = character.phoneSecret;
  return (
    <div className="vp-phone vp-enter">
      <div className="mx-auto mb-4 h-1 w-12 rounded-full bg-white/20" />
      <dl>
        <dt><Mail size={15} />凌晨未发草稿</dt>
        <dd className="vp-serif text-base">{unsentDraft}</dd>
        <dt><NotebookPen size={15} />私密备忘</dt>
        <dd>{secretNote}</dd>
        <dt><MessageCircle size={15} />最近暗线消息</dt>
        <dd className="rounded-xl bg-white/5 p-3">
          <div className="mb-1 flex justify-between text-xs text-[#e8caa6]">{recentChat.sender}<span>{recentChat.time}</span></div>
          {recentChat.text}
        </dd>
        <dt><Clapperboard size={15} />四幕主线章节</dt>
        <dd><ol>{character.chapters.map((chapter, i) => (
          <li key={chapter}><span className="mr-3 text-[var(--violet)] tabular-nums">0{i + 1}</span>{chapter}</li>
        ))}</ol></dd>
      </dl>
    </div>
  );
}

function spotlight(event: PointerEvent<HTMLElement>) {
  if (event.pointerType === "touch" || reducedMotion()) return;
  const card = event.currentTarget;
  const rect = card.getBoundingClientRect();
  card.style.setProperty("--light-x", `${event.clientX - rect.left}px`);
  card.style.setProperty("--light-y", `${event.clientY - rect.top}px`);
}

function CastDeck({ launcher }: { launcher: Launcher }) {
  const [genre, setGenre] = useState<string>("全部");
  const [peekId, setPeekId] = useState<string | null>(null);
  const cast = filterPromoCharacters(genre);
  return (
    <section id="cast-deck" className="scroll-mt-24">
      <div className="flex items-center justify-between gap-2">
        <h2 className="vp-serif text-3xl sm:text-4xl">十二主角</h2>
        <a href="#destiny-cta" className="text-[#d7c4ff]"><Dices size={18} />命定抽签<ArrowRight size={16} /></a>
      </div>
      <div role="group" aria-label="按题材筛选" className="my-6 flex flex-wrap gap-2">
        {PROMO_GENRES.map((label) => {
          const Icon = genreIcons[label];
          return (
            <button key={label} className="vp-genre" aria-label={label} aria-pressed={label === genre}
              onClick={() => { setGenre(label); setPeekId(null); }}>
              <Icon size={16} />{label}
              {label === genre && <span aria-live="polite">{cast.length}</span>}
            </button>
          );
        })}
      </div>
      <div className="grid grid-cols-1 items-start gap-5 sm:grid-cols-2 lg:grid-cols-3">
        {cast.map((c) => (
          <article key={c.id} aria-label={c.name} className="vp-card relative overflow-hidden rounded-3xl" onPointerMove={spotlight}>
            <div className="relative flex h-56 items-end p-5 pb-0">
              <Artwork character={c} />
              <span className="vp-hud absolute top-4 left-4 text-[#ffe1bb]">{c.category}</span>
              <div className="relative">
                <h3 className="vp-serif">{c.name}</h3>
                <p className="mt-1 text-base">{c.title}</p>
              </div>
            </div>
            <div className="p-5 pt-3">
              <div className="flex flex-wrap gap-2 text-xs text-[#cfb9ff]">
                {c.tags.map((tag) => <span key={tag} className="rounded-md bg-[#b79bff14] px-2 py-1">{tag}</span>)}
              </div>
              <p className="my-4 min-h-[4.9em] text-[var(--mute)]">{c.teaser}</p>
              <div className="flex gap-2">
                <button className="vp-outline flex-1" aria-expanded={peekId === c.id}
                  onClick={() => setPeekId(peekId === c.id ? null : c.id)}>
                  <Smartphone size={16} />{peekId === c.id ? "收起手机秘密" : "潜入手机秘密"}
                </button>
                <TrialButton launcher={launcher} id={c.id} variant="small">立即试玩</TrialButton>
              </div>
              {peekId === c.id && <PhonePeek character={c} />}
            </div>
          </article>
        ))}
      </div>
    </section>
  );
}

function Destiny({ launcher }: { launcher: Launcher }) {
  const [picked, setPicked] = useState<PromoCharacter | null>(null);
  const [rolling, setRolling] = useState(false);
  const timer = useRef<number | undefined>(undefined);
  useEffect(() => () => window.clearInterval(timer.current), []);

  function draw() {
    if (rolling) return;
    const winner = pickRandomPromoCharacter(picked?.id);
    if (reducedMotion()) return setPicked(winner);
    setRolling(true);
    let ticks = 0;
    timer.current = window.setInterval(() => {
      if (++ticks < 8) {
        setPicked((prev) => PROMO_CHARACTERS[(PROMO_CHARACTERS.indexOf(prev ?? winner) + 1) % PROMO_CHARACTERS.length]);
      } else {
        window.clearInterval(timer.current);
        setPicked(winner);
        setRolling(false);
      }
    }, 85);
  }

  return (
    <section id="destiny-cta" className="vp-destiny relative mt-16 scroll-mt-24 overflow-hidden rounded-3xl sm:mt-24">
      <Artwork character={picked ?? PROMO_CHARACTERS[11]} />
      <div className="relative flex flex-col items-start gap-5 p-6 sm:p-12">
        <h2 className="vp-serif text-2xl sm:text-4xl">命定对手戏抽签台</h2>
        <div aria-live="polite" aria-busy={rolling}>
          {picked ? (
            <div className="max-w-md">
              <p className="text-base text-[#ffe3bb]">{picked.name} · {picked.title}</p>
              <p className="vp-serif mt-2 text-lg">“{picked.phoneSecret.unsentDraft}”</p>
            </div>
          ) : <p>十二封没发出的草稿，今夜拆开哪一封？</p>}
        </div>
        <div className="flex flex-wrap gap-3">
          <button className={picked ? "vp-outline px-4" : "vp-primary"} disabled={rolling} onClick={draw}>
            <Dices size={18} />随机抽选今夜对手戏
          </button>
          {picked && !rolling && <TrialButton launcher={launcher} id={picked.id}>与 TA 开启试玩</TrialButton>}
        </div>
        <Link href="/" className="text-[#e3daf4]">进入 Velvet 完整游戏大厅<ArrowUpRight size={16} /></Link>
      </div>
    </section>
  );
}

export default function PromoLanding() {
  const router = useRouter();
  const [index, setIndex] = useState(0);
  const [launchingId, setLaunchingId] = useState<string | null>(null);
  const [error, setError] = useState("");
  const activeStage = stages[index];

  async function launchCharacter(characterId: string) {
    if (launchingId) return;
    setLaunchingId(characterId);
    setError("");
    try {
      const auth = await api.authMe();
      if (auth.authenticated) {
        const rows = await api.sessions();
        const existing = rows.find((row) => row.character_id === characterId);
        if (existing) return router.push(playUrl(existing.id));
      } else {
        await api.guestLogin();
      }
      const session = await api.create(characterId);
      router.push(playUrl(session.id));
    } catch (err) {
      setError(reason(err));
    } finally {
      setLaunchingId(null);
    }
  }

  const launcher = { launchingId, launchCharacter };
  return (
    <div className="vp">
      <style>{promoStyles}</style>
      <header className="fixed top-4 right-4 left-4 z-30 mx-auto flex max-w-6xl items-center gap-3 rounded-2xl px-3 py-2 sm:px-6">
        <Link href="/" aria-label="Velvet 绮幕"><Logo /></Link>
        <span className="hidden rounded-full border border-white/15 px-3 py-1 text-xs tracking-widest text-[#d6c6ed] md:block">暗夜互动剧场</span>
        <nav className="ml-auto flex items-center gap-2 sm:gap-7">
          <a href="#mini-stage">现场试戏</a>
          <a href="#cast-deck">十二主角</a>
          <Link href="/" className="vp-hall">进入大厅<ArrowUpRight size={16} /></Link>
        </nav>
      </header>
      {error && (
        <div role="alert" className="fixed inset-x-4 top-24 z-30 mx-auto flex max-w-xl items-center gap-3 rounded-xl border border-rose-400/50 bg-[#40162a] px-4 py-2 shadow-xl">
          <p className="mr-auto">开局失败 · {error}</p>
          <Link href="/" className="shrink-0 underline">进入游戏大厅</Link>
          <button className="w-11 shrink-0" aria-label="关闭错误提示" onClick={() => setError("")}><X size={18} /></button>
        </div>
      )}
      <main className="mx-auto max-w-[1200px] px-4 sm:px-6">
        <section id="mini-stage" className="grid items-center gap-9 pt-28 pb-16 sm:pt-32 sm:pb-24 lg:grid-cols-12 lg:gap-4">
          <div className="vp-curtain pointer-events-none absolute inset-x-0 top-0 -z-10">
            <Picture src={assetUrl(activeStage.character.scenePath)} alt={`${activeStage.character.name}的主舞台全景`}
              className="size-full object-cover object-left" />
          </div>
          <div className="lg:col-span-5">
            <p className="vp-kicker flex items-center gap-2 text-xs sm:text-sm">
              <Sparkles size={16} />切幕驱动主线 · 双维情感羁绊 · 零门槛即刻开演
            </p>
            <h1 className="vp-serif mt-6 mb-6">
              不是陪聊机器人，<br />是一场由你掌镜的<br /><span>暗夜对手戏</span>
            </h1>
            <p className="max-w-[25em] text-base leading-8 text-[#e1dae9]">
              从一句试探开始。你说出口的话，会改变 TA 的心意，也会让藏在手机里的秘密浮出水面。
            </p>
            <div className="vp-features mt-6 flex flex-wrap gap-2 text-xs">
              <span><Clapperboard size={15} />四幕导演切镜</span>
              <span><Heart size={15} />好感/信任实时跳动</span>
              <span><Smartphone size={15} />潜入角色私密手机</span>
            </div>
            <div className="vp-actions mt-8 flex flex-wrap items-center gap-4 sm:gap-6">
              <TrialButton launcher={launcher} id={activeStage.characterId}>与当前主角免注册开局</TrialButton>
              <Link href="/">浏览完整大厅<ArrowRight size={17} /></Link>
            </div>
          </div>
          <MiniStage launcher={launcher} index={index} select={setIndex} />
        </section>
        <CastDeck launcher={launcher} />
        <Destiny launcher={launcher} />
      </main>
      <footer className="px-4 py-10 text-center text-xs tracking-wider text-[var(--mute)]">
        虚构剧情 · 所有角色均设定为 18 周岁以上成年人
      </footer>
    </div>
  );
}

const promoStyles = `
.vp {
  isolation: isolate;
  position: relative;
  background: radial-gradient(ellipse at 95% 32%, #22173377, transparent 53%), var(--night);
  --panel: #17131f;
  --accent: var(--violet);
}
.vp :is(button,a) { min-height: 44px; }
.vp :is(button,a):focus-visible { outline: 2px solid #ffe6b9; outline-offset: 2px; }
.vp header {
  background: #120e1ed9;
  border: 1px solid #eee1ff29;
  box-shadow: inset 0 1px #ffffff0a, 0 10px 35px #07020e33;
  backdrop-filter: blur(22px);
}
.vp nav a { color: #e1d9ed; border-radius: 10px; }
.vp nav .vp-hall { color: #f0e7ff; padding: 0 18px; background: #c6a8ff19; border: 1px solid #ceb4ff47; }
.vp nav .vp-hall:hover { background: #c6a8ff35; }
.vp-curtain {
  height: 920px;
  mask-image: linear-gradient(black 50%, transparent);
}
.vp-curtain::after {
  content: ""; position: absolute; inset: 0;
  background: linear-gradient(90deg, #100b19a6, #110c1dcc 43%, #140e20a8),
    linear-gradient(#10091d36, #130c23a3 76%, var(--night));
}
.vp .vp-serif { font-family: var(--serif); font-weight: 600; }
.vp h1 { font-size: clamp(34px, 4.15vw, 52px); line-height: 1.32; letter-spacing: .015em; }
.vp h1 span {
  display: inline-block; font-size: 1.36em; letter-spacing: .045em;
  background: linear-gradient(110deg, #e4cfff, #c6a2ff 45%, #f3b9c9 87%, #ffdea9);
  background-clip: text; color: transparent;
}
.vp-kicker { color: color-mix(in srgb, var(--gold) 35%, white); letter-spacing: .05em; }
.vp-features span, .vp-hud, .vp-clue, .vp-phone dt {
  display: flex; align-items: center; gap: 6px;
}
.vp-features span {
  border: 1px solid #ffffff1c; color: #e6dcf6; border-radius: 9px;
  padding: 7px 9px; background: #1c17267d;
}
.vp-features svg { color: #cdb1ff; }
.vp-features span:nth-child(2) svg { color: #ff9cb4; }
.vp-features span:last-child svg { color: #f4ca92; }
.vp-primary, .vp-small, .vp-outline { border-radius: 12px; min-height: 46px; }
.vp .vp-primary {
  padding: 0 18px; color: #21122e; font-weight: 700;
  background: linear-gradient(110deg, #e0cdff, #ba99ff 68%, #d4aaff);
  box-shadow: inset 0 1px #ffffff55, 0 5px 25px #9e69ff24;
}
.vp .vp-actions .vp-primary { min-height: 54px; font-size: 16px; padding: 0 24px; border-radius: 14px; }
.vp .vp-small { padding: 0 18px; background: #b18bff21; border-color: #be9dff42; color: #e3d2ff; }
.vp .vp-outline { color: #e6dcf7; border-color: #ffffff26; background: #ffffff06; }
.vp .vp-primary:hover:not(:disabled) { color: #21122e; filter: brightness(1.1); transform: translateY(-2px); }
.vp .vp-outline:hover, .vp .vp-small:hover, .vp .vp-choice:hover { background: #b98cff21; border-color: #c6aaff77; }
.vp .vp-stage {
  background: var(--panel); border: 1px solid #d6baff52; border-radius: 24px;
  box-shadow: 0 35px 80px #08041188, 0 0 65px #9565ff14;
  overflow: hidden;
}
.vp .vp-stage[data-limitless=true] { --accent: var(--rose); border-color: #e96b8e88; box-shadow: 0 12px 80px #d7204829; }
.vp [role=tab] { color: var(--mute); min-height: 48px; border-radius: 16px; gap: 10px; }
.vp [role=tab][aria-selected=true], .vp .vp-genre[aria-pressed=true], .vp .vp-choice[aria-pressed=true], .vp .vp-outline[aria-expanded=true] {
  color: #fff; background: color-mix(in srgb, var(--accent) 19%, var(--panel));
  border-color: color-mix(in srgb, var(--accent) 62%, transparent);
}
.vp [role=tab][aria-selected=false] img { opacity: .76; }
.vp-frame { min-height: 322px; }
.vp-art { overflow: hidden; isolation: isolate; }
.vp-portrait { width: 57%; object-position: center 24%; mask-image: linear-gradient(90deg, transparent, black 36%); }
.vp-art::after {
  content: ""; position: absolute; inset: 0;
  background: linear-gradient(0deg, var(--panel) 0%, #17131fee 19%, transparent 58%),
    linear-gradient(90deg, #100b1dd6, transparent 78%);
}
.vp-frame h2 { text-shadow: 0 2px 8px #090511; }
.vp-frame .vp-art::before {
  position: absolute; content: ""; inset: 0; z-index: 1;
  box-shadow: inset 0 45px 100px -25px #100918b3, inset 0 20px 110px -35px var(--accent);
  background: linear-gradient(130deg, #f59e0b1c, transparent 48%);
  transition: box-shadow .32s;
  mask-image: linear-gradient(black, transparent 99%);
}
.vp [data-limitless=true] .vp-art::before { background: linear-gradient(135deg, #960c3a99, #bd143315 65%, #a7093077); }
.vp-hud, .vp .vp-switch, .vp-clue {
  font-size: 12px; line-height: 1.6; padding: 5px 10px; border-radius: 16px;
  background: #100b19cf; border: 1px solid #ffffff29; backdrop-filter: blur(10px);
}
.vp .vp-switch { border-radius: 22px; gap: 5px; }
.vp-switch span { width: 28px; height: 16px; padding: 3px; background: #66596e; border-radius: 10px; }
.vp-switch span::before { content: ""; display: block; width: 10px; height: 10px; border-radius: 50%; background: white; transition: transform .2s; }
.vp .vp-switch[aria-pressed=true] { background: #600f29e0; border-color: #ff97ae; }
.vp-switch[aria-pressed=true] span { background: var(--rose); }
.vp-switch[aria-pressed=true] span::before { transform: translateX(12px); }
.vp .vp-line {
  display: block; width: 100%; font: 500 17px/1.65 var(--serif); text-align: left;
  color: white; text-shadow: 0 1px 6px #030108;
}
.vp .vp-line:hover { background: transparent; }
.vp-line em { display: block; color: #dfd6e8; font: italic 14px/1.7 sans-serif; margin-bottom: 4px; }
.vp-clue { margin-top: 10px; width: fit-content; border-color: #ffda9933; color: #ffdfab; }
.vp .vp-choice {
  justify-content: flex-start; padding: 9px 14px; gap: 12px; text-align: left; font-weight: 450;
  background: #ffffff06; border-color: #ffffff1c; color: #f5eefc;
}
.vp-choice span { color: #d0b5ff; font-size: 12px; border-right: 1px solid #ffffff30; padding-right: 12px; flex-shrink: 0; }
.vp-choice svg { color: #bdaacb; }
.vp .vp-genre { font-size: 13px; color: #cec6db; border-radius: 22px; border: 1px solid #ffffff21; padding: 0 14px; }
.vp-genre span { font-variant-numeric: tabular-nums; color: #d8bcff; }
.vp-card, .vp-destiny { border: 1px solid #ffffff20; background: var(--panel); }
.vp-card h3 { font-size: 28px; }
.vp-phone { margin-top: 18px; padding: 15px 18px; background: #0d0a14; border: 1px solid #dec5ff29; border-radius: 20px; }
.vp-phone dt { font-size: 12px; color: #c8adff; margin: 14px 0 6px; }
.vp-destiny .vp-portrait { width: 42%; }
.vp-destiny .vp-art::after { background: linear-gradient(90deg,#181122, #181122dc 38%, transparent 86%); }
@media (prefers-reduced-motion: no-preference) {
  .vp-frame .vp-art { animation: vp-cut .45s ease-out; }
  .vp-line[data-skip=false] > * > span { animation: vp-letter 45ms backwards; }
  .vp-enter { animation: vp-enter .28s ease-out; }
  .vp-card::after {
    content: ""; position: absolute; inset: 0; pointer-events: none; opacity: 0; transition: opacity .25s;
    background: radial-gradient(250px circle at var(--light-x) var(--light-y), #caadff26, transparent);
  }
  .vp-card:hover::after { opacity: 1; }
}
@keyframes vp-cut { from { opacity: .55; } }
@keyframes vp-letter { from { opacity: 0; } }
@keyframes vp-enter { from { opacity: 0; transform: translateY(6px); } }
@media (forced-colors: active) {
  .vp h1 span { color: CanvasText; }
}
@media (prefers-reduced-transparency: reduce) {
  .vp header, .vp-hud, .vp .vp-switch { background: #181221; }
}
@media (max-width: 639px) {
  .vp .logo { font-size: 23px; gap: 2px; }
  .vp .logo svg { width: 19px; }
  .vp header { gap: 5px; }
  .vp nav { font-size: 12px; }
  .vp nav .vp-hall { padding: 0 8px; }
  .vp nav svg { display: none; }
  .vp-kicker { letter-spacing: 0; }
  .vp h1 { font-size: 9.6vw; }
  .vp .vp-actions .vp-primary { font-size: 14px; padding: 0 14px; }
  .vp [role=tab] { flex-direction: column; font-size: 12px; gap: 3px; padding: 4px 0; }
  .vp-portrait { width: 72%; object-position: 50% 16%; }
  .vp-frame { min-height: 350px; }
  .vp-hud { font-size: 11px; padding: 5px 7px; gap: 4px; }
  .vp .vp-switch { padding: 4px 8px; font-size: 11px; }
  .vp .vp-switch svg { display: none; }
  .vp .vp-primary, .vp .vp-small, .vp .vp-outline { padding: 0 8px; font-size: 13px; gap: 4px; }
  .vp .vp-genre { padding: 0 10px; font-size: 12px; gap: 5px; }
  .vp .vp-choice { padding: 8px 10px; font-size: 13px; gap: 8px; }
  .vp-line em { font-size: 13px; }
  .vp-destiny .vp-portrait { width: 72%; }
  .vp-destiny .vp-art::after { background: linear-gradient(90deg,#181122f5,#18112255), linear-gradient(transparent,#181122ea); }
}
`;
