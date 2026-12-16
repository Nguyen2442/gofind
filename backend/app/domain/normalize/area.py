from __future__ import annotations

import re
from typing import Any

from app.domain.normalize.text import norm_vi

ADMIN_PREFIX_RE = re.compile(r"^(?:quan|q\.?|huyen|h\.?|tp\.?|thanh pho)\s*")


def _area_initials(area_norm: str) -> str:
    stripped = ADMIN_PREFIX_RE.sub("", area_norm).strip()
    parts = stripped.split()
    if len(parts) >= 2:
        return "".join(p[0] for p in parts if p)
    return stripped


def _area_compact_code(area_norm: str) -> list[str]:
    """Generate dynamic normalized keys for any DB area without hard-coding area names."""
    codes = {area_norm}
    stripped = ADMIN_PREFIX_RE.sub("", area_norm).strip()
    if stripped:
        codes.add(stripped)
    if area_norm.startswith("quan ") and stripped.isdigit():
        codes.add(f"q{stripped}")
        codes.add(f"q.{stripped}")
    initials = _area_initials(area_norm)
    if len(initials) >= 2:
        codes.add(initials)
    return list(codes)


def resolve_areas(raw_span: str, available_areas: list[str]) -> tuple[list[str], list[str]]:
    """
    Resolve Vietnamese area names strictly against LIVE DB available_areas.
    Returns (matched_canonical_areas, unmatched_tokens).
    """
    if not raw_span or not available_areas:
        return [], []

    span_norm = norm_vi(raw_span)
    # Build lookup from live DB areas
    canon_by_norm: dict[str, str] = {}
    code_to_canon: dict[str, str] = {}
    for a in available_areas:
        an = norm_vi(a)
        canon_by_norm[an] = a
        for code in _area_compact_code(an):
            # Only bind unambiguous short codes
            if code not in code_to_canon:
                code_to_canon[code] = a

    matched: list[str] = []

    # 1. Substring phrase match (longest first) for multi-word area names
    for an in sorted(canon_by_norm.keys(), key=len, reverse=True):
        if re.search(rf"(?<!\w){re.escape(an)}(?!\w)", span_norm):
            canon = canon_by_norm[an]
            if canon not in matched:
                matched.append(canon)

    # 2. Split clauses on Vietnamese conjunctions/delimiters for abbreviations & unmatched detection
    clauses = re.split(r"[,;/|]|\b(?:hoac|hay|va|voi|or)\b", span_norm)
    unmatched: list[str] = []
    for cl in clauses:
        cl_clean = re.sub(r"\b(?:o|tai|khu vuc|khu|vung|gan|quan|duong)\b", " ", cl).strip()
        cl_full = cl.strip()
        if not cl_full:
            continue
        # Check if already matched by phrase match
        if any(norm_vi(m) in cl_full or ADMIN_PREFIX_RE.sub("", norm_vi(m)) in cl_full for m in matched):
            continue
        # Try code lookup on full or cleaned clause
        found = code_to_canon.get(cl_full) or code_to_canon.get(cl_clean)
        if not found:
            # Try qN pattern inside clause
            qm = re.search(r"\bq\.?\s*(\d{1,2})\b", cl_full)
            if qm:
                found = code_to_canon.get(f"q{qm.group(1)}")
        if found:
            if found not in matched:
                matched.append(found)
        elif cl_clean and len(cl_clean) >= 2:
            unmatched.append(cl_clean)

    return matched, unmatched


def resolve_place(raw_span: str, places: list[dict[str, Any]]) -> dict[str, Any] | None:
    """
    Resolve a landmark/place strictly against LIVE DB places (name + aliases).
    NEVER guesses if the place does not exist in DB!
    """
    if not raw_span or not places:
        return None
    span_norm = norm_vi(raw_span)
    # Strip leading prepositions
    span_clean = re.sub(r"^(?:toi|den|ra|gan|o|tai|khu vuc|cach)\s+", "", span_norm).strip()

    best_match: tuple[int, dict[str, Any]] | None = None
    for place in places:
        candidates = [norm_vi(place["name"])] + [
            norm_vi(alias) for alias in place.get("aliases", [])
        ]
        for cand in candidates:
            if not cand:
                continue
            if span_clean == cand or span_norm == cand:
                return place
            if re.search(rf"(?<!\w){re.escape(cand)}(?!\w)", span_norm):
                score = len(cand)
                if best_match is None or score > best_match[0]:
                    best_match = (score, place)
    return best_match[1] if best_match else None
