from __future__ import annotations

import datetime
import uuid

import structlog
from langgraph.graph import END, StateGraph

from core.models.code_graph import CodeGraph
from core.models.plan import Plan, Tier
from core.nodes.commit_node import commit
from core.nodes.detect_node import detect_smells
from core.nodes.ingest_node import ingest
from core.nodes.plan_node import plan
from core.nodes.route_node import route_risk
from core.nodes.transform_node import transform
from core.nodes.verify_node import verify
from core.state import AgentState

log = structlog.get_logger(__name__)


def _await_approval(state: AgentState) -> dict:
    """Write a pending approval record to disk for YELLOW-tier plans."""
    from api.models import ApprovalRecord
    from api.store import save_record

    transformation_plan = state["transformation_plan"]
    candidate = state["current_candidate"]
    diffs = state.get("workspace_diffs", [])
    risk_tier = state.get("risk_tier")
    tier_str = risk_tier.value if hasattr(risk_tier, "value") else str(risk_tier)

    record_id = str(uuid.uuid4())
    record = ApprovalRecord(
        id=record_id,
        candidate_id=transformation_plan.candidate_id,
        smell_types=[s.value for s in candidate.smell_types],
        rationale=transformation_plan.rationale,
        risk_tier=tier_str,
        risk_breakdown=_build_risk_breakdown(transformation_plan, state.get("code_graph")),
        unified_diffs=[d.raw_unified for d in diffs if d.raw_unified],
        affected_files=transformation_plan.affected_files,
        steps=[{"operation": s.operation, "parameters": s.parameters}
               for s in transformation_plan.steps],
        created_at=datetime.datetime.utcnow().isoformat(),
        updated_at=datetime.datetime.utcnow().isoformat(),
    )
    save_record(record)
    log.info(
        "approval_pending",
        id=record_id,
        candidate=transformation_plan.candidate_id,
        msg=f"Approve with: refactor-agent approve {record_id}",
    )
    return {"pending_human_approval": True, "approval_id": record_id}


def _build_risk_breakdown(plan: Plan, graph: CodeGraph | None) -> dict[str, str]:
    """Explain which YELLOW thresholds were crossed."""
    from core.config import get_config
    tiers = get_config().tiers
    breakdown: dict[str, str] = {}
    files = len(plan.affected_files)
    if files > tiers.green_max_files:
        breakdown["files"] = f"{files} affected files (GREEN threshold: ≤{tiers.green_max_files})"

    if graph is not None:
        coverages = [graph.coverage.get(u, 0.0) for u in plan.affected_units]
        if coverages:
            min_cov = min(coverages)
            if min_cov < tiers.green_min_coverage:
                breakdown["coverage"] = (
                    f"min coverage {min_cov:.0%} "
                    f"(GREEN threshold: ≥{tiers.green_min_coverage:.0%})"
                )

        callers = [
            graph.nodes[u].caller_count
            for u in plan.affected_units
            if u in graph.nodes
        ]
        if callers:
            max_callers = max(callers)
            if max_callers > tiers.green_max_callers:
                breakdown["callers"] = (
                    f"max {max_callers} callers "
                    f"(GREEN threshold: ≤{tiers.green_max_callers})"
                )

    if any(s.changes_public_api for s in plan.steps):
        breakdown["public_api"] = "plan modifies public API"

    return breakdown


def _advance_candidate(state: AgentState) -> dict:
    """Increment candidate_index and load the next SmellCandidate."""
    candidates = state.get("smell_candidates", [])
    new_index = state.get("candidate_index", 0) + 1
    next_candidate = candidates[new_index] if new_index < len(candidates) else None
    log.info(
        "advance_candidate",
        candidate_index=new_index,
        total=len(candidates),
        next=next_candidate.unit_id if next_candidate else None,
    )
    return {
        "candidate_index": new_index,
        "current_candidate": next_candidate,
        "transformation_plan": None,
        "risk_tier": None,
        "workspace_diffs": [],
        "test_results": None,
        "failure_count": 0,
        "pending_human_approval": False,
        "approval_id": None,
    }


def _advance_or_end(state: AgentState) -> str:
    """Route to 'plan' if budget allows more candidates, else 'end'."""
    from core.config import get_config
    idx = state.get("candidate_index", 0)
    candidates = state.get("smell_candidates", [])
    max_c = state.get("max_candidates", get_config().max_candidates)
    return "plan" if idx < len(candidates) and idx < max_c else "end"


def _verify_outcome(state: AgentState) -> str:
    from core.config import get_config
    test_results = state.get("test_results")
    if test_results and test_results.success:
        return "commit"
    if state.get("failure_count", 0) < get_config().max_retries:
        return "retry"
    return "advance_candidate"


def build_graph() -> object:
    graph = StateGraph(AgentState)

    graph.add_node("ingest", ingest)
    graph.add_node("detect_smells", detect_smells)
    graph.add_node("plan", plan)
    graph.add_node("transform", transform)
    graph.add_node("verify", verify)
    graph.add_node("commit", commit)
    graph.add_node("await_approval", _await_approval)
    graph.add_node("advance_candidate", _advance_candidate)

    graph.set_entry_point("ingest")
    graph.add_edge("ingest", "detect_smells")
    graph.add_edge("detect_smells", "plan")

    graph.add_conditional_edges(
        "plan",
        route_risk,
        {
            "transform": "transform",
            "await_approval": "await_approval",
            "end": END,
        },
    )

    graph.add_edge("transform", "verify")

    graph.add_conditional_edges(
        "verify",
        _verify_outcome,
        {
            "commit": "commit",
            "retry": "plan",
            "advance_candidate": "advance_candidate",
        },
    )

    graph.add_edge("commit", "advance_candidate")
    graph.add_edge("await_approval", "advance_candidate")

    graph.add_conditional_edges(
        "advance_candidate",
        _advance_or_end,
        {
            "plan": "plan",
            "end": END,
        },
    )

    return graph.compile()
