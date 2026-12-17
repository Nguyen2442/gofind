from __future__ import annotations

from datetime import date, datetime
from typing import Any
from zoneinfo import ZoneInfo

from app.config import VN_TZ_NAME
from app.domain.services.geo import estimate_road_km
from app.domain.services.slots import get_available_slots

VN_TZ = ZoneInfo(VN_TZ_NAME)


def _clamp(v: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, v))


def rank_listings(
    candidates: list[dict[str, Any]],
    *,
    top_k: int = 3,
    budget_max_vnd: int | None = None,
    commute_place: dict[str, Any] | None = None,
    viewing_date: date | None = None,
    requested_pets: list[str] | None = None,
    booked_slots_by_listing: dict[str, set[str]] | None = None,
    now: datetime | None = None,
) -> list[dict[str, Any]]:
    """
    Transparent, 100% deterministic 100-point ranking formula with explicit reasons.
    Listing descriptions are NEVER read here, making ranking mathematically immune to injection.
    """
    if not candidates:
        return []

    ref_now = now or datetime.now(VN_TZ)
    booked_map = booked_slots_by_listing or {}

    # Precompute distance and price/m2 ranges across candidate pool
    distances: dict[str, float | None] = {}
    ppm2: dict[str, float] = {}
    for c in candidates:
        lid = c["id"]
        ppm2[lid] = float(c["price_vnd"]) / max(float(c["size_m2"]), 1.0)
        if commute_place:
            distances[lid] = estimate_road_km(
                c["lat"], c["lng"], commute_place["lat"], commute_place["lng"]
            )
        else:
            distances[lid] = None

    min_ppm2 = min(ppm2.values())
    max_ppm2 = max(ppm2.values())
    prices = [int(c["price_vnd"]) for c in candidates]
    min_price, max_price = min(prices), max(prices)
    valid_dists = [d for d in distances.values() if d is not None]
    min_dist = min(valid_dists) if valid_dists else 0.0
    max_dist = max(valid_dists) if valid_dists else 1.0

    scored: list[dict[str, Any]] = []
    for c in candidates:
        lid = c["id"]
        dist = distances[lid]

        # Weight allocation (shifts distance weight to price/value if no commute_place)
        w_price = 25.0 if commute_place else 40.0
        w_value = 20.0 if commute_place else 30.0
        w_dist = 25.0 if commute_place else 0.0

        # 1. Price score
        if budget_max_vnd and budget_max_vnd > 0:
            saving_ratio = (budget_max_vnd - c["price_vnd"]) / max(budget_max_vnd * 0.35, 1.0)
            s_price = w_price * _clamp(saving_ratio, 0.0, 1.0)
        elif max_price > min_price:
            s_price = w_price * (1.0 - (c["price_vnd"] - min_price) / (max_price - min_price))
        else:
            s_price = w_price

        # 2. Value (price per m2) score
        if max_ppm2 > min_ppm2:
            s_value = w_value * (1.0 - (ppm2[lid] - min_ppm2) / (max_ppm2 - min_ppm2))
        else:
            s_value = w_value

        # 3. Distance score
        if commute_place and dist is not None:
            if max_dist > min_dist:
                s_dist = w_dist * (1.0 - (dist - min_dist) / (max_dist - min_dist))
            else:
                s_dist = w_dist
        else:
            s_dist = 0.0

        # 4. Freshness & slot readiness (stale price receives explicit penalty!)
        stale = bool(c.get("stale_price"))
        s_fresh = -10.0 if stale else 12.0

        slots_info = get_available_slots(
            c,
            now=ref_now,
            target_date=viewing_date,
            booked_slots=booked_map.get(lid, set()),
        )
        if viewing_date and slots_info["slots_on_date"]:
            s_slot = 8.0
        elif slots_info["future_slots"]:
            s_slot = 4.0
        else:
            s_slot = 0.0

        # 5. Pet certainty & content hygiene penalty
        s_pet = 10.0 if (not requested_pets or c["pet_policy"] in ("cat_ok", "dog_ok", "all_ok")) else 0.0
        s_hygiene = -6.0 if bool(c.get("injection_suspected")) else 0.0

        total = round(s_price + s_value + s_dist + s_fresh + s_slot + s_pet + s_hygiene, 1)

        # Deterministic human-readable reasons
        reasons: list[str] = []
        if commute_place and dist is not None:
            if dist == min_dist and len(valid_dists) > 1:
                reasons.append(f"Gần {commute_place['name']} nhất (~{dist} km ước tính)")
            else:
                reasons.append(f"Cách {commute_place['name']} ~{dist} km (ước tính)")
        if not stale:
            reasons.append("Giá cập nhật mới")
        else:
            reasons.append("Cảnh báo: giá cập nhật > 30 ngày")
        if c["size_m2"] >= 60:
            reasons.append(f"Diện tích rộng ({int(c['size_m2'])}m²)")
        elif c["price_vnd"] == min_price and len(prices) > 1:
            reasons.append(f"Giá tốt nhất ({c['price_vnd'] / 1_000_000:g} triệu)")
        if viewing_date and slots_info["slots_on_date"]:
            reasons.append(f"Có {len(slots_info['slots_on_date'])} khung giờ trống ngày {viewing_date.strftime('%d/%m')}")

        enriched = dict(c)
        enriched["score"] = total
        enriched["distance_km_est"] = dist
        enriched["distance_note"] = (
            f"~{dist} km tới {commute_place['name']} (ước tính)" if (commute_place and dist is not None) else None
        )
        enriched["rank_reasons"] = reasons[:3]
        enriched["available_slots_on_date"] = slots_info["slots_on_date"]
        scored.append(enriched)

    def _posted_ts(item: dict[str, Any]) -> float:
        try:
            return datetime.fromisoformat(item["posted_at"]).timestamp()
        except ValueError:
            return 0.0

    scored.sort(
        key=lambda x: (
            -x["score"],
            1 if x.get("stale_price") else 0,
            1 if x.get("injection_suspected") else 0,
            x["price_vnd"],
            -_posted_ts(x),
            x["id"],
        )
    )
    return scored[: max(1, top_k)]
