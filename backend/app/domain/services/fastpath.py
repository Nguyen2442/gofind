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
    r"\b(?:(?:dat\s+lich(?:\s+xem)?|hen(?:\s+lich)?\s+xem)\s+)?"
    r"(?:(?:can|nha|tin)\s*(?:thu|so)\s*(?P<num>\d+)\b|(?:can|nha)\s*(?P<word>dau tien|thu nhat|cuoi cung|cuoi)\b)"
)
LISTING_ID_SELECT_RE = re.compile(
    r"\b(?:chon|dat\s+lich(?:\s+xem)?|hen(?:\s+lich)?(?:\s+xem)?)\s+(?:can\s+|tin\s+|nha\s+)?(?P<lid>l\d{3})\b"
)
FORGET_RE = re.compile(
    r"\b(?:quen|xoa|bo)\s+(?:tieu chi\s+)?(?P<field>ngan sach|gia|tien|khu vuc|quan|phong ngu|pn|thu cung|meo|cho|pet|moc|dia diem|dien tich)\b"
)
CHAT_META_RE = re.compile(
    r"\b(?:"
    r"xin\s+chao|chao\s+ban|chao\s+gofind|chao\s+ad|hello|hi|hey"
    r"|cam\s+on(?:\s+ban|\s+nhieu)?|thanks|thank\s+you"
    r"|ban\s+la\s+ai|ban\s+lam\s+duoc\s+gi|huong\s+dan(?:\s+su\s+dung)?"
    r")\b"
)
CHAT_META_STOPWORDS = {
    "xin", "chao", "gofind", "ban", "lam", "gi", "la", "ai", "cam", "on", "nhieu", "huong", "dan", "the", "nao",
}

RECALL_MEMORY_RE = re.compile(
    r"\b(?:"
    r"(?:dang\s+)?nho\s+gi(?:\s+ve\s+(?:toi|minh|em))?"
    r"|(?:xem\s+lai\s+|xem\s+|hien\s+thi\s+)?(?:bo\s+nho|search\s+brief)"
    r"|(?:nhu\s+cau|tieu\s+chi)(?:\s+(?:da\s+luu|hien\s+tai|tim\s+nha|cua\s+(?:toi|minh|em)))+"
    r")\b"
)

RECALL_SHORTLIST_RE = re.compile(
    r"\b(?:"
    r"shortlist(?:\s+cua\s+(?:toi|minh|em))?"
    r"|(?:danh\s+sach|cac\s+can|nhung\s+can|tin)\s+(?:da\s+luu|yeu\s+thich|shortlist)"
    r")\b"
)

RECALL_SEEN_RE = re.compile(
    r"\b(?:"
    r"(?:da\s+xem)\s+(?:nhung\s+|cac\s+)?(?:can|nha|tin|phong)\s*(?:nao)?"
    r"|(?:lich\s+su)\s+(?:xem\s+nha|tin\s+da\s+xem|tim\s+kiem|cua\s+(?:toi|minh|em))"
    r"|(?:nhung\s+|cac\s+)(?:can|tin|nha)\s+da\s+xem"
    r")\b"
)

RECALL_ACTIONS_RE = re.compile(
    r"\b(?:"
    r"lich\s+hen(?:\s+xem\s+nha)?(?:\s+cua\s+(?:toi|minh|em))?"
    r"|lich\s+su\s+(?:dat\s+lich|lien\s+he|nhan\s+tin)"
    r"|da\s+dat\s+lich(?:\s+(?:xem|can|nha|nao))*"
    r"|da\s+nhan(?:\s+tin)?(?:\s+cho)?\s+chu\s+nha(?:\s+nao)?"
    r"|tin\s+nhan\s+da\s+gui"
    r")\b"
)

HISTORY_EXTRA_STOPWORDS = {
    "cua", "ve", "la", "gi", "dang", "nhung", "cac", "lai",
    "ai", "gofind", "he", "thong", "tro", "ly", "danh", "sach",
    "xem", "hien", "thi", "cho", "biet", "ke", "ten", "thong", "tin",
}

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


def has_residual_meaning(
    text_norm: str, matched_span: str, *, extra_stopwords: set[str] | None = None
) -> bool:
    """
    Residual Guard: strips matched pattern, punctuation, and Vietnamese polite fillers.
    If any meaningful tokens remain (e.g. 'nhưng hỏi chủ phí gửi xe'), escalates to LLM NLU
    so FastPath NEVER drops user nuance!
    """
    stopwords = POLITE_STOPWORDS | extra_stopwords if extra_stopwords else POLITE_STOPWORDS
    rem = text_norm.replace(matched_span, " ")
    rem = re.sub(r"[^a-z0-9\s]", " ", rem)
    tokens = [t for t in rem.split() if t and t not in stopwords]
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

    # FP-3: Short ordinal reference ("Căn thứ 2 đi", "Đặt lịch xem căn đầu tiên")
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

    # FP-3b: Direct listing ID selection / booking ("Đặt lịch căn L001", "Xem căn L024")
    lm = LISTING_ID_SELECT_RE.search(low)
    if lm and not has_residual_meaning(low, lm.group(0)):
        return {
            "type": "quick_reply",
            "payload": {
                "kind": "select_listing",
                "field": "focus_listing_id",
                "value": lm.group("lid").upper(),
                "label": text_redacted,
            },
        }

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

    # FP-6b: Typed text matching a pending question option label cleanly ("Giữ 12 triệu", "Đổi sang 15 triệu")
    if pq and pq.get("options") and len(low.split()) <= 7:
        clean_in = re.sub(r"[^a-z0-9\s]", " ", low).strip()
        clean_in = re.sub(r"\s+", " ", clean_in)
        for opt in pq.get("options", []):
            lbl_norm = norm_vi(str(opt.get("label", "")))
            lbl_base = re.sub(r"\(\+\d+.*?\)", "", lbl_norm)  # strip '(+12 căn)' count suffix if present
            lbl_clean = re.sub(r"\s+", " ", re.sub(r"[^a-z0-9\s]", " ", lbl_base)).strip()
            if clean_in and lbl_clean and clean_in == lbl_clean:
                return {"type": "quick_reply", "payload": opt["quick_reply"]}

    # FP-7: Recall user's stored Search Brief / memory (0 tokens!)
    rm = RECALL_MEMORY_RE.search(low)
    if rm and not has_residual_meaning(low, rm.group(0), extra_stopwords=HISTORY_EXTRA_STOPWORDS):
        return {"type": "recall_memory"}

    # FP-8: Recall shortlisted or previously seen listings (0 tokens!)
    rs = RECALL_SHORTLIST_RE.search(low)
    if rs and not has_residual_meaning(low, rs.group(0), extra_stopwords=HISTORY_EXTRA_STOPWORDS):
        return {"type": "recall_listings_history", "scope": "shortlist"}

    rseen = RECALL_SEEN_RE.search(low)
    if rseen and not has_residual_meaning(low, rseen.group(0), extra_stopwords=HISTORY_EXTRA_STOPWORDS):
        return {"type": "recall_listings_history", "scope": "seen"}

    # FP-9: Recall confirmed viewing bookings & sent owner messages (0 tokens!)
    ra = RECALL_ACTIONS_RE.search(low)
    if ra and not has_residual_meaning(low, ra.group(0), extra_stopwords=HISTORY_EXTRA_STOPWORDS):
        return {"type": "recall_actions_history"}

    # FP-10: Pure conversational greeting / thanks / help (0 tokens, <5ms!)
    cm = CHAT_META_RE.search(low)
    if cm and not has_residual_meaning(low, cm.group(0), extra_stopwords=CHAT_META_STOPWORDS):
        kind = "thanks" if any(k in low for k in ("cam on", "thanks", "thank")) else "greeting"
        return {"type": "chat_meta", "kind": kind}

    return None
