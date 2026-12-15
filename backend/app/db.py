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
 created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS auth_sessions (
 token_hash TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
 expires_at TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_auth_sessions_user ON auth_sessions(user_id);
CREATE TABLE IF NOT EXISTS characters (
 owner_user_id TEXT REFERENCES users(id), is_public INTEGER DEFAULT 0, avatar_url TEXT,
 id TEXT PRIMARY KEY, name TEXT NOT NULL, title TEXT, tagline TEXT, category TEXT,
 tags_json TEXT, avatar_svg TEXT, scene_bg_css TEXT, synopsis TEXT, chapter_goal TEXT,
 chapter_clue TEXT, personality TEXT, first_message TEXT, mes_example TEXT, visual_anchor TEXT,
 initial_affection INTEGER, initial_trust INTEGER, initial_tension INTEGER,
 initial_mood TEXT, initial_location TEXT, initial_outfit TEXT, stage_secrets_json TEXT,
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
 triggered_lore_ids_json TEXT, chapter_completed INTEGER DEFAULT 0, active_bg_url TEXT,
 memory_sheet_json TEXT, memory_updated_turn INTEGER DEFAULT 0, last_user_active_at TEXT,
 last_proactive_at TEXT, proactive_count_since_reply INTEGER DEFAULT 0,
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
 location_stamp TEXT, prompt_used TEXT, is_finale INTEGER DEFAULT 0, created_at TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS one_finale ON moments(session_id) WHERE is_finale=1;
CREATE INDEX IF NOT EXISTS session_album ON moments(session_id,created_at);
"""
JSON_FIELDS = {"tags", "stage_secrets", "phone_templates", "keywords", "pinned_memories",
               "triggered_lore_ids", "variants", "memory_sheet"}
FLAGS = {"is_builtin", "is_public", "is_secret_flag", "is_default", "limitless_mode", "scene_play_mode",
         "chapter_completed", "is_finale"}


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
        "characters": {"owner_user_id": "TEXT REFERENCES users(id)", "is_public": "INTEGER DEFAULT 0",
                       "avatar_url": "TEXT"},
        "personas": {"user_id": "TEXT REFERENCES users(id)"},
        "sessions": {"user_id": "TEXT REFERENCES users(id)", "memory_sheet_json": "TEXT",
                     "memory_updated_turn": "INTEGER DEFAULT 0", "last_user_active_at": "TEXT",
                     "last_proactive_at": "TEXT", "proactive_count_since_reply": "INTEGER DEFAULT 0"},
    }.items():
        columns = {row["name"] for row in conn.execute(f"PRAGMA table_info({table})")}
        for name, definition in additions.items():
            if name not in columns:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {definition}")
    conn.execute("""UPDATE sessions SET memory_sheet_json=
                    '{"user_profile":[],"key_events":[],"items_and_places":[],"open_threads":[]}'
                    WHERE memory_sheet_json IS NULL""")
    conn.execute("DROP INDEX IF EXISTS default_persona")
    conn.execute("""CREATE UNIQUE INDEX IF NOT EXISTS user_default_persona
                    ON personas(COALESCE(user_id, ''), is_default) WHERE is_default=1""")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_sessions_user ON sessions(user_id, updated_at DESC)")
    conn.execute("UPDATE characters SET is_public=1 WHERE is_builtin=1 AND is_public IS NOT 1")


def init_db():
    with connect() as conn:
        conn.executescript(SCHEMA)
        conn.execute("BEGIN IMMEDIATE")
        _migrate(conn)
        if not conn.execute("SELECT 1 FROM characters LIMIT 1").fetchone():
            for character, entries in BUILTINS:
                add_character(conn, dict(character, is_public=True), entries)
        if not conn.execute("SELECT 1 FROM personas LIMIT 1").fetchone():
            for persona in PERSONAS:
                insert(conn, "personas", dict(persona, created_at=now()))
