from __future__ import annotations

from app.domain.services.clarify_detector import AmbiguityCandidate

FIELD_TIE_RANK: dict[str, int] = {
    "viewing_slot": 10,
    "relax": 9,
    "focus_listing_id": 8,
    "areas": 7,
    "budget_max_vnd": 6,
    "bedrooms": 5,
    "pets": 4,
    "intent": 3,
}


def compute_priority(q: AmbiguityCandidate) -> tuple[float, int, int]:
    """
    Exact priority formula:
      score = 100*blocks_commit + 50*is_conflict + 30*blocks_search
              + 20*info_gain - 10*has_safe_default
    Tie-breaker: conflict > action param > ref > areas > budget_max > bedrooms > optional.
    """
    is_conflict = 1 if q.ambiguity_type == "conflict" else 0
    score = (
        100.0 * (1 if q.blocks_commit else 0)
        + 50.0 * is_conflict
        + 30.0 * (1 if q.blocks_search else 0)
        + 20.0 * q.info_gain
        - 10.0 * (1 if q.has_safe_default else 0)
    )
    return (score, is_conflict, FIELD_TIE_RANK.get(q.field, 1))


def select_single_question(
    candidates: list[AmbiguityCandidate],
) -> AmbiguityCandidate | None:
    """Strictly returns AT MOST ONE highest-priority question per turn."""
    if not candidates:
        return None
    ranked = sorted(candidates, key=compute_priority, reverse=True)
    return ranked[0]
