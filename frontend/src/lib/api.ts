import type {
  AuthResponse,
  AuthState,
  Character,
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

export const rawBase = (process.env.NEXT_PUBLIC_API_BASE_URL || "http://127.0.0.1:8000").replace(
  /\/+$/,
  "",
);
export const apiOrigin = rawBase;
const base = rawBase + "/api";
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
  ) {
    super(message);
  }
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
    throw new ApiError(
      r.status,
      r.status === 409 && path.startsWith("/sessions/")
        ? "剧情已在其他窗口更新，请刷新后重试。"
        : Array.isArray(detail)
          ? detail.map((d) => d.loc.at(-1) + " · " + d.msg).join("，")
          : detail || "请求失败 " + r.status,
    );
  }
  return r;
}
async function json<T>(path: string, method?: string, body?: object): Promise<T> {
  return (await request(path, method, body)).json();
}

export async function readTurn(
  stream: ReadableStream<Uint8Array>,
  append: (chunk: string) => void,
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
        if (event === "done") return payload;
        if (event === "error")
          throw new Error(payload.status === 409 ? "剧情已更新，请核对记录后重试。" : payload.detail);
      }
      if (done) throw new Error("回复中断，请核对记录后重试。");
    }
  } finally {
    await reader.cancel().catch(() => {});
  }
}

type Credentials = { username: string; password: string };
type Bookmarks = { character_ids: string[] };

export const api = {
  authMe: () => json<AuthState>("/auth/me"),
  async register(data: Credentials & { display_name?: string }) {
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
  async tts(text: string, characterId: string, signal?: AbortSignal): Promise<TTSResponse> {
    try {
      const r = await request("/tts", "POST", { text, character_id: characterId }, signal);
      if (r.status !== 204) return r.json();
    } catch (e) {
      const unavailable = e instanceof ApiError && (e.status === 404 || e.status === 503);
      if (signal?.aborted || (!unavailable && !(e instanceof TypeError))) throw e;
    }
    return { provider: "browser", audio_url: null };
  },
  settings: () => json<Settings>("/settings"),
  testSettings: (patch: SettingsPatch & { target?: "primary" | "limitless" }) =>
    json<SettingsTestResponse>("/settings/test", "POST", patch),
  save: (patch: SettingsPatch) => json<Settings>("/settings", "POST", patch),
  characters: () => json<Character[]>("/characters"),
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
  async turn(
    id: string,
    content: string,
    append: (chunk: string) => void,
    signal: AbortSignal,
  ): Promise<TurnResult> {
    const stream = typeof ReadableStream !== "undefined";
    const r = await request(sid(id) + "/messages", "POST", { content, stream }, signal);
    return stream && r.body ? readTurn(r.body, append) : r.json();
  },
  change: (id: string, mid: string, patch?: { active_index: number } | { edited_content: string }) =>
    json<{ message: Message; session: SessionInfo }>(
      sid(id) + "/messages/" + encodeURIComponent(mid) + (patch ? "" : "/reroll"),
      patch ? "PATCH" : "POST",
      patch,
    ),
  inspire: (id: string) => json<{ suggestions: Suggestion[] }>(sid(id) + "/inspiration", "POST"),
  phone: (id: string) => json<Phone>(sid(id) + "/phone"),
  snap: (id: string) => json<Moment>(sid(id) + "/polaroid", "POST", {}),
  branch: (id: string, premise: string) => json<Session>(sid(id) + "/what-if", "POST", { premise }),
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
