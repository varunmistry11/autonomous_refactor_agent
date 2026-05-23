from __future__ import annotations

import subprocess

import structlog

from adapters.base import get_adapter
from core.models.diff import Diff
from core.state import AgentState

log = structlog.get_logger(__name__)


def verify(state: AgentState) -> dict:
    language = state.get("language", "java")
    repo_path = state["repo_path"]
    diffs = state.get("workspace_diffs", [])

    # Skip verification when dry_run — no changes were committed to disk
    if state.get("dry_run", False):
        log.info("verify_skipped_dry_run")
        from core.models.results import TestResult
        return {"test_results": TestResult(passed=0, failed=0, errors=0, skipped=0)}

    adapter = get_adapter(language)
    test_result = adapter.run_tests(repo_path)

    if not test_result.success:
        log.warning("tests_failed_rolling_back",
                    failed=test_result.failed, errors=test_result.errors)
        _rollback(repo_path, diffs)
        failure_count = state.get("failure_count", 0) + 1
        return {
            "test_results": test_result,
            "failure_count": failure_count,
            "workspace_diffs": [],
        }

    log.info("verify_passed", passed=test_result.passed)
    return {"test_results": test_result}


def _rollback(repo_path: str, diffs: list[Diff]) -> None:
    affected = [d.file_path for d in diffs if d.file_path]
    if not affected:
        return
    log.info("rollback", files=affected)
    subprocess.run(
        ["git", "-C", repo_path, "checkout", "--"] + affected,
        check=False,
    )
