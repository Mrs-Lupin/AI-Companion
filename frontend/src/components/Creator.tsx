import { useState, useEffect, useRef } from "react";
import { UploadCloud, WandSparkles, Settings2, Check, Cable, Unplug, ChevronDown, ImagePlus } from "lucide-react";
import { api, reason } from "@/lib/api";
import type { Profile, Settings, SettingsPatch, SettingsTestResponse, User } from "@/lib/types";
import { parseProse } from "./Story";
import { Modal, Portrait, savePortrait } from "./UI";

export function AuthModal({
  hasAnyUsers,
  smtpConfigured,
  defaultMode,
  promptReason,
  close,
  onAuthenticated,
}: {
  hasAnyUsers: boolean;
  smtpConfigured?: boolean;
  defaultMode?: "login" | "register";
  promptReason?: string;
  close: () => void;
  onAuthenticated: (user: User) => void | Promise<void>;
}) {
  const showCodeTab = smtpConfigured !== false;
  const initialMode = !hasAnyUsers ? "register" : (defaultMode ?? "login");
  const [mode, setMode] = useState<"login" | "code" | "register">(initialMode);
  const activeMode = !showCodeTab && mode === "code" ? "login" : mode;
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const registering = activeMode === "register";
  const byCode = activeMode === "code";
  const [email, setEmail] = useState("");
  const [code, setCode] = useState("");
  const [notice, setNotice] = useState("");
  const [noticeTone, setNoticeTone] = useState<"info" | "warn">("info");
  const [remaining, setRemaining] = useState(0);
  const address = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (!remaining) return;
    const timer = setTimeout(() => setRemaining(remaining - 1), 1000);
    return () => clearTimeout(timer);
  }, [remaining]);

  async function sendCode() {
    if (!address.current?.reportValidity() || busy || remaining) return;
    setBusy(true);
    setError("");
    setNotice("");
    setCode("");
    try {
      const res = await api.sendEmailCode(email.trim());
      if (res.dev_code) {
        setRemaining(60);
        setCode(res.dev_code);
        setNoticeTone("info");
        setNotice("本地免发信预览验证码：" + res.dev_code);
      } else if (res.delivery === "smtp") {
        setRemaining(60);
        setNoticeTone("info");
        setNotice("验证码已发送，10 分钟内有效。请检查收件箱和垃圾邮件。");
      } else {
        setNoticeTone("warn");
        setNotice("站点尚未配置邮件服务，请切换至密码登录或注册新账号。");
      }
    } catch (e) {
      setError(reason(e));
    } finally {
      setBusy(false);
    }
  }

  async function submit(form: FormData) {
    if (busy) return;
    setBusy(true);
    setError("");
    const credentials = {
      username: String(form.get("username")).trim(),
      password: String(form.get("password")),
    };
    try {
      const res = byCode ? await api.verifyEmailCode(email.trim(), code) : registering
        ? await api.register({
            ...credentials,
            email: email.trim() || undefined,
            display_name: String(form.get("display_name")).trim() || undefined,
          })
        : await api.login(credentials);
      await onAuthenticated(res.user);
    } catch (e) {
      setError(reason(e));
    } finally {
      setBusy(false);
    }
  }

  const tabs = showCodeTab
    ? (["login", "code", "register"] as const)
    : (["login", "register"] as const);

  return (
    <Modal title="Velvet 账号" close={close} busy={busy} error={error}>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          void submit(new FormData(e.currentTarget));
        }}
      >
        <fieldset disabled={busy} className="stack min-w-0">
          {promptReason && (
            <p className="rounded-xl border border-violet-300/30 bg-violet-500/15 p-3 text-sm leading-relaxed text-violet-100">
              {promptReason}
            </p>
          )}
          <div className={`grid ${showCodeTab ? "grid-cols-3" : "grid-cols-2"} gap-1 rounded-xl bg-black/30 p-1`}>
            {tabs.map((tab) => (
              <button
                key={tab}
                type="button"
                aria-pressed={tab === activeMode}
                className="rounded-lg! border-transparent! bg-transparent py-2 text-sm max-sm:text-xs text-zinc-400 hover:bg-white/5! aria-pressed:border-violet-400/35! aria-pressed:bg-violet-500/30! aria-pressed:text-violet-50"
                onClick={() => {
                  setMode(tab);
                  setError("");
                }}
              >
                {tab === "login"
                  ? "密码登录"
                  : tab === "code"
                    ? "邮箱验证码"
                    : hasAnyUsers
                      ? "注册领 80 水晶"
                      : "注册新账号"}
              </button>
            ))}
          </div>
          {!hasAnyUsers && (
            <p className="rounded-xl border border-amber-300/25 bg-amber-400/10 p-3 text-sm text-amber-100">
              当前尚未创建账号。首个注册账号将自动成为管理员，并接管本机已有对话与角色存档。
            </p>
          )}
          {!byCode && (
            <label>
              {registering ? "用户名" : "用户名或邮箱"}
              <input name="username" required minLength={registering ? 3 : 1}
                maxLength={registering ? 32 : 120} autoComplete="username"
                placeholder={registering ? "3–32 个字符，可用中文、字母、数字、点、下划线和短横线" : "输入用户名或邮箱"} />
            </label>
          )}
          {(registering || byCode) && (
            <label>
              {registering ? "绑定邮箱（选填）" : "邮箱"}
              <input type="email" ref={address} value={email} required={byCode}
                maxLength={120} autoComplete="email" placeholder="name@example.com"
                onChange={(e) => {
                  setEmail(e.target.value);
                  setNotice("");
                  setCode("");
                }} />
            </label>
          )}
          {byCode && (
            <>
              <div className="flex items-end gap-2">
                <label className="min-w-0 flex-1">
                  6 位验证码
                  <input required inputMode="numeric" autoComplete="one-time-code" pattern="[0-9]{6}"
                    value={code} maxLength={6} placeholder="000000" onChange={(e) => setCode(e.target.value)} />
                </label>
                <button className="secondary shrink-0" type="button" disabled={!!remaining || !email.trim()}
                  onClick={sendCode}>
                  {remaining ? remaining + " 秒后重发" : "获取验证码"}
                </button>
              </div>
              {notice && (
                <p
                  role="status"
                  className={
                    noticeTone === "warn"
                      ? "rounded-xl border border-amber-300/30 bg-amber-400/10 px-3 py-2 text-sm text-amber-100"
                      : "rounded-xl bg-violet-500/15 px-3 py-2 text-sm text-violet-100"
                  }
                >
                  {notice}
                </p>
              )}
              <small>首次使用的邮箱将在验证后自动注册。</small>
            </>
          )}
          {registering && (
            <label>
              显示昵称
              <input
                name="display_name"
                maxLength={60}
                autoComplete="nickname"
                placeholder="选填，默认使用用户名"
              />
            </label>
          )}
          {!byCode && <label>
            密码
            <input
              key={activeMode}
              type="password"
              name="password"
              required
              minLength={6}
              maxLength={128}
              autoComplete={registering ? "new-password" : "current-password"}
              placeholder="至少 6 个字符"
            />
          </label>}
          <button className="primary">
            {registering ? (hasAnyUsers ? "注册并领取 80 水晶" : "注册并登录") : byCode ? "免密登录" : "登录"}
          </button>
        </fieldset>
      </form>
    </Modal>
  );
}

export function AccountModal({
  user,
  close,
  onUpdated,
}: {
  user: User;
  close: () => void;
  onUpdated: (user: User) => void;
}) {
  const [displayName, setDisplayName] = useState(user.display_name);
  const [currentPassword, setCurrentPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function submit() {
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      const patch: { display_name?: string; current_password?: string; new_password?: string } = {};
      if (displayName.trim() && displayName.trim() !== user.display_name) {
        patch.display_name = displayName.trim();
      }
      if (newPassword) {
        patch.current_password = currentPassword;
        patch.new_password = newPassword;
      }
      if (!Object.keys(patch).length) {
        close();
        return;
      }
      const updatedUser = await api.updateProfile(patch);
      onUpdated(updatedUser);
      close();
    } catch (e) {
      setError(reason(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal title="个人资料与账号安全" close={close} busy={busy} error={error}>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          void submit();
        }}
      >
        <fieldset disabled={busy} className="stack min-w-0">
          <div className="rounded-xl border border-white/10 bg-white/5 px-3.5 py-2.5 text-xs text-zinc-300">
            用户名：<b className="text-violet-100">{user.username}</b>
            {user.email ? ` · 邮箱：${user.email}` : ""}
          </div>
          <label>
            显示昵称
            <input
              required
              maxLength={60}
              value={displayName}
              onChange={(e) => setDisplayName(e.target.value)}
              placeholder="展示在个人栏的昵称"
            />
          </label>
          <details className="rounded-xl border border-white/10 px-3.5 py-2.5">
            <summary className="flex! w-full justify-between! py-1 text-xs text-violet-200">
              修改登录密码（选填）
              <ChevronDown size={15} />
            </summary>
            <div className="stack pt-3">
              <label>
                当前密码
                <input
                  type="password"
                  autoComplete="current-password"
                  maxLength={128}
                  value={currentPassword}
                  onChange={(e) => setCurrentPassword(e.target.value)}
                  placeholder="修改密码时必填"
                />
              </label>
              <label>
                新密码
                <input
                  type="password"
                  autoComplete="new-password"
                  minLength={6}
                  maxLength={128}
                  value={newPassword}
                  onChange={(e) => setNewPassword(e.target.value)}
                  placeholder="至少 6 个字符，留空则不修改"
                />
              </label>
            </div>
          </details>
          <button className="primary" disabled={!displayName.trim() || (Boolean(newPassword) && !currentPassword)}>
            <Check /> 保存资料
          </button>
        </fieldset>
      </form>
    </Modal>
  );
}

export function CharacterEditorModal({
  character: c,
  close,
  onSaved,
}: {
  character: Profile;
  close: () => void;
  onSaved: (updated: Profile) => void;
}) {
  const [name, setName] = useState(c.name);
  const [title, setTitle] = useState(c.title === c.name ? "" : c.title);
  const [category, setCategory] = useState(c.category);
  const [tags, setTags] = useState(c.tags.join(" "));
  const [tagline, setTagline] = useState(c.tagline);
  const [synopsis, setSynopsis] = useState(c.synopsis);
  const [firstMessage, setFirstMessage] = useState(c.first_message);
  const [avatarFile, setAvatarFile] = useState<File>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function submit() {
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      if (avatarFile) {
        await api.uploadCharacterAvatar(c.id, avatarFile);
      }
      const parsedTags = tags
        .split(/[\s,，、/]+/)
        .map((t) => t.trim())
        .filter(Boolean)
        .slice(0, 8);
      const updated = await api.patchCharacter(c.id, {
        name: name.trim(),
        title: title.trim() || name.trim(),
        category: category.trim() || "开放长篇",
        tags: parsedTags,
        tagline: tagline.trim(),
        synopsis: synopsis.trim(),
        first_message: firstMessage.trim(),
      });
      onSaved(updated);
      close();
    } catch (e) {
      setError(reason(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal title={"编辑角色 · " + c.name} close={close} busy={busy} error={error}>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          void submit();
        }}
      >
        <fieldset disabled={busy} className="stack min-w-0">
          <div className="flex items-center gap-3 rounded-xl border border-white/10 bg-white/5 p-3">
            <div className="relative size-14 shrink-0 overflow-hidden rounded-xl border border-white/20">
              <Portrait character={c} className="size-full object-cover" />
            </div>
            <div className="min-w-0 flex-1">
              <p className="truncate text-sm font-medium">{avatarFile ? avatarFile.name : "角色立绘封面"}</p>
              <small>支持 PNG / JPG / WebP，最大 8 MiB</small>
            </div>
            <label className="secondary w-auto! shrink-0 cursor-pointer px-3! py-1.5! text-xs">
              <ImagePlus size={15} /> 更换立绘
              <input
                type="file"
                className="sr-only"
                accept=".png,.jpg,.jpeg,.webp"
                onChange={(e) => setAvatarFile(e.target.files?.[0])}
              />
            </label>
          </div>
          <div className="grid grid-cols-2 gap-3 max-sm:grid-cols-1">
            <label>
              角色姓名
              <input required maxLength={120} value={name} onChange={(e) => setName(e.target.value)} />
            </label>
            <label>
              篇章副标题
              <input maxLength={200} value={title} onChange={(e) => setTitle(e.target.value)} placeholder="例如：雨夜急诊、旧日回响" />
            </label>
          </div>
          <div className="grid grid-cols-2 gap-3 max-sm:grid-cols-1">
            <label>
              题材分类
              <input maxLength={120} value={category} onChange={(e) => setCategory(e.target.value)} placeholder="如：都市豪门、奇幻军校" />
            </label>
            <label>
              标签（空格或逗号分隔）
              <input maxLength={200} value={tags} onChange={(e) => setTags(e.target.value)} placeholder="如：宿命重逢 极限拉扯" />
            </label>
          </div>
          <label>
            海报钩子（一句话卖点）
            <input maxLength={300} value={tagline} onChange={(e) => setTagline(e.target.value)} placeholder="展示在探索页卡片底部的简短悬念" />
          </label>
          <label>
            背景简介
            <textarea rows={3} maxLength={4000} value={synopsis} onChange={(e) => setSynopsis(e.target.value)} />
          </label>
          <label>
            序幕开场白（可用 ⸻ 分幕）
            <textarea required rows={6} maxLength={8000} value={firstMessage} onChange={(e) => setFirstMessage(e.target.value)} />
          </label>
          <button className="primary" disabled={!name.trim() || !firstMessage.trim()}>
            <Check /> 保存角色修改
          </button>
        </fieldset>
      </form>
    </Modal>
  );
}

export function PreviewModal({ character: c, close, play }: {
  character: Profile;
  close: () => void;
  play: () => void;
}) {
  const opening = c.first_message.replaceAll("{{user}}", "你").replaceAll("{{char}}", () => c.name);
  return (
    <Modal
      title={"预览序幕 · " + c.name}
      close={close}
      footer={
        <button className="primary w-full" onClick={play}>
          立即入戏
        </button>
      }
    >
      <div className="stack">
        {c.title && c.title !== c.name && <h3>{c.title}</h3>}
        <div className="flex flex-wrap gap-2">
          {c.tags.map((tag, i) => (
            <span className="rounded-full bg-violet-400/15 px-3 py-1 text-xs text-violet-100" key={i}>{tag}</span>
          ))}
        </div>
        <p className="text-sm leading-relaxed">{c.synopsis}</p>
        <small>共 {c.lorebook_count} 条线索 · {c.secret_count} 条隐藏线索　{c.chapter_clue}</small>
        {opening.split("⸻").map((act, i) => (
          <section key={i} className="space-y-3 border-t border-white/10 pt-4 leading-loose">
            <h4 className="text-xs tracking-widest text-violet-300">第 {i + 1} 幕</h4>
            {parseProse(act).map(({ type, text }, j) => type === "speech"
              ? <p key={j} className="text-violet-100">“{text}”</p>
              : <p key={j} className="text-sm text-zinc-300">{text}</p>)}
          </section>
        ))}
      </div>
    </Modal>
  );
}

const COMPILER_DRAFT_KEY = "velvet-compiler-draft";

const examples = [
  "他来参加我的婚礼，却带着十年后我写给他的求救信。",
  "我在暴雪封山的旅馆醒来，失踪三年的恋人说我们昨天才分手。",
  "星舰最后一次跃迁前，指挥官把唯一的返航名额写成了我的名字。",
];
type Props = {
  busy: boolean;
  run: (work: () => Promise<void>) => void;
  enter: (id: string) => Promise<void>;
};
export function Compiler({ busy, run, enter }: Props) {
  const [draft, setDraft] = useState(() => {
    try {
      const saved = sessionStorage.getItem(COMPILER_DRAFT_KEY);
      if (saved) return JSON.parse(saved) as { hook?: string; name?: string; category?: string };
    } catch {}
    return {};
  });
  const hook = draft.hook ?? "";
  const name = draft.name ?? "";
  const category = draft.category ?? "";

  function updateDraft(patch: { hook?: string; name?: string; category?: string }) {
    const next = { hook, name, category, ...patch };
    setDraft(next);
    try {
      sessionStorage.setItem(COMPILER_DRAFT_KEY, JSON.stringify(next));
    } catch {}
  }

  return (
    <form
      className="stack"
      onSubmit={(e) => {
        e.preventDefault();
        run(async () => {
          const c = await api.compile({
            hook: hook.trim(),
            name: name.trim() || undefined,
            category: category.trim() || undefined,
          });
          try {
            sessionStorage.removeItem(COMPILER_DRAFT_KEY);
            if (c.compiled_live === false) {
              sessionStorage.setItem(
                "velvet-notice",
                "大模型编剧响应超时，已为你载入应急剧本框架，可返回探索页点击「编辑角色」自由调整。",
              );
            }
          } catch {}
          await enter(c.id);
        });
      }}
    >
      <label>
        一句话故事
        <textarea
          required
          value={hook}
          onChange={(e) => updateDraft({ hook: e.target.value })}
          rows={4}
          maxLength={600}
          placeholder="谁在什么场合，说了一句不该说的话？"
        />
      </label>
      <div className="flex gap-3">
        <label>
          角色名
          <input
            name="name"
            value={name}
            onChange={(e) => updateDraft({ name: e.target.value })}
            maxLength={120}
            placeholder="选填"
          />
        </label>
        <label>
          题材
          <input
            name="category"
            value={category}
            onChange={(e) => updateDraft({ category: e.target.value })}
            maxLength={120}
            placeholder="选填"
          />
        </label>
      </div>
      <p className="muted">试试这些开场</p>
      {examples.map((text) => (
        <button type="button" key={text} className="option" onClick={() => updateDraft({ hook: text })}>
          {text}
        </button>
      ))}
      {busy && (
        <p role="status" className="rounded-xl border border-violet-300/25 bg-violet-500/10 px-3 py-2 text-xs leading-relaxed text-violet-100">
          ✦ 正在构思三幕开场与 8 条人物暗线（约 10–25 秒），角色立绘将在入戏后自动后台绘制…
        </p>
      )}
      <button className="primary" disabled={busy || !hook.trim()}>
        <WandSparkles /> {busy ? "正在编写故事开场…" : "生成故事开场与 8 条暗线，立即入戏 · 💎 3"}
      </button>
    </form>
  );
}
export function Importer({ busy, run, enter }: Props) {
  const [over, setOver] = useState(false);
  const [file, setFile] = useState<File>();
  return (
    <div className="stack">
      <label
        className={"drop " + (over ? "over" : "")}
        onDragOver={(e) => {
          e.preventDefault();
          setOver(true);
        }}
        onDragLeave={() => setOver(false)}
        onDrop={(e) => {
          e.preventDefault();
          setOver(false);
          setFile(e.dataTransfer.files[0]);
        }}
      >
        <UploadCloud size={38} />
        {file?.name || "拖放文件到这里，或点击选择"}
        <input
          className="sr-only"
          type="file"
          accept=".png,.json"
          onChange={(e) => setFile(e.target.files?.[0])}
        />
        <small>SillyTavern V2 / V3 · PNG 或 JSON · 最大 8 MiB</small>
      </label>
      <p className="muted">保留角色开场白与内嵌故事书，PNG 立绘将持久化保存在你的账号空间中。</p>
      <button
        className="primary"
        disabled={busy || !file}
        onClick={() =>
          file &&
          run(async () => {
            if (!/\.(png|json)$/i.test(file.name) || file.size > 8 * 1024 ** 2)
              throw new Error("请选择不超过 8 MiB 的 PNG 或 JSON 文件。");
            const c = await api.importCard(file);
            if (!c.avatar_url && /\.png$/i.test(file.name) && c.avatar_svg.trim().startsWith("<svg")) {
              try {
                await savePortrait(c.id, file);
              } catch {
                try {
                  sessionStorage.setItem("velvet-warning", "浏览器未保存立绘，已使用默认头像。");
                } catch {
                  /* Storage is disabled. The API still has the card. */
                }
              }
            }
            await enter(c.id);
          })
        }
      >
        <UploadCloud />
        导入并入戏
      </button>
    </div>
  );
}
const presets = [
  {
    id: "gateway",
    label: "AI Gateway 顶配 (V4-Pro + 真人语音 + 锁脸生图)",
    values: {
      base_url: "http://aigateway.prod.qima-inc.com/yz/v1",
      rp_standard_model: "deepseek-v4-pro",
      rp_limitless_model: "deepseek-v4.1-flash-1214",
      utility_fast_model: "deepseek-v4.1-flash-1214",
      image_base_url: "http://aigateway.prod.qima-inc.com/yz/v1beta",
      image_model: "gemini-3.1-flash-image-preview",
    },
  },
  {
    id: "deepseek",
    label: "DeepSeek 官方直连",
    values: {
      base_url: "https://api.deepseek.com/v1",
      rp_standard_model: "deepseek-chat",
      rp_limitless_model: "deepseek-chat",
      utility_fast_model: "deepseek-chat",
    },
  },
  {
    id: "siliconflow",
    label: "SiliconFlow 硅基流动",
    values: {
      base_url: "https://api.siliconflow.cn/v1",
      rp_standard_model: "deepseek-ai/DeepSeek-V3",
      rp_limitless_model: "Qwen/Qwen2.5-72B-Instruct",
      utility_fast_model: "Qwen/Qwen2.5-7B-Instruct",
      image_base_url: "https://api.siliconflow.cn/v1",
      image_model: "black-forest-labs/FLUX.1-schnell",
    },
  },
  {
    id: "openrouter",
    label: "OpenRouter 双通道",
    values: {
      base_url: "https://openrouter.ai/api/v1",
      rp_standard_model: "deepseek/deepseek-chat",
      rp_limitless_model: "x-ai/grok-4.7",
      utility_fast_model: "google/gemini-2.5-flash",
    },
  },
  {
    id: "local",
    label: "本地 Ollama / 自定义",
    values: { base_url: "http://127.0.0.1:11434/v1" },
  },
] as const;

export function OfflineBanner({
  chat = false,
  readOnly = false,
  busy,
  open,
}: {
  chat?: boolean;
  readOnly?: boolean;
  busy: boolean;
  open: () => void;
}) {
  return (
    <div
      className={
        "flex shrink-0 items-center gap-2 rounded-xl border border-amber-300/35 bg-amber-400/10 text-amber-100 " +
        (chat ? "mx-3 my-1 px-3 py-2 text-xs" : "mb-5 px-4 py-3 max-sm:flex-wrap max-sm:text-xs")
      }
    >
      <Unplug size={17} className="text-amber-300 max-sm:hidden" />
      <p className="flex-1 leading-relaxed">
        {chat
          ? "当前未配置大模型 API Key（处于离线界面演示，无法理解自由对话）"
          : "当前未接入大模型 API（仅界面演示，无法真实自由对话）"}
      </p>
      <button
        className="shrink-0 bg-violet-600 px-3 py-2 text-xs text-white hover:bg-violet-500!"
        disabled={busy}
        onClick={open}
      >
        {readOnly ? "查看配置状态" : chat ? "接入真实大模型" : "立即接入大模型 (10秒配置)"}
      </button>
    </div>
  );
}

type ProviderFields = Omit<
  Settings,
  `has_${string}` | `masked_${string}` | `smtp_${string}` | "video_audio" | "active_network_profile"
>;

const channelLabels = { primary: "主通道", public: "公网通道", limitless: "Limitless" };
type TestChannel = keyof typeof channelLabels;

export function SettingsForm({
  settings: s,
  isAdmin = true,
  busy,
  run,
  saved,
}: {
  settings: Settings;
  isAdmin?: boolean;
  busy: boolean;
  run: Props["run"];
  saved: (s: Settings) => void;
}) {
  const [fields, setFields] = useState<ProviderFields>({
    network_mode: s.network_mode,
    public_base_url: s.public_base_url,
    public_rp_model: s.public_rp_model,
    public_limitless_model: s.public_limitless_model,
    public_utility_model: s.public_utility_model,
    public_image_model: s.public_image_model,
    public_video_model: s.public_video_model,
    base_url: s.base_url,
    limitless_base_url: s.limitless_base_url,
    embedding_model: s.embedding_model,
    rp_standard_model: s.rp_standard_model,
    rp_limitless_model: s.rp_limitless_model,
    utility_fast_model: s.utility_fast_model,
    image_base_url: s.image_base_url,
    image_model: s.image_model,
    video_model: s.video_model,
  });
  const [videoAudio, setVideoAudio] = useState(s.video_audio);
  const [smtpHost, setSmtpHost] = useState(s.smtp_host);
  const [smtpPassword, setSmtpPassword] = useState("");
  const [testing, setTesting] = useState<TestChannel>();
  const [target, setTarget] = useState<TestChannel>("primary");
  const [publicKey, setPublicKey] = useState("");
  const [clearPublic, setClearPublic] = useState(false);
  const [limitlessKey, setLimitlessKey] = useState("");
  const [clearLimitless, setClearLimitless] = useState(false);
  const [result, setResult] = useState<SettingsTestResponse>();
  const [expanded, setExpanded] = useState(false);
  const [key, setKey] = useState("");
  const [imageKey, setImageKey] = useState("");
  const [clear, setClear] = useState(false);
  const [clearImage, setClearImage] = useState(false);
  if (!isAdmin) {
    return (
      <div className="stack rounded-xl border border-violet-400/20 bg-violet-500/10 p-4">
        <h3>
          <Settings2 /> 当前由站点管理员统一维护模型与图像网关
        </h3>
        <p className="text-sm text-violet-100">
          {s.has_api_key || s.has_public_api_key || s.has_limitless_api_key
            ? "云端大模型已就绪 (" + (s.active_network_profile === "public" ? s.public_rp_model : s.rp_standard_model) + ")"
            : "管理员尚未配置 API Key"}
        </p>
      </div>
    );
  }
  const selected = presets.find((p) => p.values.base_url === fields.base_url);
  const local = selected?.id === "local";
  const changed = fields.base_url.trim().replace(/\/+$/, "") !== s.base_url.replace(/\/+$/, "");
  const publicChanged =
    fields.public_base_url.trim().replace(/\/+$/, "") !== s.public_base_url.replace(/\/+$/, "");
  const limitlessChanged =
    fields.limitless_base_url.trim().replace(/\/+$/, "") !== s.limitless_base_url.replace(/\/+$/, "") ||
    (!fields.limitless_base_url.trim() && changed);
  const imageChanged =
    fields.image_base_url.trim().replace(/\/+$/, "") !== s.image_base_url.replace(/\/+$/, "");
  const sharedGatewayImage =
    fields.image_base_url.includes("/yz") &&
    !imageKey.trim() &&
    (imageChanged || !s.has_image_api_key || clearImage);

  function update(values: Partial<ProviderFields>) {
    if (values.public_base_url !== undefined && values.public_base_url !== fields.public_base_url) {
      setPublicKey("");
      setClearPublic(false);
    }
    if (values.base_url !== undefined && values.base_url !== fields.base_url) {
      setKey("");
      setClear(false);
    }
    if ((values.limitless_base_url !== undefined && values.limitless_base_url !== fields.limitless_base_url) ||
        (values.base_url !== undefined && values.base_url !== fields.base_url && !fields.limitless_base_url)) {
      setLimitlessKey("");
      setClearLimitless(false);
    }
    if (values.base_url && fields.limitless_base_url) {
      values = { ...values, rp_limitless_model: fields.rp_limitless_model };
    }
    if (values.image_base_url !== undefined && values.image_base_url !== fields.image_base_url) {
      setImageKey("");
      setClearImage(false);
    }
    setFields({ ...fields, ...values });
    setResult(undefined);
  }
  function field(name: keyof ProviderFields, label: string, list?: string) {
    const url = name.endsWith("url");
    return (
      <label>
        {label}
        <input
          required={name !== "limitless_base_url"}
          placeholder={name === "limitless_base_url" ? "留空则共用主对话 Base URL" : undefined}
          name={name}
          type={url ? "url" : "text"}
          list={list}
          maxLength={url ? 8000 : 120}
          value={fields[name]}
          onChange={(e) => update({ [name]: e.target.value })}
        />
      </label>
    );
  }
  function secret(channel: TestChannel | "image") {
    const [label, name, mask, modified, value, setValue, clearing, setClearing] = ({
      primary: ["对话", "api_key", s.masked_api_key, changed, key, setKey, clear, setClear],
      public: ["公网", "public_api_key", s.masked_public_api_key, publicChanged,
        publicKey, setPublicKey, clearPublic, setClearPublic],
      limitless: ["Limitless", "limitless_api_key", s.masked_limitless_api_key, limitlessChanged,
        limitlessKey, setLimitlessKey, clearLimitless, setClearLimitless],
      image: ["图像", "image_api_key", s.masked_image_api_key, imageChanged, imageKey, setImageKey,
        clearImage, setClearImage],
    } as const)[channel];
    return (
      <div className="flex items-end gap-2">
        <label>
          {label} API Key
          <input
            type="password"
            autoComplete="off"
            name={name}
            value={value}
            disabled={clearing}
            onChange={(e) => setValue(e.target.value)}
            placeholder={mask && !modified ? mask + " · 留空保留" : "粘贴当前服务商的 API Key"}
            maxLength={2048}
          />
        </label>
        {mask && !modified && (
          <label className="inline-check">
            <input
              type="checkbox"
              checked={clearing}
              onChange={(e) => setClearing(e.target.checked)}
            />
            清除
          </label>
        )}
      </div>
    );
  }
  function patch(): SettingsPatch {
    return {
      ...fields,
      video_audio: videoAudio,
      api_key: key.trim() || undefined,
      clear_api_key: clear,
      public_api_key: publicKey.trim() || undefined,
      clear_public_api_key: clearPublic,
      limitless_base_url: fields.limitless_base_url || (s.limitless_base_url ? "" : undefined),
      limitless_api_key: limitlessKey.trim() || undefined,
      clear_limitless_api_key: clearLimitless,
      image_api_key: clearImage ? "" : imageKey.trim() || undefined,
    };
  }
  function test(channel: TestChannel) {
    run(async () => {
      setTesting(channel);
      setTarget(channel);
      setResult(undefined);
      try {
        setResult(await api.testSettings({ ...patch(), target: channel }));
      } catch (e) {
        setResult({
          ok: false,
          model: { primary: fields.rp_standard_model, public: fields.public_rp_model,
            limitless: fields.rp_limitless_model }[channel],
          preview: "",
          latency_ms: 0,
          error: reason(e),
        });
      } finally {
        setTesting(undefined);
      }
    });
  }
  return (
    <form
      onChange={() => setResult(undefined)}
      onSubmit={(e) => {
        e.preventDefault();
        const form = new FormData(e.currentTarget);
        run(async () => saved(await api.save({
          ...patch(),
          smtp_host: smtpHost.trim(),
          smtp_port: Number(form.get("smtp_port")),
          smtp_user: String(form.get("smtp_user")).trim(),
          smtp_from: String(form.get("smtp_from")).trim(),
          smtp_password: smtpPassword || undefined,
        })));
      }}
    >
      <fieldset className="stack min-w-0" disabled={busy}>
        <h3>
          <Settings2 /> 选择服务商
        </h3>
        <div className="grid grid-cols-2 gap-2">
          {presets.map((p) => (
            <button
              key={p.label}
              type="button"
              aria-pressed={selected === p}
              className="first:col-span-2 min-h-10 rounded-full! border-white/20! bg-white/5 px-2 py-1.5 text-[13px] aria-pressed:border-violet-400! aria-pressed:bg-violet-500/25 aria-pressed:text-violet-100 max-sm:text-xs"
              onClick={() => {
                // A different provider's chat key must not be reused by the Gateway image preset.
                if (!("image_base_url" in p.values) && sharedGatewayImage) {
                  const restore = !s.image_base_url.includes("/yz");
                  update({
                    ...p.values,
                    image_base_url: restore ? s.image_base_url : "https://api.together.xyz/v1",
                    image_model: restore ? s.image_model : "black-forest-labs/FLUX.1-schnell",
                  });
                } else {
                  update(p.values);
                }
                setExpanded(p.id === "local");
              }}
            >
              {p.label}
            </button>
          ))}
        </div>
        {selected?.id === "gateway" && (
          <small>只需填写对话 API Key。朗读时会发送台词，生图时会发送场景和可用的角色立绘。</small>
        )}
        {selected?.id === "openrouter" && <small>推荐用于无限制 RP，可分别设置标准与备用模型。</small>}
        {local && (
          <small>请填写已安装的模型名。本地服务免鉴权时，可在对话密钥栏填入 ollama 启用模型。</small>
        )}
        {secret("primary")}
        <details open={expanded} onToggle={(e) => setExpanded(e.currentTarget.open)}>
          <summary className="flex! w-full py-1 text-[13px] text-violet-200">
            对话模型与地址
            <span className="ml-auto min-w-0 truncate text-zinc-300">{fields.rp_standard_model}</span>
            <ChevronDown size={16} />
          </summary>
          <div className="stack pt-3">
            {field("base_url", "Base URL")}
            {field("rp_standard_model", "标准角色扮演")}
            {field("utility_fast_model", "快速辅助模型")}
            {field("embedding_model", "记忆与故事书向量模型")}
          </div>
        </details>
        <details>
          <summary className="flex! w-full py-1 text-[13px] text-violet-200">
            公网部署网关（DeepSeek Tavern · 本地内网 / 公网自动切换）
            <ChevronDown className="ml-auto shrink-0" size={16} />
          </summary>
          <div className="stack pt-3">
            <span className="self-start rounded-full bg-emerald-400/10 px-3 py-1 text-xs text-emerald-200">
              {s.active_network_profile === "public" ? "当前生效：公网网关 (DeepSeek Tavern)" : "当前生效：本地内网 / 主网关"}
            </span>
            <label>
              环境路由策略
              <select name="network_mode" value={fields.network_mode}
                onChange={(e) => update({ network_mode: e.target.value as Settings["network_mode"] })}>
                <option value="auto">自动识别（本地走内网网关 / 公网走 DeepSeek Tavern）</option>
                <option value="intranet">仅走本地内网 / 主对话网关</option>
                <option value="public">强制走公网网关</option>
              </select>
            </label>
            <small>自动模式下，配置公网密钥后，内网不可达时会将剧情、辅助请求和朗读台词发送到公网网关。</small>
            <button type="button" className="secondary" onClick={() => update({
              public_base_url: "https://deepseektavern.com/v1",
              public_rp_model: "deepseek-tavern-v2-pro-ooc",
              public_limitless_model: "deepseek-tavern-v2-pro-ooc",
              public_utility_model: "claude-haiku-5-5",
              public_image_model: "nano-banana-2.1",
              public_video_model: "gk-video-3.5",
            })}>
              填入 DeepSeek Tavern 公网预设
            </button>
            {field("public_base_url", "公网 Base URL")}
            {secret("public")}
            {field("public_rp_model", "公网主剧情模型", "public-rp-models")}
            <datalist id="public-rp-models">
              <option value="deepseek-tavern-v2-pro-ooc" />
              <option value="deepseek-v4-pro" />
              <option value="deepseek-tavern-v2-pro-low-pure" />
              <option value="glm-tavern-pro-v2-beta" />
              <option value="claude-fable-5-1-low" />
            </datalist>
            {field("public_limitless_model", "公网 Limitless 破限模型", "public-limitless-models")}
            <datalist id="public-limitless-models">
              <option value="deepseek-tavern-v2-pro-ooc" />
              <option value="deepseek-tavern-v2-pro-low-pure" />
              <option value="claude-fable-5-1-low" />
              <option value="grok-4.6" />
            </datalist>
            {field("public_utility_model", "公网快速辅助模型", "public-utility-models")}
            <datalist id="public-utility-models">
              <option value="claude-haiku-5-5" />
              <option value="deepseek-tavern-v2-pro-ooc" />
              <option value="deepseek-tavern-v2-pro-low-pure" />
              <option value="claude-fable-5-1-low" />
              <option value="gemini-3.1-flash-lite" />
              <option value="gemini-3.5-flash-lite" />
              <option value="gemini-3.8-flash" />
              <option value="deepseek-v4-flash" />
            </datalist>
            <small>使用 DeepSeek Tavern 生成拍立得或视频时，会将场景描述和可用的角色立绘或首帧图发送到公网网关。</small>
            {field("public_image_model", "公网拍立得生图模型", "public-image-models")}
            <datalist id="public-image-models">
              <option value="nano-banana-2.1" />
              <option value="nano-banana-3" />
              <option value="minimax-h3-image" />
              <option value="gpt-image-2.6-sunburst" />
            </datalist>
            {field("public_video_model", "公网动态视频模型", "public-video-models")}
            <datalist id="public-video-models">
              <option value="gk-video-3.5" />
              <option value="minimax-h3" />
            </datalist>
            <button type="button" className="secondary" disabled={clearPublic} onClick={() => test("public")}>
              <Cable /> {testing === "public" ? "测试中…" : "测试公网通道"}
            </button>
          </div>
        </details>
        <details>
          <summary className="flex! w-full py-1 text-[13px] text-violet-200">
            Limitless 独立破限网关（选填 · 双网关分流）
            <ChevronDown className="ml-auto shrink-0" size={16} />
          </summary>
          <div className="stack pt-3">
            <small>使用 DeepSeek Tavern 时，Limitless 优先走公网破限模型，此通道用于故障切换。其他网关开启 Limitless 时优先走此通道。独立地址需单独填写密钥。</small>
            <div className="flex flex-wrap gap-2 text-xs">
              <button type="button" className="secondary" onClick={() => update({
                limitless_base_url: "https://openrouter.ai/api/v1",
                rp_limitless_model: "x-ai/grok-4.7",
              })}>
                填入 OpenRouter 破限预设 (Grok-4.7)
              </button>
              <button type="button" className="secondary" onClick={() => {
                update({
                  limitless_base_url: "",
                  rp_limitless_model: selected && "rp_limitless_model" in selected.values
                    ? selected.values.rp_limitless_model : fields.rp_standard_model,
                });
                setLimitlessKey("");
                setClearLimitless(!s.limitless_base_url && s.has_limitless_api_key && !changed);
              }}>
                跟随主对话网关
              </button>
            </div>
            {field("limitless_base_url", "Limitless Base URL")}
            {secret("limitless")}
            {field("rp_limitless_model", "Limitless / 破限模型 ID")}
            <button type="button" className="secondary" onClick={() => test("limitless")}>
              <Cable /> {testing === "limitless" ? "测试中…" : "测试 Limitless 通道"}
            </button>
          </div>
        </details>
        <details>
          <summary className="flex! w-full py-1 text-[13px] text-violet-200">
            图像与视频模型（拍立得 &amp; 动态影像）
            <span className="ml-auto text-zinc-300">选填</span>
            <ChevronDown size={16} />
          </summary>
          <div className="stack pt-3">
            {field("image_base_url", "图像 Base URL")}
            {secret("image")}
            {field("image_model", "图像模型", "models")}
            <datalist id="models">
              <option value="gemini-3.1-flash-image-preview" />
              <option value="black-forest-labs/FLUX.1-Kontext-dev" />
              <option value="black-forest-labs/FLUX.1-schnell" />
            </datalist>
            {field("video_model", "视频模型", "video-models")}
            <datalist id="video-models">
              <option value="doubao-seedance-2-5" />
              <option value="doubao-seedance-2-0-fast" />
              <option value="doubao-seedance-2-0" />
              <option value="kling-3.0-turbo" />
              <option value="happywan-prime" />
            </datalist>
            <label className="flex! flex-row! items-center gap-2">
              <input type="checkbox" name="video_audio" checked={videoAudio}
                onChange={(e) => setVideoAudio(e.target.checked)} />
              生成视频环境音
            </label>
            <small>内网动态影像使用 AI Gateway（/yz），优先使用图像密钥，也可共用对话密钥。</small>
          </div>
        </details>
        <details>
          <summary className="flex! w-full py-1 text-[13px] text-violet-200">
            邮件验证码 SMTP 配置（选填 · 免费邮箱发信）
            <ChevronDown className="ml-auto shrink-0" size={16} />
          </summary>
          <div className="stack pt-3">
            <small>465 端口使用 SSL，其他端口使用 STARTTLS。更换服务器后请重新输入授权码。</small>
            <div className="grid grid-cols-3 gap-2">
              <label className="col-span-2">SMTP 服务器
                <input name="smtp_host" value={smtpHost} maxLength={255} placeholder="smtp.example.com"
                  onChange={(e) => {
                    setSmtpHost(e.target.value);
                    setSmtpPassword("");
                  }} />
              </label>
              <label>端口
                <input name="smtp_port" type="number" defaultValue={s.smtp_port} min={1} max={65535} required />
              </label>
            </div>
            <label>SMTP 用户名<input name="smtp_user" defaultValue={s.smtp_user} maxLength={255} /></label>
            <label>密码或授权码
              <input name="smtp_password" type="password" autoComplete="new-password" maxLength={2048}
                value={smtpPassword} onChange={(e) => setSmtpPassword(e.target.value)}
                placeholder={smtpHost === s.smtp_host && s.has_smtp_password ? s.masked_smtp_password + " · 留空保留" : "邮箱授权码"} />
            </label>
            <label>发件地址<input name="smtp_from" defaultValue={s.smtp_from} maxLength={255} placeholder="默认使用 SMTP 用户名" /></label>
          </div>
        </details>
        <p className="muted">
          密钥明文保存在本机后端。云端服务将收到相关剧情。更换地址后，请重新填写对应密钥。
        </p>
        {((s.has_api_key && changed && !key.trim()) ||
          (s.has_public_api_key && publicChanged && !publicKey.trim()) ||
          (s.has_limitless_api_key && limitlessChanged && !limitlessKey.trim()) ||
          (s.has_image_api_key && imageChanged && !imageKey.trim())) && (
          <p role="alert" className="text-xs text-amber-200">
            服务地址已更改，保存时会清除未重新填写的旧密钥。
          </p>
        )}
        {result &&
          (result.ok ? (
            <div role="status" className="rounded-lg bg-emerald-400/10 px-3 py-2 text-emerald-200">
              <strong>✓ {channelLabels[target]} 连接成功 ({result.latency_ms}ms)</strong>
              <p className="text-xs">
                {result.model} · {result.preview}
              </p>
            </div>
          ) : (
            <p role="alert" className="rounded-lg bg-red-400/10 px-3 py-2 text-red-200">
              {channelLabels[target]} · {result.error}
            </p>
          ))}
        <div className="grid grid-cols-2 gap-2 max-sm:text-xs">
          <button type="button" className="secondary" disabled={busy || clear} onClick={() => test("primary")}>
            <Cable /> {testing === "primary" ? "测试中…" : "测试连通性"}
          </button>
          <button className="primary" disabled={busy}>
            <Check /> 保存配置
          </button>
        </div>
      </fieldset>
    </form>
  );
}
