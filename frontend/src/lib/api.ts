import type {
  AdminOverview,
  WalletStatus,
  CheckinResponse,
  RedeemResponse,
  RedeemCodeRow,
  AdminRedeemListResponse,
  AdminUserRow,
  AdminSessionRow,
  AdminSessionDetail,
  AdminCharacterStat,
  AuthResponse,
  EmailCodeSent,
  TurnStatus,
  AuthState,
  Character,
  CharacterPatch,
  Profile,
  Persona,
  SessionRow,
  Session,
  SessionInfo,
  MemorySheet,
  ProactiveResponse,
  SessionPatch,
  Message,
  TurnResult,
  Moment,
  Phone,
  Suggestion,
  Settings,
  SettingsPatch,
  SettingsTestResponse,
  Health,
  TTSResponse,
} from "./types";

export type TTSContext = { session_id?: string; action_context?: string; mood?: string };

export const basePath = (process.env.NEXT_PUBLIC_BASE_PATH || "").replace(/\/+$/, "");
export const assetUrl = (path: string) => basePath + path;
const envBase = process.env.NEXT_PUBLIC_API_BASE_URL;
export const rawBase = (envBase ?? (process.env.NODE_ENV === "production" ? "" : "http://127.0.0.1:8000")).replace(
  /\/+$/,
  "",
);
export const apiOrigin = rawBase;
const base = (rawBase || basePath) + "/api";
const tokenKey = "velvet-auth-token";
let memoryToken: string | null | undefined;
export const authToken = {
  get(): string | null {
    if (memoryToken !== undefined) return memoryToken;
    try {
      return localStorage.getItem(tokenKey);
    } catch {
      return null;
    }
  },
  set(token: string | null) {
    try {
      if (token) localStorage.setItem(tokenKey, token);
      else localStorage.removeItem(tokenKey);
      memoryToken = undefined;
    } catch {
      // Keep the session usable in this tab when storage is blocked.
      memoryToken = token;
    }
  },
};

// Discard account-specific state, including open dialogs, when another tab switches accounts.
export function watchAccount() {
  function changed(event: StorageEvent) {
    if (event.key === tokenKey || event.key === null) location.reload();
  }
  function restored(event: PageTransitionEvent) {
    if (event.persisted) location.reload();
  }
  window.addEventListener("storage", changed);
  window.addEventListener("pageshow", restored);
  return () => {
    window.removeEventListener("storage", changed);
    window.removeEventListener("pageshow", restored);
  };
}

const sid = (id: string) => "/sessions/" + encodeURIComponent(id);

export function reason(e: unknown) {
  return e instanceof TypeError
    ? "无法连接服务，请检查后端是否运行。"
    : e instanceof Error
      ? e.message
      : "请求失败，请重试。";
}
export class ApiError extends Error {
  constructor(
    readonly status: number,
    message: string,
    readonly code?: string,
    readonly detail?: Record<string, unknown>,
  ) {
    super(message);
  }
}

export function walletDirty() {
  if (typeof window !== "undefined") window.dispatchEvent(new CustomEvent("velvet:wallet-dirty"));
}

const LOCALIZED_ERRORS: Record<string, string> = {
  "sessions record not found": "未找到该段故事记录，可能已被删除或无权访问。",
  "characters record not found": "未找到该角色档案，可能已被删除或未公开。",
  "personas record not found": "未找到该玩家角色卡。",
  "Upload not found": "未找到对应的媒体文件。",
};

function apiFailure(status: number, detail: unknown, session = false) {
  const data = detail && typeof detail === "object" && !Array.isArray(detail)
    ? detail as Record<string, unknown> : undefined;
  const code = typeof data?.code === "string" ? data.code : undefined;
  const fallback = "请求失败 " + status;
  const rawMessage = data ? String(data.message || fallback)
    : status === 409 && session ? "剧情已在其他窗口更新，请刷新后重试。"
    : Array.isArray(detail) ? detail.map((d) => d.loc.at(-1) + " · " + d.msg).join("，")
    : String(detail || fallback);
  const message = LOCALIZED_ERRORS[rawMessage] || rawMessage;
  if (typeof window !== "undefined") {
    if (code === "SAFETY_CRISIS_HELP") window.dispatchEvent(new CustomEvent("velvet:crisis-help", { detail }));
    else if (code === "GUEST_TRIAL_ENDED" || code === "GUEST_UPGRADE_REQUIRED")
      window.dispatchEvent(new CustomEvent("velvet:guest-upgrade", { detail: { code, message } }));
    else if (status === 402) window.dispatchEvent(new CustomEvent("velvet:insufficient", { detail: message }));
  }
  return new ApiError(status, message, code, data);
}

async function request(path: string, method = "GET", body?: object, signal?: AbortSignal) {
  const multipart = body instanceof FormData;
  const headers: Record<string, string> = {};
  if (body && !multipart) headers["Content-Type"] = "application/json";
  const token = authToken.get();
  if (token) headers.Authorization = "Bearer " + token;
  const r = await fetch(base + path, {
    method,
    signal,
    cache: "no-store",
    headers,
    body: multipart ? body : JSON.stringify(body),
  });
  if (!r.ok) {
    const { detail } = await r.json().catch(() => ({}));
    throw apiFailure(r.status, detail, path.startsWith("/sessions/"));
  }
  return r;
}
async function json<T>(path: string, method?: string, body?: object): Promise<T> {
  try {
    return await (await request(path, method, body)).json();
  } finally {
    if (method === "POST" && /\/(checkin|redeem|compile|consolidate|proactive-check|reroll|inspiration|video|cover-video|polaroid|what-if|credits)$/.test(path.split("?")[0]))
      walletDirty();
  }
}

export async function readTurn(
  stream: ReadableStream<Uint8Array>,
  append: (chunk: string) => void,
  onStatus?: (label: string) => void,
): Promise<TurnResult> {
  const reader = stream.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  try {
    while (true) {
      const { done, value } = await reader.read();
      buffer += decoder.decode(value, { stream: !done });
      const frames = buffer.split(/\r?\n\r?\n/);
      buffer = frames.pop()!;
      if (done && buffer.trim()) frames.push(buffer);
      for (const frame of frames) {
        const event = frame.match(/^event:\s*(\w+)/m)?.[1];
        const data = frame.match(/^data: *(.*)$/m)?.[1];
        if (!data) continue;
        const payload = JSON.parse(data);
        if (event === "chunk") append(payload.content);
        if (event === "status") onStatus?.((payload as TurnStatus).label);
        if (event === "done") return payload;
        if (event === "error")
          throw apiFailure(payload.status || 500, payload.detail, true);
      }
      if (done) throw new Error("回复中断，请核对记录后重试。");
    }
  } finally {
    await reader.cancel().catch(() => {});
  }
}

type Credentials = { username: string; password: string };
type Bookmarks = { character_ids: string[] };

function query(values: Record<string, string | number | boolean | undefined>) {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(values)) {
    if (value !== undefined && value !== "") params.set(key, String(value));
  }
  return params.toString();
}

async function postTurn(
  id: string,
  action: "messages" | "advance-scene",
  data: { content: string } | { choice?: string },
  append: (chunk: string) => void,
  signal: AbortSignal,
  onStatus?: (label: string) => void,
): Promise<TurnResult> {
  const stream = typeof ReadableStream !== "undefined";
  try {
    const r = await request(sid(id) + "/" + action, "POST", { ...data, stream }, signal);
    return await (stream && r.body ? readTurn(r.body, append, onStatus) : r.json());
  } finally {
    walletDirty();
  }
}

export const api = {
  wallet: () => json<WalletStatus>("/wallet"),
  walletCheckin: () => json<CheckinResponse>("/wallet/checkin", "POST"),
  walletRedeem: (code: string) => json<RedeemResponse>("/wallet/redeem", "POST", { code }),
  adminAdjustCredits: (id: string, body: { credits_delta: number; vip_days_delta: number; note: string }) =>
    json<AdminUserRow>("/admin/users/" + encodeURIComponent(id) + "/credits", "POST", body),
  adminRedeemCodes: (filters: { q?: string; status?: string } = {}) =>
    json<AdminRedeemListResponse>("/admin/redeem-codes?" + query(filters)),
  adminCreateRedeemCodes: (body: {
    batch_name: string; count: number; custom_code?: string; credits: number;
    vip_days: number; max_uses: number; expires_in_days?: number; prefix?: string;
  }) => json<{ created: RedeemCodeRow[] }>("/admin/redeem-codes", "POST", body),
  adminPatchRedeemCode: (code: string, is_active: boolean) =>
    json<RedeemCodeRow>("/admin/redeem-codes/" + encodeURIComponent(code), "PATCH", { is_active }),
  adminClearAlerts: (scope: "error" | "all" = "error") =>
    json<{ ok: boolean; deleted: number }>("/admin/alerts?scope=" + scope, "DELETE"),
  adminOverview: (days = 7) => json<AdminOverview>("/admin/overview?days=" + days),
  adminUsers: (filters: { q?: string; role?: string; sort?: string } = {}) =>
    json<AdminUserRow[]>("/admin/users?" + query(filters)),
  adminPatchUser: (id: string, patch: Partial<Pick<AdminUserRow, "role" | "is_disabled" | "email_verified">>) =>
    json<AdminUserRow>("/admin/users/" + encodeURIComponent(id), "PATCH", patch),
  adminSessions: (filters: {
    user_id?: string; character_id?: string; stage?: string | number; limitless?: boolean;
    q?: string; limit?: number; offset?: number;
  } = {}) => json<{ total: number; items: AdminSessionRow[] }>("/admin/sessions?" + query(filters)),
  adminSessionDetail: (id: string) => json<AdminSessionDetail>("/admin" + sid(id)),
  adminCharacterStats: () => json<AdminCharacterStat[]>("/admin/characters/stats"),
  adminPatchCharacter: (id: string, is_public: boolean) =>
    json<AdminCharacterStat>("/admin/characters/" + encodeURIComponent(id), "PATCH", { is_public }),
  authMe: () => json<AuthState>("/auth/me"),
  async guestLogin() {
    const res = await json<AuthResponse>("/auth/guest", "POST", {});
    authToken.set(res.token);
    return res;
  },
  updateProfile: (patch: { display_name?: string; current_password?: string; new_password?: string }) =>
    json<AuthResponse["user"]>("/auth/profile", "PATCH", patch),
  sendEmailCode: (email: string) => json<EmailCodeSent>("/auth/email/send-code", "POST", { email }),
  async verifyEmailCode(email: string, code: string, display_name?: string) {
    const res = await json<AuthResponse>("/auth/email/verify-login", "POST", { email, code, display_name });
    authToken.set(res.token);
    return res;
  },
  async register(data: Credentials & { display_name?: string; email?: string }) {
    const res = await json<AuthResponse>("/auth/register", "POST", data);
    authToken.set(res.token);
    return res;
  },
  async login(data: Credentials) {
    const res = await json<AuthResponse>("/auth/login", "POST", data);
    authToken.set(res.token);
    return res;
  },
  async logout() {
    try {
      await json("/auth/logout", "POST", {});
    } finally {
      authToken.set(null);
    }
  },
  bookmarks: () => json<Bookmarks>("/bookmarks"),
  addBookmark: (cid: string) => json<Bookmarks>("/bookmarks/" + encodeURIComponent(cid), "PUT", {}),
  removeBookmark: (cid: string) => json<Bookmarks>("/bookmarks/" + encodeURIComponent(cid), "DELETE"),

  health: () => json<Health>("/health"),
  async tts(text: string, characterId: string, signal?: AbortSignal, context?: TTSContext): Promise<TTSResponse> {
    try {
      const session_id = context?.session_id ?? window.location.pathname.match(/\/play\/(session_[a-f0-9]+)\/?$/)?.[1];
      const r = await request("/tts", "POST", {
        text,
        character_id: characterId,
        session_id,
        action_context: context?.action_context || undefined,
        mood: context?.mood || undefined,
      }, signal);
      if (r.status !== 204) return await r.json();
    } catch (e) {
      const unavailable = e instanceof ApiError && (e.status === 404 || e.status === 503);
      if (signal?.aborted || (!unavailable && !(e instanceof TypeError))) throw e;
    } finally {
      walletDirty();
    }
    return { provider: "browser", audio_url: null, voice_direction: null };
  },
  settings: () => json<Settings>("/settings"),
  testSettings: (patch: SettingsPatch & { target?: "primary" | "public" | "limitless" }) =>
    json<SettingsTestResponse>("/settings/test", "POST", patch),
  save: (patch: SettingsPatch) => json<Settings>("/settings", "POST", patch),
  characters: () => json<Character[]>("/characters"),
  previewCharacter: (cid: string) => json<Profile>("/characters/" + encodeURIComponent(cid)),
  patchCharacter: (cid: string, patch: CharacterPatch) =>
    json<Profile>("/characters/" + encodeURIComponent(cid), "PATCH", patch),
  uploadCharacterAvatar: (cid: string, file: File) => {
    const data = new FormData();
    data.append("file", file);
    return json<Profile>("/characters/" + encodeURIComponent(cid) + "/avatar", "POST", data);
  },
  deleteCharacter: (cid: string) => json<{ ok: boolean }>("/characters/" + encodeURIComponent(cid), "DELETE"),
  deleteSession: (id: string) => json<{ ok: boolean }>(sid(id), "DELETE"),
  rewindMessage: (id: string, mid: string) =>
    json<Session>(sid(id) + "/messages/" + encodeURIComponent(mid), "DELETE"),
  profile: (cid: string, id: string) =>
    json<Profile>("/characters/" + encodeURIComponent(cid) + "?session_id=" + encodeURIComponent(id)),
  compile: (data: { hook: string; name?: string; category?: string }) =>
    json<Profile>("/characters/compile", "POST", data),
  importCard: (file: File) => {
    const data = new FormData();
    data.append("file", file);
    return json<Profile>("/characters/import", "POST", data);
  },
  personas: () => json<Persona[]>("/personas"),
  createPersona: (data: Omit<Persona, "id" | "created_at">) => json<Persona>("/personas", "POST", data),
  sessions: (cid?: string) =>
    json<SessionRow[]>("/sessions" + (cid ? "?character_id=" + encodeURIComponent(cid) : "")),
  create: (character_id: string, persona_id?: string) =>
    json<Session>("/sessions", "POST", { character_id, persona_id }),
  session: (id: string) => json<Session>(sid(id)),
  patch: (id: string, data: SessionPatch) => json<Session>(sid(id), "PATCH", data),
  saveMemory: (id: string, memory_sheet: MemorySheet) =>
    json<Session>(sid(id) + "/memory", "PATCH", { memory_sheet }),
  consolidateMemory: (id: string) => json<Session>(sid(id) + "/memory/consolidate", "POST"),
  proactiveCheck: (id: string, simulate_minutes = 0, reason_hint?: string) =>
    json<ProactiveResponse>(sid(id) + "/proactive-check", "POST", { simulate_minutes, reason_hint }),
  turn(
    id: string,
    content: string,
    append: (chunk: string) => void,
    signal: AbortSignal,
    onStatus?: (label: string) => void,
  ): Promise<TurnResult> {
    return postTurn(id, "messages", { content }, append, signal, onStatus);
  },
  advanceScene(
    id: string,
    choice: string | undefined,
    append: (chunk: string) => void,
    signal: AbortSignal,
    onStatus?: (label: string) => void,
  ): Promise<TurnResult> {
    return postTurn(id, "advance-scene", { choice }, append, signal, onStatus);
  },
  change: (id: string, mid: string, patch?: { active_index: number } | { edited_content: string }) =>
    json<{ message: Message; session: SessionInfo }>(
      sid(id) + "/messages/" + encodeURIComponent(mid) + (patch ? "" : "/reroll"),
      patch ? "PATCH" : "POST",
      patch,
    ),
  inspire: (id: string, refresh = false) =>
    json<{ suggestions: Suggestion[] }>(sid(id) + "/inspiration" + (refresh ? "?refresh=true" : ""), "POST"),
  phone: (id: string) => json<Phone>(sid(id) + "/phone"),
  animateMoment: (id: string, mid: string, custom_note?: string) =>
    json<Moment>(sid(id) + "/moments/" + encodeURIComponent(mid) + "/video", "POST", { custom_note }),
  createVideoMoment: (id: string, custom_note?: string) =>
    json<Moment>(sid(id) + "/video", "POST", { custom_note }),
  getMoment: (id: string, mid: string) =>
    json<{ moment: Moment; active_video_url: string | null }>(sid(id) + "/moments/" + encodeURIComponent(mid)),
  generateCoverVideo: (cid: string) =>
    json<Profile>("/characters/" + encodeURIComponent(cid) + "/cover-video", "POST", {}),
  snap: (id: string) => json<Moment>(sid(id) + "/polaroid", "POST", {}),
  branch: (id: string, premise: string, upto_message_id?: string) =>
    json<Session>(sid(id) + "/what-if", "POST", { premise, upto_message_id }),
};
// Only migrate cards visible to the account that initiated the sync.
export async function syncLegacyBookmarks(cards?: Character[], saved?: string[]) {
  let legacy: unknown;
  try {
    legacy = JSON.parse(localStorage.getItem("velvet-marks") || "null");
  } catch {}
  if (!Array.isArray(legacy)) return saved ?? [];

  const token = authToken.get();
  const ids = new Set(legacy);
  const visible = cards ?? (await api.characters());
  let marks = saved ?? (await api.bookmarks()).character_ids;
  for (const { id } of visible) {
    if (authToken.get() !== token) return marks;
    if (ids.has(id) && !marks.includes(id)) marks = (await api.addBookmark(id)).character_ids;
  }
  try {
    if (authToken.get() === token) localStorage.removeItem("velvet-marks");
  } catch {}
  return marks;
}

export const playUrl = (id: string) => "/play/" + encodeURIComponent(id);
