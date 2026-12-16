from __future__ import annotations

import re
from datetime import date, datetime, time, timedelta
from pydantic import BaseModel

from app.domain.normalize.text import norm_vi

WEEKDAY_PATTERNS: list[tuple[re.Pattern[str], int]] = [
    (re.compile(r"\b(?:thu\s*2|thu\s*hai|t2)\b"), 0),
    (re.compile(r"\b(?:thu\s*3|thu\s*ba|t3)\b"), 1),
    (re.compile(r"\b(?:thu\s*4|thu\s*tu|thu\s*bon|t4)\b"), 2),
    (re.compile(r"\b(?:thu\s*5|thu\s*nam|t5)\b"), 3),
    (re.compile(r"\b(?:thu\s*6|thu\s*sau|t6)\b"), 4),
    (re.compile(r"\b(?:thu\s*7|thu\s*bay|t7)\b"), 5),
    (re.compile(r"\b(?:chu\s*nhat|cn)\b"), 6),
]

EXPLICIT_DATE_RE = re.compile(
    r"(?:ngay\s*)?(?P<day>\d{1,2})\s*(?:[/\-]|thang\s*)(?P<month>\d{1,2})(?:\s*(?:[/\-]|nam\s*)(?P<year>\d{4}))?"
)

EXPLICIT_TIME_RE = re.compile(
    r"(?<!\d)(?P<hour>\d{1,2})\s*(?:(?P<sep>h|g|gio|:)\s*(?P<minute>\d{1,2})?)\s*(?P<period>sang|trua|chieu|toi|am|pm)?\b",
    re.IGNORECASE,
)

TIME_WINDOWS: dict[str, tuple[time, time]] = {
    "sang": (time(7, 0), time(12, 0)),
    "trua": (time(11, 30), time(13, 30)),
    "chieu": (time(13, 0), time(17, 59)),
    "toi": (time(18, 0), time(21, 30)),
}


class DateTimeParseResult(BaseModel):
    dates: list[date] = []
    time_exact: time | None = None
    time_window: tuple[time, time] | None = None
    confidence: float = 0.0
    is_ambiguous: bool = True
    assumption: str | None = None
    raw: str


def _parse_time_component(
    text_norm: str,
) -> tuple[time | None, tuple[time, time] | None, bool, str | None]:
    """Return (time_exact, time_window, time_ambiguous, assumption)."""
    tm = EXPLICIT_TIME_RE.search(text_norm)
    if tm:
        # Guard against matching a date like 20/12 or weekday like t7
        hour = int(tm.group("hour"))
        minute_s = tm.group("minute")
        minute = int(minute_s) if minute_s else 0
        period = (tm.group("period") or "").lower()
        if 0 <= hour <= 23 and 0 <= minute <= 59:
            amb = False
            asm = None
            if period in ("chieu", "toi", "pm") and 1 <= hour <= 11:
                hour += 12
            elif period in ("sang", "am") and hour == 12:
                hour = 0
            elif not period and 1 <= hour <= 6:
                # Ambiguous e.g. "3h" without sáng/chiều; rental viewing usually afternoon
                amb = True
                asm = f"'{hour}h' không ghi buổi, có thể là {hour + 12:02d}:{minute:02d}"
            return time(hour, minute), None, amb, asm

    for kw, window in TIME_WINDOWS.items():
        if re.search(rf"\b{kw}\b", text_norm):
            return None, window, False, None

    return None, None, False, None


def parse_datetime_vi(raw: str, now: datetime) -> DateTimeParseResult:
    """Deterministically normalize Vietnamese date/time expressions anchored to Clock.now()."""
    cleaned = (raw or "").strip()
    if not cleaned:
        return DateTimeParseResult(raw=raw, confidence=0.0, is_ambiguous=True)

    text_norm = norm_vi(cleaned)
    today = now.date()
    monday_this_week = today - timedelta(days=today.weekday())

    dates: list[date] = []
    conf = 0.0
    amb = False
    asm: str | None = None

    # 1. Explicit date dd/mm(/yyyy)
    dm = EXPLICIT_DATE_RE.search(text_norm)
    if dm:
        day = int(dm.group("day"))
        month = int(dm.group("month"))
        year_s = dm.group("year")
        year = int(year_s) if year_s else today.year
        try:
            d = date(year, month, day)
            if not year_s and d < today:
                d = date(year + 1, month, day)
            dates = [d]
            conf = 1.0
        except ValueError:
            pass

    # 2. Relative day keywords
    if not dates:
        if re.search(r"\b(hom nay|bua nay)\b", text_norm):
            dates = [today]
            conf = 1.0
        elif re.search(r"\b(ngay mai|mai)\b", text_norm):
            dates = [today + timedelta(days=1)]
            conf = 1.0
        elif re.search(r"\b(ngay mot|mot|ngay kia)\b", text_norm):
            dates = [today + timedelta(days=2)]
            conf = 1.0

    # 3. Weekend ("cuối tuần", "cuối tuần sau")
    if not dates and re.search(r"\bcuoi tuan\b", text_norm):
        is_next = bool(re.search(r"\bcuoi tuan\s*(sau|toi)\b", text_norm))
        offset = 7 if is_next else 0
        sat = monday_this_week + timedelta(days=5 + offset)
        sun = monday_this_week + timedelta(days=6 + offset)
        if not is_next and sun < today:
            sat += timedelta(days=7)
            sun += timedelta(days=7)
        cands = [d for d in (sat, sun) if d >= today]
        dates = cands or [sat, sun]
        amb = len(dates) > 1
        conf = 0.7 if amb else 0.95
        if amb:
            asm = f"'Cuối tuần' có thể là Thứ 7 ({dates[0].strftime('%d/%m')}) hoặc Chủ nhật ({dates[1].strftime('%d/%m')})"

    # 4. Weekday ("thứ 7 này", "thứ 7 tuần sau", "chủ nhật")
    if not dates:
        is_next_week = bool(re.search(r"\btuan\s*(sau|toi)\b", text_norm))
        for pat, target_wd in WEEKDAY_PATTERNS:
            if pat.search(text_norm):
                if is_next_week:
                    target_date = monday_this_week + timedelta(days=7 + target_wd)
                    dates = [target_date]
                    conf = 1.0
                else:
                    cand = monday_this_week + timedelta(days=target_wd)
                    if cand > today:
                        dates = [cand]
                        conf = 1.0
                    elif cand == today:
                        if now.hour < 21:
                            dates = [today]
                            conf = 0.9
                            asm = f"Hiểu '{cleaned}' là hôm nay ({today.strftime('%d/%m')})"
                        else:
                            nxt = today + timedelta(days=7)
                            dates = [nxt]
                            conf = 0.75
                            asm = f"Hôm nay đã muộn, hiểu là tuần tới ({nxt.strftime('%d/%m')})"
                    else:
                        nxt = cand + timedelta(days=7)
                        dates = [nxt]
                        conf = 0.75
                        asm = f"Ngày này trong tuần đã qua, chuyển sang {nxt.strftime('%d/%m/%Y')}"
                break

    # Remove matched date token before parsing time so "20/12" doesn't collide
    time_text = EXPLICIT_DATE_RE.sub(" ", text_norm)
    time_text = re.sub(r"\b(?:thu\s*[2-7]|t[2-7])\b", " ", time_text)
    time_exact, time_window, time_amb, time_asm = _parse_time_component(time_text)

    if not dates and (time_exact is not None or time_window is not None):
        conf = 0.9 if not time_amb else 0.7

    final_amb = amb or time_amb or (not dates and time_exact is None and time_window is None)
    final_asm = " ; ".join(x for x in (asm, time_asm) if x) or None

    return DateTimeParseResult(
        dates=dates,
        time_exact=time_exact,
        time_window=time_window,
        confidence=conf,
        is_ambiguous=final_amb,
        assumption=final_asm,
        raw=cleaned,
    )
