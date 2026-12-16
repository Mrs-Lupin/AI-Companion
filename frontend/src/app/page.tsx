"use client";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import {
  Activity,
  BookOpen,
  Bookmark,
  Building2,
  Castle,
  Cpu,
  Feather,
  Flame,
  Moon,
  Music,
  Eye,
  Trash2,
  PencilLine,
  History,
  KeyRound,
  LayoutGrid,
  Search,
  Settings2,
  Sparkles,
  Swords,
  Upload,
  ArrowRight,
  WandSparkles,
  RefreshCw,
  UserRound,
  LogOut,
} from "lucide-react";
import { useWallet } from "@/components/WalletModal";
import { api, walletDirty, ApiError, authToken, playUrl, reason, syncLegacyBookmarks, watchAccount } from "@/lib/api";
import type { AuthState, Character, Profile, SessionRow, Settings } from "@/lib/types";
import { ConfirmModal, HistoryList, Loading, Logo, Modal, Portrait } from "@/components/UI";
import {
  AccountModal,
  AuthModal,
  CharacterEditorModal,
  PreviewModal,
  Compiler,
  Importer,
  OfflineBanner,
  SettingsForm,
} from "@/components/Creator";

const teasers: Record<string, string> = {
  char_luchenzhou: "晚宴上，继妹戴着他的钻戒。没人知道，另一枚刻着你名字的粉钻，他改了七次尺寸。",
  char_xielin: "他把你困在审讯椅上，逼你认罪。单向玻璃后，能给你定罪的七分钟录像已被他亲手抹去。",
  char_kael: "全城都在悬赏你。他却在十六年前就接了保护你的委托，报酬只有一枚草莓糖。",
  char_shenqichi: "她举牌以十倍天价截胡你抵押的旧怀表。没人知道，两年来你卖不出去的每一幅废片，买主都是她。",
  char_peijinxue: "她执绣春刀审你谋逆死罪。红烛阴影下，盖满她朱砂私印的假死路引正悄悄滑出袖口。",
  char_eve: "她晃着威士忌按秒收你的脑机手术费，耳后那根严禁私接的主神经线，却在替你硬扛致命反噬。",
  char_xusi: "停电后，全场都在找失温海岸的主唱。你在旧琴房找到他，也找到了用离别天数命名的母带。",
  char_linzhixia: "她说看流星雨不务正业，却为你留了三年的观测台。今夜，她把命名申请上圈红的「朋友」交给你改。",
  char_guhuaijin: "百乐门外搜捕正紧，他请你临时扮一晚新婚夫妻。戒匣里的两份婚书却早在三年前就盖了真印。",
  char_suwanyin: "两年前死在码头的歌女，趁隧道熄灯塞给你一张船票。她临时改的歌词，门外竟有人跟着唱。",
  char_xiewuwang: "山下刚为他大义灭亲立碑，你就在寒潭睁开了眼。那根牵动仙尊心跳的红绳，活结偏偏留在你手里。",
  char_baili: "你押十年阳寿查一张空合照，金瞳掌柜却当面撕了契书。铜镜里消失的六个人，都在求你别放她走。",
};
const genres: Record<string, typeof BookOpen> = {
  全部: LayoutGrid,
  都市豪门: Building2,
  奇幻军校: Castle,
  赛博废土: Cpu,
  古风权谋: Swords,
  校园青春: Music,
  民国谍影: Feather,
  东方仙侠: Moon,
  怪谈悬疑: Flame,
  我的收藏: Bookmark,
};
const titles = {
  compile: "AI 编剧工坊",
  import: "导入酒馆卡",
  settings: "模型与图像 API 设置",
  history: "最近入戏",
};
type Panel = keyof typeof titles;
type Discovery = {
  auth: AuthState;
  cards: Character[];
  rows: SessionRow[];
  settings: Settings;
  marks: string[];
};
type Action = (current: Discovery) => void;

function previewCover(c: Character) {
  if (c.cover_video_url && !window.matchMedia("(prefers-reduced-motion: reduce)").matches) return c.id;
}

let cachedDiscovery: Discovery | undefined;

async function loadDiscovery(): Promise<Discovery> {
  const [auth, cards, settings] = await Promise.all([api.authMe(), api.characters(), api.settings()]);
  if (!auth.authenticated) {
    const result = { auth, cards, settings, rows: [], marks: [] };
    cachedDiscovery = result;
    return result;
  }

  const [rows, bookmarks] = await Promise.all([api.sessions(), api.bookmarks()]);
  const marks = await syncLegacyBookmarks(cards, bookmarks.character_ids);
  const result = { auth, cards, settings, rows, marks };
  cachedDiscovery = result;
  return result;
}

export default function Discover() {
  const router = useRouter();
  const [data, setData] = useState<Discovery | undefined>(() => cachedDiscovery);
  const [hovered, setHovered] = useState<string>();
  const [focused, setFocused] = useState<string>();
  const [preview, setPreview] = useState<Profile>();
  const [editingCard, setEditingCard] = useState<Profile>();
  const [deletingCard, setDeletingCard] = useState<Character>();
  const [accountOpen, setAccountOpen] = useState(false);
  const [authMode, setAuthMode] = useState<"login" | "register">("login");
  const [authReason, setAuthReason] = useState<string>();
  const [panel, setPanel] = useState<Panel | "auth">();
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [category, setCategory] = useState("全部");
  const [search, setSearch] = useState("");
  const afterLogin = useRef<Action | undefined>(undefined);
  const auth = data?.auth;
  const isAdmin = auth?.user?.role === "admin";
  const isGuest = Boolean(auth?.user?.is_guest);
  const settings = data?.settings;
  const hasLiveModel = Boolean(settings?.has_api_key || settings?.has_public_api_key || settings?.has_limitless_api_key);
  const wallet = useWallet(auth?.user);
  const marks = data?.marks ?? [];

  function updateData(updater: Discovery | undefined | ((old: Discovery | undefined) => Discovery | undefined)) {
    setData((old) => {
      const next = typeof updater === "function" ? updater(old) : updater;
      cachedDiscovery = next;
      return next;
    });
  }

  useEffect(watchAccount, []);
  useEffect(() => {
    const onGuestUpgrade = (e: Event) => {
      const detail = (e as CustomEvent<{ message?: string }>).detail;
      openAuth("register", detail?.message || "注册正式账号即可永久保存试玩存档，并获赠 80 灵感水晶！");
    };
    window.addEventListener("velvet:guest-upgrade", onGuestUpgrade);
    return () => window.removeEventListener("velvet:guest-upgrade", onGuestUpgrade);
  }, []);
  const renderingCover = data?.cards.filter((c) => c.cover_video_status === "running").map((c) => c.id).join(",");
  useEffect(() => {
    if (!renderingCover) return;
    let stale = false;
    const interval = setInterval(() => {
      api.characters().then((cards) => {
        if (stale) return;
        if (cards.some((c) => c.cover_video_status === "failed" && renderingCover.split(",").includes(c.id))) walletDirty();
        updateData((old) => old && { ...old, cards });
      }).catch(() => {});
    }, 6000);
    return () => {
      stale = true;
      clearInterval(interval);
    };
  }, [renderingCover]);
  useEffect(() => {
    let disposed = false;
    loadDiscovery()
      .then((current) => {
        if (!disposed) updateData(current);
      })
      .catch((e) => {
        if (!disposed) setError(reason(e));
      });
    const update = () => {
      const token = authToken.get();
      api
        .settings()
        .then((settings) => {
          if (!disposed && token === authToken.get()) updateData((old) => old && { ...old, settings });
        })
        .catch(() => {});
    };
    window.addEventListener("focus", update);
    return () => {
      disposed = true;
      window.removeEventListener("focus", update);
    };
  }, []);

  function openAuth(mode: "login" | "register" = "login", prompt?: string, action?: Action) {
    afterLogin.current = action;
    setAuthMode(mode);
    setAuthReason(prompt);
    setPanel("auth");
  }

  function requireAuth(action?: Action, prompt?: string) {
    if (data?.auth.authenticated) {
      action?.(data);
      return;
    }
    openAuth("login", prompt, action);
  }

  function requireFullAccount(action?: Action, prompt?: string) {
    if (data?.auth.authenticated && !data.auth.user?.is_guest) {
      action?.(data);
      return;
    }
    openAuth(
      "register",
      prompt || (isGuest ? "当前为免费试玩访客，注册正式账号即可解锁此功能并领取 80 灵感水晶！" : "注册或登录正式账号即可使用创作与导入功能（新用户赠 80 水晶）。"),
      action,
    );
  }

  async function authenticated() {
    const current = await loadDiscovery();
    if (!current.auth.authenticated) throw new Error("登录已失效，请重试。");
    updateData(current);
    const action = afterLogin.current;
    show();
    action?.(current);
  }
  async function logout() {
    updateData(undefined);
    setCategory("全部");
    setSearch("");
    try {
      await api.logout();
    } finally {
      updateData(await loadDiscovery());
    }
  }
  function show(next?: Panel) {
    setError("");
    setAuthReason(undefined);
    afterLogin.current = undefined;
    setPanel(next);
  }
  async function run(work: () => Promise<void>, label = "modal") {
    if (busy) return;
    setBusy(label);
    setError("");
    try {
      await work();
    } catch (e) {
      if (wallet.handle(e)) setError("");
      else if (e instanceof ApiError && e.status === 401) {
        // Discard stale private data before re-authentication.
        updateData(undefined);
        openAuth("login");
        try {
          updateData(await loadDiscovery());
        } catch (refreshError) {
          show();
          setError(reason(refreshError));
        }
      } else {
        setError(reason(e));
      }
    } finally {
      setBusy("");
    }
  }
  async function enter(cid: string) {
    const session = await api.create(cid);
    router.push(playUrl(session.id));
  }
  function confirmDeleteCard(c: Character) {
    setDeletingCard(undefined);
    void run(async () => {
      await api.deleteCharacter(c.id);
      const current = await loadDiscovery();
      updateData(current);
      if (category === c.category && !current.cards.some((card) => card.category === category)) setCategory("全部");
    }, "delete");
  }
  function openEditor(c: Character) {
    void run(async () => {
      setEditingCard(await api.previewCharacter(c.id));
    }, "edit-" + c.id);
  }
  function openPreview(cid: string) {
    void run(async () => setPreview(await api.previewCharacter(cid)), "preview-" + cid);
  }
  function mark(id: string) {
    const remove = marks.includes(id);
    requireAuth(() =>
      run(async () => {
        const result = await (remove ? api.removeBookmark(id) : api.addBookmark(id));
        updateData((old) => old && { ...old, marks: result.character_ids });
      }, "bookmark"),
    );
  }
  function play(id: string) {
    if (data?.auth.authenticated) {
      const row = data.rows.find((r) => r.character_id === id);
      if (row) router.push(playUrl(row.id));
      else void run(() => enter(id), id);
      return;
    }
    // Unauthenticated visitors enter immediately with a 3-turn free guest trial.
    void run(async () => {
      await api.guestLogin();
      cachedDiscovery = undefined;
      await enter(id);
    }, id);
  }
  const categories = new Set(data?.cards.map((c) => c.category));
  categories.delete("全部");
  categories.delete("我的收藏");
  const tabs = ["全部", ...categories, "我的收藏"];
  const query = search.trim().toLowerCase();
  const visible = data?.cards.filter(
    (c) =>
      (category === "全部" || (category === "我的收藏" ? marks.includes(c.id) : category === c.category)) &&
      (!query ||
        [c.name, c.title, c.category, teasers[c.id] || "", c.tagline, c.synopsis, ...c.tags]
          .join(" ")
          .toLowerCase()
          .includes(query)),
  );
  const creator = { busy: !!busy, run, enter };
  return (
    <div className="discover">
      <header className="topbar">
        <div className="wrap flex flex-wrap items-center gap-y-2 max-[980px]:py-3">
          <Logo />
          {isAdmin || !hasLiveModel ? (
            <button
              className="model max-[550px]:hidden!"
              disabled={!data || !!busy}
              onClick={() => requireAuth(() => show("settings"))}
              title="模型与图像 API 设置"
            >
              <i className={hasLiveModel ? "live" : ""} />
              {!data ? "连接中" : hasLiveModel ? "大模型已配置" : "离线演示"}
              <Settings2 size={15} />
            </button>
          ) : (
            <span className="model status-only max-[640px]:hidden!" title="云端剧情与生图模型在线">
              <i className="live" />
              大模型在线
            </span>
          )}
          <nav className="ml-auto flex items-center gap-2.5 max-[980px]:order-last max-[980px]:w-full max-[980px]:justify-end">
            {(isAdmin || !hasLiveModel) && (
              <button
                className="icon mr-auto flex-none! min-[551px]:hidden!"
                aria-label="模型与图像 API 设置"
                disabled={!data || !!busy}
                onClick={() => requireAuth(() => show("settings"))}
              >
                <Settings2 />
              </button>
            )}
            <button
              className="history"
              title="最近入戏"
              disabled={!data || !!busy}
              onClick={() => requireAuth(() => show("history"))}
            >
              <History />
              <span>最近入戏</span>
            </button>
            <button
              className="secondary"
              title="导入酒馆卡 (PNG/JSON)"
              disabled={!data || !!busy}
              onClick={() => requireFullAccount(() => show("import"))}
            >
              <Upload className="max-[375px]:hidden!" />
              导入酒馆卡<span className="format"> (PNG/JSON)</span>
            </button>
            <button
              className="primary"
              title="一句话生成角色与 8 条暗线（消耗 3 水晶）"
              disabled={!data || !!busy}
              onClick={() => requireFullAccount(() => show("compile"))}
            >
              <WandSparkles className="max-[375px]:hidden!" /> AI 编剧工坊
            </button>
          </nav>
          <div className="ml-3 flex min-w-0 items-center gap-2 max-[980px]:ml-auto">
            {auth?.user && !isGuest ? (
              <>
                {wallet.badge}
                <button
                  type="button"
                  title="修改昵称或登录密码"
                  onClick={() => setAccountOpen(true)}
                  className="flex max-sm:hidden! items-center gap-1.5 rounded-full! border-violet-300/25! bg-violet-400/10 px-3 py-2 text-xs text-violet-100 hover:bg-violet-400/20!"
                >
                  <UserRound size={15} />
                  <span className="max-w-24 truncate max-sm:max-w-14">
                    {auth.user.display_name}
                  </span>
                  {auth.user.role === "admin" && <span className="text-amber-200">管理员</span>}
                </button>
                {auth.user.role === "admin" && (
                  <Link href="/admin" aria-label="运营后台" title="运营后台"
                    className="secondary rounded-full! border-amber-300/35! bg-amber-400/10! px-3! text-xs text-amber-100">
                    <Activity size={15} /> <span className="max-xl:hidden">运营后台</span>
                  </Link>
                )}
                <button
                  className="gap-1! px-1.5 py-2 text-xs text-zinc-300"
                  disabled={!!busy}
                  onClick={() => run(logout, "logout")}
                >
                  <LogOut size={15} /> 退出
                </button>
              </>
            ) : isGuest ? (
              <>
                {wallet.badge}
                <button
                  className="secondary rounded-full! px-3! text-xs"
                  disabled={!!busy}
                  onClick={() => openAuth("register", "注册正式账号即可永久保存试玩存档，并获赠 80 灵感水晶！")}
                >
                  <UserRound size={15} /> 登录 / 注册
                </button>
              </>
            ) : (
              <button
                className="secondary rounded-full! px-3! text-sm"
                disabled={!data || !!busy}
                onClick={() => openAuth("login")}
              >
                <UserRound size={16} /> 登录 / 注册
              </button>
            )}
          </div>
        </div>
      </header>
      <main className="wrap feed">
        {data && !hasLiveModel && (
          <OfflineBanner
            readOnly={auth?.user?.role === "user"}
            busy={!!busy}
            open={() => requireAuth(() => show("settings"))}
          />
        )}
        <div className="heading flex items-center justify-between gap-3">
          <h1>
            探索故事
            <Sparkles size={21} />
          </h1>
          <label className="search">
            <Search size={17} />
            <input
              aria-label="搜索角色或故事"
              type="search"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="搜索角色、故事或标签"
            />
          </label>
        </div>
        <div className="filters">
          {tabs.map((tab) => {
            const Icon = Object.hasOwn(genres, tab) ? genres[tab] : BookOpen;
            return (
              <button
                key={tab}
                aria-pressed={category === tab}
                onClick={() =>
                  tab === "我的收藏" ? requireAuth(() => setCategory(tab)) : setCategory(tab)
                }
              >
                <Icon />
                {tab}
              </button>
            );
          })}
        </div>
        {error && !panel && (
          <div className="error" role="alert">
            {error}{" "}
            {error === "该账号已被管理员停用" && (
              <button disabled={!!busy} onClick={() => run(logout, "logout")}>退出账号</button>
            )}
            <button onClick={() => location.reload()}>
              <RefreshCw />
              重新连接
            </button>
          </div>
        )}
        {!data && !error && (
          <div className="posters">
            {[1, 2, 3].map((i) => (
              <div key={i} className="poster skeleton" />
            ))}
          </div>
        )}
        {visible?.length === 0 && (
          <div className="empty">
            {category === "我的收藏" ? "点击海报右上角的书签，收藏喜欢的故事。" : "没有找到匹配的故事。"}
            <button
              className="secondary"
              onClick={() => {
                setCategory("全部");
                setSearch("");
              }}
            >
              查看全部
            </button>
          </div>
        )}
        <div className="posters">
          {visible?.map((c) => {
            const row = data?.rows.find((r) => r.character_id === c.id);
            const saved = marks.includes(c.id);
            return (
              <article key={c.id} className="poster" data-id={c.id} style={{ background: c.scene_bg_css }}
                onMouseEnter={() => setHovered(previewCover(c))}
                onMouseLeave={() => setHovered(undefined)}
                onFocus={() => setFocused(previewCover(c))}
                onBlur={(e) => {
                  if (!e.currentTarget.contains(e.relatedTarget)) setFocused(undefined);
                }}>
                <Portrait character={c} className="cover" animated={hovered === c.id || focused === c.id} />
                <button
                  type="button"
                  tabIndex={-1}
                  aria-hidden="true"
                  className="cover-hit"
                  disabled={!!busy}
                  onClick={() => openPreview(c.id)}
                />
                <div className="poster-top">
                  <span className="min-w-0">
                    <BookOpen size={15} /> <b className="truncate font-medium">{c.category || "开放长篇"}</b>
                  </span>
                  <button
                    className="ml-auto shrink-0 gap-1 rounded-full! px-2 py-2 text-xs"
                    disabled={!!busy}
                    onClick={() => openPreview(c.id)}
                  >
                    {busy === "preview-" + c.id ? <Loading /> : <Eye size={15} />} 预览序幕
                  </button>
                  {c.is_owner && !c.is_builtin && (
                    <>
                      <button
                        className="icon"
                        title="编辑角色与立绘"
                        aria-label={"编辑角色 " + c.name}
                        disabled={!!busy}
                        onClick={() => openEditor(c)}
                      >
                        {busy === "edit-" + c.id ? <Loading /> : <PencilLine size={15} />}
                      </button>
                      <button className="icon" title="删除角色" aria-label={"删除角色 " + c.name}
                        disabled={!!busy} onClick={() => setDeletingCard(c)}>
                        <Trash2 size={16} />
                      </button>
                    </>
                  )}
                  <button
                    className="icon"
                    aria-label={saved ? "取消收藏 " + c.name : "收藏 " + c.name}
                    aria-pressed={saved}
                    disabled={!!busy}
                    onClick={() => mark(c.id)}
                  >
                    <Bookmark fill={saved ? "currentColor" : "none"} />
                  </button>
                </div>
                <div className="poster-copy">
                  <div className="flex items-center gap-3">
                    <h2 className="truncate">{c.name}</h2>
                    <span className="heat">
                      <Flame size={16} fill="currentColor" />
                      {c.hot_score}
                    </span>
                  </div>
                  {c.title && c.title.trim() !== c.name.trim() && (
                    <p className="chapter truncate">{c.title}</p>
                  )}
                  <div className="tags">
                    {c.tags.slice(0, 3).map((tag, i) => (
                      <button
                        type="button"
                        key={i}
                        className="tag-pill truncate"
                        title={"按标签筛选：" + tag}
                        onClick={() => setSearch(tag)}
                      >
                        {tag}
                      </button>
                    ))}
                  </div>
                  <p className="teaser line-clamp-2">{teasers[c.id] || c.tagline || c.synopsis}</p>
                  <div className="poster-foot">
                    <span>
                      <KeyRound size={15} />
                      {c.secret_count
                        ? "含 " + c.secret_count + " 条隐藏故事书线索"
                        : c.lorebook_count + " 条故事书线索"}
                    </span>
                    <button className="rose" disabled={!!busy} onClick={() => play(c.id)}>
                      {row ? "继续入戏" : !auth?.authenticated ? "免费入戏" : "立即入戏"}
                      {busy === c.id ? <Loading /> : <ArrowRight />}
                    </button>
                  </div>
                </div>
              </article>
            );
          })}
        </div>
      </main>
      {preview && (
        <PreviewModal character={preview} close={() => setPreview(undefined)}
          play={() => {
            setPreview(undefined);
            play(preview.id);
          }} />
      )}
      {editingCard && (
        <CharacterEditorModal
          character={editingCard}
          close={() => setEditingCard(undefined)}
          onSaved={(updated) => {
            updateData((old) =>
              old && {
                ...old,
                cards: old.cards.map((item) => (item.id === updated.id ? { ...item, ...updated } : item)),
              },
            );
          }}
        />
      )}
      {deletingCard && (
        <ConfirmModal
          title={"删除角色 · " + deletingCard.name}
          message={"确定删除「" + deletingCard.name + "」及其所有故事线、对话和相册记录？此操作无法撤销。"}
          busy={busy === "delete"}
          onConfirm={() => confirmDeleteCard(deletingCard)}
          close={() => setDeletingCard(undefined)}
        />
      )}
      {accountOpen && auth?.user && !isGuest && (
        <AccountModal
          user={auth.user}
          close={() => setAccountOpen(false)}
          onUpdated={(user) => {
            updateData((old) => old && { ...old, auth: { ...old.auth, user } });
          }}
        />
      )}
      {data && panel === "auth" && (
        <AuthModal
          hasAnyUsers={data.auth.has_any_users}
          smtpConfigured={data.settings.smtp_configured}
          defaultMode={authMode}
          promptReason={authReason}
          close={() => show()}
          onAuthenticated={authenticated}
        />
      )}
      {data && panel && panel !== "auth" && (
        <Modal title={titles[panel]} error={error} busy={!!busy} close={() => show()}>
          {panel === "compile" && <Compiler {...creator} />}
          {panel === "import" && <Importer {...creator} />}
          {panel === "settings" && (
            <SettingsForm
              {...creator}
              settings={data.settings}
              isAdmin={auth?.user?.role === "admin"}
              saved={(settings) => {
                updateData({ ...data, settings });
                show();
              }}
            />
          )}
          {panel === "history" && (
            <HistoryList rows={data.rows} onDelete={(sid) => run(async () => {
              await api.deleteSession(sid);
              const rows = await api.sessions();
              updateData((old) => old && { ...old, rows });
            })} />
          )}
        </Modal>
      )}
      {wallet.dialogs}
    </div>
  );
}
