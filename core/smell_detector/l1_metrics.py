from __future__ import annotations

from core.models.candidate import SmellCandidate, SmellType
from core.models.code_graph import CodeGraph

THRESHOLDS: dict[str, dict[str, float]] = {
    "god_class": {
        "method_count": 20.0,
        "loc": 300.0,
        "cbo": 10.0,
    },
    "long_method": {
        "loc": 50.0,
        "cyclomatic_complexity": 10.0,
        "parameter_count": 5.0,
    },
    "feature_envy": {
        "foreign_access_ratio": 0.5,
    },
    "data_clumps": {
        "min_occurrences": 3.0,
    },
}


def detect_l1(
    code_graph: CodeGraph,
    _thresholds: dict | None = None,
) -> list[SmellCandidate]:
    if _thresholds is None:
        from core.config import get_config
        c = get_config().l1
        _thresholds = {
            "god_class": {
                "method_count": c.god_class_method_count,
                "loc": c.god_class_loc,
                "cbo": c.god_class_cbo,
            },
            "long_method": {
                "loc": c.long_method_loc,
                "cyclomatic_complexity": c.long_method_cc,
                "parameter_count": c.long_method_params,
            },
            "feature_envy": {
                "foreign_access_ratio": c.feature_envy_ratio,
            },
            "data_clumps": {
                "min_occurrences": 3.0,
            },
        }

    candidates: list[SmellCandidate] = []

    for unit_id, unit in code_graph.nodes.items():
        metrics = code_graph.metrics.get(unit_id, {})
        triggered: dict[str, float] = {}
        smell_types: list[SmellType] = []

        if unit.kind == "class":
            t = _thresholds["god_class"]
            method_count = metrics.get("method_count", 0.0)
            # Prefer PMD-reported LOC; fall back to line range from parser
            loc = metrics.get("loc", float(unit.loc))
            cbo = metrics.get("cbo", 0.0)

            if method_count >= t["method_count"]:
                triggered["method_count"] = method_count
            if loc >= t["loc"]:
                triggered["loc"] = loc
            if cbo >= t["cbo"]:
                triggered["cbo"] = cbo

            if triggered:
                smell_types.append(SmellType.GOD_CLASS)

        elif unit.kind == "method":
            t = _thresholds["long_method"]
            loc = metrics.get("loc", float(unit.loc))
            cc = metrics.get("cyclomatic_complexity", 0.0)
            params = metrics.get("parameter_count", 0.0)

            if loc >= t["loc"]:
                triggered["loc"] = loc
            if cc >= t["cyclomatic_complexity"]:
                triggered["cyclomatic_complexity"] = cc
            if params >= t["parameter_count"]:
                triggered["parameter_count"] = params

            if triggered:
                smell_types.append(SmellType.LONG_METHOD)

            # Feature envy: method calls more foreign code than its own class's code
            fe_ratio = _thresholds["feature_envy"]["foreign_access_ratio"]
            own_class = unit_id.rsplit("#", 1)[0] if "#" in unit_id else unit_id
            all_callees = [e for e in code_graph.call_edges if e.caller_id == unit_id]
            foreign_callees = [
                e for e in all_callees
                if not e.callee_id.startswith(own_class + "#")
                and not e.callee_id.startswith(own_class + ".")
            ]
            if all_callees:
                ratio = len(foreign_callees) / len(all_callees)
                if ratio >= fe_ratio:
                    triggered["foreign_access_ratio"] = ratio
                    if SmellType.FEATURE_ENVY not in smell_types:
                        smell_types.append(SmellType.FEATURE_ENVY)

        if not smell_types:
            continue

        l1_score = _compute_l1_score(triggered, _thresholds)
        coverage = code_graph.coverage.get(unit_id, 0.0)

        candidates.append(
            SmellCandidate(
                unit_id=unit_id,
                file_path=unit.file_path,
                smell_types=smell_types,
                triggered_rules=triggered,
                l1_score=l1_score,
                caller_count=unit.caller_count,
                coverage=coverage,
            )
        )

    return candidates


def _compute_l1_score(triggered: dict[str, float], thresholds: dict) -> float:
    """0.0–1.0. Higher = more rules triggered and further above threshold."""
    if not triggered:
        return 0.0

    scores: list[float] = []
    for rule, value in triggered.items():
        threshold = _get_threshold_for_rule(rule, thresholds)
        if threshold and threshold > 0:
            # Score is 0.5 at threshold, scaling up to 1.0 as value doubles the threshold
            excess = min((value - threshold) / threshold, 1.0)
            scores.append(0.5 + 0.5 * excess)
        else:
            scores.append(0.5)

    return sum(scores) / len(scores)


def _get_threshold_for_rule(rule: str, thresholds: dict) -> float | None:
    for smell_thresholds in thresholds.values():
        if rule in smell_thresholds:
            return smell_thresholds[rule]
    return None
