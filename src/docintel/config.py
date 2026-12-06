"""Settings from environment variables (no extra dependency)."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


@dataclass(frozen=True)
class Settings:
    llm_base_url: str = field(default_factory=lambda: _env("LLM_BASE_URL", "https://api.groq.com/openai/v1"))
    llm_api_key: str = field(default_factory=lambda: _env("GROQ_API_KEY") or _env("LLM_API_KEY"))
    llm_model: str = field(default_factory=lambda: _env("LLM_MODEL", "openai/gpt-oss-120b"))
    llm_fallback_model: str = field(default_factory=lambda: _env("LLM_FALLBACK_MODEL", "openai/gpt-oss-20b"))
    data_dir: Path = field(default_factory=lambda: Path(_env("DATA_DIR", "data")))
    max_upload_mb: int = field(default_factory=lambda: int(_env("MAX_UPLOAD_MB", "10")))
    max_pages: int = field(default_factory=lambda: int(_env("MAX_PAGES", "5")))
    uploads_per_hour: int = field(default_factory=lambda: int(_env("UPLOADS_PER_HOUR", "30")))
    questions_per_hour: int = field(default_factory=lambda: int(_env("QUESTIONS_PER_HOUR", "60")))
    tesseract_cmd: str = field(default_factory=lambda: _env("TESSERACT_CMD", "tesseract"))

    @property
    def has_llm(self) -> bool:
        return bool(self.llm_api_key)


@lru_cache
def get_settings() -> Settings:
    return Settings()
