from __future__ import annotations

import re

from app.domain.security.masking import VN_PHONE_RE

EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b")
CCCD_RE = re.compile(r"(?<!\d)0\d{11}(?!\d)")
BANK_ACCT_RE = re.compile(
    r"(?i)\b(stk|số\s*tài\s*khoản|so\s*tai\s*khoan|tk\s*ngân\s*hàng|tk\s*ngan\s*hang)\s*[:\-]?\s*(\d[\d\s.\-]{6,18}\d)"
)


def redact_user_pii(text: str) -> tuple[str, list[str]]:
    """Redact user's personal PII before persisting to memory or sending to any LLM."""
    if not text:
        return "", []
    redacted_types: list[str] = []
    out = text

    def _phone_sub(_: re.Match[str]) -> str:
        if "phone" not in redacted_types:
            redacted_types.append("phone")
        return "[SĐT_ĐÃ_ẨN]"

    def _email_sub(_: re.Match[str]) -> str:
        if "email" not in redacted_types:
            redacted_types.append("email")
        return "[EMAIL_ĐÃ_ẨN]"

    def _cccd_sub(_: re.Match[str]) -> str:
        if "cccd" not in redacted_types:
            redacted_types.append("cccd")
        return "[CCCD_ĐÃ_ẨN]"

    def _bank_sub(m: re.Match[str]) -> str:
        if "bank_account" not in redacted_types:
            redacted_types.append("bank_account")
        return f"{m.group(1)}: [STK_ĐÃ_ẨN]"

    out = BANK_ACCT_RE.sub(_bank_sub, out)
    out = CCCD_RE.sub(_cccd_sub, out)
    out = EMAIL_RE.sub(_email_sub, out)
    out = VN_PHONE_RE.sub(_phone_sub, out)
    return out, redacted_types
