from __future__ import annotations

import pytest


def _clear():
    from core.config import get_config
    get_config.cache_clear()


class TestAgentConfigDefaults:
    def setup_method(self):
        _clear()

    def teardown_method(self):
        _clear()

    def test_default_max_candidates(self):
        from core.config import get_config
        assert get_config().max_candidates == 5

    def test_default_max_retries(self):
        from core.config import get_config
        assert get_config().max_retries == 2

    def test_default_planner_max_iterations(self):
        from core.config import get_config
        assert get_config().planner_max_iterations == 10

    def test_default_l1_god_class_method_count(self):
        from core.config import get_config
        assert get_config().l1.god_class_method_count == 20.0

    def test_default_l1_god_class_loc(self):
        from core.config import get_config
        assert get_config().l1.god_class_loc == 300.0

    def test_default_l1_god_class_cbo(self):
        from core.config import get_config
        assert get_config().l1.god_class_cbo == 10.0

    def test_default_l1_long_method_loc(self):
        from core.config import get_config
        assert get_config().l1.long_method_loc == 50.0

    def test_default_l1_long_method_cc(self):
        from core.config import get_config
        assert get_config().l1.long_method_cc == 10.0

    def test_default_l1_long_method_params(self):
        from core.config import get_config
        assert get_config().l1.long_method_params == 5.0

    def test_default_l1_feature_envy_ratio(self):
        from core.config import get_config
        assert get_config().l1.feature_envy_ratio == 0.5

    def test_default_tiers_green_max_files(self):
        from core.config import get_config
        assert get_config().tiers.green_max_files == 3

    def test_default_tiers_green_min_coverage(self):
        from core.config import get_config
        assert get_config().tiers.green_min_coverage == 0.80

    def test_default_tiers_green_max_callers(self):
        from core.config import get_config
        assert get_config().tiers.green_max_callers == 10

    def test_default_tiers_yellow_max_files(self):
        from core.config import get_config
        assert get_config().tiers.yellow_max_files == 10

    def test_default_tiers_yellow_min_coverage(self):
        from core.config import get_config
        assert get_config().tiers.yellow_min_coverage == 0.50

    def test_default_tiers_yellow_max_callers(self):
        from core.config import get_config
        assert get_config().tiers.yellow_max_callers == 50


class TestAgentConfigEnvVarOverrides:
    def setup_method(self):
        _clear()

    def teardown_method(self):
        _clear()

    def test_max_candidates_override(self, monkeypatch):
        monkeypatch.setenv("REFACTOR_MAX_CANDIDATES", "3")
        _clear()
        from core.config import get_config
        assert get_config().max_candidates == 3

    def test_max_retries_override(self, monkeypatch):
        monkeypatch.setenv("REFACTOR_MAX_RETRIES", "5")
        _clear()
        from core.config import get_config
        assert get_config().max_retries == 5

    def test_tiers_green_max_files_nested_override(self, monkeypatch):
        monkeypatch.setenv("REFACTOR_TIERS__GREEN_MAX_FILES", "5")
        _clear()
        from core.config import get_config
        assert get_config().tiers.green_max_files == 5

    def test_l1_long_method_loc_nested_override(self, monkeypatch):
        monkeypatch.setenv("REFACTOR_L1__LONG_METHOD_LOC", "100")
        _clear()
        from core.config import get_config
        assert get_config().l1.long_method_loc == 100.0

    def test_override_does_not_affect_sibling_fields(self, monkeypatch):
        monkeypatch.setenv("REFACTOR_MAX_CANDIDATES", "1")
        _clear()
        from core.config import get_config
        cfg = get_config()
        assert cfg.max_candidates == 1
        assert cfg.max_retries == 2
