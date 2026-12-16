from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

RoleType = Literal["guest", "renter", "owner", "model", "audit", "log"]


@dataclass(frozen=True)
class Viewer:
    """Mandatory viewer identity for EVERY data-layer read. Prevents accidental phone leaks."""

    role: RoleType
    user_id: str | None = None


def can_see_raw_phone(viewer: Viewer, listing_owner_id: str) -> bool:
    """Only the owning landlord of a listing may see unmasked contact phone numbers."""
    return (
        viewer.role == "owner"
        and viewer.user_id is not None
        and viewer.user_id == listing_owner_id
    )
