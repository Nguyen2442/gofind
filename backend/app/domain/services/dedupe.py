from __future__ import annotations

import json
from datetime import date
from typing import Any

from app.config import STALE_PRICE_DAYS
from app.domain.services.geo import haversine_m


class _UnionFind:
    def __init__(self, items: list[str]) -> None:
        self.parent = {x: x for x in items}

    def find(self, x: str) -> str:
        while self.parent[x] != x:
            self.parent[x] = self.parent[self.parent[x]]
            x = self.parent[x]
        return x

    def union(self, a: str, b: str) -> None:
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.parent[rb] = ra


def _is_stale(price_updated_at: str, today: date) -> bool:
    try:
        d = date.fromisoformat(price_updated_at[:10])
        return (today - d).days > STALE_PRICE_DAYS
    except ValueError:
        return True


def are_duplicates(a: dict[str, Any], b: dict[str, Any]) -> bool:
    if a["bedrooms"] != b["bedrooms"]:
        return False
    dist_m = haversine_m(a["lat"], a["lng"], b["lat"], b["lng"])
    if dist_m > 80.0:
        return False
    max_size = max(float(a["size_m2"]), float(b["size_m2"]), 1.0)
    if abs(float(a["size_m2"]) - float(b["size_m2"])) / max_size > 0.08:
        return False
    max_price = max(int(a["price_vnd"]), int(b["price_vnd"]), 1)
    if abs(int(a["price_vnd"]) - int(b["price_vnd"])) / max_price > 0.15:
        return False
    return True


def cluster_duplicates(
    listings: list[dict[str, Any]], today: date
) -> dict[str, tuple[str, bool]]:
    """
    Cluster active duplicate listings via Union-Find.
    Returns mapping: listing_id -> (canonical_cluster_id, is_canonical).
    """
    active = [x for x in listings if x.get("status") == "active"]
    result: dict[str, tuple[str, bool]] = {
        x["id"]: (x["id"], True) for x in listings
    }
    if len(active) < 2:
        return result

    uf = _UnionFind([x["id"] for x in active])
    for i in range(len(active)):
        for j in range(i + 1, len(active)):
            if are_duplicates(active[i], active[j]):
                uf.union(active[i]["id"], active[j]["id"])

    groups: dict[str, list[dict[str, Any]]] = {}
    for item in active:
        root = uf.find(item["id"])
        groups.setdefault(root, []).append(item)

    for members in groups.values():
        if len(members) == 1:
            lid = members[0]["id"]
            result[lid] = (lid, True)
            continue

        def _canon_key(item: dict[str, Any]) -> tuple[Any, ...]:
            slots = item.get("viewing_slots")
            if isinstance(slots, str):
                slots = json.loads(slots)
            fresh = 0 if _is_stale(item["price_updated_at"], today) else 1
            return (
                fresh,
                item["price_updated_at"],
                item["posted_at"],
                len(slots or []),
                -int(item["price_vnd"]),
                item["id"],
            )

        # Pick canonical with highest freshness/recency/slots/lowest price
        members_sorted = sorted(
            members,
            key=lambda x: (
                0 if _is_stale(x["price_updated_at"], today) else 1,
                x["price_updated_at"],
                x["posted_at"],
                len(json.loads(x["viewing_slots_json"]) if "viewing_slots_json" in x else (x.get("viewing_slots") or [])),
                -int(x["price_vnd"]),
            ),
            reverse=True,
        )
        canonical = members_sorted[0]
        cid = canonical["id"]
        for m in members_sorted:
            result[m["id"]] = (cid, m["id"] == cid)

    return result
