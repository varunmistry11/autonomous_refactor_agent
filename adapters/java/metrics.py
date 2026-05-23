from __future__ import annotations

import os
import pathlib
import re
import shutil
import subprocess
import tempfile
import xml.etree.ElementTree as ET

import structlog

from core.models.code_graph import CodeGraph, MetricsMap

log = structlog.get_logger(__name__)

_RULESET = pathlib.Path(__file__).parent / "pmd_ruleset.xml"

# PMD rule name → metric key used in MetricsMap
_RULE_TO_METRIC: dict[str, str] = {
    "CyclomaticComplexity": "cyclomatic_complexity",
    "ExcessiveClassLength": "loc",
    "ExcessiveMethodLength": "loc",
    "TooManyMethods": "method_count",
    "ExcessiveParameterList": "parameter_count",
    "CouplingBetweenObjects": "cbo",
}

# PMD 7 XML namespace
_PMD7_NS = "https://pmd.sourceforge.io/report/2.0.0"


class PmdRunner:
    def __init__(self) -> None:
        self._pmd_cmd = _find_pmd()

    def run(self, repo_path: str, code_graph: CodeGraph) -> MetricsMap:
        if self._pmd_cmd is None:
            log.warning(
                "pmd_not_found",
                msg="Returning empty metrics. Install PMD and set PMD_HOME, "
                "or add 'pmd' to your PATH.",
            )
            return {}

        src_dir = _find_source_root(repo_path)
        if not src_dir:
            log.warning("no_java_source_root", repo_path=repo_path)
            return {}

        with tempfile.NamedTemporaryFile(suffix=".xml", delete=False) as f:
            output_file = f.name

        try:
            cmd = [
                *self._pmd_cmd,
                "check",
                "--dir", src_dir,
                "--rulesets", str(_RULESET),
                "--format", "xml",
                "--report-file", output_file,
                "--no-fail-on-violation",
                "--no-fail-on-error",
            ]
            result = subprocess.run(
                cmd, capture_output=True, text=True, timeout=120
            )
            # PMD exits 4 on violations (expected), 1+ on errors
            if result.returncode > 4:
                log.error("pmd_failed", returncode=result.returncode, stderr=result.stderr[:500])
                return {}

            xml_path = pathlib.Path(output_file)
            if not xml_path.exists() or xml_path.stat().st_size == 0:
                log.warning("pmd_empty_output", src_dir=src_dir)
                return {}

            return _parse_pmd_xml(output_file, code_graph)
        finally:
            pathlib.Path(output_file).unlink(missing_ok=True)


def _find_pmd() -> list[str] | None:
    # 1. PMD_HOME or PMD_DIST_PATH env var
    pmd_home = os.environ.get("PMD_HOME") or os.environ.get("PMD_DIST_PATH")
    if pmd_home:
        pmd_bin = pathlib.Path(pmd_home) / "bin" / "pmd"
        if pmd_bin.exists():
            return [str(pmd_bin)]

    # 2. System PATH
    pmd = shutil.which("pmd")
    if pmd:
        return [pmd]

    return None


def _find_source_root(repo_path: str) -> str | None:
    candidates = [
        pathlib.Path(repo_path) / "src" / "main" / "java",
        pathlib.Path(repo_path) / "src",
        pathlib.Path(repo_path),
    ]
    for c in candidates:
        if c.exists() and any(c.rglob("*.java")):
            return str(c)
    return None


def _parse_pmd_xml(xml_path: str, code_graph: CodeGraph) -> MetricsMap:
    metrics: MetricsMap = {}

    try:
        tree = ET.parse(xml_path)
    except ET.ParseError as e:
        log.error("pmd_xml_parse_error", path=xml_path, error=str(e))
        return {}

    root = tree.getroot()

    # Try PMD 7 namespace first, fall back to no namespace (PMD 6)
    file_elements = root.findall(f"{{{_PMD7_NS}}}file")
    if not file_elements:
        file_elements = root.findall("file")

    for file_elem in file_elements:
        file_path = file_elem.get("name", "")

        violation_elements = list(file_elem)
        for v in violation_elements:
            tag = v.tag.split("}")[-1] if "}" in v.tag else v.tag
            if tag != "violation":
                continue

            rule = v.get("rule", "")
            metric_name = _RULE_TO_METRIC.get(rule)
            if not metric_name:
                continue

            class_name = v.get("class", "")
            method_name = v.get("method", "")
            value = _extract_numeric(v.text or "")
            if value is None:
                continue

            unit_id = _resolve_unit_id(code_graph, file_path, class_name, method_name)
            if unit_id:
                if unit_id not in metrics:
                    metrics[unit_id] = {}
                # Keep the max value if PMD reports multiple violations for the same metric
                existing = metrics[unit_id].get(metric_name, 0.0)
                metrics[unit_id][metric_name] = max(existing, value)

    return metrics


def _extract_numeric(text: str) -> float | None:
    m = re.search(r"(\d+(?:\.\d+)?)", text)
    return float(m.group(1)) if m else None


def _resolve_unit_id(
    graph: CodeGraph, file_path: str, class_name: str, method_name: str
) -> str | None:
    for unit in graph.nodes.values():
        if unit.file_path != file_path:
            continue
        if method_name and unit.kind == "method":
            # Match by method name prefix — PMD gives simple method name, not full signature
            unit_method = unit.id.split("#")[-1].split("(")[0] if "#" in unit.id else ""
            if unit_method == method_name:
                return unit.id
        elif not method_name and unit.kind == "class":
            # Match by simple class name suffix
            unit_class = unit.id.split(".")[-1]
            if unit_class == class_name:
                return unit.id
    return None
