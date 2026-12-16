from __future__ import annotations

import re
from typing import Any

from app.brief.models import SearchBrief
from app.core.text import norm_vi
from app.llm.prompts import (
    COMPOSER_SYSTEM_PROMPT,
    DETAIL_SYSTEM_PROMPT,
    NLU_SYSTEM_PROMPT,
    format_listings_pipe_table,
)
from app.pipeline.session import SessionState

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
    - Static English system prompt (~115 tokens)
    - Compact brief (omits missing fields; 'empty' = 1 token!)
    - Zero history by default; conditional micro-window (<=2 pairs, 120c) ONLY when anaphora or pending_question exists.
    """
    lines = [f"Brief: {brief.compact()}"]
    pq_field = session.pending_question.get("field") if session.pending_question else "none"
    if pq_field != "none":
        lines.append(f"PendingQ: {pq_field}")

    context_items = 1
    need_history = (pq_field != "none") or bool(ANAPHORA_RE.search(norm_vi(text_redacted)))
    if need_history and session.recent_turns:
        hist_parts = [
            f"{t['role'][0].upper()}:{t['text'][:120]}" for t in session.recent_turns[-4:]
        ]
        lines.append("Hist: " + " | ".join(hist_parts))
        context_items += len(hist_parts)

    lines.append(f"Msg: {text_redacted}")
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
    Build ultra-lean Composer messages using pipe-delimited rows (~28 tokens/listing).
    NEVER includes raw listing descriptions or phone numbers.
    """
    table_str = format_listings_pipe_table(top_listings[:3])
    place_line = "none"
    if compare_table:
        if compare_table.get("place_name"):
            place_line = f"{compare_table['place_name']} (est)"
        elif compare_table.get("unresolved_place"):
            place_line = f"Chưa có dữ liệu địa điểm '{compare_table['unresolved_place']}'"

    pick1_why = ", ".join(top_listings[0].get("rank_reasons", [])) if top_listings else "none"
    cav_str = "; ".join(caveats[:3]) if caveats else "none"

    user_content = "\n".join(
        [
            f"Brief: {brief.compact()}",
            f"Place: {place_line}",
            "Top:",
            table_str,
            f"Pick1Why: {pick1_why}",
            f"Owner: {owner_name}",
            f"NeedDraft: {'yes' if need_draft else 'no'}",
            f"Note: {custom_note or 'none'}",
            f"Caveats: {cav_str}",
        ]
    )
    messages = [
        {"role": "system", "content": COMPOSER_SYSTEM_PROMPT},
        {"role": "user", "content": user_content},
    ]
    return messages, len(top_listings[:3])


def build_detail_messages(
    *,
    listing: dict[str, Any],
    sanitized_desc: str,
    user_question: str,
) -> tuple[list[dict[str, str]], int]:
    """Controlled detail Q&A with quarantined <=300-char sanitized description."""
    user_content = "\n".join(
        [
            f"Listing: {listing['id']}|{listing['title']}|{listing['area']}|{listing['price_vnd']/1_000_000:g}tr|{listing['bedrooms']}PN|{int(listing['size_m2'])}m2|pet={listing['pet_policy']}",
            f"Desc: {sanitized_desc}",
            f"Q: {user_question}",
        ]
    )
    messages = [
        {"role": "system", "content": DETAIL_SYSTEM_PROMPT},
        {"role": "user", "content": user_content},
    ]
    return messages, 1
