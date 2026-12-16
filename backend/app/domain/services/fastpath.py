from __future__ import annotations

import re
from datetime import datetime
from typing import Any

from app.domain.models.brief import SearchBrief
from app.domain.normalize.datetime_vi import parse_datetime_vi
from app.domain.normalize.money import parse_money_vi
from app.domain.normalize.text import norm_vi
from app.domain.models.session import SessionState

POLITE_STOPWORDS = {
    "a", "ạ", "nhe", "nha", "di", "giup", "minh", "toi", "em", "anh", "chi",
    "voi", "oi", "duoc", "khong", "ko", "k", "ban", "ha", "nhe", "luon", "ngay",
    "xem", "thu", "cai", "nay", "cho", "hien", "tai", "bay", "gio", "vay", "thi",
    "co", "con", "nao", "khac", "nua", "chua", "da", "roi", "can", "nha", "tin",
    "vui", "long", "ok", "oke", "dong", "y", "chon", "giu", "doi", "sang", "muc",
}

NEW_LISTINGS_RE = re.compile(
    r"\b(?:co\s+)?(?:can|nha|tin|phong)\s*(?:nao\s+)?moi(?:\s+dang|\s+len|\s+cap\s+nhat)?\b"
)
ORDINAL_RE = re.compile(
    r"\b(?:can|nha|tin)\s*(?:thu|so)\s*(?P<num>\d+)\b|\b(?:can|nha)\s*(?P<word>dau tien|thu nhat|cuoi cung|cuoi)\b"
)
FORGET_RE = re.compile(
    r"\b(?:quen|xoa|bo)\s+(?:tieu chi\s+)?(?P<field>ngan sach|gia|tien|khu vuc|quan|phong ngu|pn|thu cung|meo|cho|pet|moc|dia diem|dien tich)\b"
)

FORGET_FIELD_MAP = {
    "ngan sach": "budget_max_vnd",
    "gia": "budget_max_vnd",
    "tien": "budget_max_vnd",
    "khu vuc": "areas",
    "quan": "areas",
    "phong ngu": "bedrooms",
    "pn": "bedrooms",
    "thu cung": "pets",
    "meo": "pets",
    "cho": "pets",
    "pet": "pets",
    "moc": "commute_place",
    "dia diem": "commute_place",
    "dien tich": "size_min_m2",
}


def has_residual_meaning(text_norm: str, matched_span: str) -> bool:
    """
    Residual Guard: strips matched pattern, punctuation, and Vietnamese polite fillers.
    If any meaningful tokens remain (e.g. 'nhưng hỏi chủ phí gửi xe'), escalates to LLM NLU
    so FastPath NEVER drops user nuance!
    """
    rem = text_norm.replace(matched_span, " ")
    rem = re.sub(r"[^a-z0-9\s]", " ", rem)
    tokens = [t for t in rem.split() if t and t not in POLITE_STOPWORDS]
    return len(tokens) > 0


def try_fastpath(
    *,
    text_redacted: str | None,
    quick_reply: dict[str, Any] | None,
    brief: SearchBrief,
    session: SessionState,
    now: datetime,
) -> dict[str, Any] | None:
    """
    Zero-token deterministic FastPath Router.
    Returns structured FastPath action dict if matched cleanly with zero residual meaning, else None.
    """
    # FP-1: Structured Quick-Reply click (always 0 tokens, 100% precision)
    if quick_reply is not None:
        return {"type": "quick_reply", "payload": quick_reply}

    if not text_redacted:
        return None

    low = norm_vi(text_redacted)

    # FP-2: "Có căn nào mới không?" (must have no extra constraints!)
    nm = NEW_LISTINGS_RE.search(low)
    if nm and not has_residual_meaning(low, nm.group(0)):
        return {"type": "search_new"}

    # FP-3: Short ordinal reference ("Căn thứ 2 đi", "Căn đầu tiên")
    om = ORDINAL_RE.search(low)
    if om and not has_residual_meaning(low, om.group(0)):
        idx: int
        if om.group("num"):
            idx = int(om.group("num")) - 1
        elif om.group("word") in ("dau tien", "thu nhat"):
            idx = 0
        else:
            idx = -1
        return {"type": "select_ordinal", "index": idx, "raw": om.group(0)}

    # FP-4: "Quên ngân sách đi" / "Xóa tiêu chí thú cưng"
    fm = FORGET_RE.search(low)
    if fm and not has_residual_meaning(low, fm.group(0)):
        field = FORGET_FIELD_MAP.get(fm.group("field"))
        if field:
            return {"type": "forget_criterion", "field": field}

    # FP-5: Direct slot answer to pending viewing_slot question ("9h", "09:00", "3h chiều")
    pq = session.pending_question
    if pq and pq.get("field") == "viewing_slot":
        dt_res = parse_datetime_vi(text_redacted, now)
        if dt_res.time_exact is not None and len(low.split()) <= 4:
            target_hhmm = dt_res.time_exact.strftime("%H:%M")
            for opt in pq.get("options", []):
                qr = opt.get("quick_reply", {})
                val = str(qr.get("value", ""))
                if f"T{target_hhmm}" in val:
                    return {"type": "quick_reply", "payload": qr}

    # FP-6: Direct conflict resolution answer ("12 triệu", "15 củ")
    if pq and pq.get("ambiguity_type") == "conflict" and brief.conflicts:
        conf = brief.conflicts[0]
        if conf.field in ("budget_max_vnd", "budget_min_vnd") and len(low.split()) <= 5:
            m_res = parse_money_vi(text_redacted)
            if m_res.exact_vnd in (conf.confirmed_value, conf.candidate_value):
                return {
                    "type": "quick_reply",
                    "payload": {
                        "kind": "resolve_conflict",
                        "field": conf.field,
                        "value": m_res.exact_vnd,
                        "label": text_redacted,
                    },
                }

    return None
