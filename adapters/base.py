from __future__ import annotations

from abc import ABC, abstractmethod

from core.models.code_graph import CodeGraph, CoverageMap, MetricsMap
from core.models.diff import Diff
from core.models.plan import PlanStep
from core.models.results import StaticDelta, TestResult


class LanguageAdapter(ABC):
    @abstractmethod
    def parse_repo(self, repo_path: str) -> CodeGraph:
        """Build AST + call graph + module dependency graph."""

    @abstractmethod
    def compute_metrics(self, code_graph: CodeGraph) -> MetricsMap:
        """Cyclomatic complexity, LOC, fan-in/out per unit."""

    @abstractmethod
    def get_coverage(self, repo_path: str) -> CoverageMap:
        """Map each method/class to its test coverage %."""

    @abstractmethod
    def apply_transformation(self, plan_step: PlanStep) -> Diff:
        """Execute one transformation step. Return the diff."""

    @abstractmethod
    def run_tests(self, repo_path: str) -> TestResult:
        """Run the full test suite. Return pass/fail + details."""

    @abstractmethod
    def compute_static_delta(self, before: MetricsMap, after: MetricsMap) -> StaticDelta:
        """Compare metrics before and after transformation."""


_registry: dict[str, type[LanguageAdapter]] = {}


def register_adapter(language: str, adapter_cls: type[LanguageAdapter]) -> None:
    _registry[language] = adapter_cls


def get_adapter(language: str) -> LanguageAdapter:
    if language not in _registry:
        raise KeyError(
            f"No adapter registered for language '{language}'. "
            f"Available: {list(_registry.keys())}"
        )
    return _registry[language]()
