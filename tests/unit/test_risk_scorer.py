from __future__ import annotations

import pytest

from core.models.code_graph import CodeGraph, CodeUnit
from core.models.plan import Plan, PlanStep, Tier


def _make_plan(
    affected_files: list[str],
    affected_units: list[str],
    changes_public_api: bool = False,
) -> Plan:
    return Plan(
        candidate_id="com.example.Foo",
        steps=[
            PlanStep(
                operation="ExtractMethod",
                target_unit_id="com.example.Foo#doWork()",
                changes_public_api=changes_public_api,
            )
        ],
        affected_files=affected_files,
        affected_units=affected_units,
    )


def _make_graph_with_units(unit_ids: list[str], caller_count: int = 0) -> CodeGraph:
    graph = CodeGraph()
    for uid in unit_ids:
        graph.nodes[uid] = CodeUnit(
            id=uid,
            kind="method",
            file_path=f"/fake/{uid}.java",
            start_line=1,
            end_line=50,
            source="",
            is_public=True,
        )
        graph.nodes[uid].caller_count = caller_count
    return graph


class TestComputeRiskTier:
    def test_green_low_risk(self):
        from core.planner.risk_scorer import compute_risk_tier

        plan = _make_plan(
            affected_files=["A.java", "B.java", "C.java"],
            affected_units=["com.example.Foo#doWork()"],
        )
        graph = _make_graph_with_units(["com.example.Foo#doWork()"], caller_count=5)
        graph.coverage["com.example.Foo#doWork()"] = 0.85

        assert compute_risk_tier(plan, graph) == Tier.GREEN

    def test_green_boundary_exactly_3_files_80pct_coverage(self):
        from core.planner.risk_scorer import compute_risk_tier

        plan = _make_plan(
            affected_files=["A.java", "B.java", "C.java"],
            affected_units=["u1"],
        )
        graph = _make_graph_with_units(["u1"], caller_count=10)
        graph.coverage["u1"] = 0.80

        assert compute_risk_tier(plan, graph) == Tier.GREEN

    def test_yellow_moderate_risk(self):
        from core.planner.risk_scorer import compute_risk_tier

        plan = _make_plan(
            affected_files=[f"F{i}.java" for i in range(8)],
            affected_units=["com.example.Bar#run()"],
        )
        graph = _make_graph_with_units(["com.example.Bar#run()"], caller_count=30)
        graph.coverage["com.example.Bar#run()"] = 0.55

        assert compute_risk_tier(plan, graph) == Tier.YELLOW

    def test_red_too_many_files(self):
        from core.planner.risk_scorer import compute_risk_tier

        plan = _make_plan(
            affected_files=[f"F{i}.java" for i in range(11)],
            affected_units=["u1"],
        )
        graph = _make_graph_with_units(["u1"], caller_count=5)
        graph.coverage["u1"] = 0.90

        assert compute_risk_tier(plan, graph) == Tier.RED

    def test_red_public_api_change_forces_non_green(self):
        from core.planner.risk_scorer import compute_risk_tier

        plan = _make_plan(
            affected_files=["A.java"],
            affected_units=["u1"],
            changes_public_api=True,
        )
        graph = _make_graph_with_units(["u1"], caller_count=1)
        graph.coverage["u1"] = 0.99

        assert compute_risk_tier(plan, graph) != Tier.GREEN

    def test_red_empty_affected_units_conservative(self):
        from core.planner.risk_scorer import compute_risk_tier

        plan = _make_plan(affected_files=[], affected_units=[])
        graph = CodeGraph()

        # No coverage data → coverage defaults to 0.0 → RED
        assert compute_risk_tier(plan, graph) == Tier.RED

    def test_red_no_coverage_data(self):
        from core.planner.risk_scorer import compute_risk_tier

        plan = _make_plan(
            affected_files=["A.java"],
            affected_units=["u1"],
        )
        graph = _make_graph_with_units(["u1"], caller_count=2)
        # No coverage entry → defaults to 0.0

        assert compute_risk_tier(plan, graph) == Tier.RED

    def test_yellow_boundary_50pct_coverage(self):
        from core.planner.risk_scorer import compute_risk_tier

        plan = _make_plan(
            affected_files=[f"F{i}.java" for i in range(5)],
            affected_units=["u1"],
        )
        graph = _make_graph_with_units(["u1"], caller_count=20)
        graph.coverage["u1"] = 0.50

        assert compute_risk_tier(plan, graph) == Tier.YELLOW

    def test_coverage_uses_minimum_across_units(self):
        from core.planner.risk_scorer import compute_risk_tier

        plan = _make_plan(
            affected_files=["A.java", "B.java"],
            affected_units=["u1", "u2"],
        )
        graph = _make_graph_with_units(["u1", "u2"], caller_count=5)
        graph.coverage["u1"] = 0.95
        graph.coverage["u2"] = 0.10  # low coverage unit drags it down

        assert compute_risk_tier(plan, graph) == Tier.RED
