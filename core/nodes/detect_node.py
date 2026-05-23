from __future__ import annotations

import os

import structlog

from core.models.candidate import SmellType
from core.smell_detector.l1_metrics import detect_l1
from core.smell_detector.prioritizer import prioritize
from core.state import AgentState

log = structlog.get_logger(__name__)


def detect_smells(state: AgentState) -> dict:
    graph = state["code_graph"]

    candidates = detect_l1(graph)
    log.info("l1_detection_complete", candidates=len(candidates))

    api_key = os.environ.get("GEMINI_API_KEY")

    if state.get("use_l2", False):
        if api_key:
            from core.smell_detector.l2_classifier import classify_candidates
            candidates = classify_candidates(candidates, graph, api_key=api_key)
        else:
            log.warning("l2_skipped_no_api_key")

    if state.get("use_l3", False) and api_key:
        from core.smell_detector.l3_intent import classify_intent
        repo_path = state.get("repo_path", "")
        for c in candidates:
            c.l3_flag = classify_intent(c, graph, api_key=api_key, repo_path=repo_path)
        log.info("l3_classification_complete")

    ranked = prioritize(candidates, graph)

    # Apply smell filter if specified
    smell_filter = state.get("smell_filter")
    if smell_filter:
        try:
            target = SmellType(smell_filter)
            ranked = [c for c in ranked if target in c.smell_types]
        except ValueError:
            log.warning("unknown_smell_filter", smell_filter=smell_filter)

    current = ranked[0] if ranked else None
    log.info("detect_complete", total_ranked=len(ranked), current=current.unit_id if current else None)

    return {"smell_candidates": ranked, "current_candidate": current, "candidate_index": 0}
