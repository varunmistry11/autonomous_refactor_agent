from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

MetricsMap = dict[str, dict[str, float]]  # unit_id → metric_name → value
CoverageMap = dict[str, float]  # unit_id → instruction coverage 0.0–1.0


@dataclass
class CodeUnit:
    id: str  # "com.example.OrderService" or "com.example.OrderService#processOrder(Order)"
    kind: Literal["class", "method"]
    file_path: str
    start_line: int
    end_line: int
    source: str
    is_public: bool
    caller_count: int = 0
    callee_count: int = 0

    @property
    def loc(self) -> int:
        return self.end_line - self.start_line + 1


@dataclass
class CallEdge:
    caller_id: str
    callee_id: str
    call_site_line: int
    resolved: bool = True


@dataclass
class InheritanceEdge:
    child_id: str
    parent_id: str
    kind: Literal["extends", "implements"]


@dataclass
class CodeGraph:
    nodes: dict[str, CodeUnit] = field(default_factory=dict)
    call_edges: list[CallEdge] = field(default_factory=list)
    inheritance_edges: list[InheritanceEdge] = field(default_factory=list)
    coverage: CoverageMap = field(default_factory=dict)
    metrics: MetricsMap = field(default_factory=dict)

    def finalize(self) -> None:
        for node in self.nodes.values():
            node.caller_count = 0
            node.callee_count = 0
        for edge in self.call_edges:
            if edge.caller_id in self.nodes:
                self.nodes[edge.caller_id].callee_count += 1
            if edge.callee_id in self.nodes:
                self.nodes[edge.callee_id].caller_count += 1
