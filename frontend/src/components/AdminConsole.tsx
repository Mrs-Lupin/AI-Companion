"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useEffectEvent, useState, type ReactNode } from "react";
import {
  Activity,
  Users,
  MessagesSquare,
  BookOpen,
  ArrowLeft,
  RefreshCw,
  Settings2,
  Download,
  ShieldCheck,
  Radio,
  Clock3,
  Coins,
  TriangleAlert,
  Search,
  ChevronRight,
  ChevronLeft,
  LockKeyhole,
} from "lucide-react";
import { api, ApiError, reason, watchAccount } from "@/lib/api";
import type {
  AdminOverview,
  RedeemCodeRow,
  AdminUserRow,
  AdminSessionRow,
  AdminSessionDetail,
  AdminCharacterStat,
  AuthState,
  Message,
  TelemetryEvent,
  Settings,
} from "@/lib/types";
import { AuthModal, SettingsForm } from "./Creator";
import { Modal, Picture, safeImage } from "./UI";
import { parseProse } from "./Story";

const tabs = ["运行大盘", "账号管理", "聊天记录审计", "角色与线索漏斗", "商业计费 & 卡密"];
const icons = [Activity, Users, MessagesSquare, BookOpen, Coins];
const details = ["完整对话流 (X 光透视)", "四维长期记忆 & 归档", "手记 & 拍立得", "接口耗时明细"];
const box = "glass min-w-0 border-white/10! p-5";
const button = "secondary min-h-8! px-3! text-xs";
const heading = "mb-4 flex items-center gap-2 text-base font-semibold";
const select = "max-w-full rounded-xl border border-white/15 bg-[#181324] px-3 py-2.5 text-sm";
const muted = "text-xs text-zinc-400";
const gold = "text-amber-200";
const format = (n: number) => n.toLocaleString("zh-CN");
const hasTTFT = (kind: string, ms: number) => ["rp_turn", "scene_advance", "reroll", "proactive"].includes(kind) && ms > 0;
const time = (iso: string | null) => (iso ? new Date(iso).toLocaleString("zh-CN", { hour12: false }) : "—");
const average = (n: number, total: number) => (total ? (n / total).toFixed(1) : "0");
const statusName = {
  ok: "成功",
  offline: "离线",
  cache_hit: "缓存命中",
  refusal_failover: "拒答切流",
  refusal_blocked: "拒答拦截",
  safety_blocked: "安全红线拦截",
  error: "报错",
};
const kinds: Record<string, string> = {
  safety: "安全护栏",
  rp_turn: "剧情",
  scene_advance: "切幕",
  reroll: "重刷",
  proactive: "主动消息",
  tts: "语音",
  polaroid: "拍立得",
  video: "动态影像",
  embedding: "向量",
  utility: "辅助",
  memory: "记忆",
  diary: "手记",
  story_compiler: "编剧",
  inspiration: "灵感",
  image_prompt: "图像提示词",
};
type Jump = (userId?: string, sessionId?: string) => void;

function failure(error: unknown) {
  if (error instanceof ApiError && (error.status === 401 || error.status === 403)) location.reload();
  return reason(error);
}

// Tie every response to its filters, so late responses can never replace another account's data.
function useReport<T>(key: string, request: () => Promise<T>, delay = 0): { data?: T; error?: string } {
  const [result, set] = useState<{ key: string; data?: T; error?: string }>();
  const load = useEffectEvent(request);
  useEffect(() => {
    let active = true;
    const timer = setTimeout(() => {
      load().then(
        (data) => {
          if (active) set({ key, data });
        },
        (error) => {
          if (active) set({ key, error: failure(error) });
        },
      );
    }, delay);
    return () => {
      active = false;
      clearTimeout(timer);
    };
  }, [key, delay]);
  return result?.key === key ? result : {};
}

function State({ error, children }: { error?: string; children?: ReactNode }) {
  return (
    <p role="status" className={`p-6 text-center text-sm ${error ? "text-rose-300" : "text-zinc-400"}`}>
      {error || children || "正在加载…"}
    </p>
  );
}

function Tabs({
  labels,
  current,
  onChange,
  main = false,
}: {
  labels: string[];
  current: number;
  onChange: (i: number) => void;
  main?: boolean;
}) {
  return (
    <nav className="filters" aria-label={main ? "运营功能" : "会话详情"}>
      {labels.map((label, i) => {
        const Icon = icons[i];
        return (
          <button key={label} aria-pressed={i === current} onClick={() => onChange(i)}>
            {main && <Icon />}
            {label}
          </button>
        );
      })}
    </nav>
  );
}

function Bar({
  value,
  label,
  detail,
  color = "bg-violet-400",
}: {
  value: number;
  label?: string;
  detail?: string;
  color?: string;
}) {
  return (
    <div>
      {label && (
        <div className="mb-2 flex justify-between gap-3 text-sm">
          <span>{label}</span>
          <span className="shrink-0 text-zinc-300">
            {detail} <b className="ml-1 text-white">{value}%</b>
          </span>
        </div>
      )}
      <div className="h-1.5 overflow-hidden rounded-full bg-white/10">
        <div
          className={`h-full rounded-full ${color}`}
          style={{ width: Math.min(100, Math.max(0, value)) + "%" }}
        />
      </div>
    </div>
  );
}

function Table({ columns, children }: { columns: string[]; children: ReactNode }) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-left text-[13px] whitespace-nowrap [&_td]:border-t [&_td]:border-white/8 [&_td]:py-3 [&_td]:pr-5 [&_th]:pb-3 [&_th]:pr-5 [&_th]:font-normal [&_th]:text-zinc-400">
        <thead>
          <tr>
            {columns.map((c) => (
              <th key={c}>{c}</th>
            ))}
          </tr>
        </thead>
        <tbody>{children}</tbody>
      </table>
    </div>
  );
}

export default function AdminConsole() {
  const router = useRouter();
  const [auth, setAuth] = useState<AuthState>();
  const [error, setError] = useState("");
  useEffect(() => {
    const stop = watchAccount();
    let active = true;
    api.authMe().then(
      (a) => {
        if (active) setAuth(a);
      },
      (e) => {
        if (active) setError(reason(e));
      },
    );
    return () => {
      active = false;
      stop();
    };
  }, []);
  if (!auth) return <State error={error} />;
  if (!auth.authenticated)
    return (
      <AuthModal
        hasAnyUsers={auth.has_any_users}
        close={() => router.push("/")}
        onAuthenticated={(user) => setAuth({ authenticated: true, user, has_any_users: true })}
      />
    );
  if (auth.user?.role !== "admin")
    return (
      <main className="discover grid place-items-center">
        <section className={box + " text-center"}>
          <LockKeyhole className="mx-auto text-violet-300" />
          <h1 className="my-5 text-xl">403 · 仅管理员可访问运营后台</h1>
          <Link className="secondary rounded-xl" href="/">
            返回探索首页
          </Link>
        </section>
      </main>
    );
  return <Workbench adminId={auth.user.id} />;
}

function Workbench({ adminId }: { adminId: string }) {
  const [tab, setTab] = useState(0);
  const [days, setDays] = useState(7);
  const [settings, setSettings] = useState<Settings>();
  const gateway = useAction();
  const [revision, setRevision] = useState(0);
  const [target, setTarget] = useState({ userId: "", sessionId: "" });
  const jump: Jump = (userId = "", sessionId = "") => {
    setTarget({ userId, sessionId });
    setTab(2);
  };
  const refresh = () => setRevision((r) => r + 1);
  const report = useReport(days + "/" + revision, () => api.adminOverview(days));
  const billing = report.data?.billing;
  return (
    <main className="discover pb-12 tabular-nums">
      <header className="topbar">
        <div className="mx-auto flex max-w-[1560px] flex-wrap items-center gap-4 px-5 py-4 lg:px-9">
          <h1 className="mr-auto flex items-center gap-2 text-sm text-violet-100">
            <span className="logo">Velvet</span> · 运营监测与对话审计中心
          </h1>
          {billing && (
            <div
              className="space-y-1.5 rounded-2xl border border-amber-200/15 bg-amber-300/5 px-4 py-2 text-xs text-amber-100"
              title={billing.provider + " · 已用 $" + billing.budget_used.toFixed(2)}
            >
              {billing.budget_limit > 0 ? (
                <>
                  <p className="text-amber-100/75">{billing.provider}</p>
                  <p>网关额度剩余 ${billing.budget_remaining.toFixed(2)} / ${billing.budget_limit.toFixed(2)}</p>
                  <Bar value={(billing.budget_remaining / billing.budget_limit) * 100} color="bg-amber-300" />
                </>
              ) : (
                <p>{billing.provider} · 近30日已用 ${billing.budget_used.toFixed(2)}</p>
              )}
            </div>
          )}
          <div className="flex rounded-full border border-white/10 p-1">
            {[1, 7, 30].map((n) => (
              <button
                key={n}
                className="rounded-full! px-3 py-1.5 text-xs text-zinc-400 aria-pressed:bg-violet-400/20 aria-pressed:text-violet-100"
                aria-pressed={days === n}
                onClick={() => setDays(n)}
              >
                {n}天
              </button>
            ))}
          </div>
          <button
            className={button}
            disabled={gateway.busy}
            onClick={() => gateway.run(async () => setSettings(await api.settings()))}
          >
            <Settings2 size={14} />
            模型网关
          </button>
          <button className={button} onClick={refresh}>
            <RefreshCw size={14} className={!report.data && !report.error ? "animate-spin" : ""} />
            刷新
          </button>
          <Link href="/" className="text-sm text-zinc-300">
            <ArrowLeft size={15} />
            返回前台
          </Link>
        </div>
      </header>
      <div className="mx-auto max-w-[1560px] space-y-6 px-5 pt-6 lg:px-9">
        <Tabs labels={tabs} current={tab} onChange={setTab} main />
        {settings ? (
          <Modal title="模型与网关设置" close={() => setSettings(undefined)} busy={gateway.busy} error={gateway.error}>
            <SettingsForm
              settings={settings}
              busy={gateway.busy}
              run={gateway.run}
              saved={() => {
                setSettings(undefined);
                refresh();
              }}
            />
          </Modal>
        ) : (
          gateway.error && <State error={gateway.error} />
        )}
        {report.error && <State error={report.error} />}
        {tab === 0 && (report.data ? <Overview data={report.data} jump={jump} refresh={refresh} /> : !report.error && <State />)}
        {tab === 1 && <Accounts adminId={adminId} jump={jump} revision={revision} refresh={refresh} />}
        {tab === 2 && <Audit {...target} revision={revision} />}
        {tab === 3 && <Characters revision={revision} refresh={refresh} />}
        {tab === 4 && <Billing revision={revision} refresh={refresh} vip={report.data?.kpis.vip_users} />}
      </div>
    </main>
  );
}

function DailyActivityChart({ data }: { data: AdminOverview["daily_series"] }) {
  const [hover, setHover] = useState<number>();
  const max = Math.max(4, Math.ceil(Math.max(...data.flatMap((d) => [d.messages, d.calls])) / 4) * 4);
  const x = (i: number) => (data.length === 1 ? 360 : 44 + (i * 642) / (data.length - 1));
  const y = (v: number) => 182 - (v / max) * 164;
  const index = Math.min(hover ?? data.length - 1, data.length - 1);
  const day = data[index];
  return (
    <section className={box}>
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <h2 className="font-semibold">
          每日活跃趋势 <small className={muted}>UTC</small>
        </h2>
        <div className="flex flex-wrap gap-3 text-xs">
          <span>{day.date}</span>
          <span className="text-violet-300">● 消息 {day.messages}</span>
          <span className={gold}>● 调用 {day.calls}</span>
          <span>DAU {day.active_users}</span>
        </div>
      </div>
      <svg
        viewBox="0 0 720 215"
        className="w-full"
        role="img"
        aria-label="每日消息量和接口调用量"
        onMouseLeave={() => setHover(undefined)}
      >
        {[0, 1, 2, 3, 4].map((n) => (
          <g key={n}>
            <line
              x1="44"
              x2="686"
              y1={y((n * max) / 4)}
              y2={y((n * max) / 4)}
              stroke="#ffffff18"
              strokeDasharray="4 4"
            />
            <text x="34" textAnchor="end" y={y((n * max) / 4) + 4} fill="#aaa2b9" fontSize="11">
              {(n * max) / 4}
            </text>
          </g>
        ))}
        <line x1={x(index)} x2={x(index)} y1="12" y2="182" stroke="#ffffff33" />
        {(["messages", "calls"] as const).map((key, j) => {
          const color = j ? "#fbd088" : "#b695ff";
          return (
            <g key={key}>
              <polyline
                fill="none"
                points={data.map((d, i) => x(i) + "," + y(d[key])).join(" ")}
                stroke={color}
                strokeWidth={j ? 2 : 3}
                strokeLinejoin="round"
              />
              {data.map((d, i) => (
                <circle key={i} cx={x(i)} cy={y(d[key])} r={index === i ? 6 - j * 2 : 2.5} fill={color} />
              ))}
            </g>
          );
        })}
        {data.map((d, i) => (
          <g key={d.date}>
            {(i % Math.ceil(data.length / 7) === 0 || i === data.length - 1) && (
              <text x={x(i)} y="205" fill="#aaa2b9" textAnchor="middle" fontSize="12">
                {d.date.slice(5)}
              </text>
            )}
            <rect
              fill="transparent"
              x={x(i) - 321 / Math.max(1, data.length - 1)}
              width={642 / Math.max(1, data.length - 1)}
              height="190"
              onPointerEnter={() => setHover(i)}
            >
              <title>{`${d.date} · 消息 ${d.messages} · 调用 ${d.calls} · 活跃 ${d.active_users} · Token ${d.tokens}`}</title>
            </rect>
          </g>
        ))}
      </svg>
    </section>
  );
}

function StageFunnel({ data }: { data: AdminOverview }) {
  return (
    <section className={box + " flex flex-col justify-between gap-4"}>
      <h2 className="font-semibold">当前阶段分布</h2>
      {data.stage_funnel.map((s) => (
        <Bar
          key={s.stage}
          label={`Stage ${s.stage} · ${s.label}`}
          value={s.percentage}
          detail={s.count + " 局"}
          color={["bg-violet-400", "bg-rose-300", "bg-amber-300"][s.stage]}
        />
      ))}
      <div
        className="flex justify-between gap-2 border-t border-white/10 pt-3 text-xs text-zinc-400"
        title="按注册日分组，统计完整目标日内发过消息的玩家"
      >
        {data.retention.map((r) => (
          <span key={r.day}>
            D{r.day} 发言留存 <strong className="text-violet-200">{r.eligible ? r.rate + "%" : "—"}</strong> (
            {r.retained}/{r.eligible})
          </span>
        ))}
      </div>
    </section>
  );
}

function Overview({ data, jump, refresh }: { data: AdminOverview; jump: Jump; refresh: () => void }) {
  const clear = useAction(refresh);
  function clearErrors() {
    if (confirm("确认清空已排查的模型报错日志？（安全红线拦截与正常调用统计将保留）")) {
      void clear.run(() => api.adminClearAlerts("error"));
    }
  }
  const k = data.kpis;
  const cards = [
    [
      "注册账号",
      format(k.total_users),
      `24h 活跃 ${k.active_users_24h} · 窗口活跃 ${k.active_users_window} · VIP ${k.vip_users}`,
      Users,
    ],
    [
      "总会话",
      format(k.total_sessions),
      `人均 ${average(k.total_turns, k.total_users)} 轮 · 每局 ${k.avg_turns_per_session} 轮`,
      MessagesSquare,
    ],
    ["总对话轮数", format(k.total_turns), `主动触达 ${k.proactive_messages_sent} 次`, Radio],
    ["平均首字延迟", k.avg_ttft_ms ? format(k.avg_ttft_ms) + " ms" : "—", "TTFT · 流式剧情请求", Clock3],
    ["累计 Token 消耗", format(k.total_tokens_window), `窗口内 ${format(k.calls_window)} 次调用 · 水晶余额 ${format(k.total_credits_balance)}`, Coins],
    [
      "风控拒答 / 切流 / 报错",
      `${k.refusal_count_window} / ${k.failover_count_window} / ${k.error_count_window}`,
      `安全拦截 ${k.safety_blocks_window} 次 · 核销 ${k.redeemed_codes_window} 次`,
      TriangleAlert,
    ],
  ] as const;
  return (
    <div className="space-y-4">
      <div className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-6">
        {cards.map(([label, value, hint, Icon], i) => (
          <div key={label} className={box + " p-4!"}>
            <p className="flex items-center justify-between gap-1 text-xs text-zinc-300">
              {label}
              <Icon size={16} className={i === 5 ? "text-rose-300" : "text-violet-300"} />
            </p>
            <div className={`my-2 text-2xl font-semibold tracking-tight ${i === 5 ? "text-rose-200" : ""}`}>
              {value}
            </div>
            <div className={muted}>{hint}</div>
          </div>
        ))}
      </div>
      <div className="grid gap-4 lg:grid-cols-[1.8fr_1fr]">
        <DailyActivityChart data={data.daily_series} />
        <StageFunnel data={data} />
      </div>
      <section className={box}>
        <h2 className={heading}>
          <Activity size={17} className="text-violet-300" />
          全模态模型健康监控表
        </h2>
        {data.models.length ? (
          <Table
            columns={[
              "通道类别",
              "服务商",
              "模型 ID",
              "请求数",
              "成功率",
              "平均首字 TTFT",
              "平均总耗时",
              "Token 总量",
              "拒答 / 报错",
              "拒答率 / 切流率",
            ]}
          >
            {data.models.map((m) => (
              <tr key={JSON.stringify([m.kind, m.provider_host, m.model])}>
                <td className="text-violet-200">
                  {kinds[m.kind] || m.kind} <small className={muted}>{m.kind}</small>
                </td>
                <td>{m.provider_host}</td>
                <td className="font-mono text-xs">{m.model}</td>
                <td>{format(m.calls)}</td>
                <td
                  className={
                    m.provider_host === "offline"
                      ? "text-zinc-400"
                      : m.ok_rate >= 95
                        ? "text-emerald-300"
                        : "text-amber-200"
                  }
                >
                  {m.provider_host === "offline" ? "离线" : m.ok_rate + "%"}
                </td>
                <td>{hasTTFT(m.kind, m.avg_ttft_ms) ? format(m.avg_ttft_ms) + " ms" : "—"}</td>
                <td>{m.avg_latency_ms + " ms"}</td>
                <td title={`输入 ${m.prompt_tokens} · 输出 ${m.completion_tokens}`}>{format(m.total_tokens)}</td>
                <td>
                  {m.refusals} / {m.errors}
                </td>
                <td>{m.refusal_rate}% / {m.failover_rate}%</td>
              </tr>
            ))}
          </Table>
        ) : (
          <State>所选时间内暂无调用记录</State>
        )}
      </section>
      <div className={data.pending_email_codes.length ? "grid gap-4 lg:grid-cols-[2fr_1fr]" : ""}>
        <section className={box}>
          <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
            <h2 className="flex items-center gap-2 text-base font-semibold">
              <TriangleAlert size={17} className="text-rose-300" />
              最近风控拒答与异常日志流
            </h2>
            {data.recent_alerts.some((e) => e.status === "error") && (
              <div className="flex items-center gap-2">
                <span className={muted}>全部时间</span>
                <button className={button} disabled={clear.busy} onClick={clearErrors}>
                  清空报错记录
                </button>
              </div>
            )}
          </div>
          {clear.error && <State error={clear.error} />}
          {!data.recent_alerts.length && <State>暂无拒答或异常</State>}
          {data.recent_alerts.map((e) => (
            <div key={e.id} className="flex flex-wrap items-center gap-x-3 gap-y-1.5 border-t border-white/10 py-3 text-xs">
              <span className="rounded-full bg-rose-400/10 px-2 py-1 text-rose-200">{statusName[e.status]}</span>
              <span>{e.display_name || "系统"}{e.character_name ? " · " + e.character_name : ""}</span>
              <span className="break-all text-violet-200">
                {kinds[e.kind] || e.kind} · {e.model}
              </span>
              <span className={muted}>{format(e.latency_ms)} ms</span>
              <span className="wrap-anywhere text-zinc-200">{e.error_detail || "—"}</span>
              <time className="ml-auto text-zinc-400">{time(e.created_at)}</time>
              {e.session_id && (
                <button className={button} onClick={() => jump(e.user_id || "", e.session_id || "")}>
                  定位会话 <ChevronRight size={13} />
                </button>
              )}
            </div>
          ))}
        </section>
        {!!data.pending_email_codes.length && (
          <section className={box}>
            <h2 className={heading}>待验证邮箱验证码预览</h2>
            {data.pending_email_codes.map((c) => (
              <div className="entry mb-2" key={c.email}>
                <strong className={gold + " float-right tracking-widest"}>{c.code_preview}</strong>
                {c.email}
                <p className={muted}>{time(c.expires_at)} 到期</p>
              </div>
            ))}
          </section>
        )}
      </div>
    </div>
  );
}

type RefreshProps = { revision: number; refresh: () => void };
function useAction(refresh?: () => void) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function run(action: () => Promise<unknown>) {
    setBusy(true);
    setError("");
    try {
      await action();
      refresh?.();
    } catch (e) {
      setError(failure(e));
    } finally {
      setBusy(false);
    }
  }
  return { busy, error, run };
}

function SearchBox({
  value,
  change,
  placeholder,
}: {
  value: string;
  change: (value: string) => void;
  placeholder: string;
}) {
  return (
    <div className="relative min-w-56 flex-1">
      <Search size={16} className="absolute top-3.5 left-3 text-zinc-400" />
      <input
        aria-label={placeholder}
        type="search"
        className="pl-10!"
        value={value}
        placeholder={placeholder}
        onChange={(e) => change(e.target.value)}
      />
    </div>
  );
}

function Accounts({ adminId, jump, revision, refresh }: RefreshProps & { adminId: string; jump: Jump }) {
  const [q, setQ] = useState("");
  const [role, setRole] = useState("");
  const [sort, setSort] = useState("recent");
  const { data, error } = useReport(
    JSON.stringify([q, role, sort, revision]),
    () => api.adminUsers({ q, role, sort }),
    200,
  );
  const action = useAction(refresh);
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap gap-3">
        <SearchBox value={q} change={setQ} placeholder="搜索昵称、账号、邮箱或 ID" />
        <select aria-label="角色与状态" className={select} value={role} onChange={(e) => setRole(e.target.value)}>
          <option value="">全部</option>
          <option value="admin">管理员</option>
          <option value="user">普通玩家</option>
          <option value="disabled">已停用</option>
        </select>
        <select aria-label="账号排序" className={select} value={sort} onChange={(e) => setSort(e.target.value)}>
          <option value="recent">最近活跃</option>
          <option value="turns">对话轮数</option>
          <option value="credits">水晶余额</option>
          <option value="created">注册时间</option>
        </select>
      </div>
      {action.error && <State error={action.error} />}
      {!data ? (
        <State error={error} />
      ) : !data.length ? (
        <State>没有匹配的账号</State>
      ) : (
        data.map((u) => {
          const self = adminId === u.id;
          const admin = u.role === "admin";
          const patch = (changes: Parameters<typeof api.adminPatchUser>[1]) =>
            action.run(() => api.adminPatchUser(u.id, changes));
          return (
            <section key={u.id} className={box + " grid items-center gap-5 lg:grid-cols-[1fr_1.2fr_auto]"}>
              <div className="space-y-1">
                <h2 className="flex flex-wrap items-center gap-2 text-base font-semibold">
                  {u.display_name}
                  <small className={muted}>@{u.username}</small>
                  <small className={admin ? gold : "text-violet-300"}>{admin ? "管理员" : "普通玩家"}</small>
                  {u.is_disabled && <small className="text-rose-300">已停用</small>}
                </h2>
                <p className="text-sm text-amber-200">
                  {admin ? "管理员免扣" : "✦ " + format(u.credits) + " 水晶"}
                  {u.is_vip && " · VIP 至 " + time(u.vip_expires_at)}
                </p>
                <p>
                  {u.email || "未绑定邮箱"}{" "}
                  {u.email_verified && <small className="text-emerald-300">已验证</small>}
                </p>
                <p className={muted}>
                  最后活跃 {time(u.last_active_at)} · 注册 {time(u.created_at)}
                </p>
              </div>
              <div>
                <p className="mb-2 text-sm">
                  会话 {u.session_count} · 总轮数 {u.total_turns} · 消息 {u.message_count} · 偏爱{" "}
                  {u.favorite_character_name || "—"}
                </p>
                <div className={muted}>
                  手记 {u.diary_count} · 拍立得 {u.polaroid_count} · 原创角色 {u.custom_character_count} · 收藏{" "}
                  {u.bookmark_count}
                </div>
              </div>
              <div className="flex flex-wrap gap-2 lg:max-w-72 lg:justify-end">
                <button className={button + " text-violet-200"} onClick={() => jump(u.id)}>
                  查看聊天记录
                </button>
                <button
                  className={button + " text-rose-200"}
                  disabled={self || action.busy}
                  onClick={() => patch({ is_disabled: !u.is_disabled })}
                >
                  {u.is_disabled ? "恢复账号" : "停用账号"}
                </button>
                <button
                  className={button}
                  disabled={self || action.busy}
                  onClick={() => patch({ role: admin ? "user" : "admin" })}
                >
                  {admin ? "设为普通用户" : "设为管理员"}
                </button>
                {u.email && (
                  <button
                    className={button}
                    disabled={action.busy}
                    onClick={() => patch({ email_verified: !u.email_verified })}
                  >
                    {u.email_verified ? "取消邮箱验证" : "标记邮箱已验证"}
                  </button>
                )}
              </div>
              <AdjustWallet user={u} refresh={refresh} />
            </section>
          );
        })
      )}
    </div>
  );
}

function Characters({ revision, refresh }: RefreshProps) {
  const { data, error } = useReport(String(revision), api.adminCharacterStats);
  const action = useAction(refresh);
  if (!data) return <State error={error} />;
  return (
    <div className="grid items-start gap-4 lg:grid-cols-2 2xl:grid-cols-3">
      {action.error && <State error={action.error} />}
      {data.map((c) => (
        <section key={c.id} className={box + " space-y-5"}>
          <div className="flex items-center justify-between gap-2">
            <div>
              <h2 className="text-lg font-semibold">
                {c.name}{" "}
                <small className={muted}>{c.is_builtin ? "内置" : c.is_public ? "公开推荐" : "私有"}</small>
              </h2>
              <p className={muted}>{c.title}</p>
            </div>
            {!c.is_builtin && (
              <button
                className={button + " text-amber-200"}
                disabled={action.busy}
                onClick={() => action.run(() => api.adminPatchCharacter(c.id, !c.is_public))}
              >
                {c.is_public ? "撤回私有" : "设为公开推荐"}
              </button>
            )}
          </div>
          <dl className="grid grid-cols-4 gap-2">
            {[
              ["开局会话", c.session_count],
              ["独立玩家", c.unique_users],
              ["总轮数 / 人均", c.total_turns + " / " + average(c.total_turns, c.unique_users)],
              ["收藏", c.bookmark_count],
            ].map(([name, v]) => (
              <div key={name}>
                <dt className={muted}>{name}</dt>
                <dd className="mt-1 text-lg font-semibold">{v}</dd>
              </div>
            ))}
          </dl>
          <Bar
            label="玩家重刷率"
            value={c.reroll_rate}
            detail={`${c.rerolled_messages}/${c.assistant_messages} · 额外版本 ${c.extra_swipes}`}
            color="bg-rose-300"
          />
          <Bar label="Stage 1 动摇达成率" value={c.stage1_rate} detail={c.stage1_sessions + " 局"} />
          <Bar
            label="Stage 2 破冰达成率"
            value={c.stage2_rate}
            detail={c.stage2_sessions + " 局"}
            color="bg-amber-300"
          />
          <details className="space-y-4 border-t border-white/10 pt-4">
            <summary className="text-violet-200">
              故事书线索解锁率 · {c.lore_stats.length} 条 <ChevronRight size={14} />
            </summary>
            {c.lore_stats.map((e) => (
              <Bar key={e.id} label={e.title} value={e.unlock_rate} detail={e.unlocked_count + " 局"} />
            ))}
          </details>
        </section>
      ))}
    </div>
  );
}

function Highlight({ text, q }: { text: string; q: string }) {
  const index = text.toLowerCase().indexOf(q.toLowerCase());
  if (!q || index < 0) return text;
  return (
    <>
      {text.slice(0, index)}
      <mark className="rounded bg-amber-300/20 text-amber-200">{text.slice(index, index + q.length)}</mark>
      {text.slice(index + q.length)}
    </>
  );
}

function Scores({ s }: { s: Pick<AdminSessionRow, "affection" | "trust" | "tension"> }) {
  return (
    <div className="flex flex-wrap gap-2 text-xs">
      <span className="rounded-full bg-rose-400/10 px-2 py-1 text-rose-200">好感 {s.affection}</span>
      <span className="rounded-full bg-violet-400/15 px-2 py-1 text-violet-200">信任 {s.trust}</span>
      <span className="rounded-full bg-amber-300/10 px-2 py-1 text-amber-200">张力 {s.tension}</span>
    </div>
  );
}

const pageSize = 50;
function Audit({ userId, sessionId, revision }: { userId: string; sessionId: string; revision: number }) {
  const [filters, set] = useState({
    user_id: userId,
    character_id: "",
    stage: "",
    q: "",
    limitless: false,
    offset: 0,
  });
  const [selected, choose] = useState(sessionId);
  const users = useReport<AdminUserRow[]>(String(revision), () => api.adminUsers());
  const characters = useReport<AdminCharacterStat[]>(String(revision), api.adminCharacterStats);
  const { data, error } = useReport(
    JSON.stringify([filters, revision]),
    () => api.adminSessions({ ...filters, limitless: filters.limitless || undefined, limit: pageSize }),
    200,
  );
  function filter(patch: Partial<typeof filters>) {
    set({ ...filters, offset: 0, ...patch });
    choose("");
  }
  const current = selected || data?.items[0]?.id;
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-2">
        <select
          aria-label="玩家账号"
          className={select + " max-w-56!"}
          value={filters.user_id}
          onChange={(e) => filter({ user_id: e.target.value })}
        >
          <option value="">全部玩家账号</option>
          {users.data?.map((u) => (
            <option key={u.id} value={u.id}>
              {u.display_name} (@{u.username})
            </option>
          ))}
        </select>
        <select
          aria-label="角色"
          className={select + " max-w-48!"}
          value={filters.character_id}
          onChange={(e) => filter({ character_id: e.target.value })}
        >
          <option value="">全部角色</option>
          {characters.data?.map((c) => (
            <option key={c.id} value={c.id}>
              {c.name}
            </option>
          ))}
        </select>
        <select
          aria-label="阶段"
          className={select}
          value={filters.stage}
          onChange={(e) => filter({ stage: e.target.value })}
        >
          <option value="">全部阶段</option>
          {[0, 1, 2].map((n) => (
            <option value={n} key={n}>
              Stage {n}
            </option>
          ))}
        </select>
        <label className="mx-2 flex! w-auto! flex-row! items-center gap-2">
          <input
            type="checkbox"
            checked={filters.limitless}
            onChange={(e) => filter({ limitless: e.target.checked })}
          />
          Limitless
        </label>
        <SearchBox
          value={filters.q}
          change={(q) => filter({ q })}
          placeholder="搜索任意聊天台词、动作、角色或玩家…"
        />
      </div>
      {(users.error || characters.error) && <State error={users.error || characters.error} />}
      <div className="grid items-start gap-4 lg:grid-cols-[minmax(290px,26%)_1fr]">
        <aside className={box + " p-3!"}>
          <div className="mb-3 flex items-center gap-2 px-2">
            <strong>全部会话</strong>
            <span className="mr-auto rounded-full bg-violet-400/20 px-2 text-xs text-violet-100">
              {data?.total ?? "…"}
            </span>
            {data && data.total > pageSize && (
              <>
                <button
                  aria-label="上一页"
                  disabled={!filters.offset}
                  onClick={() => filter({ offset: filters.offset - pageSize })}
                >
                  <ChevronLeft size={16} />
                </button>
                {filters.offset / pageSize + 1}
                <button
                  aria-label="下一页"
                  disabled={filters.offset + pageSize >= data.total}
                  onClick={() => filter({ offset: filters.offset + pageSize })}
                >
                  <ChevronRight size={16} />
                </button>
              </>
            )}
          </div>
          <div className="max-h-80 space-y-2 overflow-y-auto lg:max-h-[calc(100dvh-320px)]">
            {!data ? (
              <State error={error} />
            ) : !data.total ? (
              <State>没有匹配的会话</State>
            ) : (
              data.items.map((s) => (
                <button
                  key={s.id}
                  aria-current={current === s.id ? true : undefined}
                  className="option w-full space-y-2"
                  onClick={() => choose(s.id)}
                >
                  <div className="flex justify-between gap-2">
                    <strong>{s.character_name}</strong>
                    <span className={muted}>
                      {s.turn_count} 轮 · Stage {s.stage}
                    </span>
                  </div>
                  <div>
                    {s.display_name || "未关联账号"}{" "}
                    <small className={muted}>{s.username && "@" + s.username}</small>
                  </div>
                  <Scores s={s} />
                  {(s.parent_session_id || s.limitless_mode) && (
                    <div className="text-xs text-amber-200">
                      {s.parent_session_id && "平行分支 "}
                      {s.limitless_mode && "Limitless"}
                    </div>
                  )}
                  {s.matched_excerpt && (
                    <div className="line-clamp-3 text-xs text-zinc-300">
                      <Highlight text={s.matched_excerpt} q={filters.q.trim()} />
                    </div>
                  )}
                  <div className={muted}>{time(s.updated_at)}</div>
                </button>
              ))
            )}
          </div>
        </aside>
        {current ? (
          <Inspector key={current} id={current} q={filters.q.trim()} revision={revision} />
        ) : (
          <State>{data || error ? "从列表选择会话" : undefined}</State>
        )}
      </div>
    </div>
  );
}

function download(data: AdminSessionDetail, format: "json" | "md") {
  const markdown = () =>
    [
      "# " + data.character.name + " · " + data.session.title,
      (data.owner?.display_name || "未关联账号") +
        " · " +
        data.persona.name +
        " · " +
        time(data.session.updated_at),
      ...data.messages.flatMap((m) =>
        m.variants.map((v, i) =>
          [
            `## #${m.seq} ${m.role} · 版本 ${i + 1}${i === m.active_index ? "（玩家保留）" : ""}${v.edited ? "（编辑）" : ""}`,
            time(v.created_at) + " · " + v.model_used,
            v.content,
            v.triggered_lores.length ? "命中线索 · " + v.triggered_lores.map((l) => l.title).join("、") : "",
            v.state_delta ? "状态变化 · " + JSON.stringify(v.state_delta) : "",
            ...v.choices.map((c, j) => j + 1 + ". " + c),
          ]
            .filter(Boolean)
            .join("\n\n"),
        ),
      ),
    ].join("\n\n");
  const blob = new Blob([format === "json" ? JSON.stringify(data, null, 2) : markdown()], {
    type: format === "json" ? "application/json" : "text/markdown;charset=utf-8",
  });
  const link = document.createElement("a");
  link.href = URL.createObjectURL(blob);
  link.download = `Velvet-${data.session.id}.${format}`;
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 1000);
}

function Inspector({ id, q, revision }: { id: string; q: string; revision: number }) {
  const { data, error } = useReport(id + revision, () => api.adminSessionDetail(id));
  const [tab, setTab] = useState(0);
  if (!data) return <State error={error} />;
  const { session: s, persona, character, owner } = data;
  return (
    <section className={box + " space-y-4"}>
      <div className="flex flex-wrap items-center gap-2">
        <h2 className="mr-auto text-lg font-semibold">
          {character.name}{" "}
          <span className="ml-1 text-xs text-violet-200">
            {s.stage_label} · {s.turn_count} 轮
          </span>
        </h2>
        <span className="flex items-center gap-1 text-xs text-emerald-300">
          <ShieldCheck size={14} />
          只读
        </span>
        <button className={button} onClick={() => download(data, "md")}>
          <Download size={14} />
          导出 Markdown
        </button>
        <button className={button} onClick={() => download(data, "json")}>
          <Download size={14} />
          导出 JSON
        </button>
      </div>
      <div className="space-y-2 text-sm text-zinc-300">
        <p>
          {owner ? `${owner.display_name} (@${owner.username})` : "未关联账号"} · 身份 {persona.name}{" "}
          {persona.title} · {s.title} {s.limitless_mode && " · Limitless"}
        </p>
        {s.what_if_premise && <p className={gold}>平行分支 · {s.what_if_premise}</p>}
        <p>
          {s.current_location} · {s.current_mood} · {s.character_outfit}
        </p>
        <Scores s={s} />
        <details>
          <summary className="text-xs text-violet-200">
            玩家设定与故事书 · 已解锁 {s.unlocked_secret_count} / {character.secret_count} 条秘密{" "}
            <ChevronRight size={14} />
          </summary>
          <p className="my-3">
            {persona.gender} · {persona.appearance_tags} · {persona.background_story}
          </p>
          {character.lorebook.map((l) => (
            <div key={l.id} className="border-t border-white/10 py-2">
              <span className={l.is_unlocked ? gold : muted}>
                {l.is_unlocked ? "已解锁" : "未解锁"} · {l.category} · {l.title}
              </span>
              <p>{l.content}</p>
            </div>
          ))}
        </details>
      </div>
      <Tabs labels={details} current={tab} onChange={setTab} />
      <div key={tab} className="max-h-[max(440px,calc(100dvh-530px))] space-y-3 overflow-y-auto pr-1">
        {tab === 0 &&
          data.messages.map((m) => (
            <Turn
              key={m.id}
              message={m}
              q={q}
              name={m.role === "assistant" ? character.name : m.role === "user" ? persona.name : "剧情事件"}
            />
          ))}
        {tab === 1 && <Memory data={data} />}
        {tab === 2 && <Album data={data} />}
        {tab === 3 && <Telemetry events={data.telemetry} />}
      </div>
    </section>
  );
}

function Turn({ message: m, q, name }: { message: Message; q: string; name: string }) {
  const [index, setIndex] = useState(m.active_index);
  const v = m.variants[index];
  const delta = v.state_delta;
  const changes = [
    ["affection", "好感"],
    ["trust", "信任"],
    ["tension", "张力"],
  ]
    .map(([key, label]) => {
      const value = delta?.[key];
      return typeof value === "number" ? label + (value > 0 ? "+" : "") + value : null;
    })
    .filter(Boolean);
  return (
    <article
      className={`rounded-xl border border-white/8 p-4 ${m.role === "user" ? "bg-violet-400/10" : "bg-white/4"}`}
    >
      <header className="flex flex-wrap items-center gap-2 text-xs text-zinc-400">
        <strong className="text-violet-200">
          #{m.seq} · {name}
        </strong>
        {m.role === "assistant" && (
          <>
            <span>模型 · {v.model_used}</span>
            <span className="text-rose-200">{changes.join(" / ")}</span>
            {!!v.triggered_lores.length && (
              <span className={gold}>命中线索 · {v.triggered_lores.map((e) => e.title).join("、")}</span>
            )}
            {!!delta?.proactive && <span className={gold}>✦ 主动消息</span>}
          </>
        )}
        <time className="ml-auto">{time(v.created_at)}</time>
      </header>
      {m.variants.length > 1 && (
        <div className="mt-3 flex flex-wrap gap-2">
          {m.variants.map((version, i) => (
            <button
              key={i}
              className="rounded-full! border-white/10! px-3 py-1 text-xs text-zinc-300 aria-pressed:bg-violet-400/25 aria-pressed:text-violet-100"
              aria-pressed={index === i}
              onClick={() => setIndex(i)}
            >
              版本 {i + 1}
              {version.edited && " · 编辑"}
              {m.active_index === i && <span className={gold}>玩家保留</span>}
              {q && version.content.toLowerCase().includes(q.toLowerCase()) && " · 命中"}
            </button>
          ))}
        </div>
      )}
      <div className="my-3 space-y-2 text-[15px] leading-7">
        {m.role === "assistant" ? (
          parseProse(v.content).map((p, i) => (
            <p
              key={i}
              className={
                p.type === "action"
                  ? "text-sm text-zinc-400"
                  : p.type === "break"
                    ? "text-center text-violet-300"
                    : ""
              }
            >
              <Highlight text={p.text} q={q} />
            </p>
          ))
        ) : (
          <p className="whitespace-pre-wrap">
            <Highlight text={v.content} q={q} />
          </p>
        )}
      </div>
      {!!v.choices.length && (
        <details>
          <summary className="text-xs text-violet-200">
            当时提供的 {v.choices.length} 个选项 (&lt;choices&gt;) <ChevronRight size={14} />
          </summary>
          <ol className="list-decimal pl-5 text-sm">
            {v.choices.map((choice, i) => (
              <li key={i}>{choice}</li>
            ))}
          </ol>
        </details>
      )}
      {delta && (
        <details>
          <summary className={muted}>
            完整状态变化 <ChevronRight size={14} />
          </summary>
          <pre className="text-xs whitespace-pre-wrap">{JSON.stringify(delta, null, 2)}</pre>
        </details>
      )}
    </article>
  );
}

function Memory({ data }: { data: AdminSessionDetail }) {
  const s = data.session;
  const labels = {
    user_profile: "玩家档案",
    key_events: "关键事件",
    items_and_places: "物品与地点",
    open_threads: "未完线索",
    pinned: "置顶记忆",
  };
  return (
    <>
      <div className="grid gap-3 md:grid-cols-2">
        {Object.entries({ ...s.memory_sheet, pinned: s.pinned_memories }).map(([key, items]) => (
          <section key={key} className="entry">
            <h3 className="mb-2 text-violet-200">{labels[key as keyof typeof labels]}</h3>
            {items.length ? (
              <ul className="list-disc pl-4">
                {items.map((line, i) => (
                  <li key={i}>{line}</li>
                ))}
              </ul>
            ) : (
              "暂无记录"
            )}
          </section>
        ))}
        <section className="entry">
          <h3 className="mb-2 text-violet-200">剧情摘要</h3>
          {s.rolling_summary || "暂无摘要"}
        </section>
      </div>
      <h3>长期记忆归档 · {data.memory_chunks.length}</h3>
      {data.memory_chunks.map((c) => (
        <article key={c.id} className="entry">
          <div className={gold}>
            #{c.start_seq} – #{c.end_seq}
          </div>
          {c.summary_text}
          <p className={muted}>{c.keywords_text}</p>
        </article>
      ))}
    </>
  );
}

function Album({ data }: { data: AdminSessionDetail }) {
  if (!data.diaries.length && !data.moments.length) return <State>暂无手记或拍立得</State>;
  return (
    <>
      {data.diaries.map((d) => (
        <article key={d.id} className="entry">
          <h3 className={gold}>
            {d.title} · 好感 {d.affection_snapshot}
          </h3>
          <p className={muted}>{time(d.created_at)}</p>
          <p className="mt-2">{d.content}</p>
        </article>
      ))}
      <div className="grid grid-cols-2 gap-3 xl:grid-cols-3">
        {data.moments.map((m) => {
          const url = safeImage(m.image_url);
          const video = safeImage(m.video_url || "");
          return (
            <figure key={m.id}>
              {video ? (
                <video src={video} controls playsInline preload="metadata" poster={url} className="w-full rounded-lg" />
              ) : url && <Picture src={url} alt={m.polaroid_note} className="w-full rounded-lg" />}
              <figcaption className="mt-2">
                {m.polaroid_note}
                <p className={muted}>{m.location_stamp}</p>
              </figcaption>
            </figure>
          );
        })}
      </div>
    </>
  );
}

function Telemetry({ events }: { events: TelemetryEvent[] }) {
  if (!events.length) return <State>暂无接口记录</State>;
  return (
    <Table columns={["调用时间", "通道 / 模型", "状态", "首字 ms", "总耗时 ms", "输入 / 输出 Token", "详情"]}>
      {events.map((e) => (
        <tr key={e.id}>
          <td>{time(e.created_at)}</td>
          <td>
            {kinds[e.kind] || e.kind} · {e.model}
            <div className={muted}>{e.provider_host}</div>
          </td>
          <td className={e.error_detail ? "text-rose-200" : "text-violet-200"}>
            {statusName[e.status]} · {e.status}
          </td>
          <td>{hasTTFT(e.kind, e.ttft_ms) ? format(e.ttft_ms) : "—"}</td>
          <td>{e.latency_ms}</td>
          <td>
            {e.prompt_tokens} / {e.completion_tokens}
          </td>
          <td>{e.error_detail || "—"}</td>
        </tr>
      ))}
    </Table>
  );
}

function AdjustWallet({ user, refresh }: { user: AdminUserRow; refresh: () => void }) {
  const [credits, setCredits] = useState("");
  const [days, setDays] = useState("");
  const [note, setNote] = useState("");
  const action = useAction(refresh);
  return (
    <details className="col-span-full border-t border-white/10 pt-3">
      <summary className={button + " cursor-pointer text-amber-100"}>调整水晶 / VIP</summary>
      <form className="mt-3 flex flex-wrap items-end gap-3 text-sm" onSubmit={(e) => {
        e.preventDefault();
        void action.run(() => api.adminAdjustCredits(user.id, {
          credits_delta: Number(credits), vip_days_delta: Number(days), note,
        }));
      }}>
        <div className="flex w-full flex-wrap gap-2">
          {[100, 500].map((n) => <button key={n} type="button" className={button}
            onClick={() => setCredits(String(n))}>+{n} 水晶</button>)}
          <button type="button" className={button} onClick={() => setDays("30")}>+30 天 VIP</button>
        </div>
        <label className="w-32">水晶增减<input type="number" value={credits} placeholder="0" onChange={(e) => setCredits(e.target.value)} /></label>
        <label className="w-32">VIP 天数增减<input type="number" value={days} placeholder="0" onChange={(e) => setDays(e.target.value)} /></label>
        <label className="min-w-40 flex-1">备注<input value={note} maxLength={160} placeholder="将显示在玩家收支明细中" onChange={(e) => setNote(e.target.value)} /></label>
        <button className="primary" disabled={action.busy || (!Number(days) && !Number(credits))}>确认调整</button>
      </form>
      {action.error && <State error={action.error} />}
    </details>
  );
}

const presets = [
  { label: "体验卡 · 100水晶", credits: 100, vip_days: 0, max_uses: 1, custom: false },
  { label: "月卡 VIP · 30天+300水晶", credits: 300, vip_days: 30, max_uses: 1, custom: false },
  { label: "公测通用口令 · 88水晶×100次", credits: 88, vip_days: 0, max_uses: 100, custom: true },
];
function exportCodes(rows: RedeemCodeRow[]) {
  const csv = [["卡密", "批次", "水晶", "VIP 天数", "最大次数", "有效期", "创建时间"],
    ...rows.map((r) => [r.code, r.batch_name, r.credits, r.vip_days, r.max_uses, r.expires_at || "永久", r.created_at])];
  const text = csv.map((row) => row.map((value) => {
    const safe = String(value).replace(/^(?=\s*[=+\-@])/, "'").replaceAll('"', '""');
    return '"' + safe + '"';
  }).join(",")).join("\r\n");
  const link = document.createElement("a");
  link.href = URL.createObjectURL(new Blob(["\ufeff", text], { type: "text/csv;charset=utf-8" }));
  link.download = "Velvet-" + rows[0].created_at.slice(0, 10) + ".csv";
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 1000);
}

function Billing({ revision, refresh, vip }: RefreshProps & { vip?: number }) {
  const [q, setQ] = useState("");
  const [status, setStatus] = useState("");
  const [custom, setCustom] = useState(false);
  const [preset, setPreset] = useState(presets[0]);
  const [created, setCreated] = useState<RedeemCodeRow[]>([]);
  const [feedback, setFeedback] = useState("");
  const action = useAction(refresh);
  const { data, error } = useReport(JSON.stringify([q, status, revision]), () => api.adminRedeemCodes({ q, status }), 180);
  const totals = data?.summary;
  async function copy(value: string) {
    try {
      await navigator.clipboard.writeText(value);
      setFeedback("已复制 " + value.split("\n").length + " 个卡密");
    } catch {
      setFeedback("无法访问剪贴板，请手动选中卡密复制");
    }
  }
  return (
    <div className="space-y-5">
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        {[
          ["卡密总数 / 有效卡密", totals && format(totals.total_codes) + " / " + format(totals.active_codes)],
          ["累计核销次数", totals && format(totals.total_redemptions)],
          ["卡密累计发放水晶", totals && format(totals.total_credits_redeemed)],
          ["当前有效 VIP 会员", vip != null ? format(vip) : undefined],
        ].map(([label, value]) => <div key={label} className={box}>
          <p className={muted}>{label}</p><p className="mt-2 text-2xl font-semibold">{value ?? "—"}</p>
        </div>)}
      </div>
      <section className={box}>
        <h2 className={heading}><Coins size={18} className={gold} />生成卡密与活动口令</h2>
        <div className="mb-4 flex flex-wrap gap-2">
          {presets.map((p) => <button key={p.label} className={button + " aria-pressed:border-amber-300/40! aria-pressed:text-amber-200"}
            aria-pressed={preset === p} onClick={() => { setPreset(p); setCustom(p.custom); }}>{p.label}</button>)}
        </div>
        <form key={preset.label} className="grid gap-4 text-sm sm:grid-cols-2 xl:grid-cols-4 [&_label]:grid [&_label]:gap-2"
          onSubmit={(e) => {
            e.preventDefault();
            const form = new FormData(e.currentTarget);
            const field = (key: string) => String(form.get(key) || "").trim();
            setFeedback("");
            void action.run(async () => {
              const batch = await api.adminCreateRedeemCodes({
                batch_name: field("batch"), count: custom ? 1 : Number(field("count")),
                custom_code: custom ? field("code") : undefined, credits: Number(field("credits")),
                vip_days: Number(field("days")), max_uses: Number(field("uses")),
                expires_in_days: Number(field("expiry")) || undefined,
              });
              setCreated(batch.created);
              setQ("");
              setStatus("");
            });
          }}>
          <label>批次名称<input name="batch" maxLength={120} defaultValue={preset.label.split(" · ")[0]} /></label>
          <label>模式<select className={select} value={custom ? "custom" : "batch"} onChange={(e) => setCustom(e.target.value === "custom")}>
            <option value="batch">批量随机卡密</option><option value="custom">自定义通用口令码</option>
          </select></label>
          {custom ? <label>自定义口令码<input name="code" required maxLength={64} placeholder="如 VELVET88" /></label>
            : <label>生成张数 (1–200)<input name="count" type="number" required min={1} max={200} defaultValue={10} /></label>}
          <label>单码最大可用次数<input name="uses" type="number" required min={1} max={1000000} defaultValue={preset.max_uses} /></label>
          <label>包含水晶<input name="credits" type="number" required min={0} max={10000000} defaultValue={preset.credits} /></label>
          <label>包含 VIP 天数<input name="days" type="number" required min={0} max={36500} defaultValue={preset.vip_days} /></label>
          <label>有效天数<input name="expiry" type="number" min={1} max={36500} placeholder="留空永久有效" /></label>
          <button className="primary self-end" disabled={action.busy}>{custom ? "创建口令" : "生成卡密"}</button>
        </form>
      </section>
      {created.length > 0 && <section className={box}>
        <div className="mb-3 flex flex-wrap items-center gap-2">
          <h3 className="mr-auto text-emerald-200">本批已生成 {created.length} 个卡密</h3>
          <button className={button} onClick={() => copy(created.map((r) => r.code).join("\n"))}>一键复制全部卡密</button>
          <button className={button} onClick={() => exportCodes(created)}><Download size={14} /> 导出 CSV</button>
        </div>
        <pre className="max-h-40 overflow-auto rounded-xl bg-black/20 p-3 text-sm text-amber-100">{created.map((r) => r.code).join("\n")}</pre>
      </section>}
      {feedback && <p role="status" className="text-sm text-violet-200">{feedback}</p>}
      {action.error && <State error={action.error} />}
      <section className={box}>
        <div className="mb-4 flex flex-wrap items-center gap-3">
          <h2 className="mr-4">卡密库存 <small>最近 200 条</small></h2>
          <SearchBox value={q} change={setQ} placeholder="搜索卡密或批次" />
          <select className={select} aria-label="卡密状态" value={status} onChange={(e) => setStatus(e.target.value)}>
            <option value="">全部状态</option><option value="active">有效</option>
            <option value="exhausted">已领完</option><option value="inactive">已作废或过期</option>
          </select>
        </div>
        {!data ? <State error={error} /> : !data.items.length ? <State>没有匹配的卡密</State> :
          <Table columns={["卡密", "批次", "面额 / VIP", "已用 / 总次数", "状态", "有效期", "创建时间", "操作"]}>
            {data.items.map((r) => {
              const label = !r.is_active ? "已作废" : r.expires_at && new Date(r.expires_at) <= new Date() ? "已过期"
                : r.used_count >= r.max_uses ? "已领完" : "有效";
              return <tr key={r.code}>
                <td className="font-mono text-violet-100">{r.code}</td><td>{r.batch_name || "—"}</td>
                <td>{format(r.credits)} 水晶 / {r.vip_days} 天</td><td>{r.used_count} / {r.max_uses}</td>
                <td className={label === "有效" ? "text-emerald-300" : muted}>{label}</td>
                <td>{r.expires_at ? time(r.expires_at) : "永久"}</td><td>{time(r.created_at)}</td>
                <td><button className={button} onClick={() => copy(r.code)}>复制</button>
                  <button className={button + " ml-2 text-amber-200"} disabled={action.busy}
                    onClick={() => action.run(() => api.adminPatchRedeemCode(r.code, !r.is_active))}>
                    {r.is_active ? "作废" : "恢复"}
                  </button></td>
              </tr>;
            })}
          </Table>}
      </section>
    </div>
  );
}
