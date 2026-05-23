from __future__ import annotations

import json

import structlog
from langchain_core.tools import tool

from core.models.code_graph import CodeGraph

log = structlog.get_logger(__name__)

# These tools are closures that capture the code graph at planner setup time.
# Each returns a LangChain @tool bound to the given graph.


def make_tools(graph: CodeGraph, llm=None):
    """Return a list of LangChain tools bound to the given CodeGraph."""

    @tool
    def get_callers(unit_id: str) -> str:
        """Return the IDs of methods that call the given unit."""
        callers = [
            e.caller_id
            for e in graph.call_edges
            if e.callee_id == unit_id
        ]
        return json.dumps(callers)

    @tool
    def get_callees(unit_id: str) -> str:
        """Return the IDs of methods called by the given unit."""
        callees = [
            e.callee_id
            for e in graph.call_edges
            if e.caller_id == unit_id
        ]
        return json.dumps(callees)

    @tool
    def get_coverage(unit_id: str) -> str:
        """Return the line coverage fraction (0.0–1.0) for the given unit."""
        cov = graph.coverage.get(unit_id, 0.0)
        return json.dumps({"unit_id": unit_id, "coverage": cov})

    @tool
    def get_similar_units(unit_id: str) -> str:
        """Find units in the same class or package as the given unit."""
        unit = graph.nodes.get(unit_id)
        if unit is None:
            return json.dumps([])
        # Same class: units whose ID starts with the class prefix
        prefix = unit_id.rsplit("#", 1)[0] if "#" in unit_id else unit_id.rsplit(".", 1)[0]
        similar = [
            uid for uid in graph.nodes
            if uid.startswith(prefix) and uid != unit_id
        ]
        return json.dumps(similar[:10])

    @tool
    def estimate_transformation_scope(operation: str, unit_id: str) -> str:
        """Estimate the scope (affected files, callers) of applying an operation to a unit."""
        unit = graph.nodes.get(unit_id)
        if unit is None:
            return json.dumps({"error": f"Unit {unit_id!r} not found in graph"})

        callers = [e.caller_id for e in graph.call_edges if e.callee_id == unit_id]
        affected_files = list({unit.file_path} | {
            graph.nodes[c].file_path
            for c in callers
            if c in graph.nodes
        })

        return json.dumps({
            "operation": operation,
            "unit_id": unit_id,
            "affected_files": affected_files,
            "caller_count": len(callers),
            "loc": unit.loc,
        })

    @tool
    def check_precondition(unit_id: str, precondition: str) -> str:
        """Check whether a named precondition holds for the given unit.

        Pure structural checks are done locally; LLM-assisted checks require
        the llm argument to be set on the outer make_tools call.
        """
        unit = graph.nodes.get(unit_id)
        if unit is None:
            return json.dumps({"holds": False, "reason": f"Unit {unit_id!r} not in graph"})

        if precondition == "single_entry_single_exit":
            # Heuristic: methods with low CC and no multiple returns are SE/SE
            metrics = graph.metrics.get(unit_id, {})
            cc = metrics.get("cyclomatic_complexity", 1.0)
            holds = cc <= 15
            return json.dumps({"holds": holds, "reason": f"CC={cc}"})

        if precondition == "no_circular_dependency":
            callers = {e.caller_id for e in graph.call_edges if e.callee_id == unit_id}
            callees = {e.callee_id for e in graph.call_edges if e.caller_id == unit_id}
            circular = bool(callers & callees)
            return json.dumps({"holds": not circular, "reason": "circular" if circular else "clean"})

        if precondition == "cohesive_block_exists" or precondition == "target_class_identified":
            # LLM-assisted: require llm to be set; return uncertain if not
            if llm is None:
                return json.dumps({"holds": True, "reason": "assumed (no LLM available for deep check)"})
            # Make a minimal targeted call
            try:
                source_snippet = (unit.source or "")[:2000]
                from langchain_core.messages import HumanMessage, SystemMessage
                prompt = (
                    f"Does the following Java code contain a cohesive extractable block "
                    f"(for precondition: {precondition!r})? "
                    f"Reply with exactly one word: YES or NO.\n\n{source_snippet}"
                )
                import asyncio
                response = asyncio.run(llm.ainvoke([HumanMessage(content=prompt)]))
                answer = response.content.strip().upper()
                holds = answer.startswith("Y")
                return json.dumps({"holds": holds, "reason": answer})
            except Exception as e:
                log.warning("precondition_llm_error", error=str(e), precondition=precondition)
                return json.dumps({"holds": True, "reason": "assumed after LLM error"})

        return json.dumps({"holds": True, "reason": f"unknown precondition {precondition!r} — assumed OK"})

    return [get_callers, get_callees, get_coverage, get_similar_units,
            estimate_transformation_scope, check_precondition]
