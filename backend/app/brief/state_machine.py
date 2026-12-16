from __future__ import annotations

import json
from datetime import date, datetime
from typing import Any

from app.brief.models import (
    BRIEF_FIELDS,
    BriefConflict,
    BriefHistoryItem,
    Criterion,
    SearchBrief,
    UserMemoryRecord,
)
from app.clock import clock
from app.db import Database, db as default_db

CONFIRMING_SOURCES = {"user_msg", "quick_reply", "ui_edit"}


class BriefPatchResult:
    def __init__(self) -> None:
        self.brief_changed: bool = False
        self.updated_fields: list[str] = []
        self.new_conflicts: list[BriefConflict] = []
        self.assumptions: list[dict[str, Any]] = []


def apply_patch(
    brief: SearchBrief,
    field: str,
    value: Any,
    *,
    source: str,
    evidence: str = "",
    turn_id: str | None = None,
    explicit_change: bool = False,
    inferred: bool = False,
    match: str | None = None,
) -> BriefPatchResult:
    """
    Deterministic Search Brief state machine.
    Hard invariants:
    1. Inferred NEVER auto-promotes to confirmed without explicit user source.
    2. Implicit contradiction against a confirmed criterion creates a BriefConflict
       instead of silently overwriting.
    3. Explicit update (source in ui_edit/quick_reply or explicit_change=True) overwrites
       and logs history.
    """
    brief.ensure_all_fields()
    res = BriefPatchResult()
    if field not in BRIEF_FIELDS:
        return res

    now_iso = clock.now_iso()
    cur = brief.criteria[field]

    # Target status strictly controlled by source & inferred flag
    can_confirm = (source in CONFIRMING_SOURCES) and (not inferred)
    target_status = "confirmed" if can_confirm else "inferred"

    # Case A: Same value
    if cur.status != "missing" and cur.value == value:
        if cur.status == "confirmed":
            cur.set_at = now_iso
            if match:
                cur.match = match
            return res
        if cur.status in ("inferred", "stale") and can_confirm:
            cur.status = "confirmed"
            cur.source = source
            cur.evidence = evidence or cur.evidence
            cur.set_at = now_iso
            cur.turn_id = turn_id
            if match:
                cur.match = match
            brief.version += 1
            brief.updated_at = now_iso
            res.brief_changed = True
            res.updated_fields.append(field)
        return res

    # Case B: Missing -> set directly
    if cur.status == "missing":
        brief.criteria[field] = Criterion(
            value=value,
            status=target_status,
            source=source,
            evidence=evidence,
            turn_id=turn_id,
            set_at=now_iso,
            match=match or ("eq" if field == "bedrooms" else None),
        )
        brief.version += 1
        brief.updated_at = now_iso
        res.brief_changed = True
        res.updated_fields.append(field)
        return res

    # Case C: Currently inferred or stale -> overwrite cleanly (lower authority)
    if cur.status in ("inferred", "stale"):
        old_val = cur.value
        brief.criteria[field] = Criterion(
            value=value,
            status=target_status,
            source=source,
            evidence=evidence,
            turn_id=turn_id,
            set_at=now_iso,
            match=match or cur.match,
        )
        brief.history.append(
            BriefHistoryItem(field=field, old=old_val, new=value, at=now_iso, by=source, turn_id=turn_id)
        )
        brief.conflicts = [c for c in brief.conflicts if c.field != field]
        brief.version += 1
        brief.updated_at = now_iso
        res.brief_changed = True
        res.updated_fields.append(field)
        return res

    # Case D: Currently CONFIRMED and new value differs!
    # Subcase D1: Inferred signal trying to change confirmed -> ignore silently (never override confirmed with inference)
    if not can_confirm:
        return res

    # Subcase D2: Explicit change (UI edit, quick reply, or explicit user change intent like "đổi sang 15tr")
    if explicit_change or source in ("ui_edit", "quick_reply"):
        old_val = cur.value
        brief.criteria[field] = Criterion(
            value=value,
            status="confirmed",
            source=source,
            evidence=evidence,
            turn_id=turn_id,
            set_at=now_iso,
            match=match or cur.match,
        )
        brief.history.append(
            BriefHistoryItem(field=field, old=old_val, new=value, at=now_iso, by=source, turn_id=turn_id)
        )
        brief.conflicts = [c for c in brief.conflicts if c.field != field]
        brief.version += 1
        brief.updated_at = now_iso
        res.brief_changed = True
        res.updated_fields.append(field)
        return res

    # Subcase D3: Implicit contradiction against confirmed value -> create conflict, DO NOT overwrite!
    conflict = BriefConflict(
        field=field,
        confirmed_value=cur.value,
        candidate_value=value,
        evidence=evidence,
        created_at=now_iso,
    )
    brief.conflicts = [c for c in brief.conflicts if c.field != field] + [conflict]
    brief.updated_at = now_iso
    res.new_conflicts.append(conflict)
    return res


def confirm_criterion(brief: SearchBrief, field: str, *, by: str = "ui_edit") -> bool:
    """Explicitly promote inferred/stale criterion to confirmed."""
    brief.ensure_all_fields()
    if field not in BRIEF_FIELDS or by not in CONFIRMING_SOURCES:
        return False
    cur = brief.criteria[field]
    if cur.status in ("inferred", "stale") and cur.value is not None:
        cur.status = "confirmed"
        cur.source = by
        cur.set_at = clock.now_iso()
        brief.version += 1
        brief.updated_at = clock.now_iso()
        return True
    return False


def delete_criterion(
    brief: SearchBrief, field: str, *, by: str = "ui_edit", turn_id: str | None = None
) -> bool:
    brief.ensure_all_fields()
    if field not in BRIEF_FIELDS:
        return False
    cur = brief.criteria[field]
    if cur.status == "missing" and not any(c.field == field for c in brief.conflicts):
        return False
    now_iso = clock.now_iso()
    old_val = cur.value
    brief.criteria[field] = Criterion()
    brief.conflicts = [c for c in brief.conflicts if c.field != field]
    brief.history.append(
        BriefHistoryItem(field=field, old=old_val, new=None, at=now_iso, by=f"delete:{by}", turn_id=turn_id)
    )
    brief.version += 1
    brief.updated_at = now_iso
    return True


def mark_stale_criteria(brief: SearchBrief, now: datetime) -> list[str]:
    """Called when starting a new session: marks expired confirmed criteria as stale."""
    brief.ensure_all_fields()
    staled: list[str] = []
    today = now.date()
    for field, cur in brief.criteria.items():
        if cur.status != "confirmed" or not cur.set_at:
            continue
        expired = False
        try:
            set_dt = datetime.fromisoformat(cur.set_at)
            if (now.date() - set_dt.date()).days > cur.ttl_days:
                expired = True
        except ValueError:
            pass
        if field == "move_in_date" and isinstance(cur.value, str):
            try:
                if date.fromisoformat(cur.value[:10]) < today:
                    expired = True
            except ValueError:
                pass
        if expired:
            cur.status = "stale"
            staled.append(field)
    if staled:
        brief.updated_at = now.isoformat(timespec="seconds")
    return staled


class BriefStore:
    """Persistence layer for user long-term memory (survives New Session)."""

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
