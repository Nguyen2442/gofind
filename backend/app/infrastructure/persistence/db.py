from __future__ import annotations

import json
import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

from app import config
from app.infrastructure.clock import clock

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS places (
    id           TEXT PRIMARY KEY,
    name         TEXT NOT NULL,
    aliases_json TEXT NOT NULL,
    lat          REAL NOT NULL,
    lng          REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS listings (
    id                   TEXT PRIMARY KEY,
    title                TEXT NOT NULL,
    area                 TEXT NOT NULL,
    area_norm            TEXT NOT NULL,
    address_hint         TEXT NOT NULL DEFAULT '',
    lat                  REAL NOT NULL,
    lng                  REAL NOT NULL,
    price_vnd            INTEGER NOT NULL,
    price_updated_at     TEXT NOT NULL,
    bedrooms             INTEGER NOT NULL,
    size_m2              REAL NOT NULL,
    pet_policy           TEXT NOT NULL CHECK (pet_policy IN ('none','cat_ok','dog_ok','all_ok','unknown')),
    description_raw      TEXT NOT NULL DEFAULT '',
    owner_id             TEXT NOT NULL,
    owner_name           TEXT NOT NULL,
    owner_phone_raw      TEXT NOT NULL,
    viewing_slots_json   TEXT NOT NULL,
    posted_at            TEXT NOT NULL,
    status               TEXT NOT NULL CHECK (status IN ('active','inactive','rented')),
    dup_cluster_id       TEXT,
    is_canonical         INTEGER NOT NULL DEFAULT 1,
    injection_suspected  INTEGER NOT NULL DEFAULT 0,
    injection_signals    TEXT NOT NULL DEFAULT '[]',
    pet_hint             TEXT,
    raw_json             TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_listings_filter
    ON listings(status, area_norm, price_vnd, bedrooms, pet_policy);
CREATE INDEX IF NOT EXISTS idx_listings_cluster
    ON listings(dup_cluster_id);
CREATE INDEX IF NOT EXISTS idx_listings_posted
    ON listings(posted_at DESC);

CREATE TABLE IF NOT EXISTS user_memory (
    user_id               TEXT PRIMARY KEY,
    brief_json            TEXT NOT NULL,
    version               INTEGER NOT NULL DEFAULT 1,
    shortlist_json        TEXT NOT NULL DEFAULT '[]',
    seen_listing_ids_json TEXT NOT NULL DEFAULT '[]',
    contacted_ids_json    TEXT NOT NULL DEFAULT '[]',
    last_search_at        TEXT,
    updated_at            TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sessions (
    id             TEXT PRIMARY KEY,
    user_id        TEXT NOT NULL,
    state_json     TEXT NOT NULL,
    created_at     TEXT NOT NULL,
    updated_at     TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS messages (
    id             TEXT PRIMARY KEY,
    session_id     TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    turn           INTEGER NOT NULL,
    role           TEXT NOT NULL CHECK (role IN ('user','assistant','system')),
    text_redacted  TEXT NOT NULL,
    payload_json   TEXT NOT NULL DEFAULT '{}',
    created_at     TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_messages_session ON messages(session_id, turn, created_at);

CREATE TABLE IF NOT EXISTS plans (
    plan_id         TEXT PRIMARY KEY,
    task_id         TEXT NOT NULL,
    session_id      TEXT NOT NULL,
    brief_version   INTEGER NOT NULL,
    status          TEXT NOT NULL CHECK (status IN ('running','waiting_user','done','failed','degraded','budget_stopped')),
    plan_json       TEXT NOT NULL,
    replan_log_json TEXT NOT NULL DEFAULT '[]',
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL,
    duration_ms     INTEGER NOT NULL DEFAULT 0
);

CREATE INDEX IF NOT EXISTS idx_plans_task ON plans(task_id, created_at DESC);

CREATE TABLE IF NOT EXISTS subtasks (
    plan_id        TEXT NOT NULL REFERENCES plans(plan_id) ON DELETE CASCADE,
    id             TEXT NOT NULL,
    status         TEXT NOT NULL CHECK (status IN ('pending','running','done','failed','skipped','waiting_user','blocked_budget')),
    tokens_used    INTEGER NOT NULL DEFAULT 0,
    token_budget   INTEGER NOT NULL DEFAULT 0,
    output_json    TEXT,
    error_text     TEXT,
    started_at     TEXT,
    finished_at    TEXT,
    PRIMARY KEY (plan_id, id)
);

CREATE TABLE IF NOT EXISTS pending_actions (
    id                    TEXT PRIMARY KEY,
    session_id            TEXT NOT NULL,
    plan_id               TEXT,
    subtask_id            TEXT,
    task_id               TEXT NOT NULL,
    user_id               TEXT NOT NULL,
    action_type           TEXT NOT NULL CHECK (action_type IN ('book_viewing','send_owner_message')),
    risk_tier             TEXT NOT NULL DEFAULT 'T2',
    params_json           TEXT NOT NULL,
    params_hash           TEXT NOT NULL,
    token_hash            TEXT NOT NULL,
    status                TEXT NOT NULL CHECK (status IN ('pending','used','superseded','cancelled','expired')),
    supersedes_action_id  TEXT,
    linked_action_id      TEXT,
    draft_template        TEXT,
    expires_at            TEXT NOT NULL,
    created_at            TEXT NOT NULL,
    used_at               TEXT
);

CREATE INDEX IF NOT EXISTS idx_actions_session ON pending_actions(session_id, status);

CREATE TABLE IF NOT EXISTS bookings (
    id             TEXT PRIMARY KEY,
    listing_id     TEXT NOT NULL,
    slot           TEXT NOT NULL,
    renter_id      TEXT NOT NULL,
    action_id      TEXT NOT NULL UNIQUE,
    created_at     TEXT NOT NULL,
    UNIQUE(listing_id, slot)
);

CREATE TABLE IF NOT EXISTS outbox (
    id             TEXT PRIMARY KEY,
    listing_id     TEXT NOT NULL,
    owner_id       TEXT NOT NULL,
    renter_id      TEXT NOT NULL,
    message_text   TEXT NOT NULL,
    action_id      TEXT NOT NULL UNIQUE,
    sent_at        TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS audit_log (
    id                 TEXT PRIMARY KEY,
    at                 TEXT NOT NULL,
    user_id            TEXT NOT NULL,
    role               TEXT NOT NULL,
    task_id            TEXT NOT NULL,
    action_id          TEXT NOT NULL,
    action_type        TEXT NOT NULL,
    risk_tier          TEXT NOT NULL,
    params_masked_json TEXT NOT NULL,
    params_hash        TEXT NOT NULL,
    result_status      TEXT NOT NULL CHECK (result_status IN ('executed','rejected','blocked_t3')),
    result_detail      TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS llm_calls (
    call_id             TEXT PRIMARY KEY,
    run_id              TEXT NOT NULL,
    task_id             TEXT NOT NULL,
    session_id          TEXT,
    turn                INTEGER NOT NULL DEFAULT 0,
    agent               TEXT NOT NULL,
    subtask_id          TEXT,
    purpose             TEXT NOT NULL,
    model               TEXT NOT NULL,
    provider_host       TEXT NOT NULL,
    input_tokens        INTEGER NOT NULL,
    cached_input_tokens INTEGER NOT NULL DEFAULT 0,
    output_tokens       INTEGER NOT NULL,
    usage_source        TEXT NOT NULL CHECK (usage_source IN ('provider','estimated','mock')),
    retry_of            TEXT,
    latency_ms          INTEGER NOT NULL,
    prompt_chars        INTEGER NOT NULL DEFAULT 0,
    context_items       INTEGER NOT NULL DEFAULT 0,
    created_at          TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_llm_calls_run_task ON llm_calls(run_id, task_id, created_at);

CREATE TABLE IF NOT EXISTS runtime_state (
    key            TEXT PRIMARY KEY,
    value_json     TEXT NOT NULL
);
"""


class Database:
    """Thread-safe SQLite WAL manager supporting atomic BEGIN IMMEDIATE transactions."""

    def __init__(self, db_path: Path | None = None) -> None:
        self._db_path = db_path or config.DB_PATH
        self._write_lock = threading.RLock()

    @property
    def db_path(self) -> Path:
        return self._db_path

    def set_path(self, db_path: Path) -> None:
        self._db_path = db_path

    def connect(self) -> sqlite3.Connection:
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(
            str(self._db_path),
            timeout=10.0,
            isolation_level=None,  # explicit transaction control
            check_same_thread=False,
        )
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode = WAL;")
        conn.execute("PRAGMA synchronous = NORMAL;")
        conn.execute("PRAGMA foreign_keys = ON;")
        conn.execute("PRAGMA busy_timeout = 5000;")
        conn.execute("PRAGMA temp_store = MEMORY;")
        return conn

    @contextmanager
    def read(self) -> Iterator[sqlite3.Connection]:
        conn = self.connect()
        try:
            yield conn
        finally:
            conn.close()

    @contextmanager
    def transaction(self, immediate: bool = False) -> Iterator[sqlite3.Connection]:
        with self._write_lock:
            conn = self.connect()
            try:
                conn.execute("BEGIN IMMEDIATE;" if immediate else "BEGIN;")
                yield conn
                conn.execute("COMMIT;")
            except Exception:
                try:
                    conn.execute("ROLLBACK;")
                except Exception:
                    pass
                raise
            finally:
                conn.close()

    def init_schema(self) -> None:
        with self._write_lock:
            conn = self.connect()
            try:
                conn.executescript(SCHEMA_SQL)
                self._ensure_defaults(conn)
            finally:
                conn.close()

    def _ensure_defaults(self, conn: sqlite3.Connection) -> None:
        today_str = clock.now().strftime("%Y-%m-%d")
        defaults = {
            "clock_override": None,
            "active_task_id": "T1",
            "active_role": {"role": config.DEFAULT_ROLE, "user_id": config.DEFAULT_USER_ID},
            "active_run_id": f"{today_str}-01",
        }
        for k, v in defaults.items():
            conn.execute(
                "INSERT OR IGNORE INTO runtime_state(key, value_json) VALUES (?, ?)",
                (k, json.dumps(v, ensure_ascii=False)),
            )
        # Restore persisted clock override if any
        row = conn.execute(
            "SELECT value_json FROM runtime_state WHERE key = 'clock_override'"
        ).fetchone()
        if row:
            val = json.loads(row["value_json"])
            clock.set_override(val)

    def get_state(self, key: str, default: Any = None) -> Any:
        with self.read() as conn:
            row = conn.execute(
                "SELECT value_json FROM runtime_state WHERE key = ?", (key,)
            ).fetchone()
            if not row:
                return default
            return json.loads(row["value_json"])

    def set_state(self, key: str, value: Any) -> None:
        with self.transaction() as conn:
            conn.execute(
                "INSERT INTO runtime_state(key, value_json) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value_json = excluded.value_json",
                (key, json.dumps(value, ensure_ascii=False)),
            )


db = Database()
