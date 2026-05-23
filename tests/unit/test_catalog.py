from __future__ import annotations

import pytest

from core.models.candidate import SmellType


class TestLoadCatalog:
    def test_returns_non_empty_list(self):
        from core.planner.catalog import load_catalog

        specs = load_catalog()
        assert len(specs) > 0

    def test_all_specs_have_required_fields(self):
        from core.planner.catalog import load_catalog

        for spec in load_catalog():
            assert spec.name
            assert isinstance(spec.applicable_smells, list)
            assert spec.risk_base in ("LOW", "MEDIUM", "HIGH")
            assert isinstance(spec.implementation, dict)

    def test_catalog_cached_on_second_call(self, monkeypatch):
        import core.planner.catalog as catalog_mod
        from core.planner.catalog import load_catalog

        # Reset cache to ensure we start fresh
        catalog_mod._catalog_cache = None

        first = load_catalog()
        second = load_catalog()

        # Same object returned — cache is working (not re-read from disk)
        assert first is second

        # Restore for other tests
        catalog_mod._catalog_cache = None


class TestGetApplicable:
    def test_long_method_returns_extract_method(self):
        from core.planner.catalog import get_applicable

        specs = get_applicable(SmellType.LONG_METHOD)
        names = [s.name for s in specs]
        assert "ExtractMethod" in names

    def test_god_class_returns_extract_class(self):
        from core.planner.catalog import get_applicable

        specs = get_applicable(SmellType.GOD_CLASS)
        names = [s.name for s in specs]
        assert "ExtractClass" in names

    def test_feature_envy_returns_move_method(self):
        from core.planner.catalog import get_applicable

        specs = get_applicable(SmellType.FEATURE_ENVY)
        names = [s.name for s in specs]
        assert "MoveMethod" in names

    def test_unknown_smell_returns_empty(self):
        from core.planner.catalog import get_applicable

        # DATA_CLUMPS isn't mapped in the catalog
        specs = get_applicable(SmellType.DATA_CLUMPS)
        assert specs == []

    def test_filters_by_language(self):
        from core.planner.catalog import get_applicable

        # All current specs only have java implementations
        java_specs = get_applicable(SmellType.LONG_METHOD, language="java")
        python_specs = get_applicable(SmellType.LONG_METHOD, language="python")
        assert len(java_specs) > 0
        assert python_specs == []
