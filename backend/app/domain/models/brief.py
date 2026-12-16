from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

from app.config import DEFAULT_BRIEF_TTL_DAYS

CriterionStatus = Literal["missing", "inferred", "confirmed", "stale"]

BRIEF_FIELDS = (
    "areas",
    "budget_max_vnd",
    "budget_min_vnd",
    "bedrooms",
    "pets",
    "commute_place",
    "move_in_date",
    "size_min_m2",
)

FIELD_LABELS_VI: dict[str, str] = {
    "areas": "Khu vực",
    "budget_max_vnd": "Ngân sách tối đa",
    "budget_min_vnd": "Ngân sách tối thiểu",
    "bedrooms": "Số phòng ngủ",
    "pets": "Thú cưng",
    "commute_place": "Địa điểm đi lại",
    "move_in_date": "Ngày chuyển vào",
    "size_min_m2": "Diện tích tối thiểu",
}


class Criterion(BaseModel):
    value: Any = None
    status: CriterionStatus = "missing"
    source: str | None = None  # user_msg | quick_reply | ui_edit | inferred:<reason> | default
    evidence: str | None = None
    turn_id: str | None = None
    set_at: str | None = None
    ttl_days: int = DEFAULT_BRIEF_TTL_DAYS
    match: str | None = None  # e.g. 'eq' | 'gte' for bedrooms


class BriefConflict(BaseModel):
    field: str
    confirmed_value: Any
    candidate_value: Any
    evidence: str
    created_at: str


class BriefHistoryItem(BaseModel):
    field: str
    old: Any
    new: Any
    at: str
    by: str
    turn_id: str | None = None


class SearchBrief(BaseModel):
    user_id: str
    version: int = 1
    updated_at: str
    criteria: dict[str, Criterion] = Field(default_factory=dict)
    required: list[str] = Field(default_factory=lambda: ["areas", "budget_max_vnd", "bedrooms"])
    conflicts: list[BriefConflict] = Field(default_factory=list)
    history: list[BriefHistoryItem] = Field(default_factory=list)

    def ensure_all_fields(self) -> None:
        for f in BRIEF_FIELDS:
            if f not in self.criteria:
                self.criteria[f] = Criterion()

    def get_value(self, field: str) -> Any:
        c = self.criteria.get(field)
        if not c or c.status == "missing":
            return None
        return c.value

    def compact(self) -> str:
        """Ultra-compact brief representation for LLM (omits missing fields to save tokens)."""
        parts: list[str] = []
        tag = {"confirmed": "c", "inferred": "i", "stale": "s"}
        for f in BRIEF_FIELDS:
            c = self.criteria.get(f)
            if not c or c.status == "missing" or c.value is None:
                continue
            st = tag.get(c.status, "?")
            val = c.value
            if f == "areas" and isinstance(val, list):
                disp = "|".join(str(x) for x in val)
                parts.append(f"area={disp}({st})")
            elif f == "budget_max_vnd":
                parts.append(f"bmax={val / 1_000_000:g}tr({st})")
            elif f == "budget_min_vnd":
                parts.append(f"bmin={val / 1_000_000:g}tr({st})")
            elif f == "bedrooms":
                op = ">=" if c.match == "gte" else ""
                parts.append(f"br={op}{val}({st})")
            elif f == "pets" and isinstance(val, list):
                parts.append(f"pet={','.join(val)}({st})")
            elif f == "commute_place":
                name = val.get("name", val) if isinstance(val, dict) else val
                parts.append(f"place={name}({st})")
            elif f == "move_in_date":
                parts.append(f"move={val}({st})")
            elif f == "size_min_m2":
                parts.append(f"m2>={val}({st})")
        return ";".join(parts) if parts else "empty"

    def human_summary(self) -> str:
        """Natural Vietnamese summary for user-facing replies (never exposes compact LLM codes)."""
        parts: list[str] = []
        pet_vi = {"cat": "mèo", "dog": "chó"}
        for f in BRIEF_FIELDS:
            c = self.criteria.get(f)
            if not c or c.status == "missing" or c.value is None:
                continue
            val = c.value
            if f == "areas" and isinstance(val, list):
                parts.append(", ".join(str(x) for x in val))
            elif f == "budget_max_vnd":
                parts.append(f"tối đa {val / 1_000_000:g} triệu")
            elif f == "budget_min_vnd":
                parts.append(f"từ {val / 1_000_000:g} triệu")
            elif f == "bedrooms":
                if int(val) == 0:
                    parts.append("Studio")
                else:
                    prefix = "từ " if c.match == "gte" else ""
                    parts.append(f"{prefix}{val} phòng ngủ")
            elif f == "pets" and isinstance(val, list):
                parts.append("nuôi " + ", ".join(pet_vi.get(str(x), str(x)) for x in val))
            elif f == "commute_place":
                name = val.get("name", val) if isinstance(val, dict) else val
                parts.append(f"gần {name}")
            elif f == "move_in_date":
                parts.append(f"chuyển vào {val}")
            elif f == "size_min_m2":
                parts.append(f"từ {val}m²")
        return " · ".join(parts) if parts else "chưa đặt tiêu chí"


class UserMemoryRecord(BaseModel):
    user_id: str
    brief: SearchBrief
    shortlist: list[str] = Field(default_factory=list)
    seen_listing_ids: list[str] = Field(default_factory=list)
    contacted_ids: list[str] = Field(default_factory=list)
    last_search_at: str | None = None
