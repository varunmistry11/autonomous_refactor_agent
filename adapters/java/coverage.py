from __future__ import annotations

import pathlib
import re
import xml.etree.ElementTree as ET

import structlog

from core.models.code_graph import CoverageMap

log = structlog.get_logger(__name__)


class JaCoCoParser:
    def parse(self, repo_path: str) -> CoverageMap:
        jacoco_xml = (
            pathlib.Path(repo_path) / "target" / "site" / "jacoco" / "jacoco.xml"
        )
        if not jacoco_xml.exists():
            log.warning(
                "jacoco_xml_not_found",
                path=str(jacoco_xml),
                msg="Run 'mvn test jacoco:report' to generate coverage data.",
            )
            return {}
        return _parse_jacoco(str(jacoco_xml))


def _parse_jacoco(xml_path: str) -> CoverageMap:
    coverage: CoverageMap = {}

    with open(xml_path, encoding="utf-8") as f:
        content = f.read()

    # Strip DOCTYPE declaration to avoid network DTD fetch attempt
    content = re.sub(r"<!DOCTYPE[^>]+>", "", content)

    try:
        root = ET.fromstring(content)
    except ET.ParseError as e:
        log.error("jacoco_xml_parse_error", path=xml_path, error=str(e))
        return {}

    for pkg in root.iter("package"):
        for cls in pkg.iter("class"):
            cls_name = cls.get("name", "").replace("/", ".")
            cls_cov = _instruction_coverage(cls)
            coverage[cls_name] = cls_cov

            for method in cls.iter("method"):
                method_name = method.get("name", "")
                # Skip static initializers and synthetic methods for coverage mapping
                if method_name.startswith("<"):
                    continue
                method_id = f"{cls_name}#{method_name}"
                method_cov = _instruction_coverage(method)
                coverage[method_id] = method_cov

    return coverage


def _instruction_coverage(elem: ET.Element) -> float:
    for child in elem:
        if child.tag == "counter" and child.get("type") == "INSTRUCTION":
            covered = int(child.get("covered", 0))
            missed = int(child.get("missed", 0))
            total = covered + missed
            return covered / total if total > 0 else 0.0
    return 0.0
