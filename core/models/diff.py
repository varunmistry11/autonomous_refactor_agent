from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Hunk:
    old_start: int
    old_count: int
    new_start: int
    new_count: int
    lines: list[str]  # unified diff lines (+/-/space prefixed)


@dataclass
class Diff:
    file_path: str
    hunks: list[Hunk] = field(default_factory=list)
    raw_unified: str = ""  # full unified diff text for display
