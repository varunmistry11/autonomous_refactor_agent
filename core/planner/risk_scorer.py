from __future__ import annotations

from core.models.code_graph import CodeGraph
from core.models.plan import Plan, Tier


def compute_risk_tier(plan: Plan, graph: CodeGraph, _config=None) -> Tier:
    from core.config import get_config
    tiers = (_config or get_config()).tiers

    files = len(plan.affected_files)
    coverage = min(
        (graph.coverage.get(u, 0.0) for u in plan.affected_units),
        default=0.0,
    )
    max_callers = max(
        (graph.nodes[u].caller_count for u in plan.affected_units if u in graph.nodes),
        default=0,
    )
    changes_public_api = any(step.changes_public_api for step in plan.steps)

    if (
        files <= tiers.green_max_files
        and coverage >= tiers.green_min_coverage
        and max_callers <= tiers.green_max_callers
        and not changes_public_api
    ):
        return Tier.GREEN
    if (
        files <= tiers.yellow_max_files
        and coverage >= tiers.yellow_min_coverage
        and max_callers <= tiers.yellow_max_callers
    ):
        return Tier.YELLOW
    return Tier.RED
