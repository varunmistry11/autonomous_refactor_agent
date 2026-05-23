"""
Integration tests for the full ingestion pipeline.

These tests require real Java to be installed. They are automatically skipped
when Java is not available in the environment.

To run these tests:
  1. Ensure Java 11+ is installed (or set JAVA_HOME)
  2. Build the helper JAR: cd adapters/java/java_helper && mvn package
  3. pytest tests/integration/ -v
"""
from __future__ import annotations

import pathlib

import pytest

FIXTURE_GOD_CLASS = pathlib.Path(__file__).parent.parent / "fixtures" / "java" / "god_class"
FIXTURE_CLEAN = pathlib.Path(__file__).parent.parent / "fixtures" / "java" / "clean"


@pytest.fixture(scope="module")
def java_executable():
    from adapters.java.parser import _find_java

    java = _find_java()
    if java is None:
        pytest.skip("Java not available in this environment. Set JAVA_HOME or install Java 11+.")
    return java


@pytest.fixture(scope="module")
def jar_built():
    from adapters.java.parser import _JAR_PATH

    if not _JAR_PATH.exists():
        pytest.skip(
            f"Java helper JAR not built. Run: cd adapters/java/java_helper && mvn package\n"
            f"Expected at: {_JAR_PATH}"
        )
    return str(_JAR_PATH)


# ---------------------------------------------------------------------------
# Parser tests
# ---------------------------------------------------------------------------

class TestJavaParserIntegration:
    def test_parses_god_class_fixture(self, java_executable, jar_built):
        from adapters.java.parser import JavaParser

        parser = JavaParser(java_executable=java_executable)
        graph = parser.parse(str(FIXTURE_GOD_CLASS))

        # OrderService should be parsed
        order_service_nodes = [uid for uid in graph.nodes if "OrderService" in uid]
        assert len(order_service_nodes) >= 1, "OrderService class should be in the graph"

        # Should have at least 20 method nodes for OrderService
        method_nodes = [
            uid for uid, unit in graph.nodes.items()
            if unit.kind == "method" and "OrderService" in uid
        ]
        assert len(method_nodes) >= 20, (
            f"Expected >= 20 method nodes for OrderService, got {len(method_nodes)}"
        )

    def test_parses_clean_fixture(self, java_executable, jar_built):
        from adapters.java.parser import JavaParser

        parser = JavaParser(java_executable=java_executable)
        graph = parser.parse(str(FIXTURE_CLEAN))

        simple_util_nodes = [uid for uid in graph.nodes if "SimpleUtil" in uid]
        assert len(simple_util_nodes) >= 1

        method_nodes = [
            uid for uid, unit in graph.nodes.items()
            if unit.kind == "method" and "SimpleUtil" in uid
        ]
        # SimpleUtil has 3 methods
        assert len(method_nodes) == 3, f"Expected 3 methods, got {len(method_nodes)}"

    def test_call_edges_populated(self, java_executable, jar_built):
        from adapters.java.parser import JavaParser

        parser = JavaParser(java_executable=java_executable)
        graph = parser.parse(str(FIXTURE_GOD_CLASS))

        # OrderService has method calls — there should be call edges
        assert len(graph.call_edges) > 0, "Expected call edges in God Class fixture"

    def test_finalize_sets_counts(self, java_executable, jar_built):
        from adapters.java.parser import JavaParser

        parser = JavaParser(java_executable=java_executable)
        graph = parser.parse(str(FIXTURE_GOD_CLASS))

        # At least some methods should have non-zero callee counts
        method_with_callees = [
            u for u in graph.nodes.values()
            if u.kind == "method" and u.callee_count > 0
        ]
        assert len(method_with_callees) > 0


# ---------------------------------------------------------------------------
# Full pipeline: parse + metrics + L1 detection
# ---------------------------------------------------------------------------

class TestFullL1Pipeline:
    def test_god_class_appears_in_top_candidates(self, java_executable, jar_built):
        from adapters.java.adapter import JavaAdapter
        from core.smell_detector.l1_metrics import detect_l1
        from core.smell_detector.prioritizer import prioritize

        adapter = JavaAdapter()
        # Inject the specific java executable found by the fixture
        adapter._parser._java = java_executable

        graph = adapter.parse_repo(str(FIXTURE_GOD_CLASS))

        # Even without PMD, l1 falls back to unit.loc — OrderService is 300+ lines
        candidates = detect_l1(graph)
        ranked = prioritize(candidates, graph)

        assert len(ranked) > 0, "Expected at least one candidate"
        top_ids = [c.unit_id for c in ranked[:3]]
        assert any("OrderService" in uid for uid in top_ids), (
            f"OrderService should be in top 3. Got: {top_ids}"
        )

    def test_clean_fixture_produces_no_candidates(self, java_executable, jar_built):
        from adapters.java.adapter import JavaAdapter
        from core.smell_detector.l1_metrics import detect_l1

        adapter = JavaAdapter()
        adapter._parser._java = java_executable

        graph = adapter.parse_repo(str(FIXTURE_CLEAN))
        candidates = detect_l1(graph)

        assert candidates == [], (
            f"Expected zero candidates from clean fixture. Got: {[c.unit_id for c in candidates]}"
        )

    def test_god_class_has_god_class_smell_type(self, java_executable, jar_built):
        from adapters.java.adapter import JavaAdapter
        from core.models.candidate import SmellType
        from core.smell_detector.l1_metrics import detect_l1

        adapter = JavaAdapter()
        adapter._parser._java = java_executable

        graph = adapter.parse_repo(str(FIXTURE_GOD_CLASS))
        candidates = detect_l1(graph)

        order_service_candidates = [
            c for c in candidates if "OrderService" in c.unit_id and "." not in c.unit_id.split("OrderService")[-1]
        ]
        # Find the class-level candidate (not methods)
        class_candidates = [c for c in candidates if "OrderService" == c.unit_id.split(".")[-1]]
        assert len(class_candidates) >= 1
        assert SmellType.GOD_CLASS in class_candidates[0].smell_types
