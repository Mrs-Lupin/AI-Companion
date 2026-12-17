"""Small SQLite repository. JSON columns are decoded at the boundary."""
import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from uuid import uuid4

from . import config
from .seed_data import BUILTINS, PERSONAS

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
 id TEXT PRIMARY KEY, username TEXT NOT NULL UNIQUE COLLATE NOCASE, display_name TEXT NOT NULL,
 password_hash TEXT NOT NULL, role TEXT NOT NULL DEFAULT 'user' CHECK(role IN ('admin','user')),
 email TEXT, email_verified INTEGER DEFAULT 0, is_disabled INTEGER DEFAULT 0, is_guest INTEGER DEFAULT 0,
 last_active_at TEXT, credits INTEGER NOT NULL DEFAULT 80, vip_expires_at TEXT, last_checkin_date TEXT,
 created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS credit_ledger (
 id TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
 delta INTEGER NOT NULL, balance_after INTEGER NOT NULL, kind TEXT NOT NULL,
 note TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_credit_ledger_user ON credit_ledger(user_id, created_at DESC);
CREATE TABLE IF NOT EXISTS redeem_codes (
 code TEXT PRIMARY KEY COLLATE NOCASE, batch_name TEXT NOT NULL DEFAULT '',
 credits INTEGER NOT NULL DEFAULT 0, vip_days INTEGER NOT NULL DEFAULT 0,
 max_uses INTEGER NOT NULL DEFAULT 1, used_count INTEGER NOT NULL DEFAULT 0,
 expires_at TEXT, is_active INTEGER NOT NULL DEFAULT 1,
 created_by TEXT REFERENCES users(id) ON DELETE SET NULL, created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_redeem_codes_created ON redeem_codes(created_at DESC);
CREATE TABLE IF NOT EXISTS redeem_uses (
 code TEXT NOT NULL COLLATE NOCASE REFERENCES redeem_codes(code) ON DELETE CASCADE,
 user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
 redeemed_at TEXT NOT NULL, PRIMARY KEY(code,user_id)
);
CREATE INDEX IF NOT EXISTS idx_redeemed_at ON redeem_uses(redeemed_at);
CREATE TABLE IF NOT EXISTS telemetry_events (
 id TEXT PRIMARY KEY, created_at TEXT NOT NULL,
 user_id TEXT REFERENCES users(id) ON DELETE SET NULL, session_id TEXT, character_id TEXT,
 kind TEXT NOT NULL, provider_host TEXT NOT NULL, model TEXT NOT NULL, status TEXT NOT NULL,
 ttft_ms INTEGER DEFAULT 0, latency_ms INTEGER DEFAULT 0,
 prompt_tokens INTEGER DEFAULT 0, completion_tokens INTEGER DEFAULT 0,
 limitless_mode INTEGER DEFAULT 0, error_detail TEXT
);
CREATE INDEX IF NOT EXISTS idx_telemetry_created ON telemetry_events(created_at DESC);
CREATE INDEX IF NOT EXISTS idx_telemetry_user ON telemetry_events(user_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_telemetry_session ON telemetry_events(session_id, created_at);
CREATE TABLE IF NOT EXISTS email_codes (
 id TEXT PRIMARY KEY, email TEXT NOT NULL COLLATE NOCASE, code_hash TEXT NOT NULL, code_preview TEXT,
 purpose TEXT NOT NULL DEFAULT 'login', attempts INTEGER DEFAULT 0, expires_at TEXT NOT NULL,
 used_at TEXT, created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_email_codes_lookup ON email_codes(email, created_at DESC);
CREATE TABLE IF NOT EXISTS auth_sessions (
 token_hash TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
 expires_at TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_auth_sessions_user ON auth_sessions(user_id);
CREATE TABLE IF NOT EXISTS characters (
 owner_user_id TEXT REFERENCES users(id), is_public INTEGER DEFAULT 0, avatar_url TEXT,
 cover_video_url TEXT, cover_video_status TEXT, cover_video_task_id TEXT, cover_video_error TEXT,
 id TEXT PRIMARY KEY, name TEXT NOT NULL, title TEXT, tagline TEXT, category TEXT,
 tags_json TEXT, avatar_svg TEXT, scene_bg_css TEXT, synopsis TEXT, chapter_goal TEXT,
 chapter_clue TEXT, personality TEXT, first_message TEXT, mes_example TEXT, visual_anchor TEXT,
 initial_affection INTEGER, initial_trust INTEGER, initial_tension INTEGER,
 initial_mood TEXT, initial_location TEXT, initial_outfit TEXT, stage_secrets_json TEXT, scene_chapters_json TEXT,
 phone_templates_json TEXT, chapter1_diary_template TEXT, chapter2_teaser TEXT,
 hot_score TEXT, is_builtin INTEGER DEFAULT 0, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS user_bookmarks (
 user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
 character_id TEXT NOT NULL REFERENCES characters(id) ON DELETE CASCADE,
 created_at TEXT NOT NULL, PRIMARY KEY (user_id, character_id)
);
CREATE TABLE IF NOT EXISTS lorebook_entries (
 id TEXT PRIMARY KEY, character_id TEXT NOT NULL REFERENCES characters(id),
 title TEXT, category TEXT, keywords_json TEXT, content TEXT, demo_reaction TEXT,
 min_affection INTEGER DEFAULT -20, is_secret_flag INTEGER DEFAULT 1, priority INTEGER DEFAULT 10
);
CREATE INDEX IF NOT EXISTS lore_character ON lorebook_entries(character_id, priority DESC);
CREATE TABLE IF NOT EXISTS personas (
 user_id TEXT REFERENCES users(id),
 id TEXT PRIMARY KEY, name TEXT, title TEXT, gender TEXT, appearance_tags TEXT,
 background_story TEXT, is_default INTEGER DEFAULT 0, created_at TEXT
);
CREATE TABLE IF NOT EXISTS sessions (
 user_id TEXT REFERENCES users(id),
 id TEXT PRIMARY KEY, character_id TEXT NOT NULL REFERENCES characters(id),
 persona_id TEXT NOT NULL REFERENCES personas(id), title TEXT, parent_session_id TEXT REFERENCES sessions(id),
 what_if_premise TEXT, limitless_mode INTEGER DEFAULT 0, scene_play_mode INTEGER DEFAULT 0,
 affection INTEGER, trust INTEGER, tension INTEGER, current_mood TEXT, current_location TEXT,
 character_outfit TEXT, pinned_memories_json TEXT, rolling_summary TEXT,
 triggered_lore_ids_json TEXT, chapter_completed INTEGER DEFAULT 0, active_bg_url TEXT, active_video_url TEXT,
 memory_sheet_json TEXT, memory_updated_turn INTEGER DEFAULT 0, last_user_active_at TEXT,
 last_proactive_at TEXT, proactive_count_since_reply INTEGER DEFAULT 0,
 scene_index INTEGER DEFAULT 0, scene_turn_count INTEGER DEFAULT 0,
 turn_count INTEGER DEFAULT 0, created_at TEXT, updated_at TEXT
);
CREATE INDEX IF NOT EXISTS recent_sessions ON sessions(updated_at DESC);
CREATE TABLE IF NOT EXISTS memory_chunks (
 id TEXT PRIMARY KEY, session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
 start_seq INTEGER NOT NULL, end_seq INTEGER NOT NULL, summary_text TEXT NOT NULL,
 keywords_text TEXT NOT NULL, embedding_json TEXT, created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_memory_chunks_session ON memory_chunks(session_id, end_seq);
CREATE TABLE IF NOT EXISTS lore_embeddings (
 lore_id TEXT NOT NULL REFERENCES lorebook_entries(id) ON DELETE CASCADE,
 model TEXT NOT NULL, text_hash TEXT NOT NULL, embedding_json TEXT NOT NULL,
 PRIMARY KEY (lore_id, model)
);
CREATE TABLE IF NOT EXISTS messages (
 id TEXT PRIMARY KEY, session_id TEXT NOT NULL REFERENCES sessions(id), seq INTEGER NOT NULL,
 role TEXT CHECK(role IN ('user','assistant','system_event')), variants_json TEXT NOT NULL,
 active_index INTEGER DEFAULT 0, created_at TEXT, UNIQUE(session_id,seq)
);
CREATE TABLE IF NOT EXISTS diaries (
 id TEXT PRIMARY KEY, session_id TEXT NOT NULL REFERENCES sessions(id),
 character_id TEXT REFERENCES characters(id), title TEXT, content TEXT, affection_snapshot INTEGER,
 milestone_tag TEXT, created_at TEXT, UNIQUE(session_id,milestone_tag)
);
CREATE TABLE IF NOT EXISTS moments (
 id TEXT PRIMARY KEY, session_id TEXT NOT NULL REFERENCES sessions(id),
 character_id TEXT REFERENCES characters(id), image_url TEXT, polaroid_note TEXT,
 video_url TEXT, video_status TEXT, video_task_id TEXT, video_error TEXT,
 location_stamp TEXT, prompt_used TEXT, is_finale INTEGER DEFAULT 0, created_at TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS one_finale ON moments(session_id) WHERE is_finale=1;
CREATE INDEX IF NOT EXISTS session_album ON moments(session_id,created_at);
"""
JSON_FIELDS = {"tags", "stage_secrets", "scene_chapters", "phone_templates", "keywords", "pinned_memories",
               "triggered_lore_ids", "variants", "memory_sheet"}
FLAGS = {"is_builtin", "is_public", "is_secret_flag", "is_default", "limitless_mode", "scene_play_mode",
         "chapter_completed", "is_finale", "email_verified", "is_disabled", "is_active", "is_guest"}


def now():
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def uid(prefix):
    return prefix + "_" + uuid4().hex


@contextmanager
def connect(write=False):
    path = config.db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=10)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA busy_timeout=5000")
        conn.execute("PRAGMA synchronous=NORMAL")
        conn.execute("PRAGMA temp_store=MEMORY")
        conn.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        yield conn
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    finally:
        conn.close()


def decode(row):
    return {key.removesuffix("_json"): json.loads(value) if key.endswith("_json") and value is not None
            else bool(value) if key in FLAGS else value for key, value in dict(row).items()}


def encode(data):
    return {k + "_json" if k in JSON_FIELDS else k:
            json.dumps(v, ensure_ascii=False) if k in JSON_FIELDS else v for k, v in data.items()}


# Table and column identifiers always come from internal code, never from card fields.
def insert(conn, table, data):
    values = encode(data)
    conn.execute(f"INSERT INTO {table} ({','.join(values)}) VALUES ({','.join('?' for _ in values)})",
                 tuple(values.values()))


def update(conn, table, row_id, data):
    values = encode(data)
    assignments = ",".join(f"{k}=?" for k in values)
    conn.execute(f"UPDATE {table} SET {assignments} WHERE id=?", (*values.values(), row_id))


def get(conn, table, row_id):
    row = conn.execute(f"SELECT * FROM {table} WHERE id=?", (row_id,)).fetchone()
    return decode(row) if row else None


def query(conn, sql, *params):
    return [decode(row) for row in conn.execute(sql, params)]


def lores(conn, cid):
    return query(conn, "SELECT * FROM lorebook_entries WHERE character_id=? ORDER BY priority DESC,rowid", cid)


def messages(conn, sid):
    return query(conn, "SELECT * FROM messages WHERE session_id=? ORDER BY seq", sid)


def add_character(conn, character, entries):
    insert(conn, "characters", dict(character, created_at=now()))
    for entry in entries:
        insert(conn, "lorebook_entries", entry)


def _migrate(conn):
    # Indexes on new columns must be created after upgrading pre-account tables.
    for table, additions in {
        "users": {"email": "TEXT", "email_verified": "INTEGER DEFAULT 0",
                  "is_disabled": "INTEGER DEFAULT 0", "is_guest": "INTEGER DEFAULT 0", "last_active_at": "TEXT",
                  "credits": "INTEGER DEFAULT 80", "vip_expires_at": "TEXT", "last_checkin_date": "TEXT"},
        "characters": {"scene_chapters_json": "TEXT", "owner_user_id": "TEXT REFERENCES users(id)", "is_public": "INTEGER DEFAULT 0",
                       "avatar_url": "TEXT", "cover_video_url": "TEXT", "cover_video_status": "TEXT",
                       "cover_video_task_id": "TEXT", "cover_video_error": "TEXT"},
        "moments": {"video_url": "TEXT", "video_status": "TEXT", "video_task_id": "TEXT", "video_error": "TEXT"},
        "personas": {"user_id": "TEXT REFERENCES users(id)"},
        "sessions": {"scene_index": "INTEGER DEFAULT 0", "scene_turn_count": "INTEGER DEFAULT 0",
                     "active_video_url": "TEXT", "user_id": "TEXT REFERENCES users(id)", "memory_sheet_json": "TEXT",
                     "memory_updated_turn": "INTEGER DEFAULT 0", "last_user_active_at": "TEXT",
                     "last_proactive_at": "TEXT", "proactive_count_since_reply": "INTEGER DEFAULT 0"},
    }.items():
        columns = {row["name"] for row in conn.execute(f"PRAGMA table_info({table})")}
        for name, definition in additions.items():
            if name not in columns:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {definition}")
    conn.execute("UPDATE sessions SET scene_play_mode=0 WHERE scene_play_mode IS NOT 0")
    conn.execute("UPDATE sessions SET scene_index=0 WHERE scene_index IS NULL")
    conn.execute("UPDATE sessions SET scene_turn_count=0 WHERE scene_turn_count IS NULL")
    conn.execute("UPDATE users SET credits=80 WHERE credits IS NULL")
    conn.execute("""UPDATE sessions SET memory_sheet_json=
                    '{"user_profile":[],"key_events":[],"items_and_places":[],"open_threads":[]}'
                    WHERE memory_sheet_json IS NULL""")
    conn.execute("""CREATE UNIQUE INDEX IF NOT EXISTS idx_users_email ON users(LOWER(email))
                    WHERE email IS NOT NULL AND email != ''""")
    conn.execute("DROP INDEX IF EXISTS default_persona")
    conn.execute("""CREATE UNIQUE INDEX IF NOT EXISTS user_default_persona
                    ON personas(COALESCE(user_id, ''), is_default) WHERE is_default=1""")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_sessions_user ON sessions(user_id, updated_at DESC)")
    conn.execute("UPDATE characters SET is_public=1 WHERE is_builtin=1 AND is_public IS NOT 1")


def init_db():
    from .main import clear_inspiration_cache
    from .services import safety_service
    clear_inspiration_cache()
    safety_service.reset_rate_limits()
    with connect() as conn:
        conn.executescript(SCHEMA)
        conn.execute("BEGIN IMMEDIATE")
        _migrate(conn)
        for character, entries in BUILTINS:
            if not conn.execute("SELECT 1 FROM characters WHERE id=?", (character["id"],)).fetchone():
                add_character(conn, dict(character, is_public=True), entries)
                continue
            stages = json.dumps(character["stage_secrets"], ensure_ascii=False)
            scenes = json.dumps(character["scene_chapters"], ensure_ascii=False)
            conn.execute("""UPDATE characters SET stage_secrets_json=?, scene_chapters_json=?
                            WHERE id=? AND is_builtin=1 AND (stage_secrets_json IS NOT ? OR scene_chapters_json IS NOT ?)""",
                         (stages, scenes, character["id"], stages, scenes))
            for entry in entries:
                if not conn.execute("SELECT 1 FROM lorebook_entries WHERE id=?", (entry["id"],)).fetchone():
                    insert(conn, "lorebook_entries", entry)
        if not conn.execute("SELECT 1 FROM personas LIMIT 1").fetchone():
            for persona in PERSONAS:
                insert(conn, "personas", dict(persona, created_at=now()))
