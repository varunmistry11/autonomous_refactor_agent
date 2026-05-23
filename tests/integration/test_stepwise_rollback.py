from __future__ import annotations

from unittest.mock import MagicMock, call, patch

import pytest

from core.models.diff import Diff, Hunk
from core.models.plan import Plan, PlanStep, Tier
from core.models.results import TestResult
from core.nodes.transform_node import _stepwise_transform


def _make_hunk() -> Hunk:
    return Hunk(old_start=1, old_count=3, new_start=1, new_count=5, lines=[" a", "+b", " c"])


def _make_diff(file_path: str = "Foo.java") -> Diff:
    return Diff(file_path=file_path, hunks=[_make_hunk()], raw_unified="--- a\n+++ b\n")


def _make_plan(operations: list[str]) -> Plan:
    steps = [
        PlanStep(operation=op, target_unit_id=f"com.example.Foo#{op}")
        for op in operations
    ]
    return Plan(
        candidate_id="com.example.Foo",
        steps=steps,
        affected_files=["Foo.java"],
        affected_units=["com.example.Foo"],
        risk_tier=Tier.GREEN,
    )


class TestStepwiseTransform:
    def test_all_steps_succeed(self):
        plan = _make_plan(["ExtractClass", "ExtractClass"])
        diff1 = _make_diff("Foo.java")
        diff2 = _make_diff("Bar.java")

        adapter = MagicMock()
        adapter.apply_transformation.side_effect = [diff1, diff2]
        adapter.run_tests.return_value = TestResult(passed=5, failed=0, errors=0, skipped=0)

        state = {"failure_count": 0}
        result = _stepwise_transform(state, plan, adapter, "/repo", dry_run=False)

        assert result["workspace_diffs"] == [diff1, diff2]
        assert "test_results" not in result
        assert "failure_count" not in result
        assert adapter.apply_transformation.call_count == 2
        assert adapter.run_tests.call_count == 2

    def test_first_step_fails_stops_and_rollbacks(self):
        plan = _make_plan(["ExtractClass", "ExtractClass"])
        diff1 = _make_diff("Foo.java")

        adapter = MagicMock()
        adapter.apply_transformation.return_value = diff1
        adapter.run_tests.return_value = TestResult(passed=0, failed=1, errors=0, skipped=0)

        state = {"failure_count": 0}
        with patch("core.nodes.transform_node.subprocess.run") as mock_run:
            result = _stepwise_transform(state, plan, adapter, "/repo", dry_run=False)

        assert result["workspace_diffs"] == []
        assert result["test_results"].success is False
        assert result["failure_count"] == 1
        assert adapter.apply_transformation.call_count == 1
        assert adapter.run_tests.call_count == 1
        mock_run.assert_called_once_with(
            ["git", "-C", "/repo", "checkout", "--", "Foo.java"],
            check=False,
        )

    def test_second_step_fails_keeps_first_diff(self):
        plan = _make_plan(["ExtractClass", "ExtractClass"])
        diff1 = _make_diff("Foo.java")
        diff2 = _make_diff("Bar.java")

        adapter = MagicMock()
        adapter.apply_transformation.side_effect = [diff1, diff2]
        adapter.run_tests.side_effect = [
            TestResult(passed=5, failed=0, errors=0, skipped=0),
            TestResult(passed=3, failed=2, errors=0, skipped=0),
        ]

        state = {"failure_count": 1}
        with patch("core.nodes.transform_node.subprocess.run") as mock_run:
            result = _stepwise_transform(state, plan, adapter, "/repo", dry_run=False)

        assert result["workspace_diffs"] == [diff1]
        assert result["test_results"].failed == 2
        assert result["failure_count"] == 2
        mock_run.assert_called_once_with(
            ["git", "-C", "/repo", "checkout", "--", "Bar.java"],
            check=False,
        )

    def test_failing_step_with_empty_file_path_skips_checkout(self):
        plan = _make_plan(["ExtractClass"])
        diff_no_path = Diff(file_path="", hunks=[_make_hunk()])

        adapter = MagicMock()
        adapter.apply_transformation.return_value = diff_no_path
        adapter.run_tests.return_value = TestResult(passed=0, failed=1, errors=0, skipped=0)

        state = {"failure_count": 0}
        with patch("core.nodes.transform_node.subprocess.run") as mock_run:
            result = _stepwise_transform(state, plan, adapter, "/repo", dry_run=False)

        assert result["workspace_diffs"] == []
        mock_run.assert_not_called()

    def test_dry_run_flag_passed_to_steps(self):
        plan = _make_plan(["ExtractClass"])
        diff1 = _make_diff()

        adapter = MagicMock()
        adapter.apply_transformation.return_value = diff1
        adapter.run_tests.return_value = TestResult(passed=2, failed=0, errors=0, skipped=0)

        state = {"failure_count": 0}
        _stepwise_transform(state, plan, adapter, "/repo", dry_run=True)

        step = adapter.apply_transformation.call_args[0][0]
        assert step.parameters.get("dry_run") is True
