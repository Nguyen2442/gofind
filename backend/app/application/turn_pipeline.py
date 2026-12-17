from __future__ import annotations

import asyncio
import re
import time
from datetime import date
from typing import Any

from app.infrastructure.actions.gateway import ActionGateway, ActionGatewayError, action_gateway as default_gateway
from app.domain.models.brief import FIELD_LABELS_VI, SearchBrief
from app.domain.services.brief_state import apply_patch, confirm_criterion, delete_criterion
from app.infrastructure.persistence.brief_store import BriefStore, brief_store as default_brief_store
from app.domain.services.clarify_detector import detect_ambiguities, format_slot_vi, format_vnd_vi
from app.domain.services.clarify_selector import select_single_question
from app.infrastructure.clock import clock
from app.domain.normalize.area import resolve_areas, resolve_place
from app.domain.normalize.datetime_vi import parse_datetime_vi
from app.domain.normalize.money import parse_money_vi
from app.domain.security.pii import redact_user_pii
from app.domain.normalize.text import norm_vi
from app.domain.security.masking import contains_unmasked_phone
from app.infrastructure.persistence.listing_repo import ListingRepository, Viewer, listing_repo as default_repo
from app.infrastructure.persistence.db import Database, db as default_db
from app.infrastructure.llm.gateway import LLMGateway, llm_gateway as default_llm
from app.domain.services.prompts import (
    build_fallback_owner_draft,
    build_fallback_summary,
)
from app.infrastructure.llm.providers import mock_provider
from app.domain.services.context_builder import (
    build_composer_messages,
    build_detail_messages,
    build_nlu_messages,
)
from app.domain.services.fastpath import try_fastpath
from app.infrastructure.persistence.session_store import SessionState, SessionStore, session_store as default_session_store
from app.domain.services.plan_budget import BudgetGuard
from app.domain.services.plan_compiler import compile_plan
from app.domain.services.plan_dsl import URL_RE, evaluate_done_when
from app.infrastructure.persistence.plan_store import PlanStore, plan_store as default_plan_store
from app.domain.services.compare import build_compare_table
from app.domain.services.rank import rank_listings
from app.application.search_service import search_listings
from app.domain.services.slots import get_available_slots


def _parse_pets_span(raw: str) -> list[str]:
    low = norm_vi(raw)
    pets: list[str] = []
    if "meo" in low:
        pets.append("cat")
    if re.search(r"\b(cho|cun)\b", low):
        pets.append("dog")
    if not pets and "thu cung" in low:
        pets = ["cat", "dog"]
    return pets


def _parse_int_span(raw: str) -> int | None:
    low = norm_vi(str(raw or ""))
    if "studio" in low:
        return 0
    m = re.search(r"\d+", low)
    return int(m.group(0)) if m else None


class TurnPipeline:
    """Deterministic Turn Orchestrator + Live DAG Executor."""

    def __init__(
        self,
        *,
        database: Database | None = None,
        repo: ListingRepository | None = None,
        brief_store: BriefStore | None = None,
        session_store: SessionStore | None = None,
        plan_store: PlanStore | None = None,
        action_gateway: ActionGateway | None = None,
        llm_gateway: LLMGateway | None = None,
    ) -> None:
        self._db = database or default_db
        self._repo = repo or default_repo
        self._briefs = brief_store or default_brief_store
        self._sessions = session_store or default_session_store
        self._plans = plan_store or default_plan_store
        self._gateway = action_gateway or default_gateway
        self._llm = llm_gateway or default_llm

    def _compute_relax_options(
        self, brief: SearchBrief, viewer: Viewer
    ) -> list[dict[str, Any]]:
        """Replan helper when count == 0: tests relaxing each constraint and counts REAL matches."""
        options: list[dict[str, Any]] = []
        bmax = brief.get_value("budget_max_vnd")
        if bmax:
            bumped = int(round((bmax * 1.2) / 500_000) * 500_000)
            r = search_listings(
                brief, viewer, repo=self._repo, override_criteria={"budget_max_vnd": bumped}
            )
            if r["count"] > 0:
                options.append(
                    {
                        "field": "budget_max_vnd",
                        "value": bumped,
                        "label": f"Nới ngân sách lên {format_vnd_vi(bumped)}",
                        "hits": r["count"],
                    }
                )
            else:
                # Find the real minimum budget that unlocks matching listings in the dataset
                r_no_cap = search_listings(
                    brief, viewer, repo=self._repo, override_criteria={"budget_max_vnd": None}
                )
                if r_no_cap["count"] > 0:
                    min_real = min(int(c["price_vnd"]) for c in r_no_cap["candidates"])
                    target_b = int(((min_real + 499_999) // 500_000) * 500_000)
                    r_min = search_listings(
                        brief, viewer, repo=self._repo, override_criteria={"budget_max_vnd": target_b}
                    )
                    if r_min["count"] > 0:
                        options.append(
                            {
                                "field": "budget_max_vnd",
                                "value": target_b,
                                "label": f"Nới ngân sách tối thiểu {format_vnd_vi(target_b)}",
                                "hits": r_min["count"],
                            }
                        )
                    options.append(
                        {
                            "field": "budget_max_vnd",
                            "value": None,
                            "label": "Bỏ tạm giới hạn ngân sách",
                            "hits": r_no_cap["count"],
                        }
                    )
        if brief.get_value("areas"):
            r = search_listings(
                brief, viewer, repo=self._repo, override_criteria={"areas": None}
            )
            if r["count"] > 0:
                options.append(
                    {
                        "field": "areas",
                        "value": None,
                        "label": "Mở rộng sang mọi khu vực",
                        "hits": r["count"],
                    }
                )
        if brief.get_value("bedrooms") is not None:
            r = search_listings(
                brief, viewer, repo=self._repo, relax_bedrooms_gte=True
            )
            if r["count"] > 0:
                options.append(
                    {
                        "field": "bedrooms_match",
                        "value": "gte",
                        "label": f"Mở rộng từ {brief.get_value('bedrooms')} PN trở lên",
                        "hits": r["count"],
                    }
                )
        if brief.get_value("pets"):
            r = search_listings(
                brief, viewer, repo=self._repo, override_criteria={"pets": None}
            )
            if r["count"] > 0:
                options.append(
                    {
                        "field": "pets",
                        "value": None,
                        "label": "Bỏ tạm lọc thú cưng",
                        "hits": r["count"],
                    }
                )
        return sorted(options, key=lambda x: -x["hits"])

    def _create_t2_cards(
        self,
        *,
        listing: dict[str, Any],
        slot: str,
        draft_template: str | None,
        session: SessionState,
        user_id: str,
        task_id: str,
        plan_id: str | None,
        want_book: bool,
        want_draft: bool,
        pets: list[str] | None,
    ) -> list[dict[str, Any]]:
        cards: list[dict[str, Any]] = []
        book_card: dict[str, Any] | None = None

        if want_book:
            book_card = self._gateway.propose(
                action_type="book_viewing",
                params={
                    "listing_id": listing["id"],
                    "slot": slot,
                    "renter_id": user_id,
                },
                session_id=session.session_id,
                user_id=user_id,
                task_id=task_id,
                plan_id=plan_id,
                subtask_id="S9" if plan_id else None,
            )
            cards.append(book_card)

        if want_draft:
            tpl = draft_template or build_fallback_owner_draft(
                listing["contact"]["name"], pets=pets
            )
            slot_disp = format_slot_vi(slot)
            filled_text = tpl.replace("{slot}", slot_disp).replace("{title}", listing["title"])
            msg_card = self._gateway.propose(
                action_type="send_owner_message",
                params={
                    "listing_id": listing["id"],
                    "renter_id": user_id,
                    "text": filled_text,
                },
                session_id=session.session_id,
                user_id=user_id,
                task_id=task_id,
                plan_id=plan_id,
                subtask_id="S10" if plan_id else None,
                draft_template=tpl,
            )
            if book_card:
                self._gateway.link_actions(book_card["action_id"], msg_card["action_id"])
                book_card["linked_action_id"] = msg_card["action_id"]
            cards.append(msg_card)

        return cards

    async def handle_turn(
        self,
        *,
        session_id: str | None,
        text: str | None,
        quick_reply: dict[str, Any] | None,
        viewer: Viewer,
    ) -> dict[str, Any]:
        t0 = time.perf_counter()
        user_id = viewer.user_id or "R001"
        task_id = self._db.get_state("active_task_id", "T1")
        now = clock.now()
        now_iso = now.isoformat(timespec="seconds")

        mem = self._briefs.get_or_create(user_id)
        brief = mem.brief
        session = self._sessions.get_or_create(session_id, user_id)
        session.turn_count += 1
        turn_no = session.turn_count
        turn_id = f"t{turn_no}"

        # 1. Redact user PII BEFORE persisting or calling any model
        raw_display = (quick_reply.get("label") if quick_reply else None) or (text or "")
        text_redacted, redacted_pii = redact_user_pii(text or "")
        display_redacted, _ = redact_user_pii(raw_display)

        self._sessions.append_message(
            session_id=session.session_id,
            turn=turn_no,
            role="user",
            text_redacted=display_redacted,
        )

        # 2. Try 0-token FastPath first
        fp = try_fastpath(
            text_redacted=text_redacted if text else None,
            quick_reply=quick_reply,
            brief=brief,
            session=session,
            now=now,
        )
        if fp is not None:
            resp = await self._execute_fastpath(
                fp=fp,
                mem=mem,
                session=session,
                viewer=viewer,
                user_id=user_id,
                task_id=task_id,
                turn_no=turn_no,
                turn_id=turn_id,
                redacted_pii=redacted_pii,
            )
            self._finalize_turn(session, mem, turn_no, display_redacted, resp)
            return resp

        # 3. Multi-step Turn: S1 (NLU LLM) -> Plan Compiler -> Live DAG Execution
        nlu_msgs, nlu_ctx_items = build_nlu_messages(
            text_redacted=text_redacted, brief=brief, session=session
        )

        def _validate_nlu(obj: dict[str, Any]) -> str | None:
            if not isinstance(obj.get("i"), list) or len(obj["i"]) == 0:
                return "missing non-empty intents list 'i'"
            if "s" in obj and not isinstance(obj.get("s"), dict):
                return "'s' must be an object"
            return None

        nlu_tokens = {"calls": 0, "input_tokens": 0, "cached_input_tokens": 0, "output_tokens": 0}
        nlu_fallback_warning: str | None = None
        try:
            nlu_res = await self._llm.call_json(
                agent="nlu",
                purpose="understand",
                messages=nlu_msgs,
                max_tokens=240,
                temperature=0.0,
                task_id=task_id,
                session_id=session.session_id,
                turn=turn_no,
                subtask_id="S1",
                context_items=nlu_ctx_items,
                max_retries=1,
                validator=_validate_nlu,
            )
            task_spec = nlu_res["data"]
            nlu_tokens["calls"] = len(nlu_res["call_ids"])
            nlu_tokens["input_tokens"] = nlu_res["input_tokens"]
            nlu_tokens["cached_input_tokens"] = nlu_res["cached_input_tokens"]
            nlu_tokens["output_tokens"] = nlu_res["output_tokens"]
        except Exception as nlu_exc:
            # Deterministic fallback parser so system NEVER crashes on provider failure
            from app.infrastructure.llm.keyvault import sanitize_secret_text

            nlu_fallback_warning = sanitize_secret_text(
                f"Model trực tiếp lỗi ở bước NLU ({str(nlu_exc)[:120]}), tạm dùng bộ phân tích dự phòng."
            )
            task_spec = mock_provider._mock_nlu(f"Msg: {text_redacted}")

        intents: list[str] = list(task_spec.get("i") or ["search"])
        spans: dict[str, Any] = dict(task_spec.get("s") or {})
        text_norm_for_guards = norm_vi(text_redacted)
        # Deterministic guard: "negotiate" requires an actual bargaining cue (never misclassify a budget tweak as bargaining)
        if "negotiate" in intents and not re.search(
            r"\b(thuong luong|tra gia|mac ca|giam gia|bot gia|xin giam|deal|fix gia|ep gia)\b",
            text_norm_for_guards,
        ):
            intents = [x for x in intents if x != "negotiate"]
            if not intents:
                intents = ["search"]
        # Deterministic guard: an update to an already-confirmed criterion is explicit when:
        # (a) user uses an explicit replacement cue ("đổi sang", "chuyển sang", "nâng lên"...), OR
        # (b) user starts a full fresh multi-criteria search ("tìm/lọc/kiếm..." with >=2 core criteria).
        # Single-criterion implicit mentions (e.g. "Tầm 15 củ cũng được") STILL raise BriefConflict!
        explicit_replace_cue = bool(
            re.search(
                r"\b(doi sang|doi thanh|chuyen sang|sua thanh|thoi bo|cap nhat|nang len|tang len|giam xuong|chot lai)\b",
                text_norm_for_guards,
            )
        )
        core_span_keys = {"area", "bmax", "bmin", "br", "pet", "size"} & set(spans.keys())
        is_fresh_multi_search = (
            "search" in intents
            and len(core_span_keys) >= 2
            and bool(re.search(r"\b(tim|kiem|loc)\b", text_norm_for_guards))
        )
        updated_keys: set[str] = set(spans.keys()) if (explicit_replace_cue or is_fresh_multi_search) else set()
        negated_keys: set[str] = set(task_spec.get("n") or [])
        refs: list[str] = list(task_spec.get("r") or [])
        custom_note: str | None = task_spec.get("m")

        # Handle lightweight conversational greetings / help without spamming search results
        if intents == ["chat"] and not spans:
            is_thanks = any(k in text_norm_for_guards for k in ("cam on", "thanks", "thank"))
            chat_reply = self._build_chat_meta_reply(brief, is_thanks=is_thanks)
            resp = self._build_response(
                session=session,
                turn_no=turn_no,
                task_id=task_id,
                fastpath_used=False,
                assistant_text=chat_reply,
                listings=[],
                compare_table=None,
                question=None,
                assumptions=[],
                draft_preview=None,
                pending_actions=[],
                plan_id=session.current_plan_id,
                turn_tokens=nlu_tokens,
            )
            self._finalize_turn(session, mem, turn_no, display_redacted, resp)
            return resp

        # Handle detail Q&A on focused/referenced listing directly with quarantined <=300c description
        if intents == ["detail"] or ("detail" in intents and not any(k in intents for k in ("search", "book", "compare"))):
            return await self._handle_detail_qa(
                text_redacted=text_redacted,
                refs=refs,
                mem=mem,
                session=session,
                viewer=viewer,
                task_id=task_id,
                turn_no=turn_no,
                nlu_tokens=nlu_tokens,
                display_redacted=display_redacted,
            )

        # Compile dynamic minimal DAG plan
        plan = compile_plan(
            task_id=task_id,
            intents=intents,
            brief_version=brief.version,
            has_focus_listing=session.focus_listing_id is not None,
            has_commute_place="place" in spans or brief.get_value("commute_place") is not None,
            nlu_already_done=True,
        )
        plan_id = plan["plan_id"]
        self._plans.create_plan(plan, session_id=session.session_id)
        session.current_plan_id = plan_id

        # Record S1 completion & credit S1 tokens
        s1_used = nlu_tokens["input_tokens"] + nlu_tokens["output_tokens"]
        self._plans.update_subtask(plan_id, "S1", status="done", output=task_spec, started=True, finished=True)
        with self._db.transaction(immediate=True) as conn:
            conn.execute(
                "UPDATE subtasks SET tokens_used = ? WHERE plan_id = ? AND id = 'S1'",
                (s1_used, plan_id),
            )

        total_budget_tok = int(plan["total_budget"]["input_tokens"]) + int(plan["total_budget"]["output_tokens"])
        budget_guard = BudgetGuard(total_budget_tokens=total_budget_tok, warn_at_pct=80, tokens_used=s1_used)
        replan_events: list[dict[str, Any]] = []
        turn_tokens = dict(nlu_tokens)
        assumptions: list[dict[str, Any]] = []
        vague_items: list[dict[str, Any]] = []
        caveats: list[str] = []

        if redacted_pii:
            caveats.append("Thông tin cá nhân nhạy cảm (SĐT/email/CCCD/STK) đã được ẩn khỏi bộ nhớ và không gửi cho AI.")
        if nlu_fallback_warning:
            caveats.append(nlu_fallback_warning)

        # --- S2: Normalize + Brief State Machine (code) ---
        self._plans.update_subtask(plan_id, "S2", status="running", started=True)
        available_areas = self._repo.get_distinct_areas(only_active=True)
        places = self._repo.list_places()

        # Deletions requested in "n"
        key_to_brief = {"area": "areas", "bmax": "budget_max_vnd", "bmin": "budget_min_vnd", "br": "bedrooms", "pet": "pets", "place": "commute_place", "size": "size_min_m2"}
        for nk in negated_keys:
            bf = key_to_brief.get(nk)
            if bf:
                delete_criterion(brief, bf, by="user_msg", turn_id=turn_id, now_iso=now_iso)

        # Helper to safely stringify span values even if a model returns a JSON list
        def _span_str(key: str) -> str:
            v = spans.get(key)
            if v is None:
                return ""
            if isinstance(v, list):
                return ", ".join(str(x) for x in v if x is not None)
            return str(v)

        # Areas
        if spans.get("area"):
            area_raw = _span_str("area")
            matched_areas, unmatched_areas = resolve_areas(area_raw, available_areas)
            if matched_areas:
                apply_patch(
                    brief,
                    "areas",
                    matched_areas,
                    source="user_msg",
                    evidence=area_raw,
                    turn_id=turn_id, now_iso=now_iso,
                    explicit_change="area" in updated_keys,
                )
            elif unmatched_areas:
                caveats.append(f"Chưa có tin đăng ở khu vực '{', '.join(unmatched_areas)}'.")

        # Budget max / min
        if spans.get("bmax"):
            m_res = parse_money_vi(str(spans["bmax"]))
            if m_res.min_vnd and m_res.max_vnd and m_res.min_vnd != m_res.max_vnd:
                apply_patch(
                    brief, "budget_min_vnd", m_res.min_vnd, source="user_msg",
                    evidence=str(spans["bmax"]), turn_id=turn_id, explicit_change="bmax" in updated_keys
                )
                apply_patch(
                    brief, "budget_max_vnd", m_res.max_vnd, source="user_msg",
                    evidence=str(spans["bmax"]), turn_id=turn_id, explicit_change="bmax" in updated_keys
                )
            elif m_res.max_vnd or m_res.exact_vnd:
                val = m_res.max_vnd or m_res.exact_vnd
                apply_patch(
                    brief,
                    "budget_max_vnd",
                    val,
                    source="user_msg",
                    evidence=str(spans["bmax"]),
                    turn_id=turn_id,
                    explicit_change="bmax" in updated_keys,
                    inferred=m_res.confidence < 0.8,
                )
                if m_res.assumption:
                    assumptions.append(
                        {
                            "id": "asm_budget",
                            "field": "budget_max_vnd",
                            "text": m_res.assumption,
                            "editable": True,
                        }
                    )
            else:
                all_prices = sorted(
                    int(x["price_vnd"])
                    for x in self._repo.list_all(viewer, only_active=True, only_canonical=True)
                )
                if all_prices:
                    tiers = sorted(
                        {
                            round(all_prices[len(all_prices) // 4] / 500_000) * 500_000,
                            round(all_prices[len(all_prices) // 2] / 500_000) * 500_000,
                            round(all_prices[(3 * len(all_prices)) // 4] / 500_000) * 500_000,
                        }
                    )
                else:
                    tiers = [8_000_000, 10_000_000, 15_000_000]
                vague_items.append(
                    {
                        "field": "budget_max_vnd",
                        "text": f"Mức giá '{spans['bmax']}' chưa rõ con số cụ thể. Bạn muốn lọc tối đa mức nào?",
                        "options": [
                            {
                                "label": f"Tối đa {format_vnd_vi(t)}",
                                "quick_reply": {
                                    "kind": "select_criterion",
                                    "field": "budget_max_vnd",
                                    "value": t,
                                    "label": f"Tối đa {format_vnd_vi(t)}",
                                },
                            }
                            for t in tiers
                        ],
                    }
                )

        if spans.get("bmin"):
            m_min = parse_money_vi(str(spans["bmin"]))
            if m_min.min_vnd or m_min.exact_vnd:
                apply_patch(
                    brief, "budget_min_vnd", m_min.min_vnd or m_min.exact_vnd,
                    source="user_msg", evidence=str(spans["bmin"]), turn_id=turn_id,
                    explicit_change="bmin" in updated_keys,
                )

        # Bedrooms (0 = Studio)
        if spans.get("br"):
            br_n = _parse_int_span(str(spans["br"]))
            if br_n is not None:
                apply_patch(
                    brief, "bedrooms", br_n, source="user_msg",
                    evidence=str(spans["br"]), turn_id=turn_id, now_iso=now_iso,
                    explicit_change="br" in updated_keys, match="eq",
                )
                br_disp = "Studio" if br_n == 0 else f"{br_n} phòng ngủ"
                br_short = "Studio" if br_n == 0 else f"{br_n} PN"
                assumptions.append(
                    {
                        "id": "asm_bedrooms",
                        "field": "bedrooms",
                        "text": f"Đang lọc đúng {br_disp}",
                        "editable": True,
                        "edit_options": [
                            {"label": f"Đúng {br_short}", "quick_reply": {"kind": "confirm_assumption", "field": "bedrooms_match", "value": "eq", "label": f"Đúng {br_short}"}},
                            {"label": f"Từ {br_short} trở lên", "quick_reply": {"kind": "confirm_assumption", "field": "bedrooms_match", "value": "gte", "label": f"Từ {br_short} trở lên"}},
                        ],
                    }
                )

        # Pets
        if spans.get("pet"):
            pet_raw = _span_str("pet")
            pets_list = _parse_pets_span(pet_raw)
            if pets_list:
                apply_patch(
                    brief, "pets", pets_list, source="user_msg",
                    evidence=pet_raw, turn_id=turn_id, now_iso=now_iso,
                    explicit_change="pet" in updated_keys,
                )

        # Size
        if spans.get("size"):
            sz = _parse_int_span(str(spans["size"]))
            if sz:
                apply_patch(
                    brief, "size_min_m2", sz, source="user_msg",
                    evidence=str(spans["size"]), turn_id=turn_id, now_iso=now_iso,
                    explicit_change="size" in updated_keys,
                )

        # Commute place (NEVER guesses unknown places! Generic distance-cue safety net if LLM omitted s.place)
        commute_place: dict[str, Any] | None = None
        unresolved_place: str | None = None
        place_raw = _span_str("place")
        if not place_raw:
            pm = re.search(
                r"(?:quang duong|khoang cach|di chuyen|cach)\s+(?:toi|den|ra)\s+([^,.;?!]+?)(?:\s*,|\s+roi\b|\s+va\b|$)",
                norm_vi(text_redacted),
            )
            if pm:
                place_raw = pm.group(1).strip()
        if place_raw:
            resolved = resolve_place(place_raw, places)
            if resolved:
                commute_place = resolved
                apply_patch(
                    brief,
                    "commute_place",
                    {"id": resolved["id"], "name": resolved["name"]},
                    source="inferred:task_compare",
                    evidence=place_raw,
                    turn_id=turn_id, now_iso=now_iso,
                    inferred=True,
                )
            else:
                unresolved_place = place_raw.strip()
                replan_events.append(
                    {"trigger": "commute_place_unresolved", "action": f"Bỏ ước tính khoảng cách cho '{unresolved_place}', không đoán"}
                )
                caveats.append(f"Chưa có dữ liệu địa điểm '{unresolved_place}' trong hệ thống nên không ước tính khoảng cách.")
        elif brief.get_value("commute_place"):
            saved_p = brief.get_value("commute_place")
            pid = saved_p.get("id") if isinstance(saved_p, dict) else saved_p
            commute_place = next((p for p in places if p["id"] == pid), None)

        # Viewing date & time
        viewing_date: date | None = None
        time_exact = None
        time_window = None
        date_span_combined = " ".join(x for x in (str(spans.get("date") or ""), str(spans.get("time") or "")) if x).strip()
        if date_span_combined:
            dt_res = parse_datetime_vi(date_span_combined, now)
            if len(dt_res.dates) == 1:
                viewing_date = dt_res.dates[0]
            elif len(dt_res.dates) > 1:
                viewing_date = dt_res.dates[0]
                vague_items.append(
                    {
                        "field": "viewing_date",
                        "text": f"'{date_span_combined}' gồm nhiều ngày. Bạn muốn xem vào ngày nào?",
                        "options": [
                            {"label": d.strftime("%d/%m/%Y"), "quick_reply": {"kind": "select_date", "field": "viewing_date", "value": d.isoformat(), "label": d.strftime("%d/%m/%Y")}}
                            for d in dt_res.dates
                        ],
                        "blocks_commit": "book" in intents,
                        "has_safe_default": True,
                    }
                )
            time_exact = dt_res.time_exact
            time_window = dt_res.time_window
            if dt_res.assumption:
                assumptions.append({"id": "asm_date", "field": "viewing_date", "text": dt_res.assumption, "editable": False})

        top_k = _parse_int_span(str(spans.get("topk") or "")) or 3
        top_k = max(1, min(top_k, 10))

        # Resolve any listing references from NLU
        unresolved_ref: str | None = None
        for r in refs:
            rn = norm_vi(r)
            lm = re.search(r"\bl(\d{3})\b", rn)
            if lm:
                cand = self._repo.get_by_id(f"L{lm.group(1)}", viewer)
                if cand:
                    session.focus_listing_id = cand["id"]
                    continue
            om = re.search(r"(?:thu|so)\s*(\d+)", rn)
            if om:
                idx = int(om.group(1)) - 1
                pool = session.last_results or mem.shortlist
                if 0 <= idx < len(pool):
                    session.focus_listing_id = pool[idx]
                else:
                    unresolved_ref = r
            elif "dau tien" in rn:
                pool = session.last_results or mem.shortlist
                if pool:
                    session.focus_listing_id = pool[0]
                else:
                    unresolved_ref = r
            elif any(w in rn for w in ("do", "nay", "kia")) and not session.focus_listing_id:
                unresolved_ref = r

        s2_out = {
            "brief_version": brief.version,
            "conflicts": [c.model_dump() for c in brief.conflicts],
            "assumptions": assumptions,
            "viewing_date": viewing_date.isoformat() if viewing_date else None,
            "top_k": top_k,
            "commute_place": commute_place["id"] if commute_place else None,
        }
        self._plans.update_subtask(plan_id, "S2", status="done", output=s2_out, finished=True)

        # --- Handle T3 Deposit / Negotiate early ---
        if "deposit" in intents:
            session.stage = "deposit"
            try:
                self._gateway.block_t3(
                    action_type="deposit",
                    params={"listing_id": session.focus_listing_id or "UNSPECIFIED", "user_text": text_redacted[:120]},
                    viewer=viewer,
                    task_id=task_id,
                )
            except ActionGatewayError:
                pass
            guidance = (
                "Hành động đặt cọc/ký hợp đồng thuộc tầng rủi ro T3 (tài chính - pháp lý) nên hệ thống chặn tự thực thi và chuyển cho bạn xử lý trực tiếp. "
                "Checklist an toàn trước khi đặt cọc: (1) Xem nhà thực tế và xác minh chủ sở hữu/giấy tờ ủy quyền, "
                "(2) Ghi rõ tiền cọc, điều kiện hoàn cọc, chi phí điện/nước/xe và quy định thú cưng trong hợp đồng, "
                "(3) Không chuyển khoản cọc trước khi xem nhà."
            )
            self._plans.update_subtask(plan_id, "S3", status="done", output={"decision": "BLOCK_HUMAN_HANDOFF", "guidance": guidance}, started=True, finished=True)
            self._plans.update_plan_status(plan_id, status="done", duration_ms=int((time.perf_counter() - t0) * 1000))
            resp = self._build_response(
                session=session,
                turn_no=turn_no,
                task_id=task_id,
                fastpath_used=False,
                assistant_text=guidance,
                listings=[],
                compare_table=None,
                question=None,
                assumptions=assumptions,
                draft_preview=None,
                pending_actions=[],
                plan_id=plan_id,
                turn_tokens=turn_tokens,
            )
            self._finalize_turn(session, mem, turn_no, display_redacted, resp)
            return resp

        if "negotiate" in intents:
            session.stage = "negotiate"
            all_active = self._repo.list_all(viewer, only_active=True, only_canonical=True)
            areas_cur = brief.get_value("areas") or []
            peers = [x["price_vnd"] for x in all_active if not areas_cur or x["area"] in areas_cur]
            median_vnd = sorted(peers)[len(peers) // 2] if peers else 11_000_000
            guidance = (
                f"Mức giá trung vị các căn tương tự hiện vào khoảng {format_vnd_vi(median_vnd)}/tháng. "
                "Bạn có thể cho mình biết mức giá mong muốn hoặc thời hạn thuê dài hạn (12–24 tháng) để mình soạn sẵn tin nhắn trao đổi với chủ nhà."
            )
            self._plans.update_subtask(plan_id, "S3", status="done", output={"decision": "DO_T1_DRAFT", "guidance": guidance}, started=True, finished=True)
            self._plans.update_plan_status(plan_id, status="done", duration_ms=int((time.perf_counter() - t0) * 1000))
            resp = self._build_response(
                session=session,
                turn_no=turn_no,
                task_id=task_id,
                fastpath_used=False,
                assistant_text=guidance,
                listings=[],
                compare_table=None,
                question=None,
                assumptions=assumptions,
                draft_preview=None,
                pending_actions=[],
                plan_id=plan_id,
                turn_tokens=turn_tokens,
            )
            self._finalize_turn(session, mem, turn_no, display_redacted, resp)
            return resp

        # --- S3 & S4: Search + Dedupe + Rank (code) ---
        subtask_ids = {s["id"]: s for s in plan["subtasks"]}
        all_active = self._repo.list_all(viewer, only_active=True, only_canonical=True)
        booked_map = self._gateway.get_booked_slots_map()
        candidates: list[dict[str, Any]] = []
        top_listings: list[dict[str, Any]] = []
        relax_options: list[dict[str, Any]] = []

        if "S3" in subtask_ids:
            self._plans.update_subtask(plan_id, "S3", status="running", started=True)
            sr = search_listings(brief, viewer, repo=self._repo)
            candidates = sr["candidates"]

            # Replan 1: if < top_k with exact bedrooms, try bedrooms >= N with explicit assumption
            if len(candidates) < top_k and brief.get_value("bedrooms") is not None:
                sr_gte = search_listings(brief, viewer, repo=self._repo, relax_bedrooms_gte=True)
                if sr_gte["count"] > len(candidates):
                    candidates = sr_gte["candidates"]
                    br_n = brief.get_value("bedrooms")
                    replan_events.append({"trigger": "few_results_exact_br", "action": f"Mở rộng sang >= {br_n} PN"})
                    assumptions.append(
                        {
                            "id": "asm_br_relax",
                            "field": "bedrooms",
                            "text": f"Chỉ có {sr['count']} căn đúng {br_n}PN nên đã bổ sung căn từ {br_n}PN trở lên",
                            "editable": True,
                        }
                    )

            if sr["unknown_pet_count"] > 0:
                hint_note = (
                    f" (gồm {', '.join(sr['pet_hint_ids'])} có nhắc tới thú cưng trong mô tả nhưng chưa xác nhận)"
                    if sr["pet_hint_ids"]
                    else ""
                )
                caveats.append(f"Đã loại {sr['unknown_pet_count']} căn chưa rõ chính sách thú cưng{hint_note}.")

            # Replan 2: 0 candidates -> compute data-backed relaxation options
            if len(candidates) == 0:
                relax_options = self._compute_relax_options(brief, viewer)
                replan_events.append(
                    {"trigger": "S3.output.count == 0", "action": f"replan:relax_constraints ({len(relax_options)} gợi ý nới tiêu chí)"}
                )

            s3_out = {"count": len(candidates), "excluded": sr["excluded"], "candidates": [c["id"] for c in candidates]}
            assert evaluate_done_when(subtask_ids["S3"]["done_when"], {"output": s3_out})
            self._plans.update_subtask(plan_id, "S3", status="done", output=s3_out, finished=True)

            # S4: Rank top-k
            self._plans.update_subtask(plan_id, "S4", status="running", started=True)
            top_listings = rank_listings(
                candidates,
                top_k=top_k,
                budget_max_vnd=brief.get_value("budget_max_vnd"),
                commute_place=commute_place,
                viewing_date=viewing_date,
                requested_pets=brief.get_value("pets"),
                booked_slots_by_listing=booked_map,
                now=now,
            )
            s4_out = {"top": [{"id": x["id"], "score": x["score"], "dup_cluster_id": x["dup_cluster_id"]} for x in top_listings]}
            assert evaluate_done_when(subtask_ids["S4"]["done_when"], {"output": s4_out})
            self._plans.update_subtask(plan_id, "S4", status="done", output=s4_out, finished=True)

            # Update user memory & session shortlist
            if top_listings:
                session.last_results = [x["id"] for x in top_listings]
                session.focus_listing_id = top_listings[0]["id"]
                session.stage = "shortlist" if len(top_listings) > 1 else "contact"
                for x in top_listings:
                    if x["id"] not in mem.seen_listing_ids:
                        mem.seen_listing_ids.append(x["id"])
                    if x["id"] not in mem.shortlist:
                        mem.shortlist.append(x["id"])
                mem.shortlist = mem.shortlist[-10:]
                mem.last_search_at = clock.now_iso()
        elif session.focus_listing_id:
            focused = self._repo.get_by_id(session.focus_listing_id, viewer)
            if focused:
                top_listings = [focused]

        target_listing = top_listings[0] if top_listings else None

        # --- Parallel Execution Layer: S5 (Compare) || S6 (Slots) via asyncio.gather ---
        compare_table: dict[str, Any] | None = None
        slot_info: dict[str, Any] | None = None

        async def _run_s5() -> dict[str, Any] | None:
            if "S5" not in subtask_ids:
                return None
            self._plans.update_subtask(plan_id, "S5", status="running", started=True)
            tbl = build_compare_table(
                top_listings,
                commute_place=commute_place,
                unresolved_place_name=unresolved_place,
            )
            assert evaluate_done_when(subtask_ids["S5"]["done_when"], {"output": tbl})
            self._plans.update_subtask(plan_id, "S5", status="done", output={"rows": len(tbl["rows"]), "place": tbl["place_name"]}, finished=True)
            return tbl

        async def _run_s6() -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
            if "S6" not in subtask_ids or not target_listing:
                if "S6" in subtask_ids:
                    self._plans.update_subtask(plan_id, "S6", status="skipped", finished=True)
                return None, target_listing
            self._plans.update_subtask(plan_id, "S6", status="running", started=True)
            chosen_target = target_listing
            s_info = get_available_slots(
                chosen_target,
                now=now,
                target_date=viewing_date,
                time_window=time_window,
                booked_slots=booked_map.get(chosen_target["id"], set()),
            )
            # Replan 3: If Top 1 has no slot on requested date, check next ranked listing!
            if viewing_date and not s_info["slots_on_date"] and len(top_listings) > 1:
                for alt in top_listings[1:]:
                    alt_info = get_available_slots(
                        alt,
                        now=now,
                        target_date=viewing_date,
                        time_window=time_window,
                        booked_slots=booked_map.get(alt["id"], set()),
                    )
                    if alt_info["slots_on_date"]:
                        replan_events.append(
                            {
                                "trigger": f"{chosen_target['id']} không có slot ngày {viewing_date}",
                                "action": f"Chuyển sang gợi ý đặt lịch căn kế tiếp {alt['id']} có lịch trống",
                            }
                        )
                        caveats.append(
                            f"Căn #1 ({chosen_target['id']}) không có lịch trống ngày {viewing_date.strftime('%d/%m')}, chuyển sang căn #2 ({alt['id']})."
                        )
                        assumptions.append(
                            {
                                "id": "asm_slot_fallback",
                                "field": "focus_listing_id",
                                "text": f"Chuyển lịch xem sang {alt['id']} do {chosen_target['id']} hết slot ngày {viewing_date.strftime('%d/%m')}",
                                "editable": True,
                            }
                        )
                        chosen_target = alt
                        s_info = alt_info
                        break
            self._plans.update_subtask(plan_id, "S6", status="done", output=s_info, finished=True)
            return s_info, chosen_target

        compare_table, (slot_info, target_listing) = await asyncio.gather(_run_s5(), _run_s6())
        if target_listing:
            session.focus_listing_id = target_listing["id"]

        # --- S7: Clarify (detect 5 ambiguity types & pick <= 1 question) ---
        self._plans.update_subtask(plan_id, "S7", status="running", started=True)
        chosen_slot: str | None = None
        if slot_info and target_listing:
            pool_slots = slot_info["slots_on_date"] if viewing_date else slot_info["future_slots"]
            if time_exact is not None:
                hhmm = time_exact.strftime("%H:%M")
                for s in pool_slots:
                    if f"T{hhmm}" in s:
                        chosen_slot = s
                        break
            elif len(pool_slots) == 1 and not brief.conflicts:
                # Single available slot -> pre-fill with explicit assumption (still needs T2 confirmation!)
                chosen_slot = pool_slots[0]
                assumptions.append(
                    {
                        "id": "asm_single_slot",
                        "field": "viewing_slot",
                        "text": f"Chỉ còn 1 khung giờ trống nên đã điền sẵn {format_slot_vi(chosen_slot)}",
                        "editable": True,
                    }
                )

        amb_cands = detect_ambiguities(
            brief=brief,
            intents=intents,
            all_active_listings=all_active,
            matched_candidates=candidates if "S3" in subtask_ids else top_listings,
            last_results=[x for x in all_active if x["id"] in (session.last_results or [])],
            slot_info=slot_info,
            chosen_slot=chosen_slot,
            unresolved_ref=unresolved_ref,
            vague_items=vague_items,
            target_listing=target_listing,
            relax_options=relax_options,
        )
        selected_q = select_single_question(amb_cands)
        question_dict = selected_q.model_dump() if selected_q else None
        session.pending_question = question_dict
        s7_out = {"chosen_slot": chosen_slot, "question": question_dict, "assumptions": assumptions}
        self._plans.update_subtask(plan_id, "S7", status="done", output=s7_out, finished=True)

        # --- S8: Selective Composer (LLM only when needed & within budget; else 0-token template) ---
        self._plans.update_subtask(plan_id, "S8", status="running", started=True)
        wants_draft = any(i in intents for i in ("draft", "send")) and target_listing is not None
        use_llm_s8 = (
            subtask_ids["S8"]["agent"] == "llm:composer"
            and len(top_listings) > 0
            and not brief.conflicts
            and budget_guard.can_call_llm()
            and not budget_guard.is_degraded
        )

        owner_name = target_listing["contact"]["name"] if target_listing else "anh/chị"
        summary_text = ""
        draft_template: str | None = None

        if use_llm_s8:
            comp_msgs, comp_ctx = build_composer_messages(
                brief=brief,
                top_listings=top_listings,
                compare_table=compare_table,
                need_draft=wants_draft,
                owner_name=owner_name,
                custom_note=custom_note,
                caveats=caveats,
            )

            def _validate_comp(obj: dict[str, Any]) -> str | None:
                s_val = str(obj.get("sum") or "").strip()
                if not s_val or len(s_val) > 450:
                    return "invalid 'sum' length"
                if contains_unmasked_phone(s_val) or URL_RE.search(s_val):
                    return "forbidden phone or URL in sum"
                if wants_draft:
                    d_val = str(obj.get("draft") or "").strip()
                    if not d_val or "{slot}" not in d_val:
                        return "draft must contain {slot}"
                    if contains_unmasked_phone(d_val) or URL_RE.search(d_val):
                        return "forbidden phone or URL in draft"
                    if len(d_val.split()) > 120:
                        return "draft exceeds 120 words"
                return None

            try:
                comp_res = await self._llm.call_json(
                    agent="composer",
                    purpose="compose",
                    messages=comp_msgs,
                    max_tokens=280 if wants_draft else 150,
                    temperature=0.2,
                    task_id=task_id,
                    session_id=session.session_id,
                    turn=turn_no,
                    plan_id=plan_id,
                    subtask_id="S8",
                    context_items=comp_ctx,
                    max_retries=0 if budget_guard.is_degraded else 1,
                    validator=_validate_comp,
                )
                summary_text = comp_res["data"]["sum"].strip()
                # Append deterministic caveats by code (0 LLM input/output tokens spent echoing static caveats!)
                for cav in caveats[:2]:
                    if cav and cav[:20].lower() not in summary_text.lower():
                        summary_text = f"{summary_text} {cav}"
                draft_template = comp_res["data"].get("draft")
                turn_tokens["calls"] += len(comp_res["call_ids"])
                turn_tokens["input_tokens"] += comp_res["input_tokens"]
                turn_tokens["cached_input_tokens"] += comp_res["cached_input_tokens"]
                turn_tokens["output_tokens"] += comp_res["output_tokens"]
                budget_guard.add_usage(comp_res["tokens_used"])
            except Exception:
                summary_text = build_fallback_summary(
                    top_listings,
                    place_name=commute_place["name"] if commute_place else None,
                    unresolved_place=unresolved_place,
                    caveats=caveats,
                )
                if wants_draft:
                    draft_template = build_fallback_owner_draft(
                        owner_name, pets=brief.get_value("pets"), custom_note=custom_note
                    )
        else:
            if budget_guard.is_exceeded:
                caveats.append("Đã dừng gọi model để giữ ngân sách token của kế hoạch.")
            summary_text = build_fallback_summary(
                top_listings,
                place_name=commute_place["name"] if commute_place else None,
                unresolved_place=unresolved_place,
                caveats=caveats,
            )
            if wants_draft:
                draft_template = build_fallback_owner_draft(
                    owner_name, pets=brief.get_value("pets"), custom_note=custom_note
                )

        s8_out = {"sum": summary_text, "draft": draft_template, "has_target": target_listing is not None}
        assert evaluate_done_when(subtask_ids["S8"]["done_when"], {"output": s8_out})
        self._plans.update_subtask(
            plan_id,
            "S8",
            status="blocked_budget" if (subtask_ids["S8"]["agent"] == "llm:composer" and budget_guard.is_exceeded) else "done",
            output=s8_out,
            finished=True,
        )

        # Save draft template on session so Turn 2 (slot selection) & card revise need 0 LLM tokens!
        if draft_template and target_listing:
            session.last_draft_template = draft_template
            session.last_draft_listing_id = target_listing["id"]

        # --- S9 & S10: Confirmation Cards (T2) OR waiting_user ---
        pending_actions: list[dict[str, Any]] = []
        draft_preview: dict[str, Any] | None = None
        plan_final_status = "done"

        if ("S9" in subtask_ids or "S10" in subtask_ids) and target_listing:
            if chosen_slot and not brief.conflicts:
                pending_actions = self._create_t2_cards(
                    listing=target_listing,
                    slot=chosen_slot,
                    draft_template=draft_template,
                    session=session,
                    user_id=user_id,
                    task_id=task_id,
                    plan_id=plan_id,
                    want_book="S9" in subtask_ids,
                    want_draft="S10" in subtask_ids,
                    pets=brief.get_value("pets"),
                )
                session.stage = "contact"
                for sid in ("S9", "S10"):
                    if sid in subtask_ids:
                        self._plans.update_subtask(plan_id, sid, status="waiting_user", output={"status": "pending"}, started=True)
                plan_final_status = "waiting_user"
            else:
                # Waiting for user to pick slot / resolve conflict first! Show proactive draft preview (T1)
                if draft_template:
                    preview_slot = (
                        f"[chọn giờ ngày {viewing_date.strftime('%d/%m')}]"
                        if viewing_date
                        else "[chọn ngày giờ xem nhà]"
                    )
                    draft_preview = {
                        "listing_id": target_listing["id"],
                        "owner_name": owner_name,
                        "text": draft_template.replace("{title}", target_listing["title"]).replace("{slot}", preview_slot),
                    }
                for sid in ("S9", "S10"):
                    if sid in subtask_ids:
                        self._plans.update_subtask(
                            plan_id, sid, status="waiting_user", output={"status": "waiting_user"}, started=True
                        )
                plan_final_status = "waiting_user"
        elif "S9" in subtask_ids or "S10" in subtask_ids:
            for sid in ("S9", "S10"):
                if sid in subtask_ids:
                    self._plans.update_subtask(plan_id, sid, status="skipped", output={"status": "skipped"}, finished=True)

        if budget_guard.is_exceeded:
            plan_final_status = "budget_stopped"
        elif budget_guard.is_degraded and plan_final_status == "done":
            plan_final_status = "degraded"

        self._plans.update_plan_status(
            plan_id,
            status=plan_final_status,
            duration_ms=int((time.perf_counter() - t0) * 1000),
            replan_events=replan_events,
        )

        resp = self._build_response(
            session=session,
            turn_no=turn_no,
            task_id=task_id,
            fastpath_used=False,
            assistant_text=summary_text,
            listings=top_listings,
            compare_table=compare_table,
            question=question_dict,
            assumptions=assumptions,
            draft_preview=draft_preview,
            pending_actions=pending_actions,
            plan_id=plan_id,
            turn_tokens=turn_tokens,
        )
        self._finalize_turn(session, mem, turn_no, display_redacted, resp)
        return resp

    async def _execute_fastpath(
        self,
        *,
        fp: dict[str, Any],
        mem: Any,
        session: SessionState,
        viewer: Viewer,
        user_id: str,
        task_id: str,
        turn_no: int,
        turn_id: str,
        redacted_pii: list[str],
    ) -> dict[str, Any]:
        brief = mem.brief
        now = clock.now()
        now_iso = now.isoformat(timespec="seconds")
        zero_tokens = {"calls": 0, "input_tokens": 0, "cached_input_tokens": 0, "output_tokens": 0}
        fp_type = fp["type"]

        # 1. "Có căn nào mới không?" (uses persisted Brief + seen_listing_ids + last_search_at, 0 tokens!)
        if fp_type == "search_new":
            has_any_brief = brief.compact() != "empty"
            stale_fields = [
                f for f, c in brief.criteria.items() if c.status == "stale" and c.value is not None
            ]
            fp_assumptions: list[dict[str, Any]] = []
            if stale_fields:
                stale_labels = ", ".join(FIELD_LABELS_VI.get(f, f) for f in stale_fields)
                fp_assumptions.append(
                    {
                        "id": "asm_stale_brief",
                        "field": stale_fields[0],
                        "text": f"Các tiêu chí đã lưu quá hạn ({stale_labels}) đang tạm dùng lại — bạn có thể chốt lại hoặc sửa.",
                        "editable": True,
                        "edit_options": [
                            {
                                "label": "Giữ & chốt lại bộ nhớ cũ",
                                "quick_reply": {
                                    "kind": "confirm_all_stale",
                                    "label": "Giữ & chốt lại bộ nhớ cũ",
                                },
                            }
                        ],
                    }
                )
            sr = search_listings(
                brief,
                viewer,
                repo=self._repo,
                only_new_since=mem.last_search_at,
                exclude_seen_ids=set(mem.seen_listing_ids) if mem.seen_listing_ids else None,
            )
            places = self._repo.list_places()
            saved_p = brief.get_value("commute_place")
            commute_p = next((p for p in places if saved_p and p["id"] == (saved_p.get("id") if isinstance(saved_p, dict) else saved_p)), None)
            top = rank_listings(
                sr["candidates"],
                top_k=5,
                budget_max_vnd=brief.get_value("budget_max_vnd"),
                commute_place=commute_p,
                requested_pets=brief.get_value("pets"),
                booked_slots_by_listing=self._gateway.get_booked_slots_map(),
                now=now,
            )
            if top:
                session.last_results = [x["id"] for x in top]
                session.focus_listing_id = top[0]["id"]
                for x in top:
                    if x["id"] not in mem.seen_listing_ids:
                        mem.seen_listing_ids.append(x["id"])
                mem.last_search_at = clock.now_iso()
                txt = (
                    f"Mình tìm thấy {len(top)} căn mới chưa xem phù hợp với nhu cầu của bạn ({brief.human_summary()})."
                    if has_any_brief
                    else f"Hiện có {len(top)} căn hộ mới chưa xem để bạn tham khảo."
                )
                question = None
            else:
                since_str = mem.last_search_at[:16].replace("T", " ") if mem.last_search_at else "lần tìm gần nhất"
                txt = (
                    f"Hiện chưa có thêm căn mới nào chưa xem kể từ {since_str} khớp với nhu cầu ({brief.human_summary()})."
                    if has_any_brief
                    else "Hiện chưa có thêm căn mới nào chưa xem."
                )
                relax = self._compute_relax_options(brief, viewer)
                cands = detect_ambiguities(
                    brief=brief,
                    intents=["search"],
                    all_active_listings=self._repo.list_all(viewer, only_active=True, only_canonical=True),
                    matched_candidates=[],
                    relax_options=relax,
                )
                q = select_single_question(cands)
                question = q.model_dump() if q else None
                session.pending_question = question
            return self._build_response(
                session=session, turn_no=turn_no, task_id=task_id, fastpath_used=True,
                assistant_text=txt, listings=top, compare_table=None, question=question,
                assumptions=fp_assumptions, draft_preview=None, pending_actions=[],
                plan_id=session.current_plan_id, turn_tokens=zero_tokens,
            )

        # 1b. Recall stored Search Brief / User Memory (0 tokens!)
        if fp_type == "recall_memory":
            status_vi = {"confirmed": "đang áp dụng", "inferred": "gợi ý", "stale": "cần xem lại"}
            lines: list[str] = []
            stale_fields: list[str] = []
            for f, c in brief.criteria.items():
                if c.status == "missing" or c.value is None:
                    continue
                lbl = FIELD_LABELS_VI.get(f, f)
                if f in ("budget_max_vnd", "budget_min_vnd"):
                    v_str = format_vnd_vi(c.value)
                elif f == "bedrooms":
                    v_str = "Studio" if int(c.value) == 0 else f"{c.value} phòng ngủ"
                elif f == "size_min_m2":
                    v_str = f"từ {c.value}m²"
                elif isinstance(c.value, list):
                    v_str = ", ".join(str(x) for x in c.value)
                elif isinstance(c.value, dict) and c.value.get("name"):
                    v_str = str(c.value["name"])
                else:
                    v_str = str(c.value)
                suffix = f" ({status_vi[c.status]})" if c.status != "confirmed" else ""
                lines.append(f"{lbl}: {v_str}{suffix}")
                if c.status == "stale":
                    stale_fields.append(f)

            act = self._gateway.list_bookings_and_outbox(user_id=user_id)
            if not lines:
                txt = (
                    f"Bạn chưa lưu tiêu chí tìm nhà nào. "
                    f"Hoạt động gần đây: {len(mem.seen_listing_ids)} căn đã xem, {len(mem.shortlist)} căn đã lưu, "
                    f"{len(act['bookings'])} lịch hẹn xem nhà."
                )
                question = None
            else:
                conflict_note = ""
                if brief.conflicts:
                    c0 = brief.conflicts[0]
                    conflict_note = (
                        f" Hiện có tiêu chí cần bạn xác nhận lại "
                        f"({FIELD_LABELS_VI.get(c0.field, c0.field)}: {format_vnd_vi(c0.confirmed_value)} hay {format_vnd_vi(c0.candidate_value)})."
                    )
                txt = (
                    f"Nhu cầu tìm nhà bạn đang lưu: {'; '.join(lines)}. "
                    f"Bạn đã xem {len(mem.seen_listing_ids)} căn, lưu {len(mem.shortlist)} căn yêu thích và có "
                    f"{len(act['bookings'])} lịch xem nhà.{conflict_note}"
                )
                question = None
                if brief.conflicts:
                    q_cands = detect_ambiguities(
                        brief=brief,
                        intents=["search"],
                        all_active_listings=[],
                        matched_candidates=[],
                    )
                    q = select_single_question(q_cands)
                    question = q.model_dump() if q else None
                    session.pending_question = question
                elif stale_fields:
                    question = {
                        "text": "Một số tiêu chí đã lưu quá 30 ngày (quá hạn). Bạn muốn chốt lại để tiếp tục tìm không?",
                        "ambiguity_type": "vague_value",
                        "field": stale_fields[0],
                        "options": [
                            {
                                "label": "Giữ & chốt lại tất cả",
                                "quick_reply": {"kind": "confirm_all_stale", "label": "Giữ & chốt lại tất cả"},
                            },
                            {
                                "label": "Tìm tin mới theo bộ nhớ",
                                "quick_reply": {"kind": "search_new", "label": "Tìm tin mới theo bộ nhớ"},
                            },
                        ],
                    }
                    session.pending_question = question
            return self._build_response(
                session=session, turn_no=turn_no, task_id=task_id, fastpath_used=True,
                assistant_text=txt, listings=[], compare_table=None, question=question,
                assumptions=[], draft_preview=None, pending_actions=[],
                plan_id=session.current_plan_id, turn_tokens=zero_tokens,
            )

        # 1c. Recall seen or shortlisted listings (0 tokens, viewer-masked!)
        if fp_type == "recall_listings_history":
            scope = fp.get("scope", "seen")
            ids = list(mem.shortlist if scope == "shortlist" else mem.seen_listing_ids)
            hydrated = [self._repo.get_by_id(lid, viewer) for lid in ids]
            items = [x for x in hydrated if x is not None]
            if items:
                session.last_results = [x["id"] for x in items[:6]]
                session.focus_listing_id = items[0]["id"]
            if scope == "shortlist":
                txt = (
                    f"Danh sách yêu thích của bạn hiện có {len(items)} căn. "
                    "Bạn có thể chọn xem chi tiết hoặc hẹn lịch xem từng căn bên dưới."
                    if items
                    else "Bạn chưa lưu căn hộ nào vào danh sách yêu thích."
                )
            else:
                txt = (
                    f"Bạn đã xem {len(items)} căn hộ gần đây "
                    f"(đã lưu {len(mem.shortlist)} căn yêu thích và liên hệ {len(mem.contacted_ids)} căn)."
                    if items
                    else "Bạn chưa có lịch sử xem căn hộ nào."
                )
            return self._build_response(
                session=session, turn_no=turn_no, task_id=task_id, fastpath_used=True,
                assistant_text=txt, listings=items[:6], compare_table=None, question=None,
                assumptions=[], draft_preview=None, pending_actions=[],
                plan_id=session.current_plan_id, turn_tokens=zero_tokens,
            )

        # 1d. Recall confirmed bookings & sent owner messages (0 tokens, viewer-masked!)
        if fp_type == "recall_actions_history":
            act = self._gateway.list_bookings_and_outbox(user_id=user_id)
            bookings = act["bookings"]
            outbox = act["outbox"]
            ref_ids: list[str] = []
            parts: list[str] = []
            if bookings:
                b_items = [
                    f"căn {b['listing_id']} lúc {format_slot_vi(b['slot'])}"
                    for b in bookings[:5]
                ]
                parts.append(f"Bạn có {len(bookings)} lịch xem nhà đã hẹn: " + "; ".join(b_items))
                for b in bookings[:5]:
                    if b["listing_id"] not in ref_ids:
                        ref_ids.append(b["listing_id"])
            if outbox:
                o_items = [f"căn {o['listing_id']}" for o in outbox[:5]]
                parts.append(f"đã gửi {len(outbox)} tin nhắn cho chủ nhà ({', '.join(o_items)})")
                for o in outbox[:5]:
                    if o["listing_id"] not in ref_ids:
                        ref_ids.append(o["listing_id"])
            items = [x for x in (self._repo.get_by_id(lid, viewer) for lid in ref_ids) if x is not None]
            if items:
                session.last_results = [x["id"] for x in items]
                session.focus_listing_id = items[0]["id"]
            txt = (
                ". ".join(parts) + "."
                if parts
                else "Bạn chưa có lịch hẹn xem nhà hoặc tin nhắn nào đã gửi chủ nhà."
            )
            return self._build_response(
                session=session, turn_no=turn_no, task_id=task_id, fastpath_used=True,
                assistant_text=txt, listings=items, compare_table=None, question=None,
                assumptions=[], draft_preview=None, pending_actions=[],
                plan_id=session.current_plan_id, turn_tokens=zero_tokens,
            )

        # 2. "Căn thứ N đi" (0 tokens!)
        if fp_type == "select_ordinal":
            pool = session.last_results or mem.shortlist
            idx = fp["index"]
            if idx == -1 and pool:
                idx = len(pool) - 1
            if not pool or idx < 0 or idx >= len(pool):
                pool_dtos = [self._repo.get_by_id(lid, viewer) for lid in pool]
                pool_dtos = [x for x in pool_dtos if x]
                cands = detect_ambiguities(
                    brief=brief, intents=["book"], all_active_listings=pool_dtos,
                    matched_candidates=pool_dtos, last_results=pool_dtos,
                    unresolved_ref=fp.get("raw", "căn này"),
                )
                q = select_single_question(cands)
                qd = q.model_dump() if q else None
                session.pending_question = qd
                return self._build_response(
                    session=session, turn_no=turn_no, task_id=task_id, fastpath_used=True,
                    assistant_text=f"Danh sách hiện tại chỉ có {len(pool_dtos)} căn.",
                    listings=pool_dtos, compare_table=None, question=qd,
                    assumptions=[], draft_preview=None, pending_actions=[],
                    plan_id=session.current_plan_id, turn_tokens=zero_tokens,
                )
            chosen_id = pool[idx]
            item = self._repo.get_by_id(chosen_id, viewer)
            if not item:
                return self._build_response(
                    session=session, turn_no=turn_no, task_id=task_id, fastpath_used=True,
                    assistant_text=f"Căn hộ {chosen_id} hiện không còn hoạt động hoặc bạn không có quyền truy cập.",
                    listings=[], compare_table=None, question=None,
                    assumptions=[], draft_preview=None, pending_actions=[],
                    plan_id=session.current_plan_id, turn_tokens=zero_tokens,
                )
            session.focus_listing_id = chosen_id
            slot_info = get_available_slots(
                item, now=now, booked_slots=self._gateway.get_booked_slots_map().get(chosen_id, set())
            )
            cands = detect_ambiguities(
                brief=brief, intents=["book"], all_active_listings=[item],
                matched_candidates=[item], slot_info=slot_info, chosen_slot=None, target_listing=item,
            )
            q = select_single_question(cands)
            qd = q.model_dump() if q else None
            session.pending_question = qd
            return self._build_response(
                session=session, turn_no=turn_no, task_id=task_id, fastpath_used=True,
                assistant_text=f"Đã chọn căn #{idx + 1}: {item['id']} — {item['title']} ({format_vnd_vi(item['price_vnd'])}, {int(item['size_m2'])}m²).",
                listings=[item], compare_table=None, question=qd,
                assumptions=[], draft_preview=None, pending_actions=[],
                plan_id=session.current_plan_id, turn_tokens=zero_tokens,
            )

        # 3. "Quên ngân sách đi" (0 tokens!)
        if fp_type == "forget_criterion":
            field = fp["field"]
            delete_criterion(brief, field, by="user_msg", turn_id=turn_id, now_iso=now_iso)
            label = FIELD_LABELS_VI.get(field, field)
            return self._build_response(
                session=session, turn_no=turn_no, task_id=task_id, fastpath_used=True,
                assistant_text=f"Đã bỏ tiêu chí '{label}' khỏi nhu cầu tìm nhà của bạn.",
                listings=[], compare_table=None, question=None,
                assumptions=[], draft_preview=None, pending_actions=[],
                plan_id=session.current_plan_id, turn_tokens=zero_tokens,
            )

        # 3b. Pure conversational greeting / thanks / help (0 tokens!)
        if fp_type == "chat_meta":
            chat_reply = self._build_chat_meta_reply(brief, is_thanks=(fp.get("kind") == "thanks"))
            return self._build_response(
                session=session, turn_no=turn_no, task_id=task_id, fastpath_used=True,
                assistant_text=chat_reply,
                listings=[], compare_table=None, question=None,
                assumptions=[], draft_preview=None, pending_actions=[],
                plan_id=session.current_plan_id, turn_tokens=zero_tokens,
            )

        # 4. Structured Quick Reply (0 tokens!)
        qr = fp["payload"]
        kind = qr.get("kind")

        if kind == "delete_and_refresh":
            field = str(qr.get("field") or "")
            delete_criterion(brief, field, by="quick_reply", turn_id=turn_id, now_iso=now_iso)
            session.pending_question = None
            label_vi = FIELD_LABELS_VI.get(field, field)
            if brief.compact() == "empty":
                return self._build_response(
                    session=session, turn_no=turn_no, task_id=task_id, fastpath_used=True,
                    assistant_text=f"Đã bỏ tiêu chí '{label_vi}'. Hiện chưa còn bộ lọc nào, bạn có thể nhập nhu cầu mới để mình tìm nhé.",
                    listings=[], compare_table=None, question=None, assumptions=[],
                    draft_preview=None, pending_actions=[], plan_id=session.current_plan_id, turn_tokens=zero_tokens,
                )
            sr = search_listings(brief, viewer, repo=self._repo)
            places = self._repo.list_places()
            saved_p = brief.get_value("commute_place")
            commute_p = next((p for p in places if saved_p and p["id"] == (saved_p.get("id") if isinstance(saved_p, dict) else saved_p)), None)
            top = rank_listings(
                sr["candidates"], top_k=3, budget_max_vnd=brief.get_value("budget_max_vnd"),
                commute_place=commute_p, requested_pets=brief.get_value("pets"),
                booked_slots_by_listing=self._gateway.get_booked_slots_map(),
                now=now,
            )
            if top:
                session.last_results = [x["id"] for x in top]
                session.focus_listing_id = top[0]["id"]
                for x in top:
                    if x["id"] not in mem.seen_listing_ids:
                        mem.seen_listing_ids.append(x["id"])
                mem.last_search_at = clock.now_iso()
            summary = build_fallback_summary(
                top, place_name=commute_p["name"] if commute_p else None
            )
            return self._build_response(
                session=session, turn_no=turn_no, task_id=task_id, fastpath_used=True,
                assistant_text=f"Đã bỏ lọc '{label_vi}'. {summary}",
                listings=top, compare_table=build_compare_table(top, commute_place=commute_p) if commute_p and top else None,
                question=None, assumptions=[], draft_preview=None, pending_actions=[],
                plan_id=session.current_plan_id, turn_tokens=zero_tokens,
            )

        if kind == "search_new":
            return await self._execute_fastpath(
                fp={"type": "search_new"},
                mem=mem,
                session=session,
                viewer=viewer,
                user_id=user_id,
                task_id=task_id,
                turn_no=turn_no,
                turn_id=turn_id,
                redacted_pii=redacted_pii,
            )

        if kind == "confirm_all_stale":
            promoted: list[str] = []
            for f, c in brief.criteria.items():
                if c.status == "stale" and c.value is not None:
                    if confirm_criterion(brief, f, by="quick_reply", now_iso=now_iso):
                        promoted.append(FIELD_LABELS_VI.get(f, f))
            session.pending_question = None
            txt = (
                f"Đã xác nhận giữ lại {len(promoted)} tiêu chí ({', '.join(promoted)}) để tiếp tục tìm nhà cho bạn."
                if promoted
                else "Các tiêu chí hiện tại của bạn đều đang được áp dụng."
            )
            return self._build_response(
                session=session, turn_no=turn_no, task_id=task_id, fastpath_used=True,
                assistant_text=txt, listings=[], compare_table=None, question=None,
                assumptions=[], draft_preview=None, pending_actions=[],
                plan_id=session.current_plan_id, turn_tokens=zero_tokens,
            )

        if kind == "select_slot":
            slot = qr["value"]
            lid = qr.get("listing_id") or session.focus_listing_id
            item = self._repo.get_by_id(lid, viewer) if lid else None
            if not item:
                return self._build_response(
                    session=session, turn_no=turn_no, task_id=task_id, fastpath_used=True,
                    assistant_text="Không tìm thấy căn hộ để đặt lịch.",
                    listings=[], compare_table=None, question=None, assumptions=[],
                    draft_preview=None, pending_actions=[], plan_id=session.current_plan_id, turn_tokens=zero_tokens,
                )
            session.pending_question = None
            plan_id = session.current_plan_id
            draft_tpl = (
                session.last_draft_template
                if session.last_draft_listing_id == item["id"]
                else None
            )
            pending_actions = self._create_t2_cards(
                listing=item,
                slot=slot,
                draft_template=draft_tpl,
                session=session,
                user_id=user_id,
                task_id=task_id,
                plan_id=plan_id,
                want_book=True,
                want_draft=True,
                pets=brief.get_value("pets"),
            )
            if plan_id:
                self._plans.update_subtask(plan_id, "S7", status="done", output={"chosen_slot": slot, "question": None}, finished=True)
                self._plans.update_subtask(plan_id, "S9", status="waiting_user", output={"status": "pending", "slot": slot})
                self._plans.update_subtask(plan_id, "S10", status="waiting_user", output={"status": "pending"})
                self._plans.update_plan_status(plan_id, status="waiting_user")
            return self._build_response(
                session=session, turn_no=turn_no, task_id=task_id, fastpath_used=True,
                assistant_text=(
                    f"Mình đã chuẩn bị phiếu đặt lịch xem căn {item['title']} lúc {format_slot_vi(slot)} "
                    "cùng tin nhắn gửi chủ nhà. Bạn kiểm tra hoặc chỉnh sửa trực tiếp trên phiếu trước khi xác nhận nhé."
                ),
                listings=[item], compare_table=None, question=None, assumptions=[],
                draft_preview=None, pending_actions=pending_actions,
                plan_id=plan_id, turn_tokens=zero_tokens,
            )

        if kind == "select_date":
            date_str = str(qr.get("value") or "")
            lid = qr.get("listing_id") or session.focus_listing_id
            item = self._repo.get_by_id(lid, viewer) if lid else None
            if not item:
                return self._build_response(
                    session=session, turn_no=turn_no, task_id=task_id, fastpath_used=True,
                    assistant_text="Không tìm thấy căn hộ để xem lịch trống.",
                    listings=[], compare_table=None, question=None, assumptions=[],
                    draft_preview=None, pending_actions=[], plan_id=session.current_plan_id, turn_tokens=zero_tokens,
                )
            try:
                picked_date = date.fromisoformat(date_str)
            except ValueError:
                picked_date = None
            slot_info = get_available_slots(
                item,
                now=now,
                target_date=picked_date,
                booked_slots=self._gateway.get_booked_slots_map().get(item["id"], set()),
            )
            slots_on = slot_info.get("slots_on_date", [])
            if len(slots_on) == 1:
                slot = slots_on[0]
                session.pending_question = None
                plan_id = session.current_plan_id
                draft_tpl = session.last_draft_template if session.last_draft_listing_id == item["id"] else None
                pending_actions = self._create_t2_cards(
                    listing=item, slot=slot, draft_template=draft_tpl, session=session,
                    user_id=user_id, task_id=task_id, plan_id=plan_id,
                    want_book=True, want_draft=True, pets=brief.get_value("pets"),
                )
                if plan_id:
                    self._plans.update_subtask(plan_id, "S7", status="done", output={"chosen_slot": slot, "question": None}, finished=True)
                    self._plans.update_subtask(plan_id, "S9", status="waiting_user", output={"status": "pending", "slot": slot})
                    self._plans.update_subtask(plan_id, "S10", status="waiting_user", output={"status": "pending"})
                    self._plans.update_plan_status(plan_id, status="waiting_user")
                return self._build_response(
                    session=session, turn_no=turn_no, task_id=task_id, fastpath_used=True,
                    assistant_text=(
                        f"Ngày {qr.get('label', date_str)} hiện còn khung giờ trống {format_slot_vi(slot)}, "
                        "mình đã chuẩn bị sẵn phiếu đặt lịch và tin nhắn gửi chủ nhà để bạn xác nhận."
                    ),
                    listings=[item], compare_table=None, question=None, assumptions=[],
                    draft_preview=None, pending_actions=pending_actions,
                    plan_id=plan_id, turn_tokens=zero_tokens,
                )
            cands = detect_ambiguities(
                brief=brief, intents=["book"], all_active_listings=[item],
                matched_candidates=[item], slot_info=slot_info, chosen_slot=None, target_listing=item,
            )
            q = select_single_question(cands)
            qd = q.model_dump() if q else None
            session.pending_question = qd
            return self._build_response(
                session=session, turn_no=turn_no, task_id=task_id, fastpath_used=True,
                assistant_text=f"Đã chọn ngày {qr.get('label', date_str)} cho căn {item['title']}.",
                listings=[item], compare_table=None, question=qd, assumptions=[],
                draft_preview=None, pending_actions=[], plan_id=session.current_plan_id, turn_tokens=zero_tokens,
            )

        if kind in ("resolve_conflict", "select_criterion", "relax_constraint", "confirm_assumption", "select_listing"):
            field = qr.get("field")
            val = qr.get("value")
            if kind == "select_listing":
                item = self._repo.get_by_id(val, viewer)
                if not item:
                    return self._build_response(
                        session=session, turn_no=turn_no, task_id=task_id, fastpath_used=True,
                        assistant_text=f"Không tìm thấy căn hộ mã {val} hoặc căn này hiện không còn hoạt động.",
                        listings=[], compare_table=None, question=None, assumptions=[],
                        draft_preview=None, pending_actions=[], plan_id=session.current_plan_id, turn_tokens=zero_tokens,
                    )
                session.focus_listing_id = val
                slot_info = get_available_slots(item, now=now, booked_slots=self._gateway.get_booked_slots_map().get(val, set()))
                q = select_single_question(
                    detect_ambiguities(
                        brief=brief, intents=["book"], all_active_listings=[item],
                        matched_candidates=[item], slot_info=slot_info, chosen_slot=None, target_listing=item,
                    )
                )
                qd = q.model_dump() if q else None
                session.pending_question = qd
                return self._build_response(
                    session=session, turn_no=turn_no, task_id=task_id, fastpath_used=True,
                    assistant_text=f"Đã chọn căn {item['id']} ({item['title']}).",
                    listings=[item], compare_table=None, question=qd, assumptions=[],
                    draft_preview=None, pending_actions=[], plan_id=session.current_plan_id, turn_tokens=zero_tokens,
                )

            if field == "bedrooms_match":
                if brief.criteria.get("bedrooms"):
                    brief.criteria["bedrooms"].match = val
                    brief.version += 1
            elif val is None:
                delete_criterion(brief, field, by="quick_reply", turn_id=turn_id, now_iso=now_iso)
            else:
                apply_patch(
                    brief, field, val, source="quick_reply", evidence=str(qr.get("label", val)),
                    turn_id=turn_id, explicit_change=True,
                )
            session.pending_question = None

            # Re-run deterministic search & rank (0 tokens!)
            sr = search_listings(brief, viewer, repo=self._repo)
            places = self._repo.list_places()
            saved_p = brief.get_value("commute_place")
            commute_p = next((p for p in places if saved_p and p["id"] == (saved_p.get("id") if isinstance(saved_p, dict) else saved_p)), None)
            top = rank_listings(
                sr["candidates"], top_k=3, budget_max_vnd=brief.get_value("budget_max_vnd"),
                commute_place=commute_p, requested_pets=brief.get_value("pets"),
                booked_slots_by_listing=self._gateway.get_booked_slots_map(),
                now=now,
            )
            if top:
                session.last_results = [x["id"] for x in top]
                session.focus_listing_id = top[0]["id"]
                for x in top:
                    if x["id"] not in mem.seen_listing_ids:
                        mem.seen_listing_ids.append(x["id"])
                mem.last_search_at = clock.now_iso()
            summary = build_fallback_summary(
                top, place_name=commute_p["name"] if commute_p else None
            )
            return self._build_response(
                session=session, turn_no=turn_no, task_id=task_id, fastpath_used=True,
                assistant_text=f"Đã cập nhật tiêu chí. {summary}",
                listings=top, compare_table=build_compare_table(top, commute_place=commute_p) if commute_p and top else None,
                question=None, assumptions=[], draft_preview=None, pending_actions=[],
                plan_id=session.current_plan_id, turn_tokens=zero_tokens,
            )

        # Fallback: select_intent
        return self._build_response(
            session=session, turn_no=turn_no, task_id=task_id, fastpath_used=True,
            assistant_text="Bạn hãy nhập yêu cầu cụ thể hơn để mình hỗ trợ ngay nhé.",
            listings=[], compare_table=None, question=None, assumptions=[],
            draft_preview=None, pending_actions=[], plan_id=session.current_plan_id, turn_tokens=zero_tokens,
        )

    def _build_chat_meta_reply(self, brief: SearchBrief, *, is_thanks: bool) -> str:
        if is_thanks:
            return "Không có chi ạ! Khi nào cần lọc thêm căn mới, so sánh khoảng cách hoặc hẹn lịch xem nhà, bạn cứ nhắn mình nhé."
        if brief.compact() != "empty":
            return (
                f"Chào bạn! Mình vẫn đang lưu nhu cầu tìm nhà của bạn ({brief.human_summary()}). "
                "Bạn muốn xem các căn mới đăng, đổi khu vực/ngân sách, hay so sánh thêm căn nào không?"
            )
        sample_areas = self._repo.get_distinct_areas(only_active=True)[:6]
        area_hint = f" ({', '.join(sample_areas)}...)" if sample_areas else ""
        return (
            "Chào bạn! Mình là GoFind — trợ lý tìm nhà thuê thông minh. "
            f"Bạn chỉ cần mô tả khu vực{area_hint}, ngân sách và loại phòng (Studio, 1PN, 2PN, 3PN), "
            "mình sẽ tự lọc, so sánh và chuẩn bị sẵn lịch xem giúp bạn."
        )

    async def _handle_detail_qa(
        self,
        *,
        text_redacted: str,
        refs: list[str],
        mem: Any,
        session: SessionState,
        viewer: Viewer,
        task_id: str,
        turn_no: int,
        nlu_tokens: dict[str, int],
        display_redacted: str,
    ) -> dict[str, Any]:
        target_id: str | None = None
        for r in refs:
            lm = re.search(r"\bL(\d{3})\b", str(r).upper())
            if lm:
                target_id = f"L{lm.group(1)}"
                break
        if not target_id:
            lm_txt = re.search(r"\bL(\d{3})\b", text_redacted.upper())
            if lm_txt:
                target_id = f"L{lm_txt.group(1)}"
        if not target_id:
            target_id = session.focus_listing_id or (session.last_results[0] if session.last_results else None)
        listing = self._repo.get_by_id(target_id, viewer) if target_id else None
        if not listing:
            resp = self._build_response(
                session=session, turn_no=turn_no, task_id=task_id, fastpath_used=False,
                assistant_text="Bạn muốn hỏi chi tiết căn nào? Hãy tìm hoặc chọn một căn trước nhé.",
                listings=[], compare_table=None, question=None, assumptions=[],
                draft_preview=None, pending_actions=[], plan_id=session.current_plan_id, turn_tokens=nlu_tokens,
            )
            self._finalize_turn(session, mem, turn_no, display_redacted, resp)
            return resp

        san_desc = self._repo.get_sanitized_description_for_model(listing["id"])
        msgs, ctx = build_detail_messages(
            listing=listing, sanitized_desc=san_desc, user_question=text_redacted
        )
        turn_tokens = dict(nlu_tokens)
        try:
            res = await self._llm.call_json(
                agent="composer",
                purpose="compose",
                messages=msgs,
                max_tokens=160,
                temperature=0.1,
                task_id=task_id,
                session_id=session.session_id,
                turn=turn_no,
                context_items=ctx,
            )
            ans = res["data"].get("sum") or "Không có thêm thông tin."
            turn_tokens["calls"] += len(res["call_ids"])
            turn_tokens["input_tokens"] += res["input_tokens"]
            turn_tokens["cached_input_tokens"] += res["cached_input_tokens"]
            turn_tokens["output_tokens"] += res["output_tokens"]
        except Exception:
            ans = f"Thông tin {listing['id']}: {listing['title']}, {format_vnd_vi(listing['price_vnd'])}, {int(listing['size_m2'])}m²."

        resp = self._build_response(
            session=session, turn_no=turn_no, task_id=task_id, fastpath_used=False,
            assistant_text=ans, listings=[listing], compare_table=None, question=None,
            assumptions=[], draft_preview=None, pending_actions=[],
            plan_id=session.current_plan_id, turn_tokens=turn_tokens,
        )
        self._finalize_turn(session, mem, turn_no, display_redacted, resp)
        return resp

    def _build_response(
        self,
        *,
        session: SessionState,
        turn_no: int,
        task_id: str,
        fastpath_used: bool,
        assistant_text: str,
        listings: list[dict[str, Any]],
        compare_table: dict[str, Any] | None,
        question: dict[str, Any] | None,
        assumptions: list[dict[str, Any]],
        draft_preview: dict[str, Any] | None,
        pending_actions: list[dict[str, Any]],
        plan_id: str | None,
        turn_tokens: dict[str, int],
    ) -> dict[str, Any]:
        # Hard invariant: strictly AT MOST ONE question per turn!
        assert question is None or isinstance(question, dict)
        plan_view = self._plans.get_plan(plan_id) if plan_id else None
        tot = int(turn_tokens.get("input_tokens", 0)) + int(turn_tokens.get("output_tokens", 0))
        return {
            "session_id": session.session_id,
            "turn": turn_no,
            "task_id": task_id,
            "fastpath_used": fastpath_used,
            "assistant_text": assistant_text,
            "listings": listings,
            "compare_table": compare_table,
            "question": question,
            "assumptions": assumptions,
            "draft_preview": draft_preview,
            "pending_actions": pending_actions,
            "plan": plan_view,
            "turn_tokens": {
                "calls": int(turn_tokens.get("calls", 0)),
                "input_tokens": int(turn_tokens.get("input_tokens", 0)),
                "cached_input_tokens": int(turn_tokens.get("cached_input_tokens", 0)),
                "output_tokens": int(turn_tokens.get("output_tokens", 0)),
                "total_tokens": tot,
            },
        }

    def _finalize_turn(
        self,
        session: SessionState,
        mem: Any,
        turn_no: int,
        user_display: str,
        resp: dict[str, Any],
    ) -> None:
        session.recent_turns.append({"role": "user", "text": user_display[:120]})
        session.recent_turns.append({"role": "assistant", "text": resp["assistant_text"][:120]})
        self._briefs.save(mem)
        self._sessions.save(session)
        self._sessions.append_message(
            session_id=session.session_id,
            turn=turn_no,
            role="assistant",
            text_redacted=resp["assistant_text"],
            payload={
                "listings": resp["listings"],
                "compare_table": resp["compare_table"],
                "question": resp["question"],
                "assumptions": resp["assumptions"],
                "draft_preview": resp["draft_preview"],
                "pending_actions": resp["pending_actions"],
                "fastpath_used": resp["fastpath_used"],
                "turn_tokens": resp["turn_tokens"],
            },
        )


turn_pipeline = TurnPipeline()
