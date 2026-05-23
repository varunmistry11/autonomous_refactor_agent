from __future__ import annotations

from core.models.candidate import SmellCandidate, SmellType


def _make_candidate(unit_id: str) -> SmellCandidate:
    return SmellCandidate(
        unit_id=unit_id,
        file_path=f"/fake/{unit_id}.java",
        smell_types=[SmellType.LONG_METHOD],
        triggered_rules={"loc": 60.0},
        l1_score=0.6,
    )


def _base_state(num_candidates: int = 3, max_candidates: int = 5) -> dict:
    candidates = [_make_candidate(f"com.example.C{i}") for i in range(num_candidates)]
    return {
        "smell_candidates": candidates,
        "current_candidate": candidates[0],
        "candidate_index": 0,
        "max_candidates": max_candidates,
        "transformation_plan": object(),
        "risk_tier": "GREEN",
        "workspace_diffs": [object()],
        "test_results": object(),
        "failure_count": 3,
        "pending_human_approval": True,
        "approval_id": "old-id",
    }


class TestAdvanceCandidate:
    def test_increments_candidate_index(self):
        from core.agent import _advance_candidate

        state = _base_state(num_candidates=3)
        state["candidate_index"] = 0
        result = _advance_candidate(state)

        assert result["candidate_index"] == 1

    def test_loads_next_candidate(self):
        from core.agent import _advance_candidate

        state = _base_state(num_candidates=3)
        state["candidate_index"] = 0
        result = _advance_candidate(state)

        expected_unit_id = state["smell_candidates"][1].unit_id
        assert result["current_candidate"].unit_id == expected_unit_id

    def test_resets_per_candidate_state(self):
        from core.agent import _advance_candidate

        state = _base_state(num_candidates=3)
        state["candidate_index"] = 0
        result = _advance_candidate(state)

        assert result["transformation_plan"] is None
        assert result["risk_tier"] is None
        assert result["workspace_diffs"] == []
        assert result["test_results"] is None
        assert result["failure_count"] == 0
        assert result["pending_human_approval"] is False
        assert result["approval_id"] is None

    def test_current_candidate_is_none_when_exhausted(self):
        from core.agent import _advance_candidate

        state = _base_state(num_candidates=2)
        state["candidate_index"] = 1
        state["current_candidate"] = state["smell_candidates"][1]
        result = _advance_candidate(state)

        assert result["candidate_index"] == 2
        assert result["current_candidate"] is None


class TestAdvanceOrEnd:
    def test_routes_to_plan_when_more_candidates_remain(self):
        from core.agent import _advance_or_end

        state = _base_state(num_candidates=3, max_candidates=5)
        state["candidate_index"] = 1
        assert _advance_or_end(state) == "plan"

    def test_routes_to_end_when_candidates_exhausted(self):
        from core.agent import _advance_or_end

        state = _base_state(num_candidates=2, max_candidates=5)
        state["candidate_index"] = 2
        assert _advance_or_end(state) == "end"

    def test_routes_to_end_when_max_candidates_reached(self):
        from core.agent import _advance_or_end

        state = _base_state(num_candidates=10, max_candidates=3)
        state["candidate_index"] = 3
        assert _advance_or_end(state) == "end"

    def test_routes_to_plan_at_first_candidate(self):
        from core.agent import _advance_or_end

        state = _base_state(num_candidates=1, max_candidates=5)
        state["candidate_index"] = 0
        assert _advance_or_end(state) == "plan"

    def test_state_max_candidates_overrides_config_default(self):
        from core.agent import _advance_or_end

        state = _base_state(num_candidates=10, max_candidates=1)
        state["candidate_index"] = 1
        assert _advance_or_end(state) == "end"
