from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

from app.config import VN_TZ_NAME

VN_TZ = ZoneInfo(VN_TZ_NAME)


class Clock:
    """Centralized Vietnam timezone clock that judges can override."""

    def __init__(self) -> None:
        self._override: datetime | None = None

    def set_override(self, iso_dt: str | None) -> datetime | None:
        if iso_dt is None or str(iso_dt).strip() == "":
            self._override = None
            return None
        parsed = datetime.fromisoformat(iso_dt.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=VN_TZ)
        else:
            parsed = parsed.astimezone(VN_TZ)
        self._override = parsed
        return self._override

    def is_overridden(self) -> bool:
        return self._override is not None

    def now(self) -> datetime:
        if self._override is not None:
            return self._override
        return datetime.now(VN_TZ)

    def now_iso(self) -> str:
        return self.now().isoformat(timespec="seconds")


clock = Clock()
