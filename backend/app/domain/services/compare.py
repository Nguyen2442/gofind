from __future__ import annotations

from typing import Any

from app.domain.services.geo import estimate_road_km


def build_compare_table(
    top_listings: list[dict[str, Any]],
    *,
    commute_place: dict[str, Any] | None = None,
    unresolved_place_name: str | None = None,
) -> dict[str, Any]:
    """Build deterministic comparison table with estimated coordinate-based distances."""
    rows: list[dict[str, Any]] = []
    for idx, item in enumerate(top_listings, start=1):
        dist = item.get("distance_km_est")
        if dist is None and commute_place is not None:
            dist = estimate_road_km(
                item["lat"], item["lng"], commute_place["lat"], commute_place["lng"]
            )
        rows.append(
            {
                "rank": idx,
                "id": item["id"],
                "title": item["title"],
                "area": item["area"],
                "price_vnd": item["price_vnd"],
                "bedrooms": item["bedrooms"],
                "size_m2": item["size_m2"],
                "pet_policy": item["pet_policy"],
                "distance_km_est": dist,
                "stale_price": bool(item.get("stale_price")),
                "score": item.get("score"),
                "duplicate_count": item.get("duplicate_count", 0),
                "slots_count": len(item.get("viewing_slots", [])),
            }
        )

    if commute_place is not None:
        place_name = commute_place["name"]
        note = f"Quãng đường tới {place_name} là ước tính từ toạ độ (Haversine × 1.3, không dùng API bản đồ)."
    elif unresolved_place_name:
        place_name = None
        note = f"Chưa có dữ liệu địa điểm '{unresolved_place_name}' trong hệ thống nên không ước tính khoảng cách."
    else:
        place_name = None
        note = "Chưa chỉ định địa điểm mốc để so sánh quãng đường."

    return {
        "place_name": place_name,
        "unresolved_place": unresolved_place_name,
        "distance_note": note,
        "rows": rows,
    }
