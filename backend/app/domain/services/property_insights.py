from __future__ import annotations

import re
from statistics import median
from typing import Any

from app.domain.normalize.text import norm_vi
from app.domain.services.geo import estimate_road_km


def _parse_vnd_short(raw_num: str, unit: str) -> int:
    val = float(raw_num.replace(",", "."))
    u = norm_vi(unit)
    if u in ("tr", "trieu"):
        return int(round(val * 1_000_000))
    if u in ("k", "nghin", "ngan"):
        return int(round(val * 1_000))
    return int(round(val))


def _money_token_to_vnd(raw: str) -> int:
    """Parses '120k', '120.000', '120,000', '120000' into VND."""
    t = raw.replace(" ", "").lower()
    if t.endswith("k"):
        return int(round(float(t[:-1].replace(",", ".")) * 1000))
    return int(t.replace(".", "").replace(",", ""))


def extract_cost_profile(listing: dict[str, Any]) -> dict[str, Any]:
    """
    Deterministically parses utility fees, management fees, parking, and deposit
    from listing description text (0 LLM tokens).
    Provides transparent defaults when not explicitly stated so renters can estimate
    true monthly out-of-pocket cost without hidden surprises.
    """
    desc = str(listing.get("description") or "")
    low = norm_vi(desc).replace("²", "2").replace("³", "3")
    rent = int(listing["price_vnd"])
    size_m2 = float(listing.get("size_m2") or 40.0)

    # 1. Electricity (VND / kWh)
    elec_rate = 3_800
    elec_is_state = False
    elec_source = "ước tính phổ biến"
    m_elec = re.search(r"dien\s*(?:gia\s*)?(\d{1,2}(?:[.,]\d{1,3})?)\s*(k|d|vnd)?\s*/?\s*kwh", low)
    if m_elec:
        raw_n = m_elec.group(1)
        unit = m_elec.group(2) or ""
        if "." in raw_n and len(raw_n.split(".")[-1]) == 3:
            elec_rate = int(raw_n.replace(".", ""))
        elif unit == "k":
            elec_rate = _parse_vnd_short(raw_n, "k")
        else:
            v = float(raw_n.replace(",", "."))
            elec_rate = int(v * 1000) if v < 20 else int(v)
        elec_source = "theo tin đăng"
    elif re.search(r"dien\s*(?:nuoc\s*)?(?:tinh\s*theo\s*)?(?:hoa\s*don\s*|gia\s*)?(?:nha\s*nuoc|chinh\s*thuc)", low):
        elec_rate = 2_700
        elec_is_state = True
        elec_source = "giá nhà nước (theo tin đăng)"

    # 2. Water (per person OR per m3)
    water_mode = "per_person"  # per_person | per_m3
    water_rate = 100_000
    water_source = "ước tính phổ biến"
    m_w_person = re.search(r"nuoc\s*(\d{2,3}\s*k|\d{2,3}(?:[.,]\d{3})?)\s*(?:d|vnd)?\s*/\s*nguoi", low)
    m_w_m3 = re.search(r"nuoc\s*(?:may\s*)?(\d{1,2}\s*k|\d{1,2}(?:[.,]\d{3})?)\s*(?:d|vnd)?\s*/\s*m3", low)
    if m_w_person:
        water_rate = _money_token_to_vnd(m_w_person.group(1))
        water_mode = "per_person"
        water_source = "theo tin đăng"
    elif m_w_m3:
        water_rate = _money_token_to_vnd(m_w_m3.group(1))
        water_mode = "per_m3"
        water_source = "theo tin đăng"
    elif re.search(r"dien\s*nuoc\s*(?:tinh\s*theo\s*)?(?:hoa\s*don\s*|gia\s*)?(?:nha\s*nuoc|chinh\s*thuc)", low):
        water_mode = "per_m3"
        water_rate = 16_000
        water_source = "giá nhà nước (theo tin đăng)"

    # 3. Management fee (VND / month)
    mgmt_fee = 0
    mgmt_source = "chưa nêu (cần hỏi chủ)"
    if re.search(r"(?:bao|mien\s*phi|free)\s*phi\s*quan\s*ly", low):
        mgmt_fee = 0
        mgmt_source = "miễn phí (theo tin đăng)"
    else:
        m_mgmt_m2 = re.search(r"phi\s*quan\s*ly\s*(\d{1,2}\s*k|\d{1,2}(?:[.,]\d{3})?)\s*(?:d|vnd)?\s*/\s*m2", low)
        if m_mgmt_m2:
            per_m2 = _money_token_to_vnd(m_mgmt_m2.group(1))
            mgmt_fee = int(round(per_m2 * size_m2))
            mgmt_source = f"{per_m2:,}đ/m² × {int(size_m2)}m²".replace(",", ".")

    # 4. Motorbike & Car parking (VND / vehicle / month)
    moto_fee = 120_000
    moto_source = "ước tính phổ biến"
    if re.search(r"gui\s*xe\s*(?:may\s*)?mien\s*phi|mien\s*phi\s*(?:gui\s*)?xe", low):
        moto_fee = 0
        moto_source = "miễn phí (theo tin đăng)"
    else:
        m_moto = re.search(r"xe\s*may\s*(\d{2,3}\s*k|\d{2,3}(?:[.,]\d{3})?)", low)
        if m_moto:
            moto_fee = _money_token_to_vnd(m_moto.group(1))
            moto_source = "theo tin đăng"

    car_fee = 1_200_000
    car_source = "ước tính chung cư"
    m_car = re.search(r"(?:o\s*to|oto)\s*(\d(?:[.,]\d)?)\s*(tr|trieu)", low)
    if m_car:
        car_fee = _parse_vnd_short(m_car.group(1), m_car.group(2))
        car_source = "theo tin đăng"

    # 5. Deposit months & contract term
    deposit_months = 1.5
    deposit_label = "1–2 tháng (ước tính)"
    m_dep_range = re.search(r"coc\s*(\d(?:[.,]\d)?)\s*(?:-|–|den)\s*(\d(?:[.,]\d)?)\s*thang", low)
    m_dep_single = re.search(r"coc\s*(\d(?:[.,]\d)?)\s*thang", low)
    if m_dep_range:
        d1 = float(m_dep_range.group(1).replace(",", "."))
        d2 = float(m_dep_range.group(2).replace(",", "."))
        deposit_months = d2
        deposit_label = f"{d1:g}–{d2:g} tháng (theo tin đăng)"
    elif m_dep_single:
        d1 = float(m_dep_single.group(1).replace(",", "."))
        deposit_months = d1
        deposit_label = f"{d1:g} tháng (theo tin đăng)"

    # Baseline estimate: 1 person, 1 motorbike, 0 cars, medium AC (150 kWh)
    base_kwh = 150
    base_elec = base_kwh * elec_rate
    base_water = water_rate if water_mode == "per_person" else water_rate * 4
    base_extras = base_elec + base_water + mgmt_fee + moto_fee
    estimated_total_vnd = rent + base_extras
    move_in_cash_vnd = int(round(rent * (1.0 + deposit_months)))

    has_disclosed_fees = sum(
        1
        for src in (elec_source, water_source, mgmt_source, moto_source, deposit_label)
        if "theo tin đăng" in src or "×" in src
    )

    return {
        "rent_vnd": rent,
        "electricity_rate_kwh": elec_rate,
        "electricity_is_state_rate": elec_is_state,
        "electricity_source": elec_source,
        "water_mode": water_mode,
        "water_rate": water_rate,
        "water_source": water_source,
        "management_fee_vnd": mgmt_fee,
        "management_source": mgmt_source,
        "moto_parking_vnd": moto_fee,
        "moto_source": moto_source,
        "car_parking_vnd": car_fee,
        "car_source": car_source,
        "deposit_months": deposit_months,
        "deposit_label": deposit_label,
        "baseline_extras_vnd": base_extras,
        "estimated_total_vnd": estimated_total_vnd,
        "move_in_cash_vnd": move_in_cash_vnd,
        "disclosed_items_count": has_disclosed_fees,
    }


def compute_market_benchmark(
    listing: dict[str, Any], all_active_canonical: list[dict[str, Any]]
) -> dict[str, Any]:
    """
    Compares listing price against real DB peers in the SAME area & bedroom tier
    (falls back to same area when fewer than 3 bedroom-matched peers exist).
    """
    area = listing["area"]
    br = int(listing["bedrooms"])
    price = int(listing["price_vnd"])
    size_m2 = max(1.0, float(listing["size_m2"]))
    unit_price = int(round(price / size_m2))

    same_area_br = [
        x for x in all_active_canonical
        if x["area"] == area and int(x["bedrooms"]) == br
    ]
    scope_label = f"{area} · {'Studio' if br == 0 else f'{br}PN'}"
    peers = same_area_br
    if len(peers) < 3:
        peers = [x for x in all_active_canonical if x["area"] == area]
        scope_label = area
    if not peers:
        peers = [listing]

    prices = sorted(int(x["price_vnd"]) for x in peers)
    unit_prices = sorted(int(round(int(x["price_vnd"]) / max(1.0, float(x["size_m2"])))) for x in peers)
    min_p = prices[0]
    max_p = prices[-1]
    med_p = int(round(median(prices)))
    med_unit = int(round(median(unit_prices)))

    diff_pct = int(round(((price - med_p) / med_p) * 100)) if med_p > 0 else 0
    if max_p > min_p:
        pos_pct = max(0, min(100, int(round(((price - min_p) / (max_p - min_p)) * 100))))
    else:
        pos_pct = 50

    if diff_pct <= -35:
        level = "warn"
        verdict = f"Thấp hơn mặt bằng {abs(diff_pct)}% — cần xem nhà trực tiếp và xác minh kỹ trước khi cọc"
    elif diff_pct <= -8:
        level = "good"
        verdict = f"Tốt hơn mặt bằng {scope_label} khoảng {abs(diff_pct)}%"
    elif diff_pct <= 8:
        level = "fair"
        verdict = f"Sát mặt bằng giá {scope_label}"
    else:
        level = "high"
        verdict = f"Cao hơn trung vị {scope_label} {diff_pct}% (vị trí đẹp hoặc nội thất cao cấp)"

    return {
        "scope_label": scope_label,
        "peer_count": len(peers),
        "min_vnd": min_p,
        "median_vnd": med_p,
        "max_vnd": max_p,
        "price_per_m2": unit_price,
        "median_price_per_m2": med_unit,
        "diff_vs_median_pct": diff_pct,
        "position_pct": pos_pct,
        "level": level,
        "verdict": verdict,
    }


def compute_trust_passport(
    listing: dict[str, Any],
    market: dict[str, Any],
    cost_profile: dict[str, Any],
) -> dict[str, Any]:
    """Deterministic transparency & anti-scam trust check (0 LLM tokens)."""
    checks: list[dict[str, Any]] = []
    score = 100

    # 1. Fresh price update
    fresh_price = not bool(listing.get("stale_price"))
    if not fresh_price:
        score -= 18
    checks.append(
        {
            "passed": fresh_price,
            "label": "Giá cập nhật gần đây" if fresh_price else "Giá cập nhật quá 30 ngày",
            "detail": f"Cập nhật ngày {listing.get('price_updated_at', '—')}",
        }
    )

    # 2. Realistic price vs district median
    realistic_price = market["level"] != "warn"
    if not realistic_price:
        score -= 25
    checks.append(
        {
            "passed": realistic_price,
            "label": "Giá khớp mặt bằng khu vực" if realistic_price else "Giá thấp bất thường so với mặt bằng",
            "detail": market["verdict"],
        }
    )

    # 3. Clear street/ward address
    addr = str(listing.get("address_hint") or "").strip()
    clear_addr = len(addr) >= 12
    if not clear_addr:
        score -= 12
    checks.append(
        {
            "passed": clear_addr,
            "label": "Địa chỉ đường/phường rõ ràng" if clear_addr else "Địa chỉ còn chung chung",
            "detail": addr or listing["area"],
        }
    )

    # 4. Transparent living expenses
    clear_fees = cost_profile["disclosed_items_count"] >= 2
    if not clear_fees:
        score -= 12
    checks.append(
        {
            "passed": clear_fees,
            "label": "Công khai biểu phí điện/nước/cọc" if clear_fees else "Chưa nêu đủ biểu phí sinh hoạt",
            "detail": (
                f"Điện {cost_profile['electricity_rate_kwh']:,}đ/kWh · {cost_profile['deposit_label']}".replace(",", ".")
            ),
        }
    )

    # 5. Clean content & dedupe status
    clean_content = not bool(listing.get("injection_suspected"))
    if not clean_content:
        score -= 22
    dup_cnt = int(listing.get("duplicate_count") or 0)
    if dup_cnt > 0:
        score -= 5
    checks.append(
        {
            "passed": clean_content,
            "label": (
                "Nội dung tin sạch" if clean_content else "Phát hiện nội dung bất thường (đã cách ly)"
            ),
            "detail": (
                f"Đã gộp {dup_cnt} tin đăng lặp của cùng căn hộ"
                if dup_cnt > 0
                else "Không có tin đăng trùng lặp"
            ),
        }
    )

    score = max(10, min(100, score))
    if score >= 85:
        tier, label = "high", "Minh bạch cao"
    elif score >= 65:
        tier, label = "medium", "Khá minh bạch"
    else:
        tier, label = "low", "Cần kiểm tra kỹ"

    return {
        "score": score,
        "tier": tier,
        "label": label,
        "checks": checks,
    }


def compute_nearest_places(
    listing: dict[str, Any], places: list[dict[str, Any]], *, limit: int = 3
) -> list[dict[str, Any]]:
    ranked: list[dict[str, Any]] = []
    for p in places:
        km = estimate_road_km(
            float(listing["lat"]), float(listing["lng"]), float(p["lat"]), float(p["lng"])
        )
        ranked.append({"id": p["id"], "name": p["name"], "distance_km_est": km})
    ranked.sort(key=lambda x: x["distance_km_est"])
    return ranked[:limit]


def build_side_by_side_comparison(
    listings: list[dict[str, Any]],
    all_active_canonical: list[dict[str, Any]],
    places: list[dict[str, Any]],
    *,
    commute_place: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Builds a rich 0-token decision matrix comparing 2-4 apartments side-by-side."""
    items: list[dict[str, Any]] = []
    for item in listings:
        cost = extract_cost_profile(item)
        market = compute_market_benchmark(item, all_active_canonical)
        trust = compute_trust_passport(item, market, cost)
        dist_km: float | None = None
        if commute_place:
            dist_km = estimate_road_km(
                float(item["lat"]),
                float(item["lng"]),
                float(commute_place["lat"]),
                float(commute_place["lng"]),
            )
        items.append(
            {
                "listing": item,
                "cost_profile": cost,
                "market_benchmark": market,
                "trust_passport": trust,
                "commute_distance_km_est": dist_km,
                "nearest_places": compute_nearest_places(item, places, limit=2),
            }
        )

    best: dict[str, str | None] = {
        "lowest_rent": None,
        "lowest_total_cost": None,
        "lowest_price_per_m2": None,
        "largest_size": None,
        "highest_trust": None,
        "closest_commute": None,
    }
    if items:
        best["lowest_rent"] = min(items, key=lambda x: x["listing"]["price_vnd"])["listing"]["id"]
        best["lowest_total_cost"] = min(items, key=lambda x: x["cost_profile"]["estimated_total_vnd"])["listing"]["id"]
        best["lowest_price_per_m2"] = min(items, key=lambda x: x["market_benchmark"]["price_per_m2"])["listing"]["id"]
        best["largest_size"] = max(items, key=lambda x: float(x["listing"]["size_m2"]))["listing"]["id"]
        best["highest_trust"] = max(items, key=lambda x: x["trust_passport"]["score"])["listing"]["id"]
        with_dist = [x for x in items if x["commute_distance_km_est"] is not None]
        if with_dist:
            best["closest_commute"] = min(with_dist, key=lambda x: x["commute_distance_km_est"])["listing"]["id"]

    # Generate concise human recommendation verdicts
    verdicts: list[dict[str, str]] = []
    by_id = {x["listing"]["id"]: x for x in items}
    if best["lowest_total_cost"] and best["lowest_total_cost"] in by_id:
        win = by_id[best["lowest_total_cost"]]
        verdicts.append(
            {
                "badge": "Tiết kiệm thực chi nhất",
                "listing_id": win["listing"]["id"],
                "title": win["listing"]["title"],
                "reason": f"Tổng ước tính ~{win['cost_profile']['estimated_total_vnd'] / 1_000_000:.1f} triệu/tháng (đã gồm điện, nước, xe).",
            }
        )
    if best["largest_size"] and best["largest_size"] in by_id:
        win = by_id[best["largest_size"]]
        verdicts.append(
            {
                "badge": "Không gian rộng nhất",
                "listing_id": win["listing"]["id"],
                "title": win["listing"]["title"],
                "reason": f"Diện tích {int(win['listing']['size_m2'])} m² (~{win['market_benchmark']['price_per_m2'] // 1000}k/m²).",
            }
        )
    if best["closest_commute"] and best["closest_commute"] in by_id and commute_place:
        win = by_id[best["closest_commute"]]
        verdicts.append(
            {
                "badge": f"Gần {commute_place['name']} nhất",
                "listing_id": win["listing"]["id"],
                "title": win["listing"]["title"],
                "reason": f"Ước tính chỉ cách ~{win['commute_distance_km_est']} km.",
            }
        )
    elif best["highest_trust"] and best["highest_trust"] in by_id:
        win = by_id[best["highest_trust"]]
        verdicts.append(
            {
                "badge": "Minh bạch cao nhất",
                "listing_id": win["listing"]["id"],
                "title": win["listing"]["title"],
                "reason": f"Đạt {win['trust_passport']['score']}/100 điểm minh bạch giá & chi phí.",
            }
        )

    return {
        "commute_place_name": commute_place["name"] if commute_place else None,
        "items": items,
        "best": best,
        "verdicts": verdicts,
    }
