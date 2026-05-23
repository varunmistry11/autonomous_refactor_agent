from __future__ import annotations

import json
import pathlib
import re

import structlog
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_google_genai import ChatGoogleGenerativeAI

from core.models.candidate import SmellCandidate
from core.models.code_graph import CodeGraph
from core.models.plan import Plan, PlanStep, Tier
from core.planner.tools import make_tools

log = structlog.get_logger(__name__)

_PROMPT_PATH = pathlib.Path(__file__).parent.parent.parent / "prompts" / "planner_system.txt"
_prompt_cache: str | None = None

def plan(
    candidate: SmellCandidate,
    code_graph: CodeGraph,
    api_key: str,
    model: str = "gemini-2.5-pro",
) -> Plan | None:
    """Run the ReAct planner. Returns a Plan on success, None if CANNOT_PLAN_SAFELY."""
    from core.config import get_config
    max_iterations = get_config().planner_max_iterations

    system_prompt = _load_prompt()
    llm = ChatGoogleGenerativeAI(
        model=model,
        google_api_key=api_key,
        temperature=0,
    )

    tools = make_tools(code_graph, llm=llm)
    llm_with_tools = llm.bind_tools(tools)
    tool_map = {t.name: t for t in tools}

    initial_content = _build_initial_message(candidate, code_graph)
    messages: list = [
        SystemMessage(content=system_prompt),
        HumanMessage(content=initial_content),
    ]

    log.info("react_planner_start", unit_id=candidate.unit_id, model=model)

    for iteration in range(max_iterations):
        response = llm_with_tools.invoke(messages)
        messages.append(response)

        # Check if the LLM produced a final JSON answer (no tool calls)
        if not _has_tool_calls(response):
            result = _extract_plan_json(response.content)
            if result is not None:
                return _parse_plan(result, candidate)
            log.warning("react_planner_no_parseable_json", iteration=iteration, content=response.content[:200])
            return None

        # Execute tool calls and append results
        for tool_call in response.tool_calls:
            tool_name = tool_call["name"]
            tool_args = tool_call["args"]
            tool_id = tool_call["id"]

            if tool_name not in tool_map:
                tool_result = json.dumps({"error": f"Unknown tool: {tool_name!r}"})
            else:
                try:
                    tool_result = tool_map[tool_name].invoke(tool_args)
                except Exception as e:
                    tool_result = json.dumps({"error": str(e)})

            messages.append(ToolMessage(content=str(tool_result), tool_call_id=tool_id))
            log.debug("tool_called", tool=tool_name, iteration=iteration)

    log.warning("react_planner_max_iterations", unit_id=candidate.unit_id)
    return None


def _has_tool_calls(response) -> bool:
    return bool(getattr(response, "tool_calls", None))


def _extract_plan_json(text: str) -> dict | None:
    stripped = text.strip()
    try:
        return json.loads(stripped)
    except json.JSONDecodeError:
        pass
    match = re.search(r"\{.*\}", stripped, re.DOTALL)
    if match:
        try:
            return json.loads(match.group(0))
        except json.JSONDecodeError:
            pass
    return None


def _parse_plan(result: dict, candidate: SmellCandidate) -> Plan | None:
    action = result.get("action")
    if action == "CANNOT_PLAN_SAFELY":
        log.info("planner_cannot_plan", reason=result.get("reason", ""))
        return None

    if action != "PLAN":
        log.warning("planner_unknown_action", action=action)
        return None

    raw_steps = result.get("steps", [])
    steps = []
    for s in raw_steps:
        steps.append(PlanStep(
            operation=s.get("operation", "ExtractMethod"),
            target_unit_id=s.get("target_unit_id", candidate.unit_id),
            parameters=s.get("parameters", {}),
            changes_public_api=s.get("changes_public_api", False),
        ))

    return Plan(
        candidate_id=result.get("candidate_id", candidate.unit_id),
        steps=steps,
        affected_files=result.get("affected_files", []),
        affected_units=result.get("affected_units", [candidate.unit_id]),
        risk_tier=Tier.RED,  # will be updated by risk_scorer
        rationale=result.get("rationale", ""),
    )


def _build_initial_message(candidate: SmellCandidate, code_graph: CodeGraph) -> str:
    unit = code_graph.nodes.get(candidate.unit_id)
    source_snippet = ""
    if unit and unit.source:
        lines = unit.source.splitlines()
        source_snippet = "\n".join(lines[:80])

    metrics = code_graph.metrics.get(candidate.unit_id, {})

    context = {
        "unit_id": candidate.unit_id,
        "smell_types": [s.value for s in candidate.smell_types],
        "triggered_rules": {k: round(v, 1) for k, v in candidate.triggered_rules.items()},
        "metrics": {k: round(v, 1) for k, v in metrics.items()},
        "l1_score": round(candidate.l1_score, 3),
        "source_preview": source_snippet,
    }
    return json.dumps(context, indent=2)


def _load_prompt() -> str:
    global _prompt_cache
    if _prompt_cache is None:
        if not _PROMPT_PATH.exists():
            raise FileNotFoundError(
                f"Planner system prompt not found at {_PROMPT_PATH}."
            )
        _prompt_cache = _PROMPT_PATH.read_text(encoding="utf-8")
    return _prompt_cache
