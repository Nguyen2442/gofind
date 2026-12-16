from __future__ import annotations

import pytest

from app.domain.services.plan_compiler import compile_plan, topological_layers, validate_plan
from app.domain.services.plan_dsl import UnsafeDSLError, evaluate_done_when


@pytest.mark.parametrize(
    "intents",
    [
        ["search"],
        ["search", "compare"],
        ["search", "rank", "compare", "book", "draft"],
        ["book", "draft"],
        ["deposit"],
        ["negotiate"],
    ],
)
def test_dynamic_plan_compiler_valid_schema_and_dag(intents: list[str]):
    plan = compile_plan(
        task_id="T_VAR",
        intents=intents,
        brief_version=2,
        has_focus_listing=("search" not in intents),
        has_commute_place=("compare" in intents),
    )
    layers = validate_plan(plan)
    assert len(layers) >= 2

    # Simple search MUST NOT spawn booking/drafting subtasks (adheres to A4)
    sub_ids = {s["id"] for s in plan["subtasks"]}
    if intents == ["search"]:
        assert "S9" not in sub_ids
        assert "S10" not in sub_ids
        assert plan["subtasks"][-1]["agent"] == "code:template_composer"  # 0-token selective composer!
    if intents == ["search", "rank", "compare", "book", "draft"]:
        assert ["S5", "S6"] in plan["parallel_groups"]
        assert "S9" in sub_ids and "S10" in sub_ids


def test_cycle_detection_in_dag():
    bad = [
        {"id": "S1", "depends_on": ["S2"]},
        {"id": "S2", "depends_on": ["S1"]},
    ]
    with pytest.raises(ValueError, match="Cycle"):
        topological_layers(bad)


def test_safe_ast_dsl_evaluator():
    env = {
        "output": {
            "count": 3,
            "top": [
                {"id": "L001", "score": 90, "dup_cluster_id": "L001"},
                {"id": "L002", "score": 80, "dup_cluster_id": "L002"},
            ],
            "draft": "Chào Anh Minh, xem {title} lúc {slot}.",
        }
    }
    assert evaluate_done_when(
        "output.count >= 1 and unique_clusters(output.top) and sorted_desc(output.top, 'score')",
        env,
    ) is True
    assert evaluate_done_when(
        "'{slot}' in output.draft and not contains_phone(output.draft) and word_count(output.draft) <= 120",
        env,
    ) is True

    # Malicious expressions MUST be rejected!
    for evil in [
        "__import__('os').system('echo hi')",
        "open('/etc/passwd').read()",
        "(lambda: 1)()",
        "output.__class__",
    ]:
        with pytest.raises(UnsafeDSLError):
            evaluate_done_when(evil, env)
