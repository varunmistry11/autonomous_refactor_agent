from __future__ import annotations

import os

import structlog

from core.planner.react_planner import plan as react_plan
from core.planner.risk_scorer import compute_risk_tier
from core.state import AgentState

log = structlog.get_logger(__name__)


def plan(state: AgentState) -> dict:
    candidate = state.get("current_candidate")
    if candidate is None:
        log.info("plan_skipped_no_candidate")
        return {"transformation_plan": None, "risk_tier": None}

    api_key = os.environ.get("GEMINI_API_KEY", "")
    if not api_key:
        log.warning("plan_skipped_no_api_key")
        return {"transformation_plan": None, "risk_tier": None}

    graph = state["code_graph"]
    log.info("planning", unit_id=candidate.unit_id)

    transformation_plan = react_plan(candidate, graph, api_key=api_key)

    if transformation_plan is None:
        log.info("plan_could_not_be_produced", unit_id=candidate.unit_id)
        return {"transformation_plan": None, "risk_tier": None}

    risk_tier = compute_risk_tier(transformation_plan, graph)
    transformation_plan.risk_tier = risk_tier

    log.info("plan_complete", unit_id=candidate.unit_id, risk_tier=risk_tier.value)
    return {"transformation_plan": transformation_plan, "risk_tier": risk_tier}
