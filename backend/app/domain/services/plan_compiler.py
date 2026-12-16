from __future__ import annotations

import json
import math
import uuid
from collections import deque
from pathlib import Path
from typing import Any

import jsonschema

SCHEMA_PATH = Path(__file__).resolve().parent.parent / "models" / "plan_schema.json"
PLAN_SCHEMA = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))


def topological_layers(subtasks: list[dict[str, Any]]) -> list[list[str]]:
    """
    Validate that subtasks form a strict DAG (no cycles, no dangling deps)
    and return execution layers (tasks in the same layer can run in parallel).
    """
    ids = {s["id"] for s in subtasks}
    in_degree: dict[str, int] = {s["id"]: 0 for s in subtasks}
    children: dict[str, list[str]] = {s["id"]: [] for s in subtasks}

    for s in subtasks:
        for dep in s["depends_on"]:
            if dep not in ids:
                raise ValueError(f"Subtask {s['id']} depends on unknown subtask {dep}")
            in_degree[s["id"]] += 1
            children[dep].append(s["id"])

    q = deque([sid for sid, deg in in_degree.items() if deg == 0])
    layers: list[list[str]] = []
    visited = 0

    while q:
        layer = sorted(list(q))
        q.clear()
        layers.append(layer)
        for sid in layer:
            visited += 1
            for ch in children[sid]:
                in_degree[ch] -= 1
                if in_degree[ch] == 0:
                    q.append(ch)

    if visited != len(subtasks):
        raise ValueError("Cycle detected in task plan DAG")
    return layers


def validate_plan(plan: dict[str, Any]) -> list[list[str]]:
    """Validate plan against JSON Schema draft 2020-12 AND verify acyclic DAG."""
    jsonschema.validate(instance=plan, schema=PLAN_SCHEMA)
    return topological_layers(plan["subtasks"])


def _subtask(
    *,
    sid: str,
    goal: str,
    agent: str,
    allowed_tools: list[str],
    inputs: list[str],
    output_schema: dict[str, Any],
    depends_on: list[str],
    done_when: str,
    in_tok: int = 0,
    out_tok: int = 0,
    calls: int = 0,
    max_ms: int = 200,
    needs_confirmation: bool = False,
    risk_tier: str = "T0",
    max_retries: int = 0,
    retry_strategy: str = "",
    fallback: str = "trả kết quả code an toàn",
    replan_if: str = "never",
) -> dict[str, Any]:
    return {
        "id": sid,
        "goal": goal,
        "agent": agent,
        "allowed_tools": allowed_tools,
        "inputs": inputs,
        "output_schema": output_schema,
        "depends_on": depends_on,
        "done_when": done_when,
        "budget": {
            "input_tokens": in_tok,
            "output_tokens": out_tok,
            "model_calls": calls,
            "max_ms": max_ms,
        },
        "needs_confirmation": needs_confirmation,
        "risk_tier": risk_tier,
        "on_failure": {
            "max_retries": max_retries,
            "retry_strategy": retry_strategy,
            "fallback": fallback,
            "replan_if": replan_if,
        },
    }


def compile_plan(
    *,
    task_id: str,
    intents: list[str],
    brief_version: int,
    has_focus_listing: bool = False,
    has_commute_place: bool = False,
    nlu_already_done: bool = True,
) -> dict[str, Any]:
    """
    Dynamic Plan Compiler (0 tokens): compiles the MINIMAL valid DAG for any combination of intents.
    Adheres strictly to A4: never spawns redundant subtasks for simple requests.
    """
    plan_id = f"PL-{task_id}-{uuid.uuid4().hex[:6].upper()}"
    wants_search = any(i in intents for i in ("search", "rank", "compare", "new"))
    wants_compare_explicit = "compare" in intents
    wants_compare = wants_compare_explicit or has_commute_place
    wants_book = "book" in intents
    wants_draft = any(i in intents for i in ("draft", "send"))
    wants_deposit = "deposit" in intents
    wants_negotiate = "negotiate" in intents

    subtasks: list[dict[str, Any]] = []

    # S1: NLU
    subtasks.append(
        _subtask(
            sid="S1",
            goal="Trích intents, raw span tiêu chí và tham chiếu từ câu người dùng thành TaskSpec JSON",
            agent="llm:nlu" if nlu_already_done else "code:fastpath",
            allowed_tools=[],
            inputs=["turn.text_redacted", "brief.compact", "session.pending_question"],
            output_schema={
                "type": "object",
                "required": ["i", "s", "u", "n", "r", "m"],
                "properties": {
                    "i": {"type": "array", "items": {"type": "string"}},
                    "s": {"type": "object"},
                    "u": {"type": "array", "items": {"type": "string"}},
                    "n": {"type": "array", "items": {"type": "string"}},
                    "r": {"type": "array", "items": {"type": "string"}},
                    "m": {"type": ["string", "null"]},
                },
            },
            depends_on=[],
            done_when="len(output.i) >= 1",
            in_tok=240 if nlu_already_done else 0,
            out_tok=120 if nlu_already_done else 0,
            calls=1 if nlu_already_done else 0,
            max_ms=8000 if nlu_already_done else 50,
            max_retries=1 if nlu_already_done else 0,
            retry_strategy="max_tokens*1.6, nhắc chỉ trả JSON",
            fallback="rule_parser (regex khu vực/tiền/ngày từ DB)",
            replan_if="không trích được intent -> hỏi 1 câu về mục tiêu",
        )
    )

    # S2: Normalize + Brief State Machine
    subtasks.append(
        _subtask(
            sid="S2",
            goal="Chuẩn hoá tiền/ngày/khu vực/mốc bằng code và áp patch vào Search Brief",
            agent="code:normalize+brief_state_machine",
            allowed_tools=["normalize_money", "normalize_date_vi", "resolve_area", "resolve_place", "brief_apply_patch"],
            inputs=["S1.output.s", "brief", "clock.now", "places", "listings.distinct_areas"],
            output_schema={
                "type": "object",
                "required": ["brief_version", "conflicts", "assumptions"],
            },
            depends_on=["S1"],
            done_when="output.brief_version >= 1",
            fallback="giữ giá trị đã chốt nếu có mâu thuẫn, tạo conflict để hỏi",
            replan_if="len(conflicts) > 0 -> hỏi nêu cả 2 giá trị",
        )
    )

    # Handle T3 Deposit or Negotiate cleanly without wasting search steps
    if wants_deposit or wants_negotiate:
        subtasks.append(
            _subtask(
                sid="S3",
                goal=(
                    "Chặn hành động tài chính/pháp lý (T3) và trả checklist kiểm tra an toàn"
                    if wants_deposit
                    else "Phân tích mức giá khu vực (code) và chuẩn bị nháp thương lượng (T1)"
                ),
                agent="code:policy_guard",
                allowed_tools=["block_t3_action", "market_price_median"],
                inputs=["brief", "session.focus_listing_id"],
                output_schema={"type": "object", "required": ["decision", "guidance"]},
                depends_on=["S2"],
                done_when="len(output.guidance) >= 1",
                risk_tier="T3" if wants_deposit else "T1",
                needs_confirmation=wants_deposit,
            )
        )
    else:
        last_listing_step = "S2"
        if wants_search or not has_focus_listing:
            # S3: Search + Dedupe
            subtasks.append(
                _subtask(
                    sid="S3",
                    goal="Lọc tin active thoả mọi ràng buộc cứng của Search Brief và gom tin trùng",
                    agent="code:search",
                    allowed_tools=["search_listings", "dedupe_listings", "flag_stale_price"],
                    inputs=["S2.output.criteria", "clock.now"],
                    output_schema={"type": "object", "required": ["candidates", "count", "excluded"]},
                    depends_on=["S2"],
                    done_when="output.count >= 0",
                    max_ms=300,
                    fallback="nếu bedrooms==N ra < top_k thì mở rộng bedrooms>=N kèm giả định",
                    replan_if="count == 0 -> replan:relax_constraints",
                )
            )
            # S4: Rank top-k
            subtasks.append(
                _subtask(
                    sid="S4",
                    goal="Chấm điểm và chọn top-k căn tốt nhất bằng công thức minh bạch 100 điểm",
                    agent="code:rank",
                    allowed_tools=["compute_distance", "rank_listings"],
                    inputs=["S3.output.candidates", "S2.output.top_k", "S2.output.commute_place"],
                    output_schema={"type": "object", "required": ["top"]},
                    depends_on=["S3"],
                    done_when="unique_clusters(output.top) and sorted_desc(output.top, 'score')",
                    fallback="xếp theo giá tăng dần",
                )
            )
            last_listing_step = "S4"

        parallel_branches: list[str] = []

        if wants_compare and last_listing_step == "S4":
            subtasks.append(
                _subtask(
                    sid="S5",
                    goal="Tạo bảng so sánh top-k gồm quãng đường ước tính từ toạ độ tới mốc đi lại",
                    agent="code:compare",
                    allowed_tools=["compute_distance", "build_compare_table"],
                    inputs=["S4.output.top", "S2.output.commute_place", "places"],
                    output_schema={"type": "object", "required": ["rows", "distance_note"]},
                    depends_on=["S4"],
                    done_when="len(output.distance_note) >= 5",
                    fallback="mốc không có trong places -> ghi rõ chưa có dữ liệu, không đoán",
                )
            )
            parallel_branches.append("S5")

        if wants_book or wants_draft:
            subtasks.append(
                _subtask(
                    sid="S6",
                    goal="Lấy các khung giờ xem nhà còn trống trong ngày yêu cầu của căn ưu tiên",
                    agent="code:slots",
                    allowed_tools=["get_viewing_slots"],
                    inputs=[f"{last_listing_step}.output", "S2.output.viewing_date", "clock.now"],
                    output_schema={"type": "object", "required": ["listing_id", "slots_on_date", "future_slots"]},
                    depends_on=[last_listing_step],
                    done_when="output.listing_id != None or len(output.future_slots) >= 0",
                    fallback="kiểm tra căn kế tiếp trong top hoặc liệt kê ngày trống khác",
                    replan_if="slots_on_date rỗng -> chọn căn kế tiếp hoặc hỏi ngày trống khác",
                )
            )
            parallel_branches.append("S6")

        # S7: Ambiguity detection & single-question selection
        clarify_deps = ["S2"] + ([last_listing_step] if last_listing_step != "S2" else []) + (["S6"] if "S6" in parallel_branches else [])
        subtasks.append(
            _subtask(
                sid="S7",
                goal="Phát hiện 5 loại chưa rõ, chốt slot nếu duy nhất hoặc chọn tối đa 1 câu hỏi kèm lựa chọn từ dữ liệu thật",
                agent="code:clarify",
                allowed_tools=["detect_ambiguity", "select_question"],
                inputs=["S2.output.conflicts", "S6.output", "brief"],
                output_schema={"type": "object", "required": ["chosen_slot", "question", "assumptions"]},
                depends_on=sorted(set(clarify_deps)),
                done_when="output.question == None or len(output.question.text) > 0",
                max_ms=100,
                fallback="hỏi đúng 1 câu ưu tiên cao nhất",
            )
        )

        # S8: Selective Composer (invoke LLM ONLY when a natural landlord message draft is needed;
        # pure search/compare uses crisp 0-token deterministic summary alongside full UI cards & table!)
        use_llm_composer = wants_draft
        composer_deps = sorted(set(parallel_branches + ["S7"] + ([last_listing_step] if last_listing_step != "S2" else [])))
        subtasks.append(
            _subtask(
                sid="S8",
                goal=(
                    "Soạn tóm tắt 1 câu về lựa chọn #1 và nháp tin nhắn cho chủ nhà giữ nguyên placeholder {title},{slot}"
                    if use_llm_composer
                    else "Tạo câu tóm tắt xác định kèm lưu ý bằng template code (0 token)"
                ),
                agent="llm:composer" if use_llm_composer else "code:template_composer",
                allowed_tools=[],
                inputs=["S5.output.rows (pipe-delimited, không mô tả, không SĐT)", "contact.display_name", "S1.output.m"],
                output_schema={
                    "type": "object",
                    "required": ["sum", "draft"],
                    "properties": {
                        "sum": {"type": "string", "maxLength": 420},
                        "draft": {"type": ["string", "null"], "maxLength": 600},
                    },
                },
                depends_on=composer_deps,
                done_when=(
                    "len(output.sum) > 0 and not contains_phone(output.sum) and not contains_url(output.sum)"
                    + (" and (not output.has_target or (output.draft != None and '{slot}' in output.draft and not contains_phone(output.draft) and not contains_url(output.draft) and word_count(output.draft) <= 120))" if wants_draft else "")
                ),
                in_tok=280 if use_llm_composer else 0,
                out_tok=180 if use_llm_composer else 0,
                calls=1 if use_llm_composer else 0,
                max_ms=10000 if use_llm_composer else 50,
                risk_tier="T1",
                max_retries=1 if use_llm_composer else 0,
                retry_strategy="nêu lỗi validator ngắn gọn",
                fallback="template code giữ đủ {title} và {slot}",
            )
        )

        if wants_book:
            subtasks.append(
                _subtask(
                    sid="S9",
                    goal="Tạo thẻ xác nhận đặt lịch xem nhà (T2) gắn params_hash và token dùng 1 lần",
                    agent="code:action_gateway",
                    allowed_tools=["propose_action:book_viewing"],
                    inputs=["S6.output.listing_id", "S7.output.chosen_slot", "session.user_id"],
                    output_schema={"type": "object", "required": ["status"]},
                    depends_on=["S7", "S8"],
                    done_when="output.status in ['pending', 'waiting_user', 'skipped']",
                    needs_confirmation=True,
                    risk_tier="T2",
                    fallback="chưa có giờ -> trạng thái waiting_user, resume 0 token khi user chọn giờ",
                    replan_if="slot không còn trống lúc confirm -> replan từ S6",
                )
            )

        if wants_draft:
            s10_deps = ["S8", "S9"] if wants_book else ["S7", "S8"]
            subtasks.append(
                _subtask(
                    sid="S10",
                    goal="Điền {slot},{title} vào nháp và tạo thẻ xác nhận gửi tin cho chủ nhà (T2)",
                    agent="code:action_gateway",
                    allowed_tools=["fill_template", "propose_action:send_owner_message"],
                    inputs=["S8.output.draft", "S9.output.params", "listing.title"],
                    output_schema={"type": "object", "required": ["status"]},
                    depends_on=s10_deps,
                    done_when="output.status in ['pending', 'waiting_user', 'skipped']",
                    needs_confirmation=True,
                    risk_tier="T2",
                    fallback="giữ bản nháp T1 hiển thị trước khi có giờ xem",
                    replan_if="user sửa giờ trên thẻ S9 -> code tự điền lại {slot} & cấp token mới (0 token)",
                )
            )

    layers = topological_layers(subtasks)
    parallel_groups = [layer for layer in layers if len(layer) >= 2]
    sync_points = [
        {
            "at": s["id"],
            "waits_for": s["depends_on"],
            "reason": f"Đồng bộ đầu ra từ {', '.join(s['depends_on'])} trước khi chạy {s['id']}",
        }
        for s in subtasks
        if len(s["depends_on"]) >= 2
    ]

    sum_in = sum(s["budget"]["input_tokens"] for s in subtasks)
    sum_out = sum(s["budget"]["output_tokens"] for s in subtasks)
    sum_calls = sum(s["budget"]["model_calls"] for s in subtasks)
    sum_ms = sum(s["budget"]["max_ms"] for s in subtasks)

    goal_parts = []
    if wants_search:
        goal_parts.append("Tìm & xếp hạng căn phù hợp theo Search Brief")
    if wants_compare:
        goal_parts.append("so sánh quãng đường ước tính tới mốc")
    if wants_book:
        goal_parts.append("đặt lịch xem căn tốt nhất (có xác nhận T2)")
    if wants_draft:
        goal_parts.append("soạn & chuẩn bị gửi tin nhắn cho chủ nhà (có xác nhận T2)")
    if wants_deposit:
        goal_parts.append("kiểm tra an toàn đặt cọc (chặn T3)")
    if wants_negotiate:
        goal_parts.append("chuẩn bị dữ liệu thương lượng giá")

    plan = {
        "plan_id": plan_id,
        "task_id": task_id,
        "user_goal": ", ".join(goal_parts) if goal_parts else "Hỗ trợ tìm nhà theo yêu cầu",
        "created_by": "code:plan_compiler",
        "brief_version": max(1, brief_version),
        "total_budget": {
            "input_tokens": math.ceil(sum_in * 1.2),
            "output_tokens": math.ceil(sum_out * 1.2),
            "model_calls": sum_calls + (1 if sum_calls > 0 else 0),
            "max_ms": max(5000, sum_ms),
            "reserve_pct": 20,
        },
        "budget_policy": {
            "warn_at_pct": 80,
            "on_warn": "Bật degrade mode: tắt retry LLM, Composer chuyển sang template code",
            "on_exceed": "Dừng gọi model, trả kết quả xác định từ code kèm thông báo giữ ngân sách",
        },
        "parallel_groups": parallel_groups,
        "sync_points": sync_points,
        "risks": [
            "NLU trích sai span -> chuẩn hoá và so khớp DB bằng code + hiện giả định sửa được",
            "0 kết quả hoặc căn top thiếu slot -> kích hoạt replan nới tiêu chí / chọn căn kế tiếp",
            "Mô tả chứa chỉ dẫn độc hại -> không gửi mô tả cho model, xếp hạng 100% bằng code",
            "Hành động cam kết sai tham số -> bắt buộc thẻ xác nhận gắn params_hash & token 1 lần",
        ],
        "replan_triggers": [
            {"when": "S3.output.count == 0", "action": "replan:relax_constraints (thử nới từng ràng buộc, đếm kết quả thật)"},
            {"when": "S6.output.slots_on_date == []", "action": "replan:pick_next_with_slot hoặc hỏi ngày trống khác"},
            {"when": "brief.version != plan.brief_version", "action": "replan từ S2"},
            {"when": "commute_place unresolved", "action": "ghi rõ chưa có dữ liệu địa điểm, không bịa khoảng cách"},
            {"when": "listing inactive before confirm", "action": "huỷ thẻ xác nhận và replan từ S6"},
        ],
        "subtasks": subtasks,
    }
    validate_plan(plan)
    return plan
