"use client";

import { useEffect, useState } from "react";
import { CalendarCheck, Crown, Gem, HeartHandshake, Phone, Ticket } from "lucide-react";
import { api, ApiError, reason } from "@/lib/api";
import type { CrisisHotline, User, WalletStatus } from "@/lib/types";
import { Loading, Modal } from "./UI";

type Crisis = { message: string; hotlines: CrisisHotline[] };
const stamp = (iso: string) => new Date(iso).toLocaleString("zh-CN", { hour12: false });

export function useWallet(initial?: User | null) {
  const [current, setCurrent] = useState<User>();
  const [notice, setNotice] = useState<string>();
  const [crisis, setCrisis] = useState<Crisis>();
  const user = current && current.id === initial?.id ? current : initial;
  const id = initial?.id;
  useEffect(() => {
    if (!id) return;
    let revision = 0;
    function refresh() {
      const ticket = ++revision;
      api.authMe().then(({ user }) => {
        if (ticket === revision && user && user.id === id) setCurrent(user);
      }).catch(() => {});
    }
    const help = (e: Event) => setCrisis((e as CustomEvent<Crisis>).detail);
    const insufficient = (e: Event) => setNotice((e as CustomEvent<string>).detail);
    window.addEventListener("velvet:wallet-dirty", refresh);
    window.addEventListener("velvet:crisis-help", help);
    window.addEventListener("velvet:insufficient", insufficient);
    window.addEventListener("focus", refresh);
    return () => {
      revision++;
      window.removeEventListener("velvet:wallet-dirty", refresh);
      window.removeEventListener("velvet:crisis-help", help);
      window.removeEventListener("velvet:insufficient", insufficient);
      window.removeEventListener("focus", refresh);
    };
  }, [id]);

  function handle(e: unknown, silent = false) {
    if (!(e instanceof ApiError)) return false;
    if (e.code === "SAFETY_CRISIS_HELP") return true; // Also handled for nested requests by the event above.
    if (e.code === "GUEST_TRIAL_ENDED" || e.code === "GUEST_UPGRADE_REQUIRED") return true;
    if (e.status !== 402) return false;
    setNotice(silent ? undefined : e.message);
    return true;
  }
  return {
    handle,
    badge: user && <WalletBadge user={user} onClick={() => setNotice("")} />,
    dialogs: user && (crisis
      ? <CrisisHelpModal {...crisis} close={() => setCrisis(undefined)} />
      : notice !== undefined && <WalletModal key={user.id} user={user} insufficientNotice={notice}
          close={() => setNotice(undefined)} />),
  };
}

export function WalletBadge({ user, onClick }: { user: User; onClick: () => void }) {
  if (user.is_guest) {
    return (
      <button
        onClick={() =>
          window.dispatchEvent(
            new CustomEvent("velvet:guest-upgrade", {
              detail: {
                code: "GUEST_UPGRADE_REQUIRED",
                message: "注册正式账号即可永久保存当前剧情进度，并获赠 80 灵感水晶！",
              },
            }),
          )
        }
        title="试玩模式 · 点击注册正式账号并领取 80 水晶"
        className="shrink-0 gap-1.5! rounded-full! border-amber-300/35! bg-amber-400/15! px-3! py-2 text-xs! whitespace-nowrap text-amber-100! tabular-nums"
      >
        <Gem size={14} className="text-amber-300" />
        <span>试玩剩 {user.credits} 轮</span>
        <span className="max-sm:hidden text-amber-200/90">· 注册领 80 水晶</span>
      </button>
    );
  }
  return (
    <button onClick={onClick} title="灵感水晶钱包 & 会员兑换"
      className="shrink-0 gap-1.5! rounded-full! border-violet-300/30! bg-violet-400/10! px-3! py-2 text-xs! whitespace-nowrap text-violet-100! tabular-nums">
      <Gem size={15} className="text-violet-300" /> {user.role === "admin" ? "∞" : user.credits} 水晶
      {user.is_vip && <span className="flex items-center gap-1 text-amber-200"><Crown size={13} />VIP</span>}
      {!user.checked_in_today && <i title="今日可签到领水晶" className="size-1.5 rounded-full bg-amber-300 motion-safe:animate-pulse" />}
    </button>
  );
}

const items = [
  ["剧情对话 / 切幕 / 重刷 / 分支 / 主动来信", "rp_turn"], ["Limitless 模式下的以上互动", "rp_turn_limitless"],
  ["接戏灵感", "inspiration"], ["手动整理记忆", "memory_consolidate"], ["首次语音合成", "tts"],
  ["AI 编剧", "story_compiler"], ["拍立得", "polaroid"], ["5 秒动态影像", "video"],
];

export function WalletModal({ user, close, insufficientNotice }: {
  user: User; close: () => void; insufficientNotice?: string;
}) {
  const [wallet, setWallet] = useState<WalletStatus>();
  const [busy, setBusy] = useState(false);
  const [code, setCode] = useState("");
  const [success, setSuccess] = useState("");
  const [loadError, setLoadError] = useState("");
  const [actionError, setActionError] = useState("");
  useEffect(() => {
    let revision = 0;
    function refresh() {
      const ticket = ++revision;
      api.wallet().then((w) => { if (ticket === revision) setWallet(w); })
        .catch((e) => { if (ticket === revision) setLoadError(reason(e)); });
    }
    refresh();
    window.addEventListener("velvet:wallet-dirty", refresh);
    return () => {
      revision++;
      window.removeEventListener("velvet:wallet-dirty", refresh);
    };
  }, []);
  async function claim(redeem: boolean) {
    setBusy(true);
    setActionError("");
    setSuccess("");
    try {
      if (redeem) {
        const res = await api.walletRedeem(code.trim());
        setWallet(res.wallet);
        setCode("");
        setSuccess("成功兑换 " + [res.credits_added && "+" + res.credits_added + " 水晶",
          res.vip_days_added && "+" + res.vip_days_added + " 天 VIP"].filter(Boolean).join(" / ") + "！");
      } else {
        const res = await api.walletCheckin();
        setWallet(res.wallet);
        setSuccess("已领取 +" + res.reward + " 水晶，明天再来吧！");
      }
    } catch (e) {
      setActionError(reason(e));
    } finally {
      setBusy(false);
    }
  }
  return (
    <Modal title="灵感水晶钱包 & 会员兑换" close={close} busy={busy} error={loadError}>
      {!wallet ? !loadError && <Loading /> : <div className="space-y-5 text-sm">
        {insufficientNotice && !success && <p className="rounded-xl bg-amber-300/10 p-3 text-amber-200">{insufficientNotice}</p>}
        <section className="rounded-2xl border border-violet-300/20 bg-linear-to-br from-violet-400/15 to-amber-300/5 p-4">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <h3><Gem size={16} /> 灵感水晶</h3>
              <p className="mt-1 text-3xl font-semibold tabular-nums">{user.role === "admin"
                ? <span className="text-lg">管理员免扣无限畅玩</span> : wallet.credits.toLocaleString("zh-CN")}</p>
            </div>
            <button className="primary" disabled={busy || wallet.checked_in_today} onClick={() => claim(false)}>
              <CalendarCheck size={16} /> {wallet.checked_in_today ? "今日已签到 ✓" : "每日签到 +" + wallet.daily_reward + " 水晶"}
            </button>
          </div>
          <p className="mt-3 flex items-center gap-2 border-t border-white/10 pt-3 text-xs text-amber-200">
            <Crown size={15} />{wallet.is_vip && wallet.vip_expires_at
              ? "VIP 有效期至 " + stamp(wallet.vip_expires_at) : "普通会员 · 兑换 VIP 享无限畅聊"}
          </p>
        </section>
        <div className="space-y-2">
          <form className="flex gap-2" onSubmit={(e) => { e.preventDefault(); void claim(true); }}>
            <input aria-label="兑换码或活动口令" className="min-w-0" maxLength={120} value={code}
              onChange={(e) => {
                setCode(e.target.value);
                if (actionError) setActionError("");
              }}
              placeholder="输入兑换码或活动口令，如 VELVET-XXXX-XXXX-XXXX" />
            <button className="secondary" disabled={!code.trim() || busy}><Ticket size={16} />立即兑换</button>
          </form>
          {actionError && <p role="alert" className="error text-xs">{actionError}</p>}
          {success && <p role="status" className="rounded-xl bg-emerald-400/10 p-3 text-emerald-200">{success}</p>}
        </div>
        <details className="rounded-xl border border-white/10 px-4 py-3">
          <summary className="flex! w-full cursor-pointer justify-between!">计费标准 <small>当前会员价格 ▾</small></summary>
          <dl className="my-3 grid grid-cols-[1fr_auto] gap-2 text-xs text-zinc-300">
            {items.map(([label, key]) => <div className="contents" key={key}><dt>{label}</dt>
              <dd className="text-right text-violet-200">{wallet.pricing[key] ? wallet.pricing[key] + " 水晶" : "免费"}</dd></div>)}
          </dl>
          <p className="muted">离线体验与语音缓存重播免费。每日北京时间零点重置签到，普通会员领 25 水晶，VIP 领 50 水晶。</p>
          <p className="mt-2 text-xs text-amber-200">VIP 畅聊、重刷、分支、语音、灵感与记忆免费，编剧、生图与动态影像享 8 折，向下取整。</p>
        </details>
        <section>
          <h3>最近收支明细</h3>
          <ul className="mt-2 max-h-56 divide-y divide-white/10 overflow-y-auto">
            {!wallet.ledger.length && <li className="muted">暂无收支记录</li>}
            {wallet.ledger.map((row) => <li key={row.id} className="flex items-center justify-between gap-4 py-3">
              <div className="min-w-0 break-words">{row.note}<p className="mt-1 text-xs text-zinc-400">{stamp(row.created_at)} · 余额 {row.balance_after}</p></div>
              <b className={row.delta > 0 ? "text-emerald-300" : "text-violet-200"}>{row.delta > 0 && "+"}{row.delta}</b>
            </li>)}
          </ul>
        </section>
      </div>}
    </Modal>
  );
}

export function CrisisHelpModal({ message, hotlines, close }: Crisis & { close: () => void }) {
  return (
    <Modal title="心理危机关怀与 24 小时援助热线" close={close}>
      <p className="rounded-2xl border border-rose-200/15 bg-rose-300/10 p-4 text-sm leading-7 text-rose-100">
        <HeartHandshake className="mb-2 text-rose-200" />{message}
      </p>
      <div className="my-4 divide-y divide-white/10">
        {hotlines.map(({ name, phone }) => <div key={name} className="flex flex-wrap items-center justify-between gap-2 py-3">
          <span className="text-sm">{name}</span>
          <div className="flex flex-wrap gap-2">{phone.split("/").map((value) => (
            <a key={value} className="rounded-lg bg-amber-200/10 px-3 py-2 text-amber-100" href={"tel:" + value.trim()}>
              <Phone size={14} />{value.trim()}
            </a>
          ))}</div>
        </div>)}
      </div>
      <button className="secondary w-full" onClick={close}>我知道了，先休息一下</button>
    </Modal>
  );
}
