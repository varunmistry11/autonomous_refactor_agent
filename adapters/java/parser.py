from __future__ import annotations

import json
import pathlib
import shutil
import subprocess

import structlog

from core.models.code_graph import CallEdge, CodeGraph, CodeUnit, InheritanceEdge

log = structlog.get_logger(__name__)

_JAR_PATH = (
    pathlib.Path(__file__).parent
    / "java_helper"
    / "target"
    / "java-helper-1.0.0-jar-with-dependencies.jar"
)


class JavaParser:
    def __init__(self, java_executable: str | None = None) -> None:
        self._java = java_executable or _find_java()

    def parse(self, repo_path: str) -> CodeGraph:
        if self._java is None:
            raise RuntimeError(
                "Java not found. Set JAVA_HOME or install Java 11+. "
                "Alternatively, set the JAVA_HOME env var to your JDK directory."
            )
        if not _JAR_PATH.exists():
            raise RuntimeError(
                f"Java helper JAR not found at {_JAR_PATH}. "
                "Build it first: cd adapters/java/java_helper && mvn package"
            )

        result = subprocess.run(
            [self._java, "-jar", str(_JAR_PATH), repo_path],
            capture_output=True,
            text=True,
            timeout=120,
        )
        if result.returncode != 0:
            raise RuntimeError(
                f"Java helper failed (exit {result.returncode}):\n{result.stderr[:1000]}"
            )

        if not result.stdout.strip():
            raise RuntimeError("Java helper produced no output. Check stderr for errors.")

        try:
            data = json.loads(result.stdout)
        except json.JSONDecodeError as e:
            raise RuntimeError(f"Java helper output is not valid JSON: {e}") from e

        return _build_graph(data)


def _find_java() -> str | None:
    import os

    # 1. Explicit JAVA_HOME env var
    java_home = os.environ.get("JAVA_HOME")
    if java_home:
        candidate = pathlib.Path(java_home) / "bin" / "java"
        if candidate.exists():
            return str(candidate)

    # 2. System PATH
    found = shutil.which("java")
    if found:
        return found

    # 3. Known VS Code extension location on this machine
    vscode_java = (
        pathlib.Path.home()
        / ".antigravity"
        / "extensions"
        / "redhat.java-1.54.0-linux-x64"
        / "jre"
        / "21.0.10-linux-x86_64"
        / "bin"
        / "java"
    )
    if vscode_java.exists():
        log.warning(
            "java_not_on_path",
            fallback=str(vscode_java),
            msg="Using Java from VS Code extension. Set JAVA_HOME to suppress this warning.",
        )
        return str(vscode_java)

    return None


def _build_graph(data: dict) -> CodeGraph:
    graph = CodeGraph()

    for cls in data.get("classes", []):
        unit = CodeUnit(
            id=cls["id"],
            kind="class",
            file_path=cls["file_path"],
            start_line=cls["start_line"],
            end_line=cls["end_line"],
            source=_read_source(cls["file_path"], cls["start_line"], cls["end_line"]),
            is_public=cls["is_public"],
        )
        graph.nodes[unit.id] = unit

    for mth in data.get("methods", []):
        unit = CodeUnit(
            id=mth["id"],
            kind="method",
            file_path=mth["file_path"],
            start_line=mth["start_line"],
            end_line=mth["end_line"],
            source=_read_source(mth["file_path"], mth["start_line"], mth["end_line"]),
            is_public=mth["is_public"],
        )
        graph.nodes[unit.id] = unit

    for edge in data.get("call_edges", []):
        graph.call_edges.append(
            CallEdge(
                caller_id=edge["caller_id"],
                callee_id=edge["callee_id"],
                call_site_line=edge["call_site_line"],
                resolved=edge.get("resolved", True),
            )
        )

    for edge in data.get("inheritance_edges", []):
        graph.inheritance_edges.append(
            InheritanceEdge(
                child_id=edge["child_id"],
                parent_id=edge["parent_id"],
                kind=edge["kind"],
            )
        )

    errors = data.get("parse_errors", [])
    if errors:
        log.warning("parse_errors", count=len(errors), first_five=errors[:5])

    graph.finalize()
    return graph


def _read_source(file_path: str, start: int, end: int) -> str:
    try:
        lines = pathlib.Path(file_path).read_text(encoding="utf-8").splitlines()
        return "\n".join(lines[start - 1 : end])
    except Exception:
        return ""
