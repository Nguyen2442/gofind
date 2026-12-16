from __future__ import annotations

from datetime import date, datetime
from typing import Any
from zoneinfo import ZoneInfo

from app.config import VN_TZ_NAME
from app.domain.models.brief import (
    BRIEF_FIELDS,
    BriefConflict,
    BriefHistoryItem,
    Criterion,
    SearchBrief,
)

VN_TZ = ZoneInfo(VN_TZ_NAME)
CONFIRMING_SOURCES = {"user_msg", "quick_reply", "ui_edit"}


def _default_now_iso(now_iso: str | None) -> str:
    return now_iso or datetime.now(VN_TZ).isoformat(timespec="seconds")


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
    now_iso: str | None = None,
) -> BriefPatchResult:
    """
    Pure deterministic Search Brief state machine (ZERO I/O, ZERO DB).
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

    ts = _default_now_iso(now_iso)
    cur = brief.criteria[field]

    can_confirm = (source in CONFIRMING_SOURCES) and (not inferred)
    target_status = "confirmed" if can_confirm else "inferred"

    # Case A: Same value
    if cur.status != "missing" and cur.value == value:
        if cur.status == "confirmed":
            cur.set_at = ts
            if match:
                cur.match = match
            return res
        if cur.status in ("inferred", "stale") and can_confirm:
            cur.status = "confirmed"
            cur.source = source
            cur.evidence = evidence or cur.evidence
            cur.set_at = ts
            cur.turn_id = turn_id
            if match:
                cur.match = match
            brief.version += 1
            brief.updated_at = ts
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
            set_at=ts,
            match=match or ("eq" if field == "bedrooms" else None),
        )
        brief.version += 1
        brief.updated_at = ts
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
            set_at=ts,
            match=match or cur.match,
        )
        brief.history.append(
            BriefHistoryItem(field=field, old=old_val, new=value, at=ts, by=source, turn_id=turn_id)
        )
        brief.conflicts = [c for c in brief.conflicts if c.field != field]
        brief.version += 1
        brief.updated_at = ts
        res.brief_changed = True
        res.updated_fields.append(field)
        return res

    # Case D: Currently CONFIRMED and new value differs!
    if not can_confirm:
        return res

    if explicit_change or source in ("ui_edit", "quick_reply"):
        old_val = cur.value
        brief.criteria[field] = Criterion(
            value=value,
            status="confirmed",
            source=source,
            evidence=evidence,
            turn_id=turn_id,
            set_at=ts,
            match=match or cur.match,
        )
        brief.history.append(
            BriefHistoryItem(field=field, old=old_val, new=value, at=ts, by=source, turn_id=turn_id)
        )
        brief.conflicts = [c for c in brief.conflicts if c.field != field]
        brief.version += 1
        brief.updated_at = ts
        res.brief_changed = True
        res.updated_fields.append(field)
        return res

    conflict = BriefConflict(
        field=field,
        confirmed_value=cur.value,
        candidate_value=value,
        evidence=evidence,
        created_at=ts,
    )
    brief.conflicts = [c for c in brief.conflicts if c.field != field] + [conflict]
    brief.updated_at = ts
    res.new_conflicts.append(conflict)
    return res


def confirm_criterion(
    brief: SearchBrief, field: str, *, by: str = "ui_edit", now_iso: str | None = None
) -> bool:
    """Explicitly promote inferred/stale criterion to confirmed."""
    brief.ensure_all_fields()
    if field not in BRIEF_FIELDS or by not in CONFIRMING_SOURCES:
        return False
    cur = brief.criteria[field]
    if cur.status in ("inferred", "stale") and cur.value is not None:
        ts = _default_now_iso(now_iso)
        cur.status = "confirmed"
        cur.source = by
        cur.set_at = ts
        brief.version += 1
        brief.updated_at = ts
        return True
    return False


def delete_criterion(
    brief: SearchBrief,
    field: str,
    *,
    by: str = "ui_edit",
    turn_id: str | None = None,
    now_iso: str | None = None,
) -> bool:
    brief.ensure_all_fields()
    if field not in BRIEF_FIELDS:
        return False
    cur = brief.criteria[field]
    if cur.status == "missing" and not any(c.field == field for c in brief.conflicts):
        return False
    ts = _default_now_iso(now_iso)
    old_val = cur.value
    brief.criteria[field] = Criterion()
    brief.conflicts = [c for c in brief.conflicts if c.field != field]
    brief.history.append(
        BriefHistoryItem(field=field, old=old_val, new=None, at=ts, by=f"delete:{by}", turn_id=turn_id)
    )
    brief.version += 1
    brief.updated_at = ts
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
