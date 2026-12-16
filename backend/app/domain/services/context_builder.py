from __future__ import annotations

import re
from typing import Any

from app.domain.models.brief import SearchBrief
from app.domain.normalize.text import norm_vi
from app.domain.services.prompts import (
    COMPOSER_SYSTEM_PROMPT,
    DETAIL_SYSTEM_PROMPT,
    NLU_SYSTEM_PROMPT,
    format_listings_pipe_table,
)
from app.domain.models.session import SessionState

ANAPHORA_RE = re.compile(
    r"\b(?:do|nay|kia|tren|vua roi|thu \d|so \d|nhu cu|hon|nua|lai|thoi|doi|sua|tiep|no)\b"
)


def build_nlu_messages(
    *,
    text_redacted: str,
    brief: SearchBrief,
    session: SessionState,
) -> tuple[list[dict[str, str]], int]:
    """
    Build ultra-lean NLU messages:
    - Static English system prompt (~110 tokens)
    - Compact brief (omitted completely when empty!)
    - Zero history by default; conditional micro-window (<=2 pairs, 120c) ONLY when anaphora or pending_question exists.
    """
    lines: list[str] = []
    compact_b = brief.compact()
    if compact_b != "empty":
        lines.append(f"Brief:{compact_b}")
    pq_field = session.pending_question.get("field") if session.pending_question else None
    if pq_field:
        lines.append(f"PendingQ:{pq_field}")

    context_items = 1
    need_history = bool(pq_field) or bool(ANAPHORA_RE.search(norm_vi(text_redacted)))
    if need_history and session.recent_turns:
        hist_parts = [
            f"{t['role'][0].upper()}:{t['text'][:100]}" for t in session.recent_turns[-4:]
        ]
        lines.append("Hist:" + "|".join(hist_parts))
        context_items += len(hist_parts)

    lines.append(f"Msg:{text_redacted}")
    messages = [
        {"role": "system", "content": NLU_SYSTEM_PROMPT},
        {"role": "user", "content": "\n".join(lines)},
    ]
    return messages, context_items


def build_composer_messages(
    *,
    brief: SearchBrief,
    top_listings: list[dict[str, Any]],
    compare_table: dict[str, Any] | None,
    need_draft: bool,
    owner_name: str,
    custom_note: str | None,
    caveats: list[str],
) -> tuple[list[dict[str, str]], int]:
    """
    Build ultra-lean Composer messages (~145 input tokens total).
    Omits redundant Pick1Why prose, omits static caveats (appended by Python code at 0 tokens),
    and NEVER includes raw listing descriptions or phone numbers.
    """
    lines: list[str] = []
    if compare_table and compare_table.get("place_name"):
        lines.append(f"To:{compare_table['place_name']}")
    lines.append(format_listings_pipe_table(top_listings[:3]))

    meta = [f"Draft:{1 if need_draft else 0}"]
    if need_draft:
        meta.append(f"Owner:{owner_name}")
    pets = brief.get_value("pets")
    if pets:
        pet_vi = {"cat": "mèo", "dog": "chó"}
        meta.append(f"Pet:{','.join(pet_vi.get(p, p) for p in pets)}")
    lines.append("|".join(meta))

    if custom_note:
        lines.append(f"Note:{custom_note}")

    messages = [
        {"role": "system", "content": COMPOSER_SYSTEM_PROMPT},
        {"role": "user", "content": "\n".join(lines)},
    ]
    return messages, len(top_listings[:3])


def build_detail_messages(
    *,
    listing: dict[str, Any],
    sanitized_desc: str,
    user_question: str,
) -> tuple[list[dict[str, str]], int]:
    """Controlled detail Q&A with address_hint + quarantined <=420-char sanitized description."""
    br_lbl = "Studio" if int(listing["bedrooms"]) == 0 else f"{listing['bedrooms']}PN"
    addr = (listing.get("address_hint") or "").strip()
    user_content = "\n".join(
        [
            f"Listing: {listing['id']}|{listing['title']}|{listing['area']}|{addr}|{listing['price_vnd']/1_000_000:g}tr|{br_lbl}|{int(listing['size_m2'])}m2|pet={listing['pet_policy']}",
            f"Desc: {sanitized_desc}",
            f"Q: {user_question}",
        ]
    )
    messages = [
        {"role": "system", "content": DETAIL_SYSTEM_PROMPT},
        {"role": "user", "content": user_content},
    ]
    return messages, 1
