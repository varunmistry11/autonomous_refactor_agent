from __future__ import annotations

from functools import lru_cache
from typing import Any, Tuple, Type

from pydantic import BaseModel, Field
from pydantic_settings import (
    BaseSettings,
    PydanticBaseSettingsSource,
    SettingsConfigDict,
    TomlConfigSettingsSource,
)


class L1Config(BaseModel):
    god_class_method_count: float = 20.0
    god_class_loc: float = 300.0
    god_class_cbo: float = 10.0
    long_method_loc: float = 50.0
    long_method_cc: float = 10.0
    long_method_params: float = 5.0
    feature_envy_ratio: float = 0.5


class RiskTierConfig(BaseModel):
    green_max_files: int = 3
    green_min_coverage: float = 0.80
    green_max_callers: int = 10
    yellow_max_files: int = 10
    yellow_min_coverage: float = 0.50
    yellow_max_callers: int = 50


class AgentConfig(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="REFACTOR_",
        env_nested_delimiter="__",
        toml_file=["~/.refactor-agent/config.toml", "refactor.toml"],
    )

    max_candidates: int = 5
    max_retries: int = 2
    planner_max_iterations: int = 10
    l1: L1Config = Field(default_factory=L1Config)
    tiers: RiskTierConfig = Field(default_factory=RiskTierConfig)

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: Type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> Tuple[PydanticBaseSettingsSource, ...]:
        return (init_settings, env_settings, TomlConfigSettingsSource(settings_cls))


@lru_cache(maxsize=1)
def get_config() -> AgentConfig:
    return AgentConfig()
