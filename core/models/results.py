from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class TestResult:
    passed: int
    failed: int
    errors: int
    skipped: int
    failures: list[dict[str, str]] = field(default_factory=list)  # test name + message

    @property
    def success(self) -> bool:
        return self.failed == 0 and self.errors == 0


@dataclass
class StaticDelta:
    before: dict[str, float]
    after: dict[str, float]
    improved: bool


@dataclass
class VerificationResult:
    test_result: TestResult
    static_delta: StaticDelta | None
    rolled_back: bool = False
    failure_reason: str = ""
