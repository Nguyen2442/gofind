from __future__ import annotations

from datetime import date, datetime, time
from typing import Any
from zoneinfo import ZoneInfo

from app.config import VN_TZ_NAME

VN_TZ = ZoneInfo(VN_TZ_NAME)


def get_available_slots(
    listing: dict[str, Any],
    *,
    now: datetime,
    target_date: date | None = None,
    time_window: tuple[time, time] | None = None,
    booked_slots: set[str] | None = None,
) -> dict[str, Any]:
    """Filter future, unbooked viewing slots for a listing."""
    booked = booked_slots or set()
    future_slots: list[str] = []
    slots_on_date: list[str] = []
    other_dates_set: set[str] = set()

    for raw_slot in listing.get("viewing_slots", []):
        if raw_slot in booked:
            continue
        try:
            dt = datetime.fromisoformat(raw_slot)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=VN_TZ)
            else:
                dt = dt.astimezone(VN_TZ)
        except ValueError:
            continue
        if dt <= now:
            continue
        future_slots.append(raw_slot)
        d = dt.date()
        if target_date is not None:
            if d == target_date:
                if time_window is None or (time_window[0] <= dt.time() <= time_window[1]):
                    slots_on_date.append(raw_slot)
            else:
                other_dates_set.add(d.isoformat())
        else:
            other_dates_set.add(d.isoformat())

    return {
        "listing_id": listing["id"],
        "target_date": target_date.isoformat() if target_date else None,
        "slots_on_date": sorted(slots_on_date),
        "future_slots": sorted(future_slots),
        "other_dates": sorted(other_dates_set),
    }
