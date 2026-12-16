from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field

from app.config import VN_TZ_NAME
from app.domain.models.brief import FIELD_LABELS_VI, SearchBrief

VN_TZ = ZoneInfo(VN_TZ_NAME)

AmbiguityType = Literal[
    "missing_required",
    "ambiguous_ref",
    "vague_value",
    "ambiguous_intent",
    "conflict",
]

WEEKDAY_VI = ["Thứ 2", "Thứ 3", "Thứ 4", "Thứ 5", "Thứ 6", "Thứ 7", "Chủ nhật"]


def format_slot_vi(slot_iso: str) -> str:
    try:
        dt = datetime.fromisoformat(slot_iso)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=VN_TZ)
        else:
            dt = dt.astimezone(VN_TZ)
        wd = WEEKDAY_VI[dt.weekday()]
        return f"{dt.strftime('%H:%M')} ({wd} {dt.strftime('%d/%m')})"
    except ValueError:
        return slot_iso


def format_vnd_vi(amount: int | float | Any) -> str:
    if isinstance(amount, (int, float)):
        if amount >= 1_000_000:
            return f"{amount / 1_000_000:g} triệu"
        return f"{int(amount):,}đ"
    if isinstance(amount, list):
        return ", ".join(str(x) for x in amount)
    return str(amount)


class QuickReplyOption(BaseModel):
    label: str
    quick_reply: dict[str, Any]


class AmbiguityCandidate(BaseModel):
    ambiguity_type: AmbiguityType
    field: str
    text: str
    options: list[QuickReplyOption] = Field(default_factory=list)
    blocks_commit: bool = False
    blocks_search: bool = False
    info_gain: float = 0.5
    has_safe_default: bool = False


def detect_ambiguities(
    *,
    brief: SearchBrief,
    intents: list[str],
    all_active_listings: list[dict[str, Any]],
    matched_candidates: list[dict[str, Any]],
    last_results: list[dict[str, Any]] | None = None,
    slot_info: dict[str, Any] | None = None,
    chosen_slot: str | None = None,
    unresolved_ref: str | None = None,
    vague_items: list[dict[str, Any]] | None = None,
    target_listing: dict[str, Any] | None = None,
    relax_options: list[dict[str, Any]] | None = None,
) -> list[AmbiguityCandidate]:
    """Deterministic detection of all 5 ambiguity categories with REAL data-backed quick replies."""
    cands: list[AmbiguityCandidate] = []
    wants_book = any(i in intents for i in ("book", "send", "draft"))
    wants_search = any(i in intents for i in ("search", "rank", "compare", "new"))

    # 1. CONFLICT (Brief contradictions — ALWAYS state BOTH confirmed & new values)
    for conf in brief.conflicts:
        label = FIELD_LABELS_VI.get(conf.field, conf.field)
        old_disp = format_vnd_vi(conf.confirmed_value)
        new_disp = format_vnd_vi(conf.candidate_value)
        cands.append(
            AmbiguityCandidate(
                ambiguity_type="conflict",
                field=conf.field,
                text=(
                    f"Mâu thuẫn về {label.lower()}: trước đó bạn đã chốt {old_disp}, "
                    f"nhưng vừa nhắc tới {new_disp}. Bạn muốn dùng mức nào?"
                ),
                options=[
                    QuickReplyOption(
                        label=f"Giữ {old_disp}",
                        quick_reply={
                            "kind": "resolve_conflict",
                            "field": conf.field,
                            "value": conf.confirmed_value,
                            "label": f"Giữ {old_disp}",
                        },
                    ),
                    QuickReplyOption(
                        label=f"Đổi sang {new_disp}",
                        quick_reply={
                            "kind": "resolve_conflict",
                            "field": conf.field,
                            "value": conf.candidate_value,
                            "label": f"Đổi sang {new_disp}",
                        },
                    ),
                ],
                blocks_commit=wants_book,
                blocks_search=False,
                info_gain=0.9,
                has_safe_default=False,
            )
        )

    # 2. AMBIGUOUS_REF (Unresolved ordinal or pronoun)
    if unresolved_ref:
        ref_opts = [
            QuickReplyOption(
                label=f"#{i + 1}: {item['title'][:36]} ({format_vnd_vi(item['price_vnd'])})",
                quick_reply={
                    "kind": "select_listing",
                    "field": "focus_listing_id",
                    "value": item["id"],
                    "label": f"Chọn căn #{i + 1} ({item['id']})",
                },
            )
            for i, item in enumerate((last_results or [])[:4])
        ]
        cands.append(
            AmbiguityCandidate(
                ambiguity_type="ambiguous_ref",
                field="focus_listing_id",
                text=f"Mình chưa rõ '{unresolved_ref}' là căn nào. Bạn muốn chọn căn nào dưới đây?",
                options=ref_opts,
                blocks_commit=wants_book,
                blocks_search=False,
                info_gain=0.9,
                has_safe_default=False,
            )
        )

    # 3. MISSING_REQUIRED for booking slot (or slot conflict when target date has 0 slots)
    if wants_book and target_listing is not None and chosen_slot is None and slot_info is not None:
        slots_on_date = slot_info.get("slots_on_date", [])
        other_dates = slot_info.get("other_dates", [])
        future_slots = slot_info.get("future_slots", [])
        t_date = slot_info.get("target_date")
        title_short = target_listing["title"][:45]

        if slots_on_date:
            opts = [
                QuickReplyOption(
                    label=format_slot_vi(s),
                    quick_reply={
                        "kind": "select_slot",
                        "field": "viewing_slot",
                        "value": s,
                        "listing_id": target_listing["id"],
                        "label": format_slot_vi(s),
                    },
                )
                for s in slots_on_date[:5]
            ]
            date_disp = t_date or "ngày đã chọn"
            try:
                if t_date:
                    dt_d = datetime.fromisoformat(t_date)
                    date_disp = f"{WEEKDAY_VI[dt_d.weekday()]} ({dt_d.strftime('%d/%m')})"
            except ValueError:
                pass
            cands.append(
                AmbiguityCandidate(
                    ambiguity_type="missing_required",
                    field="viewing_slot",
                    text=f"Bạn muốn xem căn {target_listing['id']} ({title_short}) vào khung giờ trống nào trong {date_disp}?",
                    options=opts,
                    blocks_commit=True,
                    blocks_search=False,
                    info_gain=1.0,
                    has_safe_default=False,
                )
            )
        elif future_slots:
            # Data conflict: requested date has no slots, offer real available future slots!
            opts = [
                QuickReplyOption(
                    label=format_slot_vi(s),
                    quick_reply={
                        "kind": "select_slot",
                        "field": "viewing_slot",
                        "value": s,
                        "listing_id": target_listing["id"],
                        "label": format_slot_vi(s),
                    },
                )
                for s in future_slots[:4]
            ]
            cands.append(
                AmbiguityCandidate(
                    ambiguity_type="conflict",
                    field="viewing_slot",
                    text=(
                        f"Căn {target_listing['id']} ({title_short}) không còn lịch trống vào ngày {t_date}. "
                        f"Bạn có muốn chọn một khung giờ trống khác dưới đây không?"
                    ),
                    options=opts,
                    blocks_commit=True,
                    blocks_search=False,
                    info_gain=1.0,
                    has_safe_default=False,
                )
            )

    # 4. ZERO RESULTS RELAXATION (when search returned 0 hits)
    if wants_search and len(matched_candidates) == 0 and relax_options:
        opts = [
            QuickReplyOption(
                label=f"{ro['label']} (+{ro['hits']} căn)",
                quick_reply={
                    "kind": "relax_constraint",
                    "field": ro["field"],
                    "value": ro["value"],
                    "label": ro["label"],
                },
            )
            for ro in relax_options[:4]
        ]
        cands.append(
            AmbiguityCandidate(
                ambiguity_type="conflict",
                field="relax",
                text="Hiện chưa có căn nào khớp đủ mọi tiêu chí. Bạn muốn nới nhẹ tiêu chí nào?",
                options=opts,
                blocks_commit=wants_book,
                blocks_search=True,
                info_gain=0.95,
                has_safe_default=False,
            )
        )

    # 5. VAGUE_VALUE (e.g., "cuối tuần", "tầm 10", "rẻ rẻ")
    for v in vague_items or []:
        cands.append(
            AmbiguityCandidate(
                ambiguity_type="vague_value",
                field=v["field"],
                text=v["text"],
                options=[
                    QuickReplyOption(label=o["label"], quick_reply=o["quick_reply"])
                    for o in v.get("options", [])
                ],
                blocks_commit=bool(v.get("blocks_commit", False)),
                blocks_search=bool(v.get("blocks_search", False)),
                info_gain=float(v.get("info_gain", 0.6)),
                has_safe_default=bool(v.get("has_safe_default", False)),
            )
        )

    # 6. MISSING_REQUIRED for search (only when results are broad/unfocused)
    if wants_search and len(matched_candidates) > 3:
        if brief.get_value("areas") is None:
            area_counts: dict[str, int] = {}
            for item in matched_candidates:
                area_counts[item["area"]] = area_counts.get(item["area"], 0) + 1
            top_areas = sorted(area_counts.items(), key=lambda kv: (-kv[1], kv[0]))[:4]
            if top_areas:
                cands.append(
                    AmbiguityCandidate(
                        ambiguity_type="missing_required",
                        field="areas",
                        text="Bạn ưu tiên tìm nhà ở khu vực nào?",
                        options=[
                            QuickReplyOption(
                                label=f"{a} ({cnt} căn)",
                                quick_reply={
                                    "kind": "select_criterion",
                                    "field": "areas",
                                    "value": [a],
                                    "label": a,
                                },
                            )
                            for a, cnt in top_areas
                        ],
                        blocks_commit=False,
                        blocks_search=brief.get_value("budget_max_vnd") is None,
                        info_gain=0.8,
                        has_safe_default=False,
                    )
                )

        if brief.get_value("budget_max_vnd") is None and matched_candidates:
            prices = sorted(int(x["price_vnd"]) for x in matched_candidates)
            p25 = round(prices[len(prices) // 4] / 500_000) * 500_000
            p50 = round(prices[len(prices) // 2] / 500_000) * 500_000
            p75 = round(prices[(3 * len(prices)) // 4] / 500_000) * 500_000
            tiers = sorted({t for t in (p25, p50, p75) if t > 0})
            cands.append(
                AmbiguityCandidate(
                    ambiguity_type="missing_required",
                    field="budget_max_vnd",
                    text="Ngân sách tối đa mỗi tháng của bạn khoảng bao nhiêu?",
                    options=[
                        QuickReplyOption(
                            label=f"Tối đa {format_vnd_vi(t)}",
                            quick_reply={
                                "kind": "select_criterion",
                                "field": "budget_max_vnd",
                                "value": t,
                                "label": f"Tối đa {format_vnd_vi(t)}",
                            },
                        )
                        for t in tiers
                    ],
                    blocks_commit=False,
                    blocks_search=brief.get_value("areas") is None,
                    info_gain=0.75,
                    has_safe_default=False,
                )
            )

    # 7. AMBIGUOUS_INTENT
    if not intents or intents == ["clarify"]:
        opts = [
            QuickReplyOption(
                label="Tìm căn theo tiêu chí đã lưu",
                quick_reply={"kind": "select_intent", "field": "intent", "value": "search", "label": "Tìm căn phù hợp"},
            ),
            QuickReplyOption(
                label="Xem có căn nào mới không",
                quick_reply={"kind": "select_intent", "field": "intent", "value": "new", "label": "Xem tin mới"},
            ),
        ]
        if target_listing:
            opts.insert(
                0,
                QuickReplyOption(
                    label=f"Đặt lịch xem {target_listing['id']}",
                    quick_reply={
                        "kind": "select_intent",
                        "field": "intent",
                        "value": "book",
                        "listing_id": target_listing["id"],
                        "label": f"Đặt lịch xem {target_listing['id']}",
                    },
                ),
            )
        cands.append(
            AmbiguityCandidate(
                ambiguity_type="ambiguous_intent",
                field="intent",
                text="Bạn muốn mình hỗ trợ bước nào tiếp theo?",
                options=opts,
                blocks_commit=False,
                blocks_search=False,
                info_gain=0.7,
                has_safe_default=False,
            )
        )

    return cands
