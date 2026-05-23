from __future__ import annotations

import subprocess

import structlog

from adapters.base import get_adapter
from core.models.diff import Diff
from core.planner.catalog import load_catalog
from core.state import AgentState

log = structlog.get_logger(__name__)

_STEPWISE_OPS: set[str] = set()


def _get_stepwise_ops() -> set[str]:
    global _STEPWISE_OPS
    if not _STEPWISE_OPS:
        _STEPWISE_OPS = {spec.name for spec in load_catalog() if spec.stepwise}
    return _STEPWISE_OPS


def transform(state: AgentState) -> dict:
    language = state.get("language", "java")
    transformation_plan = state["transformation_plan"]
    repo_path = state["repo_path"]
    dry_run = state.get("dry_run", False)

    adapter = get_adapter(language)

    stepwise_ops = _get_stepwise_ops()
    first_op = transformation_plan.steps[0].operation if transformation_plan.steps else ""
    if first_op in stepwise_ops:
        return _stepwise_transform(state, transformation_plan, adapter, repo_path, dry_run)

    diffs: list[Diff] = []
    for step in transformation_plan.steps:
        step.parameters["repo_path"] = repo_path
        if dry_run:
            step.parameters["dry_run"] = True
        log.info("applying_transformation", operation=step.operation,
                 target=step.target_unit_id, dry_run=dry_run)
        diff = adapter.apply_transformation(step)
        diffs.append(diff)

    log.info("transform_complete", steps=len(diffs),
             total_hunks=sum(len(d.hunks) for d in diffs))
    return {"workspace_diffs": diffs}


def _stepwise_transform(state, plan, adapter, repo_path, dry_run) -> dict:
    all_diffs: list[Diff] = []

    for step in plan.steps:
        step.parameters["repo_path"] = repo_path
        if dry_run:
            step.parameters["dry_run"] = True

        log.info("stepwise_applying", operation=step.operation, target=step.target_unit_id)
        diff = adapter.apply_transformation(step)
        all_diffs.append(diff)

        test_result = adapter.run_tests(repo_path)
        if not test_result.success:
            if diff.file_path:
                subprocess.run(
                    ["git", "-C", repo_path, "checkout", "--", diff.file_path],
                    check=False,
                )
            log.warning("stepwise_step_failed", step=step.operation)
            return {
                "workspace_diffs": all_diffs[:-1],
                "test_results": test_result,
                "failure_count": state.get("failure_count", 0) + 1,
            }

    log.info("stepwise_complete", steps=len(all_diffs),
             total_hunks=sum(len(d.hunks) for d in all_diffs))
    return {"workspace_diffs": all_diffs}
