from __future__ import annotations

import sqlite3
import uuid
from typing import Any

from app.infrastructure.clock import clock
from app.domain.security.masking import mask_phones_in_text


def _execute_book_viewing_in_tx(
    conn: sqlite3.Connection, *, action_id: str, params: dict[str, Any]
) -> dict[str, Any]:
    """
    INTERNAL EXECUTOR — MUST ONLY BE CALLED INSIDE ActionGateway.confirm() transaction.
    Enforces DB-level UNIQUE(listing_id, slot) to guarantee zero double-booking.
    """
    booking_id = f"BK-{uuid.uuid4().hex[:8].upper()}"
    now_iso = clock.now_iso()
    conn.execute(
        """
        INSERT INTO bookings(id, listing_id, slot, renter_id, action_id, created_at)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (booking_id, params["listing_id"], params["slot"], params["renter_id"], action_id, now_iso),
    )
    return {
        "booking_id": booking_id,
        "listing_id": params["listing_id"],
        "slot": params["slot"],
        "renter_id": params["renter_id"],
        "confirmed_at": now_iso,
    }


def _execute_send_owner_message_in_tx(
    conn: sqlite3.Connection, *, action_id: str, params: dict[str, Any]
) -> dict[str, Any]:
    """
    INTERNAL EXECUTOR — MUST ONLY BE CALLED INSIDE ActionGateway.confirm() transaction.
    Writes message to simulated owner outbox with phone masking guarantee.
    """
    msg_id = f"MSG-{uuid.uuid4().hex[:8].upper()}"
    now_iso = clock.now_iso()
    safe_text = mask_phones_in_text(params["text"])
    conn.execute(
        """
        INSERT INTO outbox(id, listing_id, owner_id, renter_id, message_text, action_id, sent_at)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (
            msg_id,
            params["listing_id"],
            params["owner_id"],
            params["renter_id"],
            safe_text,
            action_id,
            now_iso,
        ),
    )
    return {
        "outbox_id": msg_id,
        "listing_id": params["listing_id"],
        "owner_id": params["owner_id"],
        "sent_at": now_iso,
        "text": safe_text,
    }
