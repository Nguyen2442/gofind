from __future__ import annotations

from enum import Enum
from typing import Literal


class RiskTier(str, Enum):
    T0 = "T0"  # Read-only: search, filter, rank, compare, slots
    T1 = "T1"  # Draft: compose message, checklist, prepare card
    T2 = "T2"  # Third-party commitment: book_viewing, send_owner_message
    T3 = "T3"  # Financial / legal: deposit, sign contract (BLOCKED in prototype)


class Decision(str, Enum):
    DO = "DO"
    DO_WITH_ASSUMPTION = "DO_WITH_ASSUMPTION"
    DO_BROAD_AND_ASK = "DO_BROAD_AND_ASK"
    DO_DRAFT_WITH_PLACEHOLDER_AND_ASK = "DO_DRAFT_WITH_PLACEHOLDER_AND_ASK"
    CREATE_CONFIRM_CARD = "CREATE_CONFIRM_CARD"
    CREATE_CONFIRM_CARD_HIGHLIGHT_ASSUMPTION = "CREATE_CONFIRM_CARD_HIGHLIGHT_ASSUMPTION"
    ASK_FIRST = "ASK_FIRST"
    BLOCK_HUMAN_HANDOFF = "BLOCK_HUMAN_HANDOFF"


Certainty = Literal["high", "medium", "low"]


def decide(tier: RiskTier, certainty: Certainty) -> Decision:
    """Deterministic Risk x Certainty decision matrix."""
    if tier == RiskTier.T3:
        return Decision.BLOCK_HUMAN_HANDOFF
    if tier == RiskTier.T2:
        if certainty == "high":
            return Decision.CREATE_CONFIRM_CARD
        if certainty == "medium":
            return Decision.CREATE_CONFIRM_CARD_HIGHLIGHT_ASSUMPTION
        return Decision.ASK_FIRST
    if tier == RiskTier.T1:
        if certainty == "high":
            return Decision.DO
        if certainty == "medium":
            return Decision.DO_WITH_ASSUMPTION
        return Decision.DO_DRAFT_WITH_PLACEHOLDER_AND_ASK
    # T0 Read
    if certainty == "high":
        return Decision.DO
    if certainty == "medium":
        return Decision.DO_WITH_ASSUMPTION
    return Decision.DO_BROAD_AND_ASK
