from __future__ import annotations

import json

from app.domain.models.brief import SearchBrief, UserMemoryRecord
from app.infrastructure.clock import clock
from app.infrastructure.persistence.db import Database, db as default_db


class BriefStore:
    """SQLite persistence adapter for durable user long-term memory (survives New Session)."""

    def __init__(self, database: Database | None = None) -> None:
        self._db = database or default_db

    def get_or_create(self, user_id: str) -> UserMemoryRecord:
        with self._db.read() as conn:
            row = conn.execute(
                "SELECT * FROM user_memory WHERE user_id = ?", (user_id,)
            ).fetchone()
        if row:
            brief = SearchBrief.model_validate(json.loads(row["brief_json"]))
            brief.ensure_all_fields()
            return UserMemoryRecord(
                user_id=user_id,
                brief=brief,
                shortlist=json.loads(row["shortlist_json"]),
                seen_listing_ids=json.loads(row["seen_listing_ids_json"]),
                contacted_ids=json.loads(row["contacted_ids_json"]),
                last_search_at=row["last_search_at"],
            )
        now_iso = clock.now_iso()
        brief = SearchBrief(user_id=user_id, updated_at=now_iso)
        brief.ensure_all_fields()
        rec = UserMemoryRecord(user_id=user_id, brief=brief)
        self.save(rec)
        return rec

    def save(self, rec: UserMemoryRecord) -> None:
        now_iso = clock.now_iso()
        rec.brief.updated_at = now_iso
        with self._db.transaction() as conn:
            conn.execute(
                """
                INSERT INTO user_memory(
                    user_id, brief_json, version, shortlist_json,
                    seen_listing_ids_json, contacted_ids_json, last_search_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(user_id) DO UPDATE SET
                    brief_json=excluded.brief_json,
                    version=excluded.version,
                    shortlist_json=excluded.shortlist_json,
                    seen_listing_ids_json=excluded.seen_listing_ids_json,
                    contacted_ids_json=excluded.contacted_ids_json,
                    last_search_at=excluded.last_search_at,
                    updated_at=excluded.updated_at
                """,
                (
                    rec.user_id,
                    rec.brief.model_dump_json(),
                    rec.brief.version,
                    json.dumps(rec.shortlist, ensure_ascii=False),
                    json.dumps(rec.seen_listing_ids, ensure_ascii=False),
                    json.dumps(rec.contacted_ids, ensure_ascii=False),
                    rec.last_search_at,
                    now_iso,
                ),
            )

    def clear_brief(self, user_id: str) -> UserMemoryRecord:
        now_iso = clock.now_iso()
        brief = SearchBrief(user_id=user_id, updated_at=now_iso)
        brief.ensure_all_fields()
        rec = UserMemoryRecord(user_id=user_id, brief=brief)
        self.save(rec)
        return rec


brief_store = BriefStore()
