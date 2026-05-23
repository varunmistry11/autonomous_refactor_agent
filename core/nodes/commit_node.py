from __future__ import annotations

import time

import git
import structlog

from core.state import AgentState

log = structlog.get_logger(__name__)


def commit(state: AgentState) -> dict:
    if state.get("dry_run", False):
        log.info("dry_run_no_commit")
        return {}

    transformation_plan = state.get("transformation_plan")
    candidate = state.get("current_candidate")
    repo_path = state["repo_path"]

    if transformation_plan is None or candidate is None:
        log.info("commit_skipped_no_plan")
        return {}

    smell_name = candidate.smell_types[0].value if candidate.smell_types else "refactor"
    branch = f"refactor/agent/{smell_name}/{int(time.time())}"

    repo = git.Repo(repo_path)
    repo.git.checkout("-b", branch)

    # Stage all changed files from the plan
    if transformation_plan.affected_files:
        repo.git.add(transformation_plan.affected_files)
    else:
        repo.git.add("-u")

    commit_msg = f"refactor: {smell_name} from {candidate.unit_id}\n\n{transformation_plan.rationale}"
    repo.git.commit("-m", commit_msg)

    log.info("committed", branch=branch, unit_id=candidate.unit_id)

    session_log = state.get("session_log", [])
    session_log = session_log + [{
        "branch": branch,
        "unit_id": candidate.unit_id,
        "plan": transformation_plan.rationale,
    }]

    return {"session_log": session_log}
