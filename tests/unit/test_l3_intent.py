from __future__ import annotations

import json
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from core.models.candidate import SmellCandidate, SmellType
from core.models.code_graph import CodeGraph, CodeUnit


def _make_candidate(unit_id: str = "com.example.OrderService") -> SmellCandidate:
    return SmellCandidate(
        unit_id=unit_id,
        file_path="/fake/OrderService.java",
        smell_types=[SmellType.GOD_CLASS],
        triggered_rules={"loc": 320.0},
        l1_score=0.8,
    )


def _make_graph(unit_id: str, file_path: str = "/repo/src/OrderService.java") -> CodeGraph:
    graph = CodeGraph()
    graph.nodes[unit_id] = CodeUnit(
        id=unit_id, kind="class", file_path=file_path,
        start_line=1, end_line=300, source="", is_public=True,
    )
    return graph


class TestParseL3Response:
    def test_valid_json_parsed(self):
        from core.smell_detector.l3_intent import _parse_l3_response

        raw = json.dumps({"l3_flag": 0.85, "rationale": "divergent history"})
        result = _parse_l3_response(raw)
        assert result["l3_flag"] == pytest.approx(0.85)

    def test_markdown_fenced_extracted(self):
        from core.smell_detector.l3_intent import _parse_l3_response

        raw = f"```json\n{json.dumps({'l3_flag': 0.6, 'rationale': 'mixed'})}\n```"
        result = _parse_l3_response(raw)
        assert result["l3_flag"] == pytest.approx(0.6)

    def test_returns_zero_on_total_garbage(self):
        from core.smell_detector.l3_intent import _parse_l3_response

        result = _parse_l3_response("Sorry I cannot help with that.")
        assert result["l3_flag"] == 0.0

    def test_value_above_1_clamped_by_classify_intent(self):
        """classify_intent itself clamps, not _parse_l3_response."""
        from core.smell_detector.l3_intent import _parse_l3_response

        raw = json.dumps({"l3_flag": 1.5, "rationale": "very divergent"})
        result = _parse_l3_response(raw)
        # Raw parse returns 1.5 — clamping is done in classify_intent
        assert result["l3_flag"] == pytest.approx(1.5)


class TestFindGitRoot:
    def test_returns_none_when_no_git_dir(self, tmp_path):
        from core.smell_detector.l3_intent import _find_git_root

        assert _find_git_root(str(tmp_path / "nonexistent.java")) is None

    def test_finds_root_from_file_inside_git_repo(self, tmp_path):
        from core.smell_detector.l3_intent import _find_git_root

        (tmp_path / ".git").mkdir()
        nested = tmp_path / "src" / "main"
        nested.mkdir(parents=True)
        java_file = nested / "Foo.java"
        java_file.write_text("class Foo {}")

        assert _find_git_root(str(java_file)) == str(tmp_path)


class TestClassifyIntent:
    def test_returns_zero_when_unit_not_in_graph(self):
        from core.smell_detector.l3_intent import classify_intent

        candidate = _make_candidate("com.example.Missing")
        graph = CodeGraph()  # no nodes

        result = classify_intent(candidate, graph, api_key="fake-key")
        assert result == 0.0

    def test_returns_zero_when_no_git_root(self, tmp_path):
        from core.smell_detector.l3_intent import classify_intent

        candidate = _make_candidate("com.example.Foo")
        graph = _make_graph("com.example.Foo", file_path=str(tmp_path / "Foo.java"))

        result = classify_intent(candidate, graph, api_key="fake-key")
        assert result == 0.0

    def test_returns_zero_when_no_commit_history(self, tmp_path):
        from core.smell_detector.l3_intent import classify_intent

        (tmp_path / ".git").mkdir()
        candidate = _make_candidate("com.example.Foo")
        graph = _make_graph("com.example.Foo", file_path=str(tmp_path / "Foo.java"))

        with patch("core.smell_detector.l3_intent._get_commit_messages", return_value=[]):
            result = classify_intent(candidate, graph, api_key="fake-key", repo_path=str(tmp_path))
        assert result == 0.0

    def test_llm_response_propagated_to_flag(self, tmp_path):
        from core.smell_detector.l3_intent import classify_intent

        (tmp_path / ".git").mkdir()
        candidate = _make_candidate("com.example.Foo")
        graph = _make_graph("com.example.Foo", file_path=str(tmp_path / "Foo.java"))

        llm_response = json.dumps({"l3_flag": 0.85, "rationale": "divergent commits"})

        async def fake_ainvoke(_):
            msg = MagicMock()
            msg.content = llm_response
            return msg

        mock_llm = MagicMock()
        mock_llm.ainvoke = fake_ainvoke

        with patch("core.smell_detector.l3_intent._get_commit_messages",
                   return_value=["add payment", "add shipping", "add email"]), \
             patch("core.smell_detector.l3_intent.ChatGoogleGenerativeAI", return_value=mock_llm), \
             patch("core.smell_detector.l3_intent._load_prompt", return_value="system prompt"):
            result = classify_intent(candidate, graph, api_key="fake-key", repo_path=str(tmp_path))

        assert result == pytest.approx(0.85)

    def test_value_clamped_above_one(self, tmp_path):
        from core.smell_detector.l3_intent import classify_intent

        (tmp_path / ".git").mkdir()
        candidate = _make_candidate("com.example.Foo")
        graph = _make_graph("com.example.Foo", file_path=str(tmp_path / "Foo.java"))

        async def fake_ainvoke(_):
            msg = MagicMock()
            msg.content = json.dumps({"l3_flag": 1.9, "rationale": "extreme"})
            return msg

        mock_llm = MagicMock()
        mock_llm.ainvoke = fake_ainvoke

        with patch("core.smell_detector.l3_intent._get_commit_messages",
                   return_value=["commit1", "commit2", "commit3"]), \
             patch("core.smell_detector.l3_intent.ChatGoogleGenerativeAI", return_value=mock_llm), \
             patch("core.smell_detector.l3_intent._load_prompt", return_value="prompt"):
            result = classify_intent(candidate, graph, api_key="fake-key", repo_path=str(tmp_path))

        assert result <= 1.0

    def test_llm_exception_returns_zero(self, tmp_path):
        from core.smell_detector.l3_intent import classify_intent

        (tmp_path / ".git").mkdir()
        candidate = _make_candidate("com.example.Foo")
        graph = _make_graph("com.example.Foo", file_path=str(tmp_path / "Foo.java"))

        with patch("core.smell_detector.l3_intent._get_commit_messages",
                   return_value=["commit1"]), \
             patch("core.smell_detector.l3_intent.ChatGoogleGenerativeAI",
                   side_effect=Exception("LLM unavailable")):
            result = classify_intent(candidate, graph, api_key="fake-key", repo_path=str(tmp_path))

        assert result == 0.0
