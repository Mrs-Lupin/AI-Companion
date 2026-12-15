export interface User {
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
}
export type TTSResponse =
  | { provider: "doubao-seed-tts-2.0"; audio_url: string }
  | { provider: "browser"; audio_url: null };

export interface SettingsTestResponse {
  ok: boolean;
  latency_ms: number;
  model: string;
  preview: string;
  error: string | null;
}
export interface Settings {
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
}
export type SettingsPatch = Partial<
  Omit<Settings, `has_${string}` | `masked_${string}`> & {
    api_key: string;
    clear_api_key: boolean;
    limitless_api_key: string;
    clear_limitless_api_key: boolean;
    image_api_key: string;
  }
>;
export interface Character {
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
}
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
  turn_count: number;
  created_at: string;
  updated_at: string;
}
export type SessionPatch = Partial<
  Pick<SessionRow, "limitless_mode" | "scene_play_mode" | "persona_id" | "pinned_memories">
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
