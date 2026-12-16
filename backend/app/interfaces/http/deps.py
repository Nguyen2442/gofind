from __future__ import annotations

from fastapi import Header

from app import config
from app.infrastructure.persistence.listing_repo import RoleType, Viewer
from app.infrastructure.persistence.db import db


def get_viewer(
    x_viewer_role: str | None = Header(default=None),
    x_viewer_user_id: str | None = Header(default=None),
) -> Viewer:
    """
    Resolve active viewer role & user_id from persisted JudgeBar state
    (or test headers). Never accepts client flags like 'show_raw_phone'.
    """
    active = db.get_state(
        "active_role", {"role": config.DEFAULT_ROLE, "user_id": config.DEFAULT_USER_ID}
    )
    role_raw = (x_viewer_role or active.get("role") or config.DEFAULT_ROLE).lower()
    if role_raw not in ("guest", "renter", "owner"):
        role_raw = "guest"
    role: RoleType = role_raw  # type: ignore[assignment]

    if role == "guest":
        uid = None
    else:
        uid = x_viewer_user_id or active.get("user_id") or (config.DEFAULT_USER_ID if role == "renter" else None)
    return Viewer(role=role, user_id=uid)
