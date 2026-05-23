from __future__ import annotations

import structlog

from adapters.base import get_adapter
from core.state import AgentState

log = structlog.get_logger(__name__)


def ingest(state: AgentState) -> dict:
    language = state.get("language", "java")
    repo_path = state["repo_path"]

    adapter = get_adapter(language)
    graph = adapter.parse_repo(repo_path)
    metrics = adapter.compute_metrics(graph)
    graph.metrics.update(metrics)

    if not state.get("skip_coverage", False):
        coverage = adapter.get_coverage(repo_path)
        graph.coverage.update(coverage)
        log.info("coverage_loaded", units=len(coverage))

    return {"code_graph": graph}
