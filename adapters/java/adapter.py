from __future__ import annotations

import pathlib

import structlog

from adapters.base import LanguageAdapter, register_adapter
from adapters.java.coverage import JaCoCoParser
from adapters.java.metrics import PmdRunner
from adapters.java.openrewrite import OpenRewriteRunner
from adapters.java.parser import JavaParser
from adapters.java.test_runner import MavenTestRunner
from core.models.code_graph import CodeGraph, CoverageMap, MetricsMap
from core.models.diff import Diff
from core.models.plan import PlanStep
from core.models.results import StaticDelta, TestResult

log = structlog.get_logger(__name__)


class JavaAdapter(LanguageAdapter):
    def __init__(self) -> None:
        self._parser = JavaParser()
        self._pmd = PmdRunner()
        self._jacoco = JaCoCoParser()
        self._openrewrite = OpenRewriteRunner()
        self._test_runner = MavenTestRunner()

    def parse_repo(self, repo_path: str) -> CodeGraph:
        log.info("parsing_repo", repo_path=repo_path)
        graph = self._parser.parse(repo_path)
        log.info(
            "repo_parsed",
            classes=sum(1 for u in graph.nodes.values() if u.kind == "class"),
            methods=sum(1 for u in graph.nodes.values() if u.kind == "method"),
            call_edges=len(graph.call_edges),
        )
        return graph

    def compute_metrics(self, code_graph: CodeGraph) -> MetricsMap:
        repo_path = _derive_repo_path(code_graph)
        if repo_path is None:
            log.warning("cannot_derive_repo_path", msg="No nodes in CodeGraph — skipping PMD")
            return {}
        log.info("computing_metrics", repo_path=repo_path)
        return self._pmd.run(repo_path, code_graph)

    def get_coverage(self, repo_path: str) -> CoverageMap:
        log.info("loading_coverage", repo_path=repo_path)
        return self._jacoco.parse(repo_path)

    def apply_transformation(self, plan_step: PlanStep) -> Diff:
        if plan_step.operation == "ExtractMethod":
            repo_path = plan_step.parameters.get("repo_path", "")
            method_pattern = plan_step.parameters.get("method_pattern", "")
            extracted_method_name = plan_step.parameters.get("extracted_method_name", "")
            dry_run = plan_step.parameters.get("dry_run", False)
            return self._openrewrite.run_extract_method(
                repo_path=repo_path,
                method_pattern=method_pattern,
                extracted_method_name=extracted_method_name,
                dry_run=dry_run,
            )
        if plan_step.operation in ("MoveMethod", "ExtractClass"):
            repo_path = plan_step.parameters.get("repo_path", "")
            unified_diff = plan_step.parameters.get("llm_generated_patch", "")
            dry_run = plan_step.parameters.get("dry_run", False)
            return self._openrewrite.apply_llm_patch(
                repo_path=repo_path,
                unified_diff=unified_diff,
                dry_run=dry_run,
            )
        raise NotImplementedError(f"Unsupported operation: {plan_step.operation}")

    def run_tests(self, repo_path: str) -> TestResult:
        return self._test_runner.run(repo_path)

    def compute_static_delta(self, before: MetricsMap, after: MetricsMap) -> StaticDelta:
        all_units = set(before) | set(after)
        improved = True

        before_agg: dict[str, float] = {}
        after_agg: dict[str, float] = {}

        for uid in all_units:
            b = before.get(uid, {})
            a = after.get(uid, {})
            for metric in ("cyclomatic_complexity", "loc"):
                b_val = b.get(metric, 0.0)
                a_val = a.get(metric, 0.0)
                before_agg[metric] = before_agg.get(metric, 0.0) + b_val
                after_agg[metric] = after_agg.get(metric, 0.0) + a_val
                # Only penalize if a unit that existed before got worse
                # New units added by extraction (not in before) are expected additions
                if uid in before and a_val > b_val:
                    improved = False

        return StaticDelta(before=before_agg, after=after_agg, improved=improved)


def _derive_repo_path(code_graph: CodeGraph) -> str | None:
    if not code_graph.nodes:
        return None
    sample_path = next(iter(code_graph.nodes.values())).file_path
    current = pathlib.Path(sample_path).parent
    for _ in range(10):
        if (current / "pom.xml").exists():
            return str(current)
        parent = current.parent
        if parent == current:
            break
        current = parent
    return str(pathlib.Path(sample_path).parent)


# Register this adapter when the module is imported
register_adapter("java", JavaAdapter)
