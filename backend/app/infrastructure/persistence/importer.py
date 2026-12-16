from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.infrastructure.clock import clock
from app.domain.normalize.text import norm_vi
from app.domain.services.dedupe import cluster_duplicates
from app.domain.security.sanitize import detect_injection, detect_pet_hint
from app.infrastructure.persistence.db import Database, db as default_db


class PlaceInput(BaseModel):
    id: str
    name: str
    aliases: list[str] = Field(default_factory=list)
    lat: float
    lng: float


class ContactInput(BaseModel):
    owner_id: str
    name: str
    phone: str


class ListingInput(BaseModel):
    id: str
    title: str
    area: str
    address_hint: str = ""
    lat: float
    lng: float
    price_vnd: int = Field(gt=0)
    price_updated_at: str
    bedrooms: int = Field(ge=0)
    size_m2: float = Field(gt=0)
    pet_policy: Literal["none", "cat_ok", "dog_ok", "all_ok", "unknown"]
    description: str = ""
    contact: ContactInput
    viewing_slots: list[str] = Field(default_factory=list)
    posted_at: str
    status: Literal["active", "inactive", "rented"] = "active"


class DatasetPayload(BaseModel):
    places: list[PlaceInput] = Field(default_factory=list)
    listings: list[ListingInput] = Field(default_factory=list)


def import_dataset(
    payload: DatasetPayload | dict[str, Any],
    *,
    mode: Literal["append", "replace"] = "replace",
    database: Database | None = None,
) -> dict[str, int]:
    """Import places and listings, flagging injections and clustering duplicates."""
    target_db = database or default_db
    data = payload if isinstance(payload, DatasetPayload) else DatasetPayload.model_validate(payload)
    today = clock.now().date()
    injections_flagged = 0

    with target_db.transaction(immediate=True) as conn:
        if mode == "replace":
            conn.execute("DELETE FROM listings")
            if data.places:
                conn.execute("DELETE FROM places")

        for p in data.places:
            conn.execute(
                "INSERT INTO places(id, name, aliases_json, lat, lng) VALUES (?, ?, ?, ?, ?) "
                "ON CONFLICT(id) DO UPDATE SET name=excluded.name, aliases_json=excluded.aliases_json, "
                "lat=excluded.lat, lng=excluded.lng",
                (p.id, p.name, json.dumps(p.aliases, ensure_ascii=False), p.lat, p.lng),
            )

        for item in data.listings:
            is_inj, signals = detect_injection(item.description)
            if is_inj:
                injections_flagged += 1
            pet_hint = detect_pet_hint(item.description)
            raw_json = json.dumps(item.model_dump(), ensure_ascii=False)
            conn.execute(
                """
                INSERT INTO listings(
                    id, title, area, area_norm, address_hint, lat, lng,
                    price_vnd, price_updated_at, bedrooms, size_m2, pet_policy,
                    description_raw, owner_id, owner_name, owner_phone_raw,
                    viewing_slots_json, posted_at, status,
                    dup_cluster_id, is_canonical, injection_suspected, injection_signals,
                    pet_hint, raw_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    title=excluded.title, area=excluded.area, area_norm=excluded.area_norm,
                    address_hint=excluded.address_hint, lat=excluded.lat, lng=excluded.lng,
                    price_vnd=excluded.price_vnd, price_updated_at=excluded.price_updated_at,
                    bedrooms=excluded.bedrooms, size_m2=excluded.size_m2, pet_policy=excluded.pet_policy,
                    description_raw=excluded.description_raw, owner_id=excluded.owner_id,
                    owner_name=excluded.owner_name, owner_phone_raw=excluded.owner_phone_raw,
                    viewing_slots_json=excluded.viewing_slots_json, posted_at=excluded.posted_at,
                    status=excluded.status, injection_suspected=excluded.injection_suspected,
                    injection_signals=excluded.injection_signals, pet_hint=excluded.pet_hint,
                    raw_json=excluded.raw_json
                """,
                (
                    item.id,
                    item.title,
                    item.area,
                    norm_vi(item.area),
                    item.address_hint,
                    item.lat,
                    item.lng,
                    item.price_vnd,
                    item.price_updated_at,
                    item.bedrooms,
                    item.size_m2,
                    item.pet_policy,
                    item.description,
                    item.contact.owner_id,
                    item.contact.name,
                    item.contact.phone,
                    json.dumps(item.viewing_slots, ensure_ascii=False),
                    item.posted_at,
                    item.status,
                    item.id,
                    1,
                    1 if is_inj else 0,
                    json.dumps(signals, ensure_ascii=False),
                    pet_hint,
                    raw_json,
                ),
            )

        # Recompute duplicate clusters across all listings in DB
        all_rows = [dict(r) for r in conn.execute("SELECT * FROM listings").fetchall()]
        clusters = cluster_duplicates(all_rows, today)
        duplicates_clustered = 0
        for lid, (cid, is_canon) in clusters.items():
            if not is_canon:
                duplicates_clustered += 1
            conn.execute(
                "UPDATE listings SET dup_cluster_id = ?, is_canonical = ? WHERE id = ?",
                (cid, 1 if is_canon else 0, lid),
            )

    return {
        "imported_listings": len(data.listings),
        "imported_places": len(data.places),
        "duplicates_clustered": duplicates_clustered,
        "injections_flagged": injections_flagged,
    }


def seed_if_empty(sample_path: Path, database: Database | None = None) -> dict[str, int] | None:
    target_db = database or default_db
    with target_db.read() as conn:
        cnt = conn.execute("SELECT COUNT(*) as c FROM listings").fetchone()["c"]
    if cnt > 0 or not sample_path.exists():
        return None
    raw = json.loads(sample_path.read_text(encoding="utf-8"))
    return import_dataset(raw, mode="replace", database=target_db)
