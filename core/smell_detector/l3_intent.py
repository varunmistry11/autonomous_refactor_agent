from __future__ import annotations

import json
import pathlib
import re
import subprocess

import structlog
from langchain_core.messages import HumanMessage, SystemMessage
from langchain_google_genai import ChatGoogleGenerativeAI

from core.models.candidate import SmellCandidate
from core.models.code_graph import CodeGraph

log = structlog.get_logger(__name__)

_PROMPT_PATH = pathlib.Path(__file__).parent.parent.parent / "prompts" / "l3_intent.txt"
_prompt_cache: str | None = None


def classify_intent(
    candidate: SmellCandidate,
    code_graph: CodeGraph,
    api_key: str,
    repo_path: str | None = None,
    model: str = "gemini-2.0-flash",
) -> float:
    """Analyze git commit history to assess if complexity is accidental.

    Returns l3_flag 0.0–1.0 (high = strong signal of accidental complexity).
    Returns 0.0 when git history is unavailable.
    """
    unit = code_graph.nodes.get(candidate.unit_id)
    if unit is None:
        return 0.0

    file_path = unit.file_path
    root = _find_git_root(repo_path or file_path)
    if root is None:
        log.debug("l3_no_git_root", unit_id=candidate.unit_id)
        return 0.0

    commit_messages = _get_commit_messages(root, file_path)
    if not commit_messages:
        log.debug("l3_no_history", unit_id=candidate.unit_id)
        return 0.0

    prompt_text = _load_prompt()
    context = {
        "unit_id": candidate.unit_id,
        "file_path": file_path,
        "commit_messages": commit_messages,
        "commit_count": len(commit_messages),
    }

    try:
        llm = ChatGoogleGenerativeAI(
            model=model,
            google_api_key=api_key,
            temperature=0,
        )
        import asyncio
        response = asyncio.run(llm.ainvoke([
            SystemMessage(content=prompt_text),
            HumanMessage(content=json.dumps(context, indent=2)),
        ]))
        result = _parse_l3_response(response.content)
        flag = max(0.0, min(1.0, float(result.get("l3_flag", 0.0))))
        log.debug("l3_classified", unit_id=candidate.unit_id, l3_flag=flag)
        return flag
    except Exception as e:
        log.warning("l3_classification_error", unit_id=candidate.unit_id, error=str(e))
        return 0.0


def _find_git_root(start_path: str) -> str | None:
    """Walk up from start_path to find a directory containing .git/."""
    current = pathlib.Path(start_path)
    if current.is_file():
        current = current.parent
    for _ in range(15):
        if (current / ".git").exists():
            return str(current)
        parent = current.parent
        if parent == current:
            break
        current = parent
    return None


def _get_commit_messages(repo_root: str, file_path: str, max_count: int = 30) -> list[str]:
    try:
        result = subprocess.run(
            [
                "git", "-C", repo_root,
                "log", "--oneline", "--follow",
                f"--max-count={max_count}",
                "--", file_path,
            ],
            capture_output=True,
            text=True,
            timeout=10,
        )
        if result.returncode != 0:
            return []
        lines = [line.strip() for line in result.stdout.splitlines() if line.strip()]
        # Strip the short hash prefix, keep just the message
        return [re.sub(r"^[0-9a-f]{7,}\s+", "", line) for line in lines]
    except Exception:
        return []


def _parse_l3_response(text: str) -> dict:
    stripped = text.strip()
    try:
        return json.loads(stripped)
    except json.JSONDecodeError:
        pass
    match = re.search(r"\{.*?\}", stripped, re.DOTALL)
    if match:
        try:
            return json.loads(match.group(0))
        except json.JSONDecodeError:
            pass
    return {"l3_flag": 0.0, "rationale": "parse error"}


def _load_prompt() -> str:
    global _prompt_cache
    if _prompt_cache is None:
        _prompt_cache = _PROMPT_PATH.read_text(encoding="utf-8")
    return _prompt_cache
