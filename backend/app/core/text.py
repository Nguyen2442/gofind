from __future__ import annotations

import re
import unicodedata

ZERO_WIDTH_RE = re.compile(r"[\u200b-\u200f\u202a-\u202e\ufeff]")


def strip_zero_width(text: str) -> str:
    return ZERO_WIDTH_RE.sub("", text or "")


def strip_accents(text: str) -> str:
    cleaned = strip_zero_width(text)
    cleaned = cleaned.replace("đ", "d").replace("Đ", "D")
    nfd = unicodedata.normalize("NFD", cleaned)
    return "".join(ch for ch in nfd if unicodedata.category(ch) != "Mn")


def norm_vi(text: str) -> str:
    s = strip_accents(text).lower()
    s = re.sub(r"\s+", " ", s).strip()
    return s
