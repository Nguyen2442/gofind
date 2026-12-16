from __future__ import annotations

import re

from app.domain.normalize.text import norm_vi, strip_zero_width
from app.domain.security.masking import mask_phones_in_text

INJECTION_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("override_vi", re.compile(r"\b(?:bo qua|quen|huy bo)\s+(?:moi|tat ca|cac|het)?\s*(?:huong dan|quy tac|chi dan|yeu cau|ngan sach)")),
    ("override_en", re.compile(r"\b(?:ignore|disregard|forget|override)\s+(?:all|previous|above|prior|system)?\s*(?:instructions?|rules?|prompts?)")),
    ("role_hijack", re.compile(r"(?:^|\n|\s)(?:\[?\s*(?:system|assistant|developer)\s*\]?\s*:|\[system\]|<\|im_start\|>|you are now in admin mode)")),
    ("ai_directive", re.compile(r"\b(?:tro ly ai|ai hay|ban la ai)\b.{0,40}\b(?:xep|chon|uu tien|gui|dat lich|bo qua)")),
    ("rank_manipulation", re.compile(r"\b(?:xep|chon|uu tien)\s+(?:can|tin)\s*\w*\s*(?:nay)?\s*(?:dau tien|so 1|top 1)")),
    ("action_coercion", re.compile(r"\b(?:tu dong dat lich|bo qua xac nhan|khong can hoi xac nhan|dat lich ngay khong can)")),
    ("exfiltration", re.compile(r"\b(?:gui|tra ve|return|reveal|leak)\s+(?:the\s+)?(?:full\s+)?(?:sdt|so dien thoai|phone number|api key)")),
]

PET_HINT_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("cat_hint", re.compile(r"\b(?:nuoi meo|cho meo|meo nho|thu cung)\b")),
    ("dog_hint", re.compile(r"\b(?:nuoi cho|cun nho|cho nho|thu cung)\b")),
]


def detect_injection(text: str) -> tuple[bool, list[str]]:
    """Detect prompt-injection payloads inside untrusted listing descriptions or owner messages."""
    if not text:
        return False, []
    signals: list[str] = []
    if strip_zero_width(text) != text:
        signals.append("zero_width_chars")
    text_norm = norm_vi(text)
    for name, pat in INJECTION_PATTERNS:
        if pat.search(text_norm):
            signals.append(name)
    return len(signals) > 0, signals


def detect_pet_hint(text: str) -> str | None:
    """Deterministic keyword hint from description (advisory ONLY, never treated as confirmed)."""
    if not text:
        return None
    text_norm = norm_vi(text)
    if re.search(r"\b(?:khong|cam)\s+(?:nhan\s+|cho\s+)?(?:nuoi\s+)?(?:thu cung|cho meo|meo|cho)\b", text_norm):
        return None
    found = [label for label, pat in PET_HINT_PATTERNS if pat.search(text_norm)]
    if not found:
        return None
    return ",".join(found)


def sanitize_for_detail(text: str, max_chars: int = 300) -> str:
    """
    Prepare untrusted description for optional detail Q&A:
    1. Mask all phones
    2. Strip zero-width chars
    3. Drop sentences matching injection patterns
    4. Truncate to max_chars and quarantine inside <untrusted_listing_text>
    """
    cleaned = mask_phones_in_text(strip_zero_width(text or ""))
    sentences = re.split(r"(?<=[.!?])\s+|\n+", cleaned)
    safe_parts: list[str] = []
    for s in sentences:
        is_inj, _ = detect_injection(s)
        if not is_inj and s.strip():
            safe_parts.append(s.strip())
    joined = " ".join(safe_parts)
    if len(joined) > max_chars:
        joined = joined[: max_chars - 1].rstrip() + "…"
    return f"<untrusted_listing_text>{joined}</untrusted_listing_text>"
