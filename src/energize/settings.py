"""Runtime settings, read from environment variables prefixed ENERGIZE_ (see .env.example)."""

from __future__ import annotations

from enum import StrEnum
from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class LlmMode(StrEnum):
    REPLAY = "replay"  # pinned outputs only; no model call is ever made (NFR-002)
    LIVE = "live"  # call the model; outputs are recorded so they can be pinned on approval


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="ENERGIZE_", env_file=".env", extra="ignore")

    data_dir: Path = Path("./data")
    config_dir: Path = Path("./config")
    state_dir: Path = Path("./var")

    llm_model: str = ""
    llm_provider: str = ""
    llm_timeout_s: float = 60.0
    llm_mode: LlmMode = LlmMode.REPLAY

    # Kept as a plain string so "AG-01,AG-03" works without JSON quoting in env files.
    disabled_capabilities: str = ""

    agent_max_iterations: int = 12
    agent_timeout_s: float = 120.0

    @property
    def disabled(self) -> frozenset[str]:
        return frozenset(
            part.strip().upper() for part in self.disabled_capabilities.split(",") if part.strip()
        )

    def is_enabled(self, capability_id: str) -> bool:
        """NFR-006: each agent (and model call) can be switched off independently."""
        return capability_id.upper() not in self.disabled


@lru_cache
def get_settings() -> Settings:
    return Settings()
