from __future__ import annotations

import json
from typing import Any

from app import config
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

    def save(self, rec: UserMemoryRecord, *, updated_at: str | None = None) -> None:
        now_iso = updated_at or clock.now_iso()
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

    def toggle_shortlist(self, user_id: str, listing_id: str) -> tuple[bool, UserMemoryRecord]:
        rec = self.get_or_create(user_id)
        if listing_id in rec.shortlist:
            rec.shortlist = [x for x in rec.shortlist if x != listing_id]
            added = False
        else:
            rec.shortlist.append(listing_id)
            added = True
        self.save(rec)
        return added, rec

    def clear_seen(self, user_id: str) -> UserMemoryRecord:
        rec = self.get_or_create(user_id)
        rec.seen_listing_ids = []
        rec.last_search_at = None
        self.save(rec)
        return rec

    def list_users(self) -> list[dict[str, Any]]:
        """Lists all known user profiles across memory, sessions, bookings, and outbox."""
        with self._db.read() as conn:
            uid_set: set[str] = {config.DEFAULT_USER_ID}
            for sql in (
                "SELECT user_id FROM user_memory",
                "SELECT DISTINCT user_id FROM sessions",
                "SELECT DISTINCT renter_id AS user_id FROM bookings",
                "SELECT DISTINCT renter_id AS user_id FROM outbox",
            ):
                for row in conn.execute(sql).fetchall():
                    if row["user_id"]:
                        uid_set.add(row["user_id"])

            mem_map = {
                r["user_id"]: r
                for r in conn.execute("SELECT * FROM user_memory").fetchall()
            }
            sess_counts = {
                r["user_id"]: int(r["cnt"])
                for r in conn.execute(
                    "SELECT user_id, COUNT(*) AS cnt FROM sessions GROUP BY user_id"
                ).fetchall()
            }
            book_counts = {
                r["renter_id"]: int(r["cnt"])
                for r in conn.execute(
                    "SELECT renter_id, COUNT(*) AS cnt FROM bookings GROUP BY renter_id"
                ).fetchall()
            }
            out_counts = {
                r["renter_id"]: int(r["cnt"])
                for r in conn.execute(
                    "SELECT renter_id, COUNT(*) AS cnt FROM outbox GROUP BY renter_id"
                ).fetchall()
            }

        users: list[dict[str, Any]] = []
        for uid in sorted(uid_set):
            row = mem_map.get(uid)
            if row:
                brief = SearchBrief.model_validate(json.loads(row["brief_json"]))
                brief.ensure_all_fields()
                statuses = [c.status for c in brief.criteria.values()]
                users.append(
                    {
                        "user_id": uid,
                        "brief_compact": brief.compact(),
                        "brief_version": brief.version,
                        "confirmed_count": statuses.count("confirmed"),
                        "inferred_count": statuses.count("inferred"),
                        "stale_count": statuses.count("stale"),
                        "conflicts_count": len(brief.conflicts),
                        "seen_count": len(json.loads(row["seen_listing_ids_json"])),
                        "shortlist_count": len(json.loads(row["shortlist_json"])),
                        "contacted_count": len(json.loads(row["contacted_ids_json"])),
                        "sessions_count": sess_counts.get(uid, 0),
                        "bookings_count": book_counts.get(uid, 0),
                        "outbox_count": out_counts.get(uid, 0),
                        "last_search_at": row["last_search_at"],
                        "updated_at": row["updated_at"],
                    }
                )
            else:
                users.append(
                    {
                        "user_id": uid,
                        "brief_compact": "empty",
                        "brief_version": 0,
                        "confirmed_count": 0,
                        "inferred_count": 0,
                        "stale_count": 0,
                        "conflicts_count": 0,
                        "seen_count": 0,
                        "shortlist_count": 0,
                        "contacted_count": 0,
                        "sessions_count": sess_counts.get(uid, 0),
                        "bookings_count": book_counts.get(uid, 0),
                        "outbox_count": out_counts.get(uid, 0),
                        "last_search_at": None,
                        "updated_at": None,
                    }
                )
        return users


brief_store = BriefStore()
