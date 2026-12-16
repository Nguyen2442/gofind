from __future__ import annotations

import json
import uuid
from typing import Any

from pydantic import BaseModel, Field

from app.clock import clock
from app.db import Database, db as default_db


class SessionState(BaseModel):
    session_id: str
    user_id: str
    turn_count: int = 0
    stage: str = "explore"  # explore | shortlist | contact | negotiate | deposit
    last_results: list[str] = Field(default_factory=list)
    focus_listing_id: str | None = None
    pending_question: dict[str, Any] | None = None
    current_plan_id: str | None = None
    last_draft_template: str | None = None
    last_draft_listing_id: str | None = None
    recent_turns: list[dict[str, str]] = Field(default_factory=list)  # max 2 pairs, <= 120c


class SessionStore:
    def __init__(self, database: Database | None = None) -> None:
        self._db = database or default_db

    def create(self, user_id: str, session_id: str | None = None) -> SessionState:
        sid = session_id or f"sess_{uuid.uuid4().hex[:8]}"
        now_iso = clock.now_iso()
        st = SessionState(session_id=sid, user_id=user_id)
        with self._db.transaction() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO sessions(id, user_id, state_json, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (sid, user_id, st.model_dump_json(), now_iso, now_iso),
            )
        return st

    def get_or_create(self, session_id: str | None, user_id: str) -> SessionState:
        if session_id:
            with self._db.read() as conn:
                row = conn.execute(
                    "SELECT state_json FROM sessions WHERE id = ?", (session_id,)
                ).fetchone()
            if row:
                return SessionState.model_validate(json.loads(row["state_json"]))
        return self.create(user_id=user_id, session_id=session_id)

    def save(self, state: SessionState) -> None:
        # Enforce strict micro-window cap on recent_turns (at most 2 pairs = 4 entries, 120 chars each)
        trimmed = []
        for t in state.recent_turns[-4:]:
            trimmed.append({"role": t["role"], "text": str(t["text"])[:120]})
        state.recent_turns = trimmed
        now_iso = clock.now_iso()
        with self._db.transaction() as conn:
            conn.execute(
                "INSERT INTO sessions(id, user_id, state_json, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?) "
                "ON CONFLICT(id) DO UPDATE SET state_json=excluded.state_json, updated_at=excluded.updated_at",
                (state.session_id, state.user_id, state.model_dump_json(), now_iso, now_iso),
            )

    def append_message(
        self,
        *,
        session_id: str,
        turn: int,
        role: str,
        text_redacted: str,
        payload: dict[str, Any] | None = None,
    ) -> None:
        mid = f"m_{uuid.uuid4().hex[:10]}"
        with self._db.transaction() as conn:
            conn.execute(
                "INSERT INTO messages(id, session_id, turn, role, text_redacted, payload_json, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    mid,
                    session_id,
                    turn,
                    role,
                    text_redacted,
                    json.dumps(payload or {}, ensure_ascii=False, default=str),
                    clock.now_iso(),
                ),
            )

    def list_messages(self, session_id: str) -> list[dict[str, Any]]:
        with self._db.read() as conn:
            rows = conn.execute(
                "SELECT * FROM messages WHERE session_id = ? ORDER BY created_at ASC, rowid ASC",
                (session_id,),
            ).fetchall()
        return [
            {
                "id": r["id"],
                "turn": r["turn"],
                "role": r["role"],
                "text": r["text_redacted"],
                "payload": json.loads(r["payload_json"]),
                "created_at": r["created_at"],
            }
            for r in rows
        ]


session_store = SessionStore()
