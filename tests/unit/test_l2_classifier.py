from __future__ import annotations

import json
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from core.models.candidate import SmellCandidate, SmellType
from core.models.code_graph import CodeGraph, CodeUnit


def _make_candidate(
    unit_id: str = "com.example.OrderService",
    smell_types: list[SmellType] | None = None,
    l1_score: float = 0.8,
) -> SmellCandidate:
    return SmellCandidate(
        unit_id=unit_id,
        file_path="/fake/OrderService.java",
        smell_types=smell_types or [SmellType.GOD_CLASS],
        triggered_rules={"loc": 320.0, "method_count": 22.0},
        l1_score=l1_score,
    )


def _make_graph_with_source(unit_id: str, source: str = "class Foo {}") -> CodeGraph:
    graph = CodeGraph()
    unit = CodeUnit(
        id=unit_id,
        kind="class",
        file_path="/fake/Foo.java",
        start_line=1,
        end_line=10,
        source=source,
        is_public=True,
    )
    graph.nodes[unit_id] = unit
    return graph


_VALID_RESPONSE = json.dumps({
    "god_class": True,
    "long_method": False,
    "feature_envy": False,
    "shotgun_surgery": False,
    "divergent_change": True,
    "data_class": False,
    "confidence": 0.87,
    "rationale": "OrderService handles payment processing, emails, and inventory.",
})

_INVALID_RESPONSE = "Sorry, I cannot classify this. Here's some markdown instead."

_MARKDOWN_FENCED_RESPONSE = f"```json\n{_VALID_RESPONSE}\n```"


# ---------------------------------------------------------------------------
# JSON parsing
# ---------------------------------------------------------------------------

class TestParseJsonResponse:
    def test_plain_json_parsed(self):
        from core.smell_detector.l2_classifier import _parse_json_response

        result = _parse_json_response(_VALID_RESPONSE)
        assert result["confidence"] == 0.87
        assert result["god_class"] is True

    def test_markdown_fenced_json_extracted(self):
        from core.smell_detector.l2_classifier import _parse_json_response

        result = _parse_json_response(_MARKDOWN_FENCED_RESPONSE)
        assert result["confidence"] == 0.87

    def test_json_embedded_in_prose(self):
        from core.smell_detector.l2_classifier import _parse_json_response

        prose = f"Here is my analysis:\n{_VALID_RESPONSE}\nHope that helps!"
        result = _parse_json_response(prose)
        assert result["god_class"] is True

    def test_raises_on_no_json(self):
        from core.smell_detector.l2_classifier import _parse_json_response

        with pytest.raises(json.JSONDecodeError):
            _parse_json_response("No JSON here at all.")

    def test_raises_on_truncated_json(self):
        from core.smell_detector.l2_classifier import _parse_json_response

        with pytest.raises(json.JSONDecodeError):
            _parse_json_response('{"confidence": 0.8, "god_class": tru')


# ---------------------------------------------------------------------------
# Source truncation
# ---------------------------------------------------------------------------

class TestTruncateSource:
    def test_short_source_unchanged(self):
        from core.smell_detector.l2_classifier import _truncate_source

        source = "\n".join(f"line {i}" for i in range(50))
        assert _truncate_source(source) == source

    def test_exactly_150_lines_unchanged(self):
        from core.smell_detector.l2_classifier import _truncate_source

        source = "\n".join(f"line {i}" for i in range(150))
        assert _truncate_source(source) == source

    def test_long_source_truncated(self):
        from core.smell_detector.l2_classifier import _truncate_source

        source = "\n".join(f"line {i}" for i in range(500))
        result = _truncate_source(source)
        assert len(result.splitlines()) < 200  # significantly fewer lines

    def test_long_source_keeps_head_and_tail(self):
        from core.smell_detector.l2_classifier import _truncate_source

        lines = [f"line {i}" for i in range(300)]
        source = "\n".join(lines)
        result = _truncate_source(source)
        result_lines = result.splitlines()

        assert "line 0" in result_lines
        assert "line 1" in result_lines
        assert "line 299" in result_lines  # last line present

    def test_method_signatures_extracted_from_middle(self):
        from core.smell_detector.l2_classifier import _truncate_source

        # 200 lines: first 50 regular, then method signatures, then last 50
        head = [f"// head {i}" for i in range(50)]
        middle = [
            "public void processOrder(Order o) {",
            "    // some code",
            "private String buildEmail() {",
            "    // more code",
        ] * 25  # 100 lines of mixed
        tail = [f"// tail {i}" for i in range(50)]
        source = "\n".join(head + middle + tail)

        result = _truncate_source(source)
        assert "public void processOrder(Order o) {" in result
        assert "private String buildEmail() {" in result


# ---------------------------------------------------------------------------
# Context building
# ---------------------------------------------------------------------------

class TestBuildContext:
    def test_includes_source_and_metrics(self):
        from core.smell_detector.l2_classifier import _build_context

        candidate = _make_candidate()
        graph = _make_graph_with_source(candidate.unit_id, source="class OrderService {}")
        graph.metrics[candidate.unit_id] = {"loc": 320.0, "method_count": 22.0}

        ctx = _build_context(candidate, graph)

        assert ctx["unit_id"] == candidate.unit_id
        assert "OrderService" in ctx["source"]
        assert ctx["metrics"]["loc"] == 320.0
        assert ctx["triggered_rules"]["method_count"] == 22.0

    def test_callers_limited_to_five(self):
        from core.smell_detector.l2_classifier import _build_context
        from core.models.code_graph import CallEdge

        candidate = _make_candidate("com.example.Foo")
        graph = _make_graph_with_source("com.example.Foo")
        for i in range(10):
            graph.call_edges.append(
                CallEdge(caller_id=f"Caller{i}#method()", callee_id="com.example.Foo", call_site_line=i)
            )

        ctx = _build_context(candidate, graph)
        assert len(ctx["callers"]) == 5

    def test_missing_unit_uses_empty_source(self):
        from core.smell_detector.l2_classifier import _build_context

        candidate = _make_candidate("com.example.Missing")
        graph = CodeGraph()  # no nodes

        ctx = _build_context(candidate, graph)
        assert ctx["source"] == ""


# ---------------------------------------------------------------------------
# classify_candidates — mocked LLM
# ---------------------------------------------------------------------------

def _make_llm_mock(responses: list[str]) -> MagicMock:
    """Build a mock ChatGoogleGenerativeAI whose ainvoke returns responses in sequence."""
    llm = MagicMock()
    response_iter = iter(responses)

    async def ainvoke(_messages):
        text = next(response_iter)
        msg = MagicMock()
        msg.content = text
        return msg

    llm.ainvoke = ainvoke
    return llm


class TestClassifyCandidates:
    def test_valid_response_populates_l2_confidence(self):
        from core.smell_detector.l2_classifier import classify_candidates

        candidate = _make_candidate()
        graph = _make_graph_with_source(candidate.unit_id)

        llm = _make_llm_mock([_VALID_RESPONSE])

        with patch("core.smell_detector.l2_classifier.ChatGoogleGenerativeAI", return_value=llm), \
             patch("core.smell_detector.l2_classifier._load_prompt", return_value="system prompt"):
            result = classify_candidates([candidate], graph, api_key="fake-key")

        assert result[0].l2_confidence == pytest.approx(0.87)
        assert result[0].l2_skipped is False

    def test_invalid_json_retries_once_then_succeeds(self):
        from core.smell_detector.l2_classifier import classify_candidates

        candidate = _make_candidate()
        graph = _make_graph_with_source(candidate.unit_id)

        llm = _make_llm_mock([_INVALID_RESPONSE, _VALID_RESPONSE])

        with patch("core.smell_detector.l2_classifier.ChatGoogleGenerativeAI", return_value=llm), \
             patch("core.smell_detector.l2_classifier._load_prompt", return_value="system prompt"):
            result = classify_candidates([candidate], graph, api_key="fake-key")

        assert result[0].l2_confidence == pytest.approx(0.87)
        assert result[0].l2_skipped is False

    def test_two_invalid_responses_sets_l2_skipped(self):
        from core.smell_detector.l2_classifier import classify_candidates

        candidate = _make_candidate()
        graph = _make_graph_with_source(candidate.unit_id)

        llm = _make_llm_mock([_INVALID_RESPONSE, _INVALID_RESPONSE])

        with patch("core.smell_detector.l2_classifier.ChatGoogleGenerativeAI", return_value=llm), \
             patch("core.smell_detector.l2_classifier._load_prompt", return_value="system prompt"):
            result = classify_candidates([candidate], graph, api_key="fake-key")

        assert result[0].l2_skipped is True
        assert result[0].l2_confidence == 0.0

    def test_l2_merges_new_smell_types(self):
        """LLM response confirming feature_envy should add it if not already in smell_types."""
        from core.smell_detector.l2_classifier import classify_candidates

        candidate = _make_candidate(smell_types=[SmellType.GOD_CLASS])
        graph = _make_graph_with_source(candidate.unit_id)

        response = json.dumps({
            "god_class": True,
            "long_method": False,
            "feature_envy": True,
            "shotgun_surgery": False,
            "divergent_change": False,
            "data_class": False,
            "confidence": 0.75,
            "rationale": "Also shows feature envy.",
        })
        llm = _make_llm_mock([response])

        with patch("core.smell_detector.l2_classifier.ChatGoogleGenerativeAI", return_value=llm), \
             patch("core.smell_detector.l2_classifier._load_prompt", return_value="system prompt"):
            result = classify_candidates([candidate], graph, api_key="fake-key")

        assert SmellType.FEATURE_ENVY in result[0].smell_types
        assert SmellType.GOD_CLASS in result[0].smell_types  # original preserved

    def test_duplicate_smell_types_not_added(self):
        """LLM confirming god_class on a candidate already tagged god_class shouldn't duplicate it."""
        from core.smell_detector.l2_classifier import classify_candidates

        candidate = _make_candidate(smell_types=[SmellType.GOD_CLASS])
        graph = _make_graph_with_source(candidate.unit_id)

        llm = _make_llm_mock([_VALID_RESPONSE])  # VALID_RESPONSE has god_class: true

        with patch("core.smell_detector.l2_classifier.ChatGoogleGenerativeAI", return_value=llm), \
             patch("core.smell_detector.l2_classifier._load_prompt", return_value="system prompt"):
            result = classify_candidates([candidate], graph, api_key="fake-key")

        assert result[0].smell_types.count(SmellType.GOD_CLASS) == 1

    def test_raises_without_api_key(self):
        from core.smell_detector.l2_classifier import classify_candidates

        candidate = _make_candidate()
        graph = _make_graph_with_source(candidate.unit_id)

        with patch.dict("os.environ", {}, clear=True):
            # Ensure GEMINI_API_KEY is not in environment
            import os
            os.environ.pop("GEMINI_API_KEY", None)
            with pytest.raises(ValueError, match="GEMINI_API_KEY"):
                classify_candidates([candidate], graph, api_key=None)

    def test_skips_already_classified_candidates(self):
        """Candidates with l2_confidence > 0 should not be re-classified."""
        from core.smell_detector.l2_classifier import classify_candidates

        candidate = _make_candidate()
        candidate.l2_confidence = 0.9  # already classified
        graph = _make_graph_with_source(candidate.unit_id)

        call_count = 0

        async def counting_ainvoke(_):
            nonlocal call_count
            call_count += 1
            msg = MagicMock()
            msg.content = _VALID_RESPONSE
            return msg

        llm = MagicMock()
        llm.ainvoke = counting_ainvoke

        with patch("core.smell_detector.l2_classifier.ChatGoogleGenerativeAI", return_value=llm), \
             patch("core.smell_detector.l2_classifier._load_prompt", return_value="system prompt"):
            classify_candidates([candidate], graph, api_key="fake-key")

        assert call_count == 0  # no LLM calls made

    def test_empty_candidates_list_returns_empty(self):
        from core.smell_detector.l2_classifier import classify_candidates

        graph = CodeGraph()
        result = classify_candidates([], graph, api_key="fake-key")
        assert result == []

    def test_confidence_clamped_to_0_1(self):
        """LLM returning confidence > 1.0 or < 0.0 should be clamped."""
        from core.smell_detector.l2_classifier import classify_candidates

        candidate = _make_candidate()
        graph = _make_graph_with_source(candidate.unit_id)

        response = json.dumps({
            "god_class": True, "long_method": False, "feature_envy": False,
            "shotgun_surgery": False, "divergent_change": False, "data_class": False,
            "confidence": 1.5,  # out of range
            "rationale": "Very confident.",
        })
        llm = _make_llm_mock([response])

        with patch("core.smell_detector.l2_classifier.ChatGoogleGenerativeAI", return_value=llm), \
             patch("core.smell_detector.l2_classifier._load_prompt", return_value="system prompt"):
            result = classify_candidates([candidate], graph, api_key="fake-key")

        assert result[0].l2_confidence <= 1.0

    def test_markdown_fenced_response_parsed(self):
        from core.smell_detector.l2_classifier import classify_candidates

        candidate = _make_candidate()
        graph = _make_graph_with_source(candidate.unit_id)

        llm = _make_llm_mock([_MARKDOWN_FENCED_RESPONSE])

        with patch("core.smell_detector.l2_classifier.ChatGoogleGenerativeAI", return_value=llm), \
             patch("core.smell_detector.l2_classifier._load_prompt", return_value="system prompt"):
            result = classify_candidates([candidate], graph, api_key="fake-key")

        assert result[0].l2_confidence == pytest.approx(0.87)
        assert result[0].l2_skipped is False
