from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class SmellType(str, Enum):
    GOD_CLASS        = "god_class"
    LONG_METHOD      = "long_method"
    FEATURE_ENVY     = "feature_envy"
    DATA_CLUMPS      = "data_clumps"
    SHOTGUN_SURGERY  = "shotgun_surgery"
    DIVERGENT_CHANGE = "divergent_change"
    DATA_CLASS       = "data_class"


@dataclass
class SmellCandidate:
    unit_id: str
    file_path: str
    smell_types: list[SmellType]
    triggered_rules: dict[str, float]  # rule_name → measured value
    l1_score: float  # 0.0–1.0
    l2_confidence: float = 0.0  # filled in Phase 2
    l3_flag: float = 0.0  # filled in Phase 4
    caller_count: int = 0
    coverage: float = 0.0
    priority: float = 0.0  # filled by prioritizer
    l2_skipped: bool = False
