"use client";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import {
  BookOpen,
  Bookmark,
  Building2,
  Castle,
  Cpu,
  Flame,
  History,
  KeyRound,
  LayoutGrid,
  Search,
  Settings2,
  Sparkles,
  Upload,
  ArrowRight,
  WandSparkles,
  RefreshCw,
  UserRound,
  LogOut,
} from "lucide-react";
import { api, ApiError, authToken, playUrl, reason, syncLegacyBookmarks, watchAccount } from "@/lib/api";
import type { AuthState, Character, SessionRow, Settings } from "@/lib/types";
import { HistoryList, Loading, Logo, Modal, Portrait } from "@/components/UI";
import { AuthModal, Compiler, Importer, OfflineBanner, SettingsForm } from "@/components/Creator";

const teasers: Record<string, string> = {
  char_luchenzhou: "晚宴上，继妹戴着他的钻戒。没人知道，另一枚刻着你名字的粉钻，他改了七次尺寸。",
  char_xielin: "他把你困在审讯椅上，逼你认罪。单向玻璃后，能给你定罪的七分钟录像已被他亲手抹去。",
  char_kael: "全城都在悬赏你。他却在十六年前就接了保护你的委托，报酬只有一枚草莓糖。",
};
const genres: Record<string, typeof BookOpen> = {
  全部: LayoutGrid,
  都市豪门: Building2,
  奇幻军校: Castle,
  赛博废土: Cpu,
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

async function loadDiscovery(): Promise<Discovery> {
  const [auth, cards, settings] = await Promise.all([api.authMe(), api.characters(), api.settings()]);
  if (!auth.authenticated) return { auth, cards, settings, rows: [], marks: [] };

  const [rows, bookmarks] = await Promise.all([api.sessions(), api.bookmarks()]);
  const marks = await syncLegacyBookmarks(cards, bookmarks.character_ids);
  return { auth, cards, settings, rows, marks };
}

export default function Discover() {
  const router = useRouter();
  const [data, setData] = useState<Discovery>();
  const [panel, setPanel] = useState<Panel | "auth">();
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [category, setCategory] = useState("全部");
  const [search, setSearch] = useState("");
  const afterLogin = useRef<Action | undefined>(undefined);
  const auth = data?.auth;
  const marks = data?.marks ?? [];

  useEffect(watchAccount, []);
  useEffect(() => {
    let disposed = false;
    loadDiscovery()
      .then((current) => {
        if (!disposed) setData(current);
      })
      .catch((e) => {
        if (!disposed) setError(reason(e));
      });
    const update = () => {
      const token = authToken.get();
      api
        .settings()
        .then((settings) => {
          if (!disposed && token === authToken.get()) setData((old) => old && { ...old, settings });
        })
        .catch(() => {});
    };
    window.addEventListener("focus", update);
    return () => {
      disposed = true;
      window.removeEventListener("focus", update);
    };
  }, []);

  function requireAuth(action?: Action) {
    if (data?.auth.authenticated) {
      action?.(data);
      return;
    }
    afterLogin.current = action;
    setPanel("auth");
  }
  async function authenticated() {
    const current = await loadDiscovery();
    if (!current.auth.authenticated) throw new Error("登录已失效，请重试。");
    setData(current);
    const action = afterLogin.current;
    show();
    action?.(current);
  }
  async function logout() {
    setData(undefined);
    setCategory("全部");
    setSearch("");
    try {
      await api.logout();
    } finally {
      setData(await loadDiscovery());
    }
  }
  function show(next?: Panel) {
    setError("");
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
      if (e instanceof ApiError && e.status === 401) {
        // Discard stale private data before re-authentication.
        setData(undefined);
        setPanel("auth");
        try {
          setData(await loadDiscovery());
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
  function mark(id: string) {
    const remove = marks.includes(id);
    requireAuth(() =>
      run(async () => {
        const result = await (remove ? api.removeBookmark(id) : api.addBookmark(id));
        setData((old) => old && { ...old, marks: result.character_ids });
      }, "bookmark"),
    );
  }
  function play(id: string) {
    requireAuth((current) => {
      const row = current.rows.find((r) => r.character_id === id);
      if (row) router.push(playUrl(row.id));
      else void run(() => enter(id), id);
    });
  }
  const categories = new Set(data?.cards.map((c) => c.category));
  categories.delete("全部");
  categories.delete("我的收藏");
  const tabs = ["全部", ...categories, "我的收藏"];
  const visible = data?.cards.filter(
    (c) =>
      (category === "全部" || (category === "我的收藏" ? marks.includes(c.id) : category === c.category)) &&
      [c.name, c.title, c.category, ...c.tags]
        .join(" ")
        .toLowerCase()
        .includes(search.trim().toLowerCase()),
  );
  const creator = { busy: !!busy, run, enter };
  return (
    <div className="discover">
      <header className="topbar">
        <div className="wrap flex flex-wrap items-center gap-y-2 max-[1080px]:py-3">
          <Logo />
          <button
            className="model max-[550px]:hidden!"
            disabled={!data || !!busy}
            onClick={() => requireAuth(() => show("settings"))}
            title="模型与图像 API 设置"
          >
            <i className={data?.settings.has_api_key ? "live" : ""} />
            {!data ? "连接中" : data.settings.has_api_key ? "大模型已配置" : "离线演示"}
            <Settings2 size={15} />
          </button>
          <nav className="ml-auto flex items-center gap-3 max-[1080px]:order-last max-[1080px]:w-full max-[1080px]:justify-end">
            <button
              className="icon mr-auto flex-none! min-[551px]:hidden!"
              aria-label="模型与图像 API 设置"
              disabled={!data || !!busy}
              onClick={() => requireAuth(() => show("settings"))}
            >
              <Settings2 />
            </button>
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
              onClick={() => requireAuth(() => show("import"))}
            >
              <Upload className="max-[375px]:hidden!" />
              导入酒馆卡<span className="format"> (PNG/JSON)</span>
            </button>
            <button
              className="primary"
              disabled={!data || !!busy}
              onClick={() => requireAuth(() => show("compile"))}
            >
              <WandSparkles className="max-[375px]:hidden!" /> AI 编剧工坊
            </button>
          </nav>
          <div className="ml-4 flex min-w-0 items-center gap-2 max-[1080px]:ml-auto">
            {auth?.user ? (
              <>
                <span className="flex items-center gap-1.5 rounded-full border border-violet-300/20 bg-violet-400/10 px-3 py-2 text-xs text-violet-100">
                  <UserRound size={15} />
                  <span className="max-w-24 truncate max-sm:max-w-14" title={auth.user.display_name}>
                    {auth.user.display_name}
                  </span>
                  {auth.user.role === "admin" && <span className="text-amber-200">管理员</span>}
                </span>
                <button
                  className="gap-1! px-1 py-2 text-xs text-zinc-300"
                  disabled={!!busy}
                  onClick={() => run(logout, "logout")}
                >
                  <LogOut size={15} /> 退出
                </button>
              </>
            ) : (
              <button
                className="secondary rounded-full! px-3! text-sm"
                disabled={!data || !!busy}
                onClick={() => requireAuth()}
              >
                <UserRound size={16} /> 登录 / 注册
              </button>
            )}
          </div>
        </div>
      </header>
      <main className="wrap feed">
        {data && !data.settings.has_api_key && (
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
              <article key={c.id} className="poster" data-id={c.id} style={{ background: c.scene_bg_css }}>
                <Portrait character={c} className="cover" />
                <div className="poster-top">
                  <span>
                    <BookOpen size={15} /> {c.category || "开放长篇"}
                  </span>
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
                  <p className="chapter truncate">{c.title}</p>
                  <div className="tags">
                    {c.tags.slice(0, 3).map((tag, i) => (
                      <span key={i} className="truncate">
                        {tag}
                      </span>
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
                      {row ? "继续入戏" : "立即入戏"}
                      {busy === c.id ? <Loading /> : <ArrowRight />}
                    </button>
                  </div>
                </div>
              </article>
            );
          })}
        </div>
      </main>
      {data && panel === "auth" && (
        <AuthModal
          hasAnyUsers={data.auth.has_any_users}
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
                setData({ ...data, settings });
                show();
              }}
            />
          )}
          {panel === "history" && <HistoryList rows={data.rows} />}
        </Modal>
      )}
    </div>
  );
}
