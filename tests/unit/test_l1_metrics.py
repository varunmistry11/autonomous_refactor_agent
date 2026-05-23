from __future__ import annotations

import pytest

from core.models.candidate import SmellType
from core.models.code_graph import CodeGraph, CodeUnit
from core.smell_detector.l1_metrics import THRESHOLDS, detect_l1
from core.smell_detector.prioritizer import prioritize


def _make_class(
    unit_id: str,
    loc: int = 10,
    method_count: float = 3.0,
    cbo: float = 0.0,
) -> CodeGraph:
    graph = CodeGraph()
    unit = CodeUnit(
        id=unit_id,
        kind="class",
        file_path=f"/fake/{unit_id.split('.')[-1]}.java",
        start_line=1,
        end_line=loc,
        source="",
        is_public=True,
    )
    graph.nodes[unit_id] = unit
    graph.metrics[unit_id] = {
        "loc": float(loc),
        "method_count": method_count,
        "cbo": cbo,
    }
    return graph


def _make_method(
    unit_id: str,
    loc: int = 10,
    cc: float = 1.0,
    params: float = 1.0,
) -> CodeGraph:
    graph = CodeGraph()
    unit = CodeUnit(
        id=unit_id,
        kind="method",
        file_path="/fake/Foo.java",
        start_line=10,
        end_line=10 + loc - 1,
        source="",
        is_public=True,
    )
    graph.nodes[unit_id] = unit
    graph.metrics[unit_id] = {
        "loc": float(loc),
        "cyclomatic_complexity": cc,
        "parameter_count": params,
    }
    return graph


# ---------------------------------------------------------------------------
# God Class detection
# ---------------------------------------------------------------------------

class TestGodClassDetection:
    def test_all_three_thresholds_triggered(self):
        graph = _make_class("com.example.OrderService", loc=320, method_count=22, cbo=12)
        candidates = detect_l1(graph)

        assert len(candidates) == 1
        c = candidates[0]
        assert c.unit_id == "com.example.OrderService"
        assert SmellType.GOD_CLASS in c.smell_types
        assert "method_count" in c.triggered_rules
        assert "loc" in c.triggered_rules
        assert "cbo" in c.triggered_rules
        assert c.triggered_rules["method_count"] == 22.0
        assert c.triggered_rules["loc"] == 320.0
        assert c.triggered_rules["cbo"] == 12.0

    def test_clean_class_not_detected(self):
        graph = _make_class("com.example.SimpleUtil", loc=15, method_count=3, cbo=0)
        assert detect_l1(graph) == []

    def test_exactly_at_threshold_is_detected(self):
        t = THRESHOLDS["god_class"]
        graph = _make_class(
            "com.example.Borderline",
            loc=int(t["loc"]),
            method_count=t["method_count"],
            cbo=t["cbo"],
        )
        candidates = detect_l1(graph)
        assert len(candidates) == 1

    def test_just_below_threshold_not_detected(self):
        t = THRESHOLDS["god_class"]
        graph = _make_class(
            "com.example.JustBelow",
            loc=int(t["loc"]) - 1,
            method_count=t["method_count"] - 1,
            cbo=t["cbo"] - 1,
        )
        assert detect_l1(graph) == []

    def test_only_loc_triggers(self):
        graph = _make_class("com.example.BigClass", loc=350, method_count=5, cbo=3)
        candidates = detect_l1(graph)
        assert len(candidates) == 1
        assert "loc" in candidates[0].triggered_rules
        assert "method_count" not in candidates[0].triggered_rules
        assert "cbo" not in candidates[0].triggered_rules

    def test_only_method_count_triggers(self):
        graph = _make_class("com.example.ManyMethods", loc=50, method_count=25, cbo=3)
        candidates = detect_l1(graph)
        assert len(candidates) == 1
        assert "method_count" in candidates[0].triggered_rules
        assert "loc" not in candidates[0].triggered_rules


# ---------------------------------------------------------------------------
# Long Method detection
# ---------------------------------------------------------------------------

class TestLongMethodDetection:
    def test_all_three_thresholds_triggered(self):
        graph = _make_method(
            "com.example.Foo#bigMethod(String)", loc=76, cc=15.0, params=6.0
        )
        candidates = detect_l1(graph)
        assert len(candidates) == 1
        c = candidates[0]
        assert SmellType.LONG_METHOD in c.smell_types
        assert "loc" in c.triggered_rules
        assert "cyclomatic_complexity" in c.triggered_rules
        assert "parameter_count" in c.triggered_rules

    def test_clean_method_not_detected(self):
        graph = _make_method("com.example.Foo#small()", loc=10, cc=2.0, params=1.0)
        assert detect_l1(graph) == []

    def test_only_complexity_triggers(self):
        graph = _make_method("com.example.Foo#complex()", loc=20, cc=12.0, params=2.0)
        candidates = detect_l1(graph)
        assert len(candidates) == 1
        assert "cyclomatic_complexity" in candidates[0].triggered_rules
        assert "loc" not in candidates[0].triggered_rules

    def test_loc_fallback_from_unit_lines(self):
        """When PMD doesn't provide loc, l1 falls back to unit.loc from line numbers."""
        graph = CodeGraph()
        unit = CodeUnit(
            id="com.example.Foo#longMethod()",
            kind="method",
            file_path="/fake/Foo.java",
            start_line=10,
            end_line=75,  # 66 lines — above threshold of 50
            source="",
            is_public=True,
        )
        graph.nodes[unit.id] = unit
        # No metrics provided — should fall back to unit.loc
        candidates = detect_l1(graph)
        assert len(candidates) == 1
        assert "loc" in candidates[0].triggered_rules
        assert candidates[0].triggered_rules["loc"] == 66.0


# ---------------------------------------------------------------------------
# L1 score
# ---------------------------------------------------------------------------

class TestL1Score:
    def test_score_increases_with_excess(self):
        """A class 2× above threshold should score higher than one just at threshold."""
        at_threshold = _make_class("com.example.A", loc=300, method_count=20, cbo=10)
        double_threshold = _make_class("com.example.B", loc=600, method_count=40, cbo=20)

        at_cands = detect_l1(at_threshold)
        double_cands = detect_l1(double_threshold)

        assert at_cands[0].l1_score < double_cands[0].l1_score

    def test_score_bounded_0_to_1(self):
        graph = _make_class("com.example.Extreme", loc=10000, method_count=500, cbo=200)
        candidates = detect_l1(graph)
        assert 0.0 <= candidates[0].l1_score <= 1.0


# ---------------------------------------------------------------------------
# Prioritizer
# ---------------------------------------------------------------------------

class TestPrioritizer:
    def test_higher_metrics_means_higher_priority(self):
        graph = CodeGraph()
        # Worst class
        bad = CodeUnit(
            id="com.example.Bad", kind="class",
            file_path="/f.java", start_line=1, end_line=500, source="", is_public=True,
        )
        graph.nodes[bad.id] = bad
        graph.metrics[bad.id] = {"loc": 500.0, "method_count": 30.0, "cbo": 15.0}

        # Mediocre class
        med = CodeUnit(
            id="com.example.Med", kind="class",
            file_path="/m.java", start_line=1, end_line=310, source="", is_public=True,
        )
        graph.nodes[med.id] = med
        graph.metrics[med.id] = {"loc": 310.0, "method_count": 21.0, "cbo": 11.0}

        candidates = detect_l1(graph)
        ranked = prioritize(candidates, graph)

        assert ranked[0].unit_id == "com.example.Bad"

    def test_high_coverage_reduces_priority(self):
        """Two identical candidates, one well-tested, one not. The uncovered one should be lower
        priority (higher risk → lower score)."""
        graph = CodeGraph()
        covered = CodeUnit(
            id="com.example.Covered", kind="class",
            file_path="/c.java", start_line=1, end_line=400, source="", is_public=True,
        )
        uncovered = CodeUnit(
            id="com.example.Uncovered", kind="class",
            file_path="/u.java", start_line=1, end_line=400, source="", is_public=True,
        )
        for u in [covered, uncovered]:
            graph.nodes[u.id] = u
            graph.metrics[u.id] = {"loc": 400.0, "method_count": 25.0, "cbo": 12.0}

        graph.coverage[covered.id] = 0.9
        graph.coverage[uncovered.id] = 0.0

        candidates = detect_l1(graph)
        ranked = prioritize(candidates, graph)

        # Covered class: low risk → higher priority
        # Uncovered class: high risk → lower priority
        covered_rank = next(i for i, c in enumerate(ranked) if c.unit_id == "com.example.Covered")
        uncovered_rank = next(i for i, c in enumerate(ranked) if c.unit_id == "com.example.Uncovered")
        assert covered_rank < uncovered_rank

    def test_returns_sorted_descending(self):
        graph = CodeGraph()
        for i, (loc, mc, cbo) in enumerate([(350, 25, 15), (310, 21, 11), (400, 30, 20)]):
            uid = f"com.example.C{i}"
            u = CodeUnit(
                id=uid, kind="class", file_path=f"/{i}.java",
                start_line=1, end_line=loc, source="", is_public=True,
            )
            graph.nodes[uid] = u
            graph.metrics[uid] = {"loc": float(loc), "method_count": float(mc), "cbo": float(cbo)}

        candidates = detect_l1(graph)
        ranked = prioritize(candidates, graph)
        priorities = [c.priority for c in ranked]
        assert priorities == sorted(priorities, reverse=True)

    def test_empty_candidates_returns_empty(self):
        graph = CodeGraph()
        assert prioritize([], graph) == []
