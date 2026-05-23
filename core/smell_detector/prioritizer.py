from __future__ import annotations

import math

from core.models.candidate import SmellCandidate
from core.models.code_graph import CodeGraph


def prioritize(
    candidates: list[SmellCandidate], code_graph: CodeGraph
) -> list[SmellCandidate]:
    for candidate in candidates:
        candidate.priority = _priority_score(candidate)
    return sorted(candidates, key=lambda c: c.priority, reverse=True)


def _priority_score(candidate: SmellCandidate) -> float:
    severity = (
        candidate.l1_score * 0.4
        + candidate.l2_confidence * 0.4
        + candidate.l3_flag * 0.2
    )
    risk = math.log(1 + candidate.caller_count) * (1 - candidate.coverage)
    value = _expected_complexity_reduction(candidate)
    return severity * value / (1 + risk)


def _expected_complexity_reduction(candidate: SmellCandidate) -> float:
    """Heuristic estimate of how much complexity this refactoring would eliminate."""
    base = 1.0
    loc = candidate.triggered_rules.get("loc", 0.0)
    cc = candidate.triggered_rules.get("cyclomatic_complexity", 0.0)
    method_count = candidate.triggered_rules.get("method_count", 0.0)

    if loc > 0:
        base *= min(loc / 100.0, 3.0)
    if cc > 0:
        base *= min(cc / 5.0, 3.0)
    if method_count > 0:
        base *= min(method_count / 10.0, 3.0)

    return max(base, 0.1)
