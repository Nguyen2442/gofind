from __future__ import annotations

import re
from typing import Any

# Matches Vietnamese mobile (03/05/07/08/09 + 8 digits) and landline (02 + 8-9 digits),
# with optional +84 / (+84) / 0084 / 84 prefix and separators (space, ., -, _, /, parentheses).
# Uses (?<!\d) and (?!\d) plus VN prefix constraints to avoid matching prices (11.500.000),
# dates (2026-12-19), or GPS coordinates (10.8012).
VN_PHONE_RE = re.compile(
    r"(?<!\d)"
    r"(?:"
    r"(?:\(\s*\+?84\s*\)|\+0?0?84|\b0084|\b84)"
    r"[\s.\-_/]*"
    r"(?:\(\s*0\s*\)[\s.\-_/]*)?"
    r"(?P<intl_body>(?:3|5|7|8|9)(?:[\s.\-_/]*\d){8}|2(?:[\s.\-_/]*\d){8,9})"
    r"|"
    r"\(?0(?P<local_body>(?:3|5|7|8|9)\)?(?:[\s.\-_/]*\d){8}|2\)?(?:[\s.\-_/]*\d){8,9})"
    r")"
    r"(?!\d)"
)


def _normalize_match_to_local_digits(match: re.Match[str]) -> str:
    body = match.group("intl_body") or match.group("local_body") or ""
    digits_body = re.sub(r"\D", "", body)
    return "0" + digits_body


def mask_digits(local_digits: str) -> str:
    """Keep first 3 and last 3 digits: 0901234567 -> 090****567."""
    digits = re.sub(r"\D", "", local_digits)
    if digits.startswith("84") and len(digits) in (11, 12):
        digits = "0" + digits[2:]
    if len(digits) < 7:
        return "***"
    middle = "*" * (len(digits) - 6)
    return f"{digits[:3]}{middle}{digits[-3:]}"


def mask_phone(raw_phone: str) -> str:
    """Mask a single phone field value."""
    if not raw_phone:
        return ""
    m = VN_PHONE_RE.search(raw_phone)
    if m:
        return mask_digits(_normalize_match_to_local_digits(m))
    digits = re.sub(r"\D", "", raw_phone)
    if len(digits) >= 7:
        return mask_digits(digits)
    return raw_phone


def mask_phones_in_text(text: str) -> str:
    """Mask all Vietnamese phone numbers embedded inside arbitrary free text."""
    if not text:
        return text

    def _repl(match: re.Match[str]) -> str:
        return mask_digits(_normalize_match_to_local_digits(match))

    return VN_PHONE_RE.sub(_repl, text)


def contains_unmasked_phone(text: str) -> bool:
    if not text:
        return False
    return VN_PHONE_RE.search(text) is not None


def scrub_phones_in_obj(obj: Any) -> Any:
    """Recursively mask any VN phone numbers inside dict/list/str structures."""
    if isinstance(obj, str):
        return mask_phones_in_text(obj)
    if isinstance(obj, list):
        return [scrub_phones_in_obj(x) for x in obj]
    if isinstance(obj, dict):
        return {k: scrub_phones_in_obj(v) for k, v in obj.items()}
    return obj
