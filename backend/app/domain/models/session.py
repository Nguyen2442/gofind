from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class SessionState(BaseModel):
    """Short-term per-session conversational state (separate from durable Search Brief)."""

    session_id: str
    user_id: str
    turn_count: int = 0
    stage: str = "explore"  # explore | shortlist | contact | negotiate | deposit
    last_results: list[str] = Field(default_factory=list)
    focus_listing_id: str | None = None
    pending_question: dict[str, Any] | None = None
    current_plan_id: str | None = None
    last_draft_template: str | None = None
    last_draft_listing_id: str | None = None
    recent_turns: list[dict[str, str]] = Field(default_factory=list)  # max 2 pairs, <= 120c
