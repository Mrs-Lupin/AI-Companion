import Link from "next/link";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { X, Feather, LoaderCircle, GitBranch, Trash2, Check, BookOpen } from "lucide-react";
import { assetUrl, basePath, playUrl, rawBase } from "@/lib/api";
import type { Character, SessionRow } from "@/lib/types";

export function Logo() {
  return (
    <span className="logo">
      <Feather size={28} />
      Velvet
    </span>
  );
}
export function Loading() {
  return <LoaderCircle className="animate-spin" aria-label="加载中" size={18} />;
}
export function Modal({
  title,
  children,
  footer,
  close,
  kind = "",
  busy = false,
  error,
}: {
  title: string;
  children: ReactNode;
  footer?: ReactNode;
  close: () => void;
  kind?: string;
  busy?: boolean;
  error?: string;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const d = ref.current!;
    d.showModal();
    return () => d.close();
  }, []);
  return (
    <dialog
      ref={ref}
      className={kind}
      aria-label={title}
      onCancel={(e) => {
        e.preventDefault();
        if (!busy) close();
      }}
      onClick={(e) => {
        if (e.target === e.currentTarget && !busy) close();
      }}
    >
      <div className="modal">
        <header className="flex items-center gap-3">
          <h2 className="mr-auto">{title}</h2>
          {busy && <Loading />}
          <button className="icon" aria-label="关闭" disabled={busy} onClick={close}>
            <X />
          </button>
        </header>
        <div className="modal-body">{children}</div>
        {error && (
          <p role="alert" className="error">
            {error}
          </p>
        )}
        {footer && <footer className="modal-footer">{footer}</footer>}
      </div>
    </dialog>
  );
}

export function ConfirmModal({
  title,
  message,
  confirmLabel = "确认删除",
  danger = true,
  busy = false,
  onConfirm,
  close,
}: {
  title: string;
  message: string;
  confirmLabel?: string;
  danger?: boolean;
  busy?: boolean;
  onConfirm: () => void;
  close: () => void;
}) {
  return (
    <Modal title={title} close={close} busy={busy}>
      <div className="stack">
        <p className="text-sm leading-relaxed text-zinc-200">{message}</p>
        <div className="flex justify-end gap-2 pt-2">
          <button type="button" className="secondary" disabled={busy} onClick={close}>
            取消
          </button>
          <button
            type="button"
            className={danger ? "rose" : "primary"}
            disabled={busy}
            onClick={onConfirm}
          >
            {confirmLabel}
          </button>
        </div>
      </div>
    </Modal>
  );
}

export function HistoryList({ rows, activeId, onDelete }: {
  rows: SessionRow[];
  activeId?: string;
  onDelete?: (sid: string) => void;
}) {
  const [confirmingId, setConfirmingId] = useState<string>();
  if (!rows.length) return <p className="muted">还没有开场的故事。在探索页选择一位角色入戏吧。</p>;
  return (
    <div className="stack">
      {rows.map((row) => (
        <div key={row.id} className="space-y-2">
          <div className="flex items-center gap-2">
            <Link
              className="option flex min-w-0 flex-1 items-center gap-3"
              href={playUrl(row.id)}
              aria-current={row.id === activeId ? "page" : undefined}
            >
              {row.parent_session_id ? <GitBranch /> : <BookOpen />}
              <div className="min-w-0 flex-1">
                <strong>
                  {row.character_name} · {row.parent_session_id ? "平行分支" : "主线"}
                </strong>
                <p className="truncate">{row.title}</p>
                <small>
                  {new Date(row.updated_at).toLocaleString("zh-CN")} · 第 {row.turn_count} 轮{" "}
                  {row.chapter_completed && " · 已破冰"}
                </small>
              </div>
              {row.id === activeId && <Check />}
            </Link>
            {onDelete && (
              <button className="icon shrink-0 hover:text-rose-300" title="删除故事线"
                aria-label={"删除故事线 " + row.title}
                onClick={() => setConfirmingId(confirmingId === row.id ? undefined : row.id)}>
                <Trash2 size={16} />
              </button>
            )}
          </div>
          {onDelete && confirmingId === row.id && (
            <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-rose-400/30 bg-rose-500/10 px-3 py-2 text-xs text-rose-100">
              <span>确定删除「{row.title}」及其全部消息、手记和相册记录？独立分支将保留。</span>
              <div className="ml-auto flex gap-2">
                <button type="button" className="px-2 py-1 text-zinc-300" onClick={() => setConfirmingId(undefined)}>
                  取消
                </button>
                <button type="button" className="rounded-lg bg-rose-600 px-2.5 py-1 text-white hover:bg-rose-500!"
                  onClick={() => {
                    setConfirmingId(undefined);
                    onDelete(row.id);
                  }}>
                  确认删除
                </button>
              </div>
            </div>
          )}
        </div>
      ))}
    </div>
  );
}

export function safeImage(src: string) {
  const value = src.trim();
  if (/^\/api\/uploads\/(?:card_[a-f0-9]{32}\.png|photo_[a-f0-9]{32}\.(?:png|jpg|webp)|video_[a-f0-9]{32}\.mp4)$/.test(value))
    return (rawBase || basePath) + value;
  if (/^\/(char_|scene_)[a-z0-9_-]+\.webp$/.test(value)) return assetUrl(value);
  if (/^<svg[\s>]/i.test(value)) return "data:image/svg+xml;charset=utf-8," + encodeURIComponent(value);
  return /^(data:image\/|https?:\/\/)/i.test(value) ? value : undefined;
}
// Native img isolates untrusted SVG markup and supports card data URLs and browser blobs.
export function Picture({
  src,
  alt,
  className,
  fallback,
}: {
  src: string;
  alt: string;
  className?: string;
  fallback?: string;
}) {
  const [failed, setFailed] = useState("");
  if (failed === src && fallback && fallback !== src)
    return <Picture src={fallback} className={className} alt={alt} />;
  if (failed === src && !alt) return null;
  if (failed === src) return <span className="muted">图片暂不可用</span>;
  return (
    // eslint-disable-next-line @next/next/no-img-element
    <img
      className={className}
      alt={alt}
      src={src}
      referrerPolicy="no-referrer"
      onError={() => setFailed(src)}
    />
  );
}

export const illustrated = (c: Character) =>
  c.is_builtin &&
  [
    "char_luchenzhou", "char_xielin", "char_kael", "char_shenqichi", "char_peijinxue", "char_eve",
    "char_xusi", "char_linzhixia", "char_guhuaijin", "char_suwanyin", "char_xiewuwang", "char_baili",
  ].includes(c.id);
async function localCard(id: string, file?: File): Promise<Blob | undefined> {
  const db = await new Promise<IDBDatabase>((resolve, reject) => {
    const open = indexedDB.open("velvet-art", 1);
    open.onupgradeneeded = () => open.result.createObjectStore("portraits");
    open.onsuccess = () => resolve(open.result);
    open.onerror = () => reject(open.error);
  });
  try {
    return await new Promise<Blob | undefined>((resolve, reject) => {
      const tx = db.transaction("portraits", file ? "readwrite" : "readonly");
      const store = tx.objectStore("portraits");
      const request = file ? store.put(file, id) : store.get(id);
      tx.oncomplete = () => resolve(file ? undefined : request.result);
      tx.onabort = () => reject(tx.error);
    });
  } finally {
    db.close();
  }
}
export async function savePortrait(id: string, file: File) {
  await localCard(id, file);
}
export function Portrait({ character: c, className = "", animated = false }: {
  character: Character;
  className?: string;
  animated?: boolean;
}) {
  const [local, setLocal] = useState<{ id: string; url: string }>();
  const uploaded = c.avatar_url ? safeImage(c.avatar_url) : undefined;
  const source = safeImage(c.avatar_svg);
  const raw = c.avatar_svg.trim().startsWith("<svg");
  useEffect(() => {
    if (uploaded || !raw || !c.id.startsWith("card_")) return;
    let expired = false,
      url = "";
    localCard(c.id)
      .then((blob) => {
        if (blob && !expired) {
          url = URL.createObjectURL(blob);
          setLocal({ id: c.id, url });
        }
      })
      .catch(() => {});
    return () => {
      expired = true;
      if (url) URL.revokeObjectURL(url);
    };
  }, [c.id, raw, uploaded]);
  const image =
    uploaded || (local?.id === c.id ? local.url : illustrated(c) && raw ? assetUrl("/" + c.id + ".webp") : source);
  const video = animated && safeImage(c.cover_video_url || "");
  return (
    <>
      {image && <Picture className={className} alt={c.name} src={image} fallback={source} />}
      {video && (
        <video key={video} className={className} src={video} autoPlay muted loop playsInline aria-hidden
          style={{ opacity: 0, transition: "opacity 250ms, transform 250ms" }}
          onPlaying={(e) => { e.currentTarget.style.opacity = "1"; }}
          onError={(e) => { e.currentTarget.style.opacity = "0"; }} />
      )}
    </>
  );
}
