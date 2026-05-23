from __future__ import annotations

import structlog

from core.models.plan import Tier
from core.state import AgentState

log = structlog.get_logger(__name__)


def route_risk(state: AgentState) -> str:
    """Conditional edge function — returns the name of the next node."""
    transformation_plan = state.get("transformation_plan")
    if transformation_plan is None:
        return "end"

    tier = state.get("risk_tier")
    if tier == Tier.GREEN:
        log.info("routing_green_auto_apply")
        return "transform"

    if tier == Tier.YELLOW:
        # Phase 3 stub: log and skip
        log.info("routing_yellow_pending_approval", unit_id=transformation_plan.candidate_id)
        return "await_approval"

    # RED — report only, no auto-apply
    log.info("routing_red_skip", unit_id=transformation_plan.candidate_id)
    return "end"
