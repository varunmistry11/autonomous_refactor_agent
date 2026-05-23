from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class Tier(str, Enum):
    GREEN = "GREEN"
    YELLOW = "YELLOW"
    RED = "RED"


@dataclass
class PlanStep:
    operation: str
    target_unit_id: str
    parameters: dict[str, Any] = field(default_factory=dict)
    changes_public_api: bool = False


@dataclass
class Plan:
    candidate_id: str
    steps: list[PlanStep]
    affected_files: list[str]
    affected_units: list[str]
    risk_tier: Tier = Tier.RED
    rationale: str = ""
