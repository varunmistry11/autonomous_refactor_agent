from __future__ import annotations

import asyncio
import json
import os
import pathlib
import re
from typing import Optional

import structlog
from langchain_core.messages import HumanMessage, SystemMessage
from langchain_google_genai import ChatGoogleGenerativeAI

from core.models.candidate import SmellCandidate, SmellType
from core.models.code_graph import CodeGraph

log = structlog.get_logger(__name__)

_PROMPT_PATH = pathlib.Path(__file__).parent.parent.parent / "prompts" / "smell_classifier.txt"
_prompt_cache: str | None = None

# Maps LLM response keys to SmellType enum values.
# Keys not in this map (shotgun_surgery, divergent_change, data_class) are logged but not added
# to smell_types — they will be added to the enum in Phase 4.
_SMELL_NAME_MAP: dict[str, SmellType] = {
    "god_class":         SmellType.GOD_CLASS,
    "long_method":       SmellType.LONG_METHOD,
    "feature_envy":      SmellType.FEATURE_ENVY,
    "shotgun_surgery":   SmellType.SHOTGUN_SURGERY,
    "divergent_change":  SmellType.DIVERGENT_CHANGE,
    "data_class":        SmellType.DATA_CLASS,
}


def classify_candidates(
    candidates: list[SmellCandidate],
    code_graph: CodeGraph,
    api_key: str | None = None,
    model: str = "gemini-2.0-flash",
    max_concurrency: int = 5,
) -> list[SmellCandidate]:
    """Populate l2_confidence on each candidate via Gemini Flash. Returns the same list."""
    if not candidates:
        return candidates

    resolved_key = api_key or os.environ.get("GEMINI_API_KEY")
    if not resolved_key:
        raise ValueError(
            "GEMINI_API_KEY not set. Set it as an environment variable or pass api_key= explicitly."
        )

    # Skip candidates that have already been classified (idempotent)
    to_classify = [c for c in candidates if not c.l2_skipped and c.l2_confidence == 0.0]
    if not to_classify:
        return candidates

    log.info("l2_classifying", total=len(to_classify), model=model)

    llm = ChatGoogleGenerativeAI(
        model=model,
        google_api_key=resolved_key,
        temperature=0,
    )
    prompt_text = _load_prompt()

    asyncio.run(
        _classify_batch_async(to_classify, code_graph, llm, prompt_text, max_concurrency)
    )

    skipped = sum(1 for c in to_classify if c.l2_skipped)
    classified = len(to_classify) - skipped
    log.info("l2_classification_complete", classified=classified, skipped=skipped)

    return candidates


async def _classify_batch_async(
    candidates: list[SmellCandidate],
    code_graph: CodeGraph,
    llm: ChatGoogleGenerativeAI,
    prompt_text: str,
    max_concurrency: int,
) -> None:
    semaphore = asyncio.Semaphore(max_concurrency)

    async def bounded(candidate: SmellCandidate) -> SmellCandidate:
        async with semaphore:
            context = _build_context(candidate, code_graph)
            return await _classify_one(candidate, context, llm, prompt_text)

    await asyncio.gather(*[bounded(c) for c in candidates])


async def _classify_one(
    candidate: SmellCandidate,
    context: dict,
    llm: ChatGoogleGenerativeAI,
    prompt_text: str,
) -> SmellCandidate:
    user_msg = json.dumps(context, indent=2)

    for attempt in range(2):
        try:
            response = await llm.ainvoke([
                SystemMessage(content=prompt_text),
                HumanMessage(content=user_msg),
            ])
            result = _parse_json_response(response.content)
            _apply_result(candidate, result)
            log.debug(
                "l2_classified",
                unit_id=candidate.unit_id,
                confidence=candidate.l2_confidence,
            )
            return candidate
        except (json.JSONDecodeError, KeyError, ValueError, TypeError) as e:
            log.warning(
                "l2_parse_error",
                unit_id=candidate.unit_id,
                attempt=attempt + 1,
                error=str(e),
            )
            if attempt == 1:
                candidate.l2_skipped = True
                log.warning("l2_skipped", unit_id=candidate.unit_id)

    return candidate


def _apply_result(candidate: SmellCandidate, result: dict) -> None:
    """Write classification result into the candidate in-place."""
    candidate.l2_confidence = max(0.0, min(1.0, float(result.get("confidence", 0.0))))

    for smell_name, flagged in result.items():
        if smell_name not in _SMELL_NAME_MAP:
            continue
        stype = _SMELL_NAME_MAP[smell_name]
        if flagged and stype not in candidate.smell_types:
            candidate.smell_types.append(stype)


def _parse_json_response(text: str) -> dict:
    """Extract and parse JSON from the LLM response, handling markdown code fences."""
    # Try direct parse first
    stripped = text.strip()
    try:
        return json.loads(stripped)
    except json.JSONDecodeError:
        pass

    # Extract JSON object from markdown fence or surrounding text
    match = re.search(r"\{.*?\}", stripped, re.DOTALL)
    if match:
        return json.loads(match.group(0))

    raise json.JSONDecodeError("No JSON object found in response", stripped, 0)


def _build_context(candidate: SmellCandidate, code_graph: CodeGraph) -> dict:
    unit = code_graph.nodes.get(candidate.unit_id)
    source = _truncate_source(unit.source if unit else "")
    metrics = code_graph.metrics.get(candidate.unit_id, {})

    # Top-5 callers by name — intentionally just IDs, not their source
    callers = [
        e.caller_id
        for e in code_graph.call_edges
        if e.callee_id == candidate.unit_id
    ][:5]

    return {
        "unit_id": candidate.unit_id,
        "source": source,
        "metrics": {k: round(v, 1) for k, v in metrics.items()},
        "callers": callers,
        "triggered_rules": {k: round(v, 1) for k, v in candidate.triggered_rules.items()},
    }


def _truncate_source(source: str, max_lines: int = 150) -> str:
    """Keep first 50 + method signatures from the middle + last 50 lines."""
    lines = source.splitlines()
    if len(lines) <= max_lines:
        return source

    head = lines[:50]
    tail = lines[-50:]
    middle = lines[50:-50]

    # Extract lines that look like method/field signatures from the middle section
    sig_keywords = ("public ", "private ", "protected ", "void ", "static ", "abstract ")
    middle_sigs = [
        line.strip()
        for line in middle
        if any(kw in line for kw in sig_keywords) and line.strip()
    ][:50]

    parts = head + ["// ... (truncated — method signatures only) ..."] + middle_sigs + ["// ..."] + tail
    return "\n".join(parts)


def _load_prompt() -> str:
    global _prompt_cache
    if _prompt_cache is None:
        if not _PROMPT_PATH.exists():
            raise FileNotFoundError(
                f"Smell classifier prompt not found at {_PROMPT_PATH}. "
                "Ensure the prompts/ directory exists at the project root."
            )
        _prompt_cache = _PROMPT_PATH.read_text(encoding="utf-8")
    return _prompt_cache
