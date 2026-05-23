from __future__ import annotations

"""Integration tests for the full transform → verify loop.

These tests require Java + Maven to be available. They are automatically
skipped when the environment is not set up.
"""

import pathlib
import shutil
import subprocess

import pytest

BOOKSTORE_PATH = pathlib.Path(__file__).parent.parent / "fixtures" / "repos" / "bookstore"


def _java_available() -> bool:
    from adapters.java.parser import _find_java
    return _find_java() is not None


def _mvn_available() -> bool:
    from adapters.java.test_runner import _find_mvn
    return _find_mvn() is not None


def _jar_built() -> bool:
    from adapters.java.parser import _JAR_PATH
    return pathlib.Path(_JAR_PATH).exists()


requires_java_mvn = pytest.mark.skipif(
    not (_java_available() and _mvn_available() and _jar_built()),
    reason="Java, Maven, and the java-helper JAR are required for integration tests",
)


# ---------------------------------------------------------------------------
# Maven test runner
# ---------------------------------------------------------------------------

class TestMavenTestRunner:
    @requires_java_mvn
    def test_bookstore_tests_pass(self):
        """The bookstore fixture should have all tests passing before any transformation."""
        from adapters.java.test_runner import MavenTestRunner

        runner = MavenTestRunner()
        result = runner.run(str(BOOKSTORE_PATH))

        assert result.success, (
            f"Bookstore tests should pass before any transformation. "
            f"Failed: {result.failed}, Errors: {result.errors}, "
            f"Failures: {result.failures[:3]}"
        )
        assert result.passed > 0


# ---------------------------------------------------------------------------
# Static delta
# ---------------------------------------------------------------------------

class TestStaticDelta:
    def test_improved_when_cc_decreases(self):
        from adapters.java.adapter import JavaAdapter

        adapter = JavaAdapter()
        before = {"m1": {"cyclomatic_complexity": 15.0, "loc": 80.0}}
        after = {"m1": {"cyclomatic_complexity": 8.0, "loc": 40.0},
                 "m2": {"cyclomatic_complexity": 6.0, "loc": 35.0}}

        delta = adapter.compute_static_delta(before, after)
        assert delta.improved is True

    def test_not_improved_when_cc_increases(self):
        from adapters.java.adapter import JavaAdapter

        adapter = JavaAdapter()
        before = {"m1": {"cyclomatic_complexity": 5.0, "loc": 30.0}}
        after = {"m1": {"cyclomatic_complexity": 10.0, "loc": 50.0}}

        delta = adapter.compute_static_delta(before, after)
        assert delta.improved is False


# ---------------------------------------------------------------------------
# MavenTestRunner — unit-level (no Java required)
# ---------------------------------------------------------------------------

class TestMavenTestRunnerUnit:
    def test_returns_error_result_when_mvn_missing(self, monkeypatch):
        import adapters.java.test_runner as tr_mod
        monkeypatch.setattr(tr_mod, "_find_mvn", lambda: None)

        from adapters.java.test_runner import MavenTestRunner
        runner = MavenTestRunner(mvn_path=None)
        result = runner.run("/nonexistent")

        assert result.errors >= 1
        assert not result.success


# ---------------------------------------------------------------------------
# OpenRewriteRunner — unit-level (no Java required)
# ---------------------------------------------------------------------------

class TestOpenRewriteRunnerUnit:
    def test_raises_when_mvn_missing(self, monkeypatch):
        import adapters.java.openrewrite as or_mod
        monkeypatch.setattr(or_mod, "_find_mvn", lambda: None)

        from adapters.java.openrewrite import OpenRewriteRunner
        runner = OpenRewriteRunner(mvn_path=None)

        with pytest.raises(RuntimeError, match="mvn not found"):
            runner.run_extract_method(
                repo_path="/nonexistent",
                method_pattern="com.example.Foo foo()",
                extracted_method_name="extractedHelper",
            )


# ---------------------------------------------------------------------------
# Full pipeline — transform + verify on bookstore fixture
# ---------------------------------------------------------------------------

class TestTransformVerifyLoop:
    @requires_java_mvn
    def test_full_pipeline_dry_run(self, tmp_path):
        """Copy bookstore to a temp dir and run dry-run pipeline end-to-end."""
        import shutil

        repo = tmp_path / "bookstore"
        shutil.copytree(BOOKSTORE_PATH, repo)

        # Re-initialize git in the copy
        subprocess.run(["git", "init"], cwd=repo, check=True, capture_output=True)
        subprocess.run(["git", "add", "-A"], cwd=repo, check=True, capture_output=True)

        from adapters.java.adapter import JavaAdapter
        from core.models.plan import Plan, PlanStep

        adapter = JavaAdapter()

        step = PlanStep(
            operation="ExtractMethod",
            target_unit_id="com.example.bookstore.BookService#processOrder(String, int, String)",
            parameters={
                "repo_path": str(repo),
                "method_pattern": "com.example.bookstore.BookService processOrder(String, int, String)",
                "extracted_method_name": "calculateOrderCosts",
                "dry_run": True,
            },
        )

        # Dry run: apply transformation then restore
        diff = adapter.apply_transformation(step)

        # Bookstore files should be restored to original state after dry run
        git_status = subprocess.run(
            ["git", "diff", "--name-only"],
            cwd=repo, capture_output=True, text=True,
        )
        assert git_status.stdout.strip() == "", (
            "Dry run should restore all files — found outstanding changes: "
            + git_status.stdout.strip()
        )

    @requires_java_mvn
    def test_rollback_on_test_failure(self, tmp_path):
        """If tests fail after transformation, the verify node rolls back."""
        import shutil

        from core.nodes.verify_node import _rollback
        from core.models.diff import Diff

        repo = tmp_path / "bookstore"
        shutil.copytree(BOOKSTORE_PATH, repo)
        subprocess.run(["git", "init"], cwd=repo, check=True, capture_output=True)
        subprocess.run(["git", "add", "-A"], cwd=repo, check=True, capture_output=True)

        target = repo / "src/main/java/com/example/bookstore/BookService.java"
        original = target.read_text()

        # Corrupt the source to make tests fail
        target.write_text(original.replace(
            "return new OrderResult(true, totalCost, \"Order placed successfully\");",
            "return new OrderResult(false, totalCost, \"CORRUPTED\");",
        ))

        diff = Diff(file_path=str(target), hunks=[])
        _rollback(str(repo), [diff])

        restored = target.read_text()
        assert restored == original, "Rollback should restore the original file content"
