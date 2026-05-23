from __future__ import annotations

from core.models.candidate import SmellType
from core.models.code_graph import CallEdge, CodeGraph, CodeUnit


def _make_graph(
    unit_id: str,
    own_class: str,
    foreign_callees: int,
    own_callees: int,
) -> CodeGraph:
    graph = CodeGraph()
    graph.nodes[unit_id] = CodeUnit(
        id=unit_id,
        kind="method",
        file_path="/fake/Foo.java",
        start_line=1,
        end_line=10,
        source="",
        is_public=True,
    )
    for i in range(foreign_callees):
        graph.call_edges.append(
            CallEdge(
                caller_id=unit_id,
                callee_id=f"com.other.Bar#foreignMethod{i}()",
                call_site_line=i + 1,
            )
        )
    for i in range(own_callees):
        graph.call_edges.append(
            CallEdge(
                caller_id=unit_id,
                callee_id=f"{own_class}#ownHelper{i}()",
                call_site_line=i + 1,
            )
        )
    return graph


class TestFeatureEnvyL1:
    def test_high_foreign_ratio_detected(self):
        from core.smell_detector.l1_metrics import detect_l1

        unit_id = "com.example.Foo#doWork()"
        graph = _make_graph(unit_id, own_class="com.example.Foo",
                             foreign_callees=4, own_callees=1)

        candidates = detect_l1(graph)
        smell_unit = next((c for c in candidates if c.unit_id == unit_id), None)
        assert smell_unit is not None
        assert SmellType.FEATURE_ENVY in smell_unit.smell_types
        assert "foreign_access_ratio" in smell_unit.triggered_rules

    def test_low_foreign_ratio_not_detected(self):
        from core.smell_detector.l1_metrics import detect_l1

        unit_id = "com.example.Foo#doWork()"
        graph = _make_graph(unit_id, own_class="com.example.Foo",
                             foreign_callees=2, own_callees=8)

        candidates = detect_l1(graph)
        smell_unit = next((c for c in candidates if c.unit_id == unit_id), None)
        if smell_unit is not None:
            assert SmellType.FEATURE_ENVY not in smell_unit.smell_types

    def test_no_callees_not_detected(self):
        from core.smell_detector.l1_metrics import detect_l1

        unit_id = "com.example.Foo#doWork()"
        graph = _make_graph(unit_id, own_class="com.example.Foo",
                             foreign_callees=0, own_callees=0)

        candidates = detect_l1(graph)
        smell_unit = next((c for c in candidates if c.unit_id == unit_id), None)
        if smell_unit is not None:
            assert SmellType.FEATURE_ENVY not in smell_unit.smell_types

    def test_both_long_method_and_feature_envy(self):
        from core.smell_detector.l1_metrics import detect_l1

        unit_id = "com.example.Foo#massiveMethod()"
        graph = _make_graph(unit_id, own_class="com.example.Foo",
                             foreign_callees=8, own_callees=2)
        # Make the method long enough to trigger long_method
        graph.nodes[unit_id].start_line = 1
        graph.nodes[unit_id].end_line = 60  # loc = 60 >= threshold 50
        graph.metrics[unit_id] = {"loc": 60.0}

        candidates = detect_l1(graph)
        smell_unit = next((c for c in candidates if c.unit_id == unit_id), None)
        assert smell_unit is not None
        assert SmellType.FEATURE_ENVY in smell_unit.smell_types
        assert SmellType.LONG_METHOD in smell_unit.smell_types

    def test_exactly_at_threshold_detected(self):
        from core.smell_detector.l1_metrics import detect_l1

        # 1 own, 1 foreign → ratio = 0.5 which equals the threshold
        unit_id = "com.example.Foo#borderlineMethod()"
        graph = _make_graph(unit_id, own_class="com.example.Foo",
                             foreign_callees=1, own_callees=1)

        candidates = detect_l1(graph)
        smell_unit = next((c for c in candidates if c.unit_id == unit_id), None)
        assert smell_unit is not None
        assert SmellType.FEATURE_ENVY in smell_unit.smell_types

    def test_foreign_ratio_recorded_in_triggered_rules(self):
        from core.smell_detector.l1_metrics import detect_l1

        unit_id = "com.example.Foo#envious()"
        graph = _make_graph(unit_id, own_class="com.example.Foo",
                             foreign_callees=3, own_callees=1)

        candidates = detect_l1(graph)
        smell_unit = next(c for c in candidates if c.unit_id == unit_id)
        ratio = smell_unit.triggered_rules["foreign_access_ratio"]
        assert abs(ratio - 0.75) < 0.01
