from __future__ import annotations

import pathlib
from dataclasses import dataclass, field
from typing import Any

import yaml

from core.models.candidate import SmellType

_CATALOG_PATH = pathlib.Path(__file__).parent.parent.parent / "catalog" / "transformations.yaml"
_catalog_cache: list[TransformationSpec] | None = None

_SMELL_NAME_MAP: dict[str, SmellType] = {
    "LongMethod": SmellType.LONG_METHOD,
    "GodClass": SmellType.GOD_CLASS,
    "FeatureEnvy": SmellType.FEATURE_ENVY,
    "DataClumps": SmellType.DATA_CLUMPS,
}


@dataclass
class TransformationSpec:
    name: str
    applicable_smells: list[str]
    risk_base: str
    preconditions: list[Any]
    implementation: dict[str, str]
    llm_assisted: bool
    stepwise: bool


def load_catalog() -> list[TransformationSpec]:
    global _catalog_cache
    if _catalog_cache is not None:
        return _catalog_cache

    with _CATALOG_PATH.open(encoding="utf-8") as f:
        data = yaml.safe_load(f)

    _catalog_cache = [
        TransformationSpec(
            name=t["name"],
            applicable_smells=t.get("applicable_smells", []),
            risk_base=t.get("risk_base", "HIGH"),
            preconditions=t.get("preconditions", []),
            implementation=t.get("implementation", {}),
            llm_assisted=t.get("llm_assisted", False),
            stepwise=t.get("stepwise", False),
        )
        for t in data.get("transformations", [])
    ]
    return _catalog_cache


def get_applicable(smell_type: SmellType, language: str = "java") -> list[TransformationSpec]:
    smell_name = _smell_to_catalog_name(smell_type)
    return [
        spec
        for spec in load_catalog()
        if smell_name in spec.applicable_smells and language in spec.implementation
    ]


def _smell_to_catalog_name(smell_type: SmellType) -> str:
    reverse = {v: k for k, v in _SMELL_NAME_MAP.items()}
    return reverse.get(smell_type, smell_type.value)
