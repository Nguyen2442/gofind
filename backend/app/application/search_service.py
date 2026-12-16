from __future__ import annotations

from datetime import datetime
from typing import Any

from app.domain.models.brief import SearchBrief
from app.domain.normalize.text import norm_vi
from app.infrastructure.persistence.listing_repo import ListingRepository, Viewer, listing_repo as default_repo


def pet_policy_matches(policy: str, requested_pets: list[str] | None) -> bool:
    if not requested_pets:
        return True
    req = set(requested_pets)
    if policy == "all_ok":
        return True
    if req == {"cat"}:
        return policy == "cat_ok"
    if req == {"dog"}:
        return policy == "dog_ok"
    if "cat" in req and "dog" in req:
        return policy == "all_ok"
    return False


def search_listings(
    brief: SearchBrief,
    viewer: Viewer,
    *,
    repo: ListingRepository | None = None,
    only_new_since: str | None = None,
    exclude_seen_ids: set[str] | None = None,
    relax_bedrooms_gte: bool = False,
    override_criteria: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """
    Deterministic hard-constraint listing search on canonical active listings.
    Returns {candidates, count, excluded, unknown_pet_count, pet_hint_ids}.
    """
    repository = repo or default_repo
    all_canon = repository.list_all(viewer, only_active=True, only_canonical=True)

    ov = override_criteria or {}
    areas = ov["areas"] if "areas" in ov else brief.get_value("areas")
    bmax = ov["budget_max_vnd"] if "budget_max_vnd" in ov else brief.get_value("budget_max_vnd")
    bmin = ov["budget_min_vnd"] if "budget_min_vnd" in ov else brief.get_value("budget_min_vnd")
    bedrooms = ov["bedrooms"] if "bedrooms" in ov else brief.get_value("bedrooms")
    br_crit = brief.criteria.get("bedrooms")
    br_match = "gte" if relax_bedrooms_gte else (br_crit.match if br_crit and br_crit.match else "eq")
    pets = ov["pets"] if "pets" in ov else brief.get_value("pets")
    size_min = ov["size_min_m2"] if "size_min_m2" in ov else brief.get_value("size_min_m2")

    areas_norm = {norm_vi(a) for a in areas} if areas else None
    since_dt = datetime.fromisoformat(only_new_since) if only_new_since else None
    seen = exclude_seen_ids or set()

    candidates: list[dict[str, Any]] = []
    excluded: dict[str, int] = {
        "area": 0,
        "budget": 0,
        "bedrooms": 0,
        "pet_denied": 0,
        "pet_unknown": 0,
        "size": 0,
        "already_seen": 0,
    }
    pet_hint_ids: list[str] = []

    for item in all_canon:
        if areas_norm and norm_vi(item["area"]) not in areas_norm:
            excluded["area"] += 1
            continue
        if bmax is not None and item["price_vnd"] > int(bmax):
            excluded["budget"] += 1
            continue
        if bmin is not None and item["price_vnd"] < int(bmin):
            excluded["budget"] += 1
            continue
        if bedrooms is not None:
            if br_match == "gte":
                if item["bedrooms"] < int(bedrooms):
                    excluded["bedrooms"] += 1
                    continue
            else:
                if item["bedrooms"] != int(bedrooms):
                    excluded["bedrooms"] += 1
                    continue
        if size_min is not None and float(item["size_m2"]) < float(size_min):
            excluded["size"] += 1
            continue
        if pets:
            if not pet_policy_matches(item["pet_policy"], pets):
                if item["pet_policy"] == "unknown":
                    excluded["pet_unknown"] += 1
                    if item.get("pet_hint"):
                        pet_hint_ids.append(item["id"])
                else:
                    excluded["pet_denied"] += 1
                continue

        if only_new_since is not None or exclude_seen_ids is not None:
            if item["id"] in seen:
                excluded["already_seen"] += 1
                continue
            if since_dt is not None and not seen:
                try:
                    posted_dt = datetime.fromisoformat(item["posted_at"])
                    if posted_dt <= since_dt:
                        excluded["already_seen"] += 1
                        continue
                except ValueError:
                    pass

        candidates.append(item)

    return {
        "candidates": candidates,
        "count": len(candidates),
        "excluded": excluded,
        "unknown_pet_count": excluded["pet_unknown"],
        "pet_hint_ids": pet_hint_ids,
    }
