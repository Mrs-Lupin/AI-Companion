import { useState } from "react";
import {
  Battery,
  Download,
  Film,
  Sparkles,
  Trash2,
  Clock,
  Moon,
  Sunrise,
  Signal,
  Wifi,
  BookHeart,
  Images,
  Plus,
  GitBranch,
  LockKeyhole,
  Check,
} from "lucide-react";
import type { MemorySheet, Phone, Session, Moment, Persona } from "@/lib/types";
import { Picture, safeImage } from "./UI";

export function PhoneView({ phone: p }: { phone: Phone }) {
  const [tab, setTab] = useState(0);
  const items = [p.unsent_drafts, p.secret_notes, p.search_history];
  return (
    <div className="phone">
      <div className="flex items-center gap-1">
        <span className="mr-auto">{p.time}</span>
        <Signal />
        <Wifi />
        {p.battery}%<Battery />
      </div>
      <strong>{p.time}</strong>
      <small>{p.stage_label}</small>
      <div className="phone-tabs">
        {["未发草稿", "私密备忘录", "搜索历史", "最近消息"].map((name, i) => (
          <button key={name} aria-pressed={tab === i} onClick={() => setTab(i)}>
            {name}
          </button>
        ))}
      </div>
      {tab === 3
        ? p.recent_chats.map((msg, i) => (
            <div className="entry" key={i}>
              <b>{msg.name}</b>
              <small className="float-right">{msg.time}</small>
              <p>{msg.content}</p>
            </div>
          ))
        : items[tab].map((item, i) => (
            <p key={i} className="entry">
              {item}
            </p>
          ))}
    </div>
  );
}
function PhotoFrame({ moment: m, thumbnail = false }: { moment: Moment; thumbnail?: boolean }) {
  const video = safeImage(m.video_url || "");
  const image = safeImage(m.image_url);
  const printed = !video && m.image_url.startsWith("data:image/svg+xml;base64,");
  return (
    <figure className={"photo " + (printed ? "printed" : "")}>
      {video ? (
        <video src={video} poster={image} controls={!thumbnail} muted loop autoPlay={!thumbnail} playsInline
          preload={thumbnail ? "none" : "metadata"} className="w-full max-h-[56dvh] rounded object-contain bg-black"
          onMouseEnter={(e) => { if (thumbnail) void e.currentTarget.play().catch(() => {}); }}
          onMouseLeave={(e) => { if (thumbnail) e.currentTarget.pause(); }} />
      ) : <Picture src={image || ""} alt={m.polaroid_note} />}
      <figcaption className={printed ? "sr-only" : ""}>
        <small>{m.location_stamp}</small>
        <p>{m.polaroid_note}</p>
      </figcaption>
    </figure>
  );
}
export function Photo({ moment, busy, animate, activate }: {
  moment: Moment;
  busy: boolean;
  animate: () => void;
  activate: (url: string) => void;
}) {
  const video = safeImage(moment.video_url || "");
  const image = safeImage(moment.image_url);
  const photoDownloadHref = image
    ? image.startsWith("data:")
      ? image
      : image + (image.includes("?") ? "&" : "?") + "download=true"
    : undefined;
  return (
    <div className="stack">
      <PhotoFrame moment={moment} />
      {moment.video_status === "running" ? (
        <div role="status" className="rounded-xl bg-violet-400/10 p-3 text-center text-sm text-violet-200">
          <p className="motion-safe:animate-pulse">✦ 正在冲印动态影像…</p>
          <small>正在渲染 5 秒动态影像，约需 1～2 分钟。可关闭窗口继续聊天。</small>
        </div>
      ) : video && moment.video_url ? (
        <div className="flex flex-wrap justify-center gap-2">
          <button className="primary" disabled={busy} onClick={() => activate(moment.video_url!)}>
            <Film />设为剧场动态背景
          </button>
          <a className="secondary inline-flex items-center gap-2" download href={video + "?download=true"}>
            <Download size={16} />下载 MP4
          </a>
          {photoDownloadHref && (
            <a
              className="secondary inline-flex items-center gap-2"
              download={"velvet-polaroid-" + moment.id + ".png"}
              href={photoDownloadHref}
            >
              <Download size={16} />下载相片
            </a>
          )}
        </div>
      ) : (
        <>
          {moment.video_status === "failed" && (
            <p role="alert" className="text-sm text-rose-200">{moment.video_error || "动态影像生成失败"}，可重新尝试。</p>
          )}
          <div className="flex flex-wrap gap-2">
            <button className="primary flex-1" disabled={busy} onClick={animate}>
              <Film />✦ 让照片动起来 (5s 动态影像 · 💎 20)
            </button>
            {photoDownloadHref && (
              <a
                className="secondary inline-flex items-center justify-center gap-2"
                download={"velvet-polaroid-" + moment.id + ".png"}
                href={photoDownloadHref}
              >
                <Download size={16} />下载相片
              </a>
            )}
          </div>
        </>
      )}
    </div>
  );
}
function Journal({ s }: { s: Session }) {
  return s.diaries.length ? (
    [...s.diaries].reverse().map((d) => (
      <article key={d.id} className="journal">
        <h3>{d.title}</h3>
        <p>{d.content}</p>
        <small>
          {d.created_at.slice(0, 10)} · 好感度 {d.affection_snapshot}
        </small>
      </article>
    ))
  ) : (
    <div className="empty">
      <LockKeyhole />
      还没有私密手记
      <p>当你们的关系悄悄改变，角色会在这里记下那些难忘的瞬间。</p>
    </div>
  );
}
export function Notebook({
  s,
  album,
  select,
}: {
  s: Session;
  album: boolean;
  select: (m: Moment) => void;
}) {
  const [photos, setPhotos] = useState(album);
  return (
    <div className="stack">
      <div className="filters">
        <button aria-pressed={!photos} onClick={() => setPhotos(false)}>
          <BookHeart />
          私密手记
        </button>
        <button aria-pressed={photos} onClick={() => setPhotos(true)}>
          <Images />
          回忆相册
        </button>
      </div>
      {photos ? (
        s.moments.length ? (
          <div className="gallery">
            {[...s.moments].reverse().map((m) => (
              <button key={m.id} onClick={() => select(m)}>
                <PhotoFrame moment={m} thumbnail />
                {m.video_status && (
                  <span className="inline-flex items-center gap-1 text-xs text-violet-200">
                    <Film size={14} />
                    {m.video_status === "running" ? "正在冲印动态影像…" : m.video_url ? "动态影像 · 5s" : "生成失败，点击重试"}
                  </span>
                )}
              </button>
            ))}
          </div>
        ) : (
          <div className="empty">
            <Images />
            在加号菜单里拍下第一张拍立得吧。
          </div>
        )
      ) : (
        <Journal s={s} />
      )}
    </div>
  );
}
const twists = [
  "我从未忘记那一晚，只是一直在装失忆。",
  "这次，先说再见的人是我。",
  "明早醒来，我们交换了所有记忆。",
];
export function WhatIf({ busy, branch }: { busy: boolean; branch: (premise: string) => void }) {
  const [premise, setPremise] = useState("");
  return (
    <div className="stack">
      <p className="muted">从此刻复制一条平行时间线，原来的故事会保留。</p>
      {twists.map((t) => (
        <button className="option" key={t} onClick={() => setPremise(t)}>
          {t}
        </button>
      ))}
      <label>
        如果…
        <textarea
          rows={3}
          maxLength={1000}
          placeholder="写下你的转折"
          value={premise}
          onChange={(e) => setPremise(e.target.value)}
        />
      </label>
      <button
        className="primary"
        disabled={!premise.trim() || busy}
        onClick={() => branch(premise.trim())}
      >
        <GitBranch />
        开启平行分支 · 💎 1
      </button>
    </div>
  );
}
type PersonProps = {
  s: Session;
  items: Persona[];
  fresh: boolean;
  busy: boolean;
  choose: (id: string) => void;
  create: (data: Omit<Persona, "id" | "created_at">) => void;
};
export function Personas({ s, items, fresh, busy, choose, create }: PersonProps) {
  const [adding, setAdding] = useState(false);
  if (adding)
    return (
      <form
        className="stack"
        onSubmit={(e) => {
          e.preventDefault();
          const form = new FormData(e.currentTarget);
          const value = (name: string) => String(form.get(name)).trim();
          create({
            name: value("name"),
            title: value("title") || "自定义主角",
            gender: value("gender") || "未设定",
            appearance_tags: value("appearance_tags"),
            background_story: value("background_story"),
            is_default: form.has("default"),
          });
        }}
      >
        <label>
          姓名
          <input name="name" maxLength={120} required pattern=".*\S.*" />
        </label>
        <label>
          身份
          <input name="title" maxLength={120} />
        </label>
        <label>
          性别
          <input name="gender" maxLength={50} />
        </label>
        <label>
          外貌特征
          <input name="appearance_tags" maxLength={1000} />
        </label>
        <label>
          背景故事
          <textarea rows={3} name="background_story" maxLength={4000} />
        </label>
        <label className="inline-check">
          <input name="default" type="checkbox" />
          设为新故事的默认主角
        </label>
        <button type="submit" disabled={busy} className="primary">
          创建并{fresh ? "开启新局" : "切换"}
        </button>
        <button type="button" onClick={() => setAdding(false)}>
          返回
        </button>
      </form>
    );
  return (
    <div className="stack">
      <p className="muted">
        {fresh ? "选择新局身份，当前进度会保留。" : "切换身份将影响后续剧情，已写下的对话会保留。"}
      </p>
      {items.map((p) => (
        <button className="option" key={p.id} disabled={busy} onClick={() => choose(p.id)}>
          <b className="flex items-center gap-1">
            {p.name} · {p.title} {p.id === s.persona_id && <Check />}
          </b>
          <p>
            {p.gender} · {p.appearance_tags}
          </p>
          <small>{p.background_story}</small>
        </button>
      ))}
      <button className="secondary" onClick={() => setAdding(true)}>
        <Plus />
        创建玩家角色卡
      </button>
    </div>
  );
}

const sections = [
  ["user_profile", "玩家画像与偏好", "例如，我喜欢茉莉花茶，不加糖"],
  ["key_events", "关键剧情时间线", "记下改变你们关系的那一刻"],
  ["items_and_places", "重要信物与场景", "记下信物的来历，或重逢的地方"],
  ["open_threads", "未解伏笔与约定", "还有什么承诺没有兑现？"],
] as const;

export function MemoryArchive({ s, busy, save, consolidate }: {
  s: Session;
  busy: boolean;
  save: (draft: MemorySheet) => void;
  consolidate: () => void;
}) {
  const [draft, setDraft] = useState(s.memory_sheet);
  const [pending, setPending] = useState<Partial<Record<keyof MemorySheet, string>>>({});
  const [tab, setTab] = useState(0);
  const [key, label, placeholder] = sections[tab];
  const lines = draft[key];
  const next = { ...draft };
  for (const [field] of sections) {
    const addition = pending[field]?.trim();
    if (addition) next[field] = [...draft[field], addition];
  }
  const dirty = JSON.stringify(next) !== JSON.stringify(s.memory_sheet);
  const replace = (items: string[]) => setDraft({ ...draft, [key]: items });
  return (
    <fieldset className="stack min-w-0" disabled={busy}>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-col gap-1" role="status">
          <small>已归档长线对话片段 {s.memory_chunks_count || 0} 段</small>
          {s.memory_updated_turn > 0 && <small>上次整理于第 {s.memory_updated_turn} 轮</small>}
        </div>
        <button className="secondary" disabled={dirty} onClick={consolidate}>
          <Sparkles /> AI 提炼长期记忆 · 💎 1
        </button>
      </div>
      <div className="filters flex-wrap" aria-label="记忆分类">
        {sections.map(([field, title], i) => (
          <button key={field} aria-pressed={tab === i} onClick={() => setTab(i)}>
            {title} · {draft[field].length}
          </button>
        ))}
      </div>
      <section className="entry space-y-3" key={key}>
        <h3>{label}<small className="ml-auto">{lines.length} / 12</small></h3>
        {lines.map((line, i) => (
          <div className="flex items-center gap-2" key={i}>
            <textarea
              rows={line.length > 30 ? 3 : 2}
              maxLength={200}
              aria-label={label + " " + (i + 1)}
              value={line}
              onChange={(e) => replace(lines.map((v, j) => j === i ? e.target.value : v))}
            />
            <button className="icon" aria-label={"删除第 " + (i + 1) + " 条"} onClick={() => replace(lines.filter((_, j) => i !== j))}>
              <Trash2 />
            </button>
          </div>
        ))}
        {lines.length < 12 && (
          <form className="flex items-center gap-2" onSubmit={(e) => {
            e.preventDefault();
            replace(next[key]);
            setPending({ ...pending, [key]: "" });
          }}>
            <input
              aria-label={"新增" + label}
              value={pending[key] || ""}
              onChange={(e) => setPending({ ...pending, [key]: e.target.value })}
              maxLength={200}
              placeholder={placeholder}
              required
            />
            <button className="icon" title="添加记忆"><Plus /></button>
          </form>
        )}
      </section>
      <small>{dirty ? "有未保存的修改，保存后可继续提炼。" : "每条最多 200 字。提炼会更新四类记忆，离线时使用本地整理。"}</small>
      <button className="primary" disabled={!dirty} onClick={() => save(next)}>
        <Check /> 保存记忆档案
      </button>
    </fieldset>
  );
}

export function TimeSkip({ s, busy, onTrigger }: {
  s: Session;
  busy: boolean;
  onTrigger: (minutes: number, hint?: string) => void;
}) {
  const [hint, setHint] = useState("");
  const [selected, setSelected] = useState<number>();
  const presets = [
    [45, "45 分钟后", Clock],
    [180, "沉默 3 小时后 · 深夜", Moon],
    [720, "隔天清晨", Sunrise],
  ] as const;
  if (s.proactive_count_since_reply >= 2) {
    return <p className="entry">角色已连续主动发来 2 条消息正在等你的回应，先回他一句吧。</p>;
  }
  return (
    <fieldset className="stack min-w-0" disabled={busy}>
      <p className="muted">
        模拟你暂时离开或沉默后时间的流逝，角色会根据当前好感、张力与未完悬念主动找你。连续未回最多触发 2 次。
      </p>
      <label>
        离开时的情境（选填）
        <input maxLength={500} value={hint} onChange={(e) => setHint(e.target.value)} placeholder="例如，手机没电了，窗外开始下雨" />
      </label>
      {presets.map(([minutes, label, Icon]) => (
        <button className="option flex! items-center gap-3" key={minutes} onClick={() => {
          setSelected(minutes);
          onTrigger(minutes, hint.trim() || undefined);
        }}>
          <Icon className="text-violet-300" /> {busy && selected === minutes ? "等待角色回应…" : label}
        </button>
      ))}
    </fieldset>
  );
}
