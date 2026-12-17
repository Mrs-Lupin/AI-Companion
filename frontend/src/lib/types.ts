export interface EmailCodeSent {
  ok: boolean;
  delivery: "smtp" | "local_preview";
  expires_in: number;
  dev_code: string | null;
}
export interface TurnStatus {
  label: string;
}
export interface User {
  credits: number;
  vip_expires_at: string | null;
  is_vip: boolean;
  checked_in_today: boolean;
  email: string | null;
  email_verified: boolean;
  is_disabled: boolean;
  is_guest?: boolean;
  last_active_at: string | null;
  id: string;
  username: string;
  display_name: string;
  role: "admin" | "user";
  created_at: string;
}
export interface AuthState {
  authenticated: boolean;
  user: User | null;
  has_any_users: boolean;
}
export interface AuthResponse {
  token: string;
  user: User;
}
export interface Health {
  ok: boolean;
  live_llm_configured: boolean;
  live_image_configured: boolean;
  live_video_configured: boolean;
}
export type TTSResponse =
  | { provider: "doubao-seed-tts-2.0" | "tavern-speech-2.8-turbo"; audio_url: string; voice_direction?: string | null }
  | { provider: "browser"; audio_url: null; voice_direction?: null };

export interface SettingsTestResponse {
  ok: boolean;
  latency_ms: number;
  model: string;
  preview: string;
  error: string | null;
}
export interface Settings {
  network_mode: "auto" | "intranet" | "public";
  active_network_profile: "intranet" | "public";
  has_public_api_key: boolean;
  masked_public_api_key: string;
  public_base_url: string;
  public_rp_model: string;
  public_limitless_model: string;
  public_utility_model: string;
  public_image_model: string;
  public_video_model: string;
  smtp_host: string;
  smtp_port: number;
  smtp_user: string;
  smtp_from: string;
  has_smtp_password: boolean;
  masked_smtp_password: string;
  smtp_configured: boolean;
  has_api_key: boolean;
  masked_api_key: string;
  has_limitless_api_key: boolean;
  masked_limitless_api_key: string;
  limitless_base_url: string;
  embedding_model: string;
  has_image_api_key: boolean;
  masked_image_api_key: string;
  base_url: string;
  rp_standard_model: string;
  rp_limitless_model: string;
  utility_fast_model: string;
  image_base_url: string;
  image_model: string;
  video_model: string;
  video_audio: boolean;
}
export type SettingsPatch = Partial<
  Omit<Settings, "smtp_configured" | "active_network_profile" | `has_${string}` | `masked_${string}`> & {
    smtp_password: string;
    api_key: string;
    clear_api_key: boolean;
    public_api_key: string;
    clear_public_api_key: boolean;
    limitless_api_key: string;
    clear_limitless_api_key: boolean;
    image_api_key: string;
  }
>;
type VideoStatus = "running" | "failed" | "ready" | null;
export interface SceneChapter {
  index: number;
  title: string;
  location: string;
  goal: string;
  transition_options: string[];
}
export interface Character {
  scene_chapters?: SceneChapter[];
  cover_video_url?: string | null;
  cover_video_status?: VideoStatus;
  cover_video_error?: string | null;
  id: string;
  name: string;
  title: string;
  tagline: string;
  category: string;
  tags: string[];
  avatar_svg: string;
  avatar_url?: string | null;
  is_owner?: boolean;
  scene_bg_css: string;
  synopsis: string;
  chapter_goal: string;
  chapter_clue: string;
  visual_anchor: string;
  initial_affection: number;
  initial_trust: number;
  initial_tension: number;
  initial_mood: string;
  initial_location: string;
  initial_outfit: string;
  hot_score: string;
  is_builtin: boolean;
  created_at: string;
  lorebook_count: number;
  secret_count: number;
}
export interface Clue {
  id: string;
  title: string;
}
export interface Lore extends Clue {
  category: string;
  is_unlocked: boolean;
  is_secret_flag: boolean;
  min_affection: number;
  content?: string;
}
export interface Profile extends Character {
  first_message: string;
  lorebook: Lore[];
  compiled_live?: boolean;
}
export type CharacterPatch = Partial<
  Pick<Profile, "name" | "title" | "category" | "tags" | "tagline" | "synopsis" | "first_message">
>;
export interface Persona {
  id: string;
  name: string;
  title: string;
  gender: string;
  appearance_tags: string;
  background_story: string;
  is_default: boolean;
  created_at: string;
}
export interface SessionRow {
  scene_index?: number;
  scene_turn_count?: number;
  current_scene_title?: string;
  current_scene_goal?: string;
  next_scene_title?: string | null;
  next_scene_location?: string | null;
  transition_options?: string[];
  id: string;
  character_id: string;
  character_name: string;
  persona_id: string;
  title: string;
  parent_session_id: string | null;
  what_if_premise: string | null;
  limitless_mode: boolean;
  scene_play_mode: boolean;
  affection: number;
  trust: number;
  tension: number;
  current_mood: string;
  current_location: string;
  character_outfit: string;
  pinned_memories: string[];
  rolling_summary: string;
  triggered_lore_ids: string[];
  chapter_completed: boolean;
  active_bg_url: string | null;
  active_video_url: string | null;
  turn_count: number;
  created_at: string;
  updated_at: string;
}
export type SessionPatch = Partial<
  Pick<SessionRow, "active_video_url" | "limitless_mode" | "scene_play_mode" | "persona_id" | "pinned_memories">
>;
export interface MemorySheet {
  user_profile: string[];
  key_events: string[];
  items_and_places: string[];
  open_threads: string[];
}
export interface ProactiveResponse {
  triggered: boolean;
  reason: string;
  elapsed_label: string;
  message: Message | null;
  session: SessionInfo;
}
export interface SessionInfo extends SessionRow {
  memory_sheet: MemorySheet;
  memory_chunks_count: number;
  memory_updated_turn: number;
  proactive_count_since_reply: number;
  last_user_active_at: string | null;
  last_proactive_at: string | null;
  stage_label: string;
  stage: number;
  unlocked_secret_count: number;
}
export interface Variant {
  edited?: boolean;
  content: string;
  model_used: string;
  triggered_lores: Clue[];
  choices: string[];
  state_delta: Record<string, unknown> | null;
  created_at: string;
}
export interface Message {
  id: string;
  session_id: string;
  seq: number;
  role: "user" | "assistant" | "system_event";
  variants: Variant[];
  active_index: number;
  created_at: string;
}
interface Reward {
  id: string;
  session_id: string;
  character_id: string;
  created_at: string;
}
export interface Diary extends Reward {
  title: string;
  content: string;
  affection_snapshot: number;
  milestone_tag: string;
}
export interface Moment extends Reward {
  video_url?: string | null;
  video_status?: VideoStatus;
  video_error?: string | null;
  image_url: string;
  polaroid_note: string;
  location_stamp: string;
  prompt_used: string;
  is_finale: boolean;
}
export interface Session extends SessionInfo {
  messages: Message[];
  unlocked_lores: (Clue & { content: string; category: string })[];
  diaries: Diary[];
  moments: Moment[];
}
export interface TurnResult {
  user_message: Message;
  assistant_message: Message;
  session: SessionInfo;
  newly_triggered_lores: Clue[];
  chapter_just_completed: boolean;
  new_diary: Diary | null;
  new_polaroid: Moment | null;
}
export interface Phone {
  battery: number;
  time: string;
  stage_label: string;
  unsent_drafts: string[];
  secret_notes: string[];
  search_history: string[];
  recent_chats: { name: string; content: string; time: string }[];
}
export interface Suggestion {
  style: string;
  content: string;
}
export const active = (m: Message) => m.variants[m.active_index];

export interface TelemetryEvent {
  id: string;
  created_at: string;
  user_id: string | null;
  session_id: string | null;
  character_id: string | null;
  kind: string;
  provider_host: string;
  model: string;
  status: "ok" | "offline" | "error" | "refusal_failover" | "refusal_blocked" | "cache_hit" | "safety_blocked";
  ttft_ms: number;
  latency_ms: number;
  prompt_tokens: number;
  completion_tokens: number;
  limitless_mode: boolean;
  error_detail: string | null;
}
export interface AdminOverview {
  kpis: {
    total_credits_balance: number;
    vip_users: number;
    redeemed_codes_window: number;
    safety_blocks_window: number;
    total_users: number;
    disabled_users: number;
    active_users_24h: number;
    active_users_window: number;
    total_sessions: number;
    total_turns: number;
    avg_turns_per_session: number;
    proactive_messages_sent: number;
    total_diaries: number;
    total_polaroids: number;
    calls_window: number;
    avg_ttft_ms: number;
    refusal_count_window: number;
    failover_count_window: number;
    error_count_window: number;
    total_tokens_window: number;
  };
  billing: { provider: string; budget_limit: number; budget_used: number; budget_remaining: number } | null;
  stage_funnel: { stage: number; label: string; count: number; percentage: number }[];
  retention: { day: number; eligible: number; retained: number; rate: number }[];
  daily_series: {
    date: string; messages: number; active_users: number; calls: number; tokens: number;
    refusals: number; errors: number;
  }[];
  models: {
    kind: string; provider_host: string; model: string; calls: number; ok_calls: number; ok_rate: number;
    avg_ttft_ms: number; avg_latency_ms: number; prompt_tokens: number; completion_tokens: number;
    total_tokens: number; refusals: number; failovers: number; errors: number;
    refusal_rate: number; failover_rate: number;
  }[];
  recent_alerts: (TelemetryEvent & {
    username: string | null; display_name: string | null; character_name: string | null;
  })[];
  pending_email_codes: {email: string; code_preview: string; expires_at: string; created_at: string}[];
}
export interface AdminUserRow extends User {
  last_checkin_date: string | null;
  session_count: number;
  total_turns: number;
  message_count: number;
  diary_count: number;
  polaroid_count: number;
  custom_character_count: number;
  bookmark_count: number;
  favorite_character_name: string | null;
}
export interface AdminSessionRow extends Pick<SessionRow,
  "id" | "character_id" | "character_name" | "title" | "parent_session_id" | "what_if_premise" |
  "limitless_mode" | "affection" | "trust" | "tension" | "triggered_lore_ids" | "turn_count" | "updated_at"> {
  user_id: string | null;
  username: string | null;
  display_name: string | null;
  email: string | null;
  stage: number;
  message_count: number;
  matched_excerpt: string | null;
}
export interface AdminSessionDetail {
  session: SessionInfo & { user_id: string | null };
  owner: User | null;
  character: Profile;
  persona: Persona;
  messages: Message[];
  memory_chunks: {
    id: string; start_seq: number; end_seq: number; summary_text: string; keywords_text: string; created_at: string;
  }[];
  diaries: Diary[];
  moments: Moment[];
  telemetry: TelemetryEvent[];
}
export interface AdminCharacterStat {
  id: string; name: string; title: string; is_builtin: boolean; is_public: boolean; owner_user_id: string | null;
  session_count: number; unique_users: number; total_turns: number; avg_turns: number; bookmark_count: number;
  assistant_messages: number; rerolled_messages: number; extra_swipes: number; reroll_rate: number;
  stage1_sessions: number; stage2_sessions: number; stage1_rate: number; stage2_rate: number;
  lore_stats: (Clue & {category: string; is_secret_flag: boolean; unlocked_count: number; unlock_rate: number})[];
}

export interface CrisisHotline {
  name: string;
  phone: string;
}
export interface LedgerEntry {
  id: string;
  user_id: string;
  delta: number;
  balance_after: number;
  kind: string;
  note: string;
  created_at: string;
}
export interface WalletStatus extends Pick<User, "credits" | "is_vip" | "vip_expires_at" | "checked_in_today"> {
  daily_reward: number;
  pricing: Record<string, number>;
  ledger: LedgerEntry[];
}
export interface CheckinResponse {
  reward: number;
  wallet: WalletStatus;
}
export interface RedeemResponse {
  code: string;
  credits_added: number;
  vip_days_added: number;
  wallet: WalletStatus;
}
export interface RedeemCodeRow {
  code: string;
  batch_name: string;
  credits: number;
  vip_days: number;
  max_uses: number;
  used_count: number;
  expires_at: string | null;
  is_active: boolean;
  created_by: string | null;
  created_at: string;
}
export interface AdminRedeemListResponse {
  summary: { total_codes: number; active_codes: number; total_redemptions: number; total_credits_redeemed: number };
  items: RedeemCodeRow[];
}
