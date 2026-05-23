from __future__ import annotations

from typing import Any, TypedDict

from core.models.candidate import SmellCandidate
from core.models.code_graph import CodeGraph
from core.models.diff import Diff
from core.models.plan import Plan, Tier
from core.models.results import TestResult


class AgentState(TypedDict, total=False):
    repo_path: str
    language: str
    code_graph: CodeGraph
    smell_candidates: list[SmellCandidate]
    current_candidate: SmellCandidate | None
    transformation_plan: Plan | None
    risk_tier: Tier | None
    pending_human_approval: bool
    workspace_diffs: list[Diff]
    test_results: TestResult | None
    failure_count: int
    candidate_index: int
    max_candidates: int
    session_log: list[dict[str, Any]]
    dry_run: bool
    use_l2: bool
    use_l3: bool
    skip_coverage: bool
    smell_filter: str | None
    approval_id: str | None
