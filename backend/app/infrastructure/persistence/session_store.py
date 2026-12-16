from __future__ import annotations

import json
import uuid
from typing import Any

from app.domain.models.session import SessionState
from app.infrastructure.clock import clock
from app.infrastructure.persistence.db import Database, db as default_db


class SessionStore:
    """SQLite persistence adapter for short-term per-session state & redacted messages."""

    def __init__(self, database: Database | None = None) -> None:
        self._db = database or default_db

    def create(
        self,
        user_id: str,
        session_id: str | None = None,
        *,
        created_at: str | None = None,
    ) -> SessionState:
        sid = session_id or f"sess_{uuid.uuid4().hex[:8]}"
        now_iso = created_at or clock.now_iso()
        st = SessionState(session_id=sid, user_id=user_id)
        with self._db.transaction() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO sessions(id, user_id, state_json, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (sid, user_id, st.model_dump_json(), now_iso, now_iso),
            )
        return st

    def get(self, session_id: str) -> dict[str, Any] | None:
        with self._db.read() as conn:
            row = conn.execute(
                "SELECT id, user_id, state_json, created_at, updated_at FROM sessions WHERE id = ?",
                (session_id,),
            ).fetchone()
        if not row:
            return None
        st = SessionState.model_validate(json.loads(row["state_json"]))
        return {
            "session_id": row["id"],
            "user_id": row["user_id"],
            "state": st,
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    def get_or_create(self, session_id: str | None, user_id: str) -> SessionState:
        if session_id:
            with self._db.read() as conn:
                row = conn.execute(
                    "SELECT state_json FROM sessions WHERE id = ?", (session_id,)
                ).fetchone()
            if row:
                return SessionState.model_validate(json.loads(row["state_json"]))
        return self.create(user_id=user_id, session_id=session_id)

    def save(self, state: SessionState, *, updated_at: str | None = None) -> None:
        trimmed = []
        for t in state.recent_turns[-4:]:
            trimmed.append({"role": t["role"], "text": str(t["text"])[:120]})
        state.recent_turns = trimmed
        now_iso = updated_at or clock.now_iso()
        with self._db.transaction() as conn:
            conn.execute(
                "INSERT INTO sessions(id, user_id, state_json, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?) "
                "ON CONFLICT(id) DO UPDATE SET state_json=excluded.state_json, updated_at=excluded.updated_at",
                (state.session_id, state.user_id, state.model_dump_json(), now_iso, now_iso),
            )

    def delete(self, session_id: str) -> bool:
        with self._db.transaction() as conn:
            cur = conn.execute("DELETE FROM sessions WHERE id = ?", (session_id,))
            return cur.rowcount > 0

    def list_sessions(
        self, *, user_id: str | None = None, limit: int = 50
    ) -> list[dict[str, Any]]:
        with self._db.read() as conn:
            if user_id:
                rows = conn.execute(
                    """
                    SELECT s.id, s.user_id, s.state_json, s.created_at, s.updated_at,
                           COUNT(m.id) AS message_count
                    FROM sessions s
                    LEFT JOIN messages m ON m.session_id = s.id
                    WHERE s.user_id = ?
                    GROUP BY s.id
                    ORDER BY s.updated_at DESC, s.created_at DESC
                    LIMIT ?
                    """,
                    (user_id, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT s.id, s.user_id, s.state_json, s.created_at, s.updated_at,
                           COUNT(m.id) AS message_count
                    FROM sessions s
                    LEFT JOIN messages m ON m.session_id = s.id
                    GROUP BY s.id
                    ORDER BY s.updated_at DESC, s.created_at DESC
                    LIMIT ?
                    """,
                    (limit,),
                ).fetchall()

            out: list[dict[str, Any]] = []
            for r in rows:
                st = SessionState.model_validate(json.loads(r["state_json"]))
                first_user = conn.execute(
                    "SELECT text_redacted FROM messages WHERE session_id = ? AND role = 'user' "
                    "ORDER BY created_at ASC, rowid ASC LIMIT 1",
                    (r["id"],),
                ).fetchone()
                last_msg = conn.execute(
                    "SELECT role, text_redacted, created_at FROM messages WHERE session_id = ? "
                    "ORDER BY created_at DESC, rowid DESC LIMIT 1",
                    (r["id"],),
                ).fetchone()
                out.append(
                    {
                        "session_id": r["id"],
                        "user_id": r["user_id"],
                        "turn_count": st.turn_count,
                        "stage": st.stage,
                        "focus_listing_id": st.focus_listing_id,
                        "last_results": st.last_results,
                        "message_count": int(r["message_count"] or 0),
                        "first_user_text": first_user["text_redacted"] if first_user else None,
                        "last_message_role": last_msg["role"] if last_msg else None,
                        "last_message_text": last_msg["text_redacted"] if last_msg else None,
                        "created_at": r["created_at"],
                        "updated_at": r["updated_at"],
                    }
                )
        return out

    def append_message(
        self,
        *,
        session_id: str,
        turn: int,
        role: str,
        text_redacted: str,
        payload: dict[str, Any] | None = None,
        created_at: str | None = None,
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
                    created_at or clock.now_iso(),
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
                "session_id": r["session_id"],
                "turn": r["turn"],
                "role": r["role"],
                "text": r["text_redacted"],
                "payload": json.loads(r["payload_json"]) if r["payload_json"] else {},
                "created_at": r["created_at"],
            }
            for r in rows
        ]


session_store = SessionStore()
