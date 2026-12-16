from __future__ import annotations

import re
from pydantic import BaseModel

from app.domain.normalize.text import norm_vi

UNIT_MULTIPLIERS = {
    "ty": 1_000_000_000,
    "toi": 1_000_000_000,
    "trieu": 1_000_000,
    "tr": 1_000_000,
    "cu": 1_000_000,
    "m": 1_000_000,
    "nghin": 1_000,
    "ngan": 1_000,
    "k": 1_000,
}

AMOUNT_UNIT_RE = re.compile(
    r"(?<!\d)"
    r"(?P<int>\d+)"
    r"(?:[.,](?P<dec>\d+))?"
    r"\s*(?P<unit>ty|toi|trieu|tr|cu|nghin|ngan|k|m)(?![a-z])"
    r"(?:\s*(?P<ruoi>ruoi)\b|\s*(?P<tail>\d{1,3})\b)?",
    re.IGNORECASE,
)

CHUC_UNIT_RE = re.compile(r"\b(?:mot\s+)?chuc\s*(?P<unit>trieu|tr|cu|m)\b", re.IGNORECASE)
LARGE_INT_RE = re.compile(r"(?<!\d)(\d{1,3}(?:[.,]\d{3}){2,}|\d{7,12})(?!\d)")
BARE_SMALL_NUM_RE = re.compile(r"(?<!\d)(\d{1,3}(?:[.,]\d{1,2})?)(?!\d)")
RANGE_RE = re.compile(
    r"(?:tu\s+)?(?P<left>[^\-~]+?)\s*(?:den|\-|~)\s*(?P<right>.+)",
    re.IGNORECASE,
)
RANGE_TOI_RE = re.compile(
    r"(?:từ\s+|tu\s+)(?P<left>.+?)\s*(?:tới|toi)\s*(?P<right>.+)",
    re.IGNORECASE,
)
TOI_BILLION_ACCENT_RE = re.compile(r"\btỏi\b", re.IGNORECASE)

MAX_CUES = ("toi da", "duoi", "khong qua", "quay dau", "do lai", "<=", "it hon", "max")
MIN_CUES = ("tu ", "tren ", "it nhat", "toi thieu", ">=", "hon ")
APPROX_CUES = ("tam", "khoang", "co ", "loanh quanh", "xap xi")
VAGUE_MONEY_CUES = ("re", "mem", "binh dan", "phai chang", "vai dong", "vua tui")


class MoneyParseResult(BaseModel):
    min_vnd: int | None = None
    max_vnd: int | None = None
    exact_vnd: int | None = None
    confidence: float = 0.0
    is_ambiguous: bool = True
    raw: str
    assumption: str | None = None


def _parse_single_amount(
    text_norm: str, *, default_unit: str | None = None, assume_rental_million: bool = True
) -> tuple[int | None, str | None, float, str | None]:
    """Return (amount_vnd, detected_unit, confidence, assumption)."""
    if re.search(r"(?:^|\s)-\s*\d", text_norm):
        return None, None, 0.0, None

    m = AMOUNT_UNIT_RE.search(text_norm)
    if m:
        unit = m.group("unit").lower()
        mult = UNIT_MULTIPLIERS[unit]
        base_int = int(m.group("int"))
        dec = m.group("dec")
        ruoi = m.group("ruoi")
        tail = m.group("tail")

        if dec:
            val = int(round(float(f"{base_int}.{dec}") * mult))
        elif ruoi:
            val = base_int * mult + mult // 2
        elif tail:
            scale = 10 ** len(tail)
            val = base_int * mult + int(tail) * (mult // scale)
        else:
            val = base_int * mult
        return val, unit, 1.0, None

    mc = CHUC_UNIT_RE.search(text_norm)
    if mc:
        unit = mc.group("unit").lower()
        return 10 * UNIT_MULTIPLIERS[unit], unit, 0.85, "Hiểu 'chục' là 10 triệu VND"

    ml = LARGE_INT_RE.search(text_norm)
    if ml:
        digits = re.sub(r"[.,]", "", ml.group(1))
        return int(digits), "vnd", 1.0, None

    ms = BARE_SMALL_NUM_RE.search(text_norm)
    if ms:
        num = float(ms.group(1).replace(",", "."))
        if default_unit and default_unit in UNIT_MULTIPLIERS:
            return int(round(num * UNIT_MULTIPLIERS[default_unit])), default_unit, 1.0, None
        if assume_rental_million and 1 <= num <= 100:
            val = int(round(num * 1_000_000))
            disp = int(num) if num.is_integer() else num
            return (
                val,
                "trieu",
                0.7,
                f"Thiếu đơn vị tiền, tạm hiểu là {disp} triệu VND/tháng",
            )
    return None, None, 0.0, None


def parse_money_vi(raw: str, *, assume_rental_million: bool = True) -> MoneyParseResult:
    """Deterministically normalize Vietnamese rental money expressions."""
    cleaned = (raw or "").strip()
    if not cleaned:
        return MoneyParseResult(raw=raw, confidence=0.0, is_ambiguous=True)

    text_norm = norm_vi(cleaned)

    # Guard against explicit negative numbers at start (not ranges like "9 - 11.5tr")
    if re.match(r"^\s*-\s*\d", text_norm):
        return MoneyParseResult(raw=cleaned, confidence=0.0, is_ambiguous=True)

    # 1. Range check: "từ 8 đến 12 triệu", "8 - 12tr", "8~10 củ", "từ 8 tới 12tr"
    # Note: do NOT treat "1 tỏi 2" (billion slang) as a range!
    rm = None
    if not TOI_BILLION_ACCENT_RE.search(cleaned):
        rm = RANGE_RE.match(text_norm) or RANGE_TOI_RE.match(text_norm)
    if rm and not text_norm.startswith("-"):
        left_s = rm.group("left").strip()
        right_s = rm.group("right").strip()
        # Only treat as range if both sides contain digits
        if re.search(r"\d", left_s) and re.search(r"\d", right_s):
            r_val, r_unit, r_conf, r_asm = _parse_single_amount(
                right_s, assume_rental_million=assume_rental_million
            )
            l_val, _, l_conf, l_asm = _parse_single_amount(
                left_s, default_unit=r_unit, assume_rental_million=assume_rental_million
            )
            if l_val is not None and r_val is not None:
                lo, hi = (l_val, r_val) if l_val <= r_val else (r_val, l_val)
                conf = min(l_conf, r_conf)
                return MoneyParseResult(
                    min_vnd=lo,
                    max_vnd=hi,
                    exact_vnd=None,
                    confidence=conf,
                    is_ambiguous=conf < 0.9,
                    raw=cleaned,
                    assumption=l_asm or r_asm,
                )

    # 2. Single amount
    val, _, conf, asm = _parse_single_amount(
        text_norm, assume_rental_million=assume_rental_million
    )
    if val is None:
        return MoneyParseResult(raw=cleaned, confidence=0.0, is_ambiguous=True)

    is_max = any(cue in text_norm for cue in MAX_CUES)
    is_min = any(cue in text_norm for cue in MIN_CUES) and not is_max
    is_approx = any(cue in text_norm for cue in APPROX_CUES)

    if is_max:
        return MoneyParseResult(
            max_vnd=val,
            exact_vnd=val,
            confidence=conf,
            is_ambiguous=conf < 0.9,
            raw=cleaned,
            assumption=asm,
        )
    if is_min:
        return MoneyParseResult(
            min_vnd=val,
            exact_vnd=val,
            confidence=conf,
            is_ambiguous=conf < 0.9,
            raw=cleaned,
            assumption=asm,
        )
    if is_approx:
        eff_conf = min(conf, 0.85)
        return MoneyParseResult(
            max_vnd=val,
            exact_vnd=val,
            confidence=eff_conf,
            is_ambiguous=eff_conf < 0.8,
            raw=cleaned,
            assumption=asm or f"Hiểu '{cleaned}' là tối đa khoảng {val // 1_000_000:g} triệu VND",
        )

    return MoneyParseResult(
        max_vnd=val,
        exact_vnd=val,
        confidence=conf,
        is_ambiguous=conf < 0.9,
        raw=cleaned,
        assumption=asm,
    )
