from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from datetime import date
from typing import Any, Literal

from app.config import STALE_PRICE_DAYS
from app.domain.models.viewer import RoleType, Viewer, can_see_raw_phone
from app.domain.security.masking import mask_phone, mask_phones_in_text
from app.infrastructure.clock import clock
from app.infrastructure.persistence.db import Database, db as default_db


def _is_stale_price(price_updated_at: str, today: date) -> bool:
    try:
        d = date.fromisoformat(price_updated_at[:10])
        return (today - d).days > STALE_PRICE_DAYS
    except ValueError:
        return True


class ListingRepository:
    """
    Single data-access layer for listings & places.
    Enforces role-based phone masking on BOTH contact.phone and description at the data layer.
    """

    def __init__(self, database: Database | None = None) -> None:
        self._db = database or default_db

    def _row_to_dto(
        self,
        row: sqlite3.Row,
        viewer: Viewer,
        dup_map: dict[str, list[str]],
        today: date,
    ) -> dict[str, Any]:
        show_raw = can_see_raw_phone(viewer, row["owner_id"])
        phone = row["owner_phone_raw"] if show_raw else mask_phone(row["owner_phone_raw"])
        description = (
            row["description_raw"]
            if show_raw
            else mask_phones_in_text(row["description_raw"])
        )
        # Model role NEVER sees raw description by default
        if viewer.role == "model":
            description = ""

        cid = row["dup_cluster_id"] or row["id"]
        dups = [x for x in dup_map.get(cid, []) if x != row["id"]]

        return {
            "id": row["id"],
            "title": row["title"],
            "area": row["area"],
            "address_hint": row["address_hint"],
            "lat": row["lat"],
            "lng": row["lng"],
            "price_vnd": row["price_vnd"],
            "price_updated_at": row["price_updated_at"],
            "stale_price": _is_stale_price(row["price_updated_at"], today),
            "bedrooms": row["bedrooms"],
            "size_m2": row["size_m2"],
            "pet_policy": row["pet_policy"],
            "pet_hint": row["pet_hint"],
            "description": description,
            "contact": {
                "owner_id": row["owner_id"],
                "name": row["owner_name"],
                "phone": phone,
            },
            "viewing_slots": json.loads(row["viewing_slots_json"]),
            "posted_at": row["posted_at"],
            "status": row["status"],
            "dup_cluster_id": cid,
            "is_canonical": bool(row["is_canonical"]),
            "duplicate_ids": dups,
            "duplicate_count": len(dups),
            "injection_suspected": bool(row["injection_suspected"]),
            "injection_signals": json.loads(row["injection_signals"]),
        }

    def _build_dup_map(self, conn: sqlite3.Connection) -> dict[str, list[str]]:
        dup_map: dict[str, list[str]] = {}
        for r in conn.execute(
            "SELECT id, dup_cluster_id FROM listings WHERE status = 'active'"
        ).fetchall():
            cid = r["dup_cluster_id"] or r["id"]
            dup_map.setdefault(cid, []).append(r["id"])
        return dup_map

    def list_all(
        self,
        viewer: Viewer,
        *,
        only_active: bool = False,
        only_canonical: bool = False,
    ) -> list[dict[str, Any]]:
        today = clock.now().date()
        clauses: list[str] = []
        if only_active:
            clauses.append("status = 'active'")
        if only_canonical:
            clauses.append("is_canonical = 1")
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        with self._db.read() as conn:
            dup_map = self._build_dup_map(conn)
            rows = conn.execute(
                f"SELECT * FROM listings {where} ORDER BY posted_at DESC, id ASC"
            ).fetchall()
            return [self._row_to_dto(r, viewer, dup_map, today) for r in rows]

    def get_by_id(self, listing_id: str, viewer: Viewer) -> dict[str, Any] | None:
        today = clock.now().date()
        with self._db.read() as conn:
            row = conn.execute(
                "SELECT * FROM listings WHERE id = ?", (listing_id,)
            ).fetchone()
            if not row:
                return None
            dup_map = self._build_dup_map(conn)
            return self._row_to_dto(row, viewer, dup_map, today)

    def get_sanitized_description_for_model(self, listing_id: str) -> str:
        """Controlled path when user explicitly asks about listing description details."""
        from app.domain.security.sanitize import sanitize_for_detail

        with self._db.read() as conn:
            row = conn.execute(
                "SELECT description_raw FROM listings WHERE id = ?", (listing_id,)
            ).fetchone()
            if not row:
                return ""
            return sanitize_for_detail(row["description_raw"], max_chars=420)

    def get_distinct_areas(self, *, only_active: bool = True) -> list[str]:
        q = (
            "SELECT DISTINCT area FROM listings WHERE status = 'active' ORDER BY area ASC"
            if only_active
            else "SELECT DISTINCT area FROM listings ORDER BY area ASC"
        )
        with self._db.read() as conn:
            return [r["area"] for r in conn.execute(q).fetchall()]

    def list_owners(self) -> list[dict[str, str]]:
        with self._db.read() as conn:
            rows = conn.execute(
                "SELECT owner_id, owner_name, COUNT(*) as cnt "
                "FROM listings GROUP BY owner_id, owner_name ORDER BY owner_id ASC"
            ).fetchall()
            return [
                {"owner_id": r["owner_id"], "name": r["owner_name"], "listings_count": r["cnt"]}
                for r in rows
            ]

    def list_places(self) -> list[dict[str, Any]]:
        with self._db.read() as conn:
            rows = conn.execute("SELECT * FROM places ORDER BY id ASC").fetchall()
            return [
                {
                    "id": r["id"],
                    "name": r["name"],
                    "aliases": json.loads(r["aliases_json"]),
                    "lat": r["lat"],
                    "lng": r["lng"],
                }
                for r in rows
            ]

    def list_market_peers(self) -> list[dict[str, Any]]:
        """
        Lightweight projection for market median/percentile benchmarks.
        Reads only numeric & area columns of active canonical listings (zero regex/JSON overhead).
        """
        with self._db.read() as conn:
            rows = conn.execute(
                "SELECT id, area, bedrooms, price_vnd, size_m2 "
                "FROM listings WHERE status = 'active' AND is_canonical = 1"
            ).fetchall()
            return [
                {
                    "id": r["id"],
                    "area": r["area"],
                    "bedrooms": int(r["bedrooms"]),
                    "price_vnd": int(r["price_vnd"]),
                    "size_m2": float(r["size_m2"]),
                }
                for r in rows
            ]

    def count_listings(self) -> int:
        with self._db.read() as conn:
            row = conn.execute("SELECT COUNT(*) as c FROM listings").fetchone()
            return int(row["c"]) if row else 0


listing_repo = ListingRepository()
