"""Server-side configuration loaded strictly from environment variables."""

from __future__ import annotations

import os
from functools import lru_cache
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


ProviderMode = Literal["auto", "yahoo", "demo", "alphavantage", "finnhub"]
LLMProviderMode = Literal["none", "openai_compatible"]


class Settings(BaseSettings):
    """Application settings.

    All provider API keys use ``SecretStr`` so they are never accidentally
    serialized into logs, repr output, or API responses.
    """

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_name: str = "MarketLens"
    app_env: Literal["development", "staging", "production"] = "development"
    host: str = "127.0.0.1"
    port: int = 8000
    log_level: str = "INFO"

    # Market data provider selection
    market_data_provider: ProviderMode = "auto"

    # Optional server-side provider credentials (never exposed to browser)
    alpha_vantage_api_key: SecretStr | None = None
    alpha_vantage_base_url: str = "https://www.alphavantage.co/query"
    alpha_vantage_rpm: int = Field(default=5, ge=1, le=300)

    finnhub_api_key: SecretStr | None = None
    finnhub_base_url: str = "https://finnhub.io/api/v1"
    finnhub_rpm: int = Field(default=50, ge=1, le=600)

    # HTTP timeouts and caching
    provider_timeout_seconds: float = Field(default=8.0, ge=1.0, le=30.0)
    cache_ttl_quote_seconds: int = Field(default=60, ge=5, le=3600)
    cache_ttl_history_seconds: int = Field(default=300, ge=10, le=86400)
    cache_ttl_profile_seconds: int = Field(default=3600, ge=60, le=86400)
    cache_ttl_events_seconds: int = Field(default=300, ge=30, le=86400)
    cache_ttl_search_seconds: int = Field(default=120, ge=10, le=3600)
    cache_max_entries: int = Field(default=500, ge=50, le=10000)

    # Server-side client IP throttling
    client_rate_limit_rpm: int = Field(default=120, ge=10, le=2000)

    # Stale threshold (seconds after which non-demo quotes are flagged stale)
    quote_stale_after_seconds: int = Field(default=900, ge=60, le=172800)

    # CORS (comma-separated origins; empty means same-origin only)
    allowed_origins: str = "http://127.0.0.1:8000,http://localhost:8000"

    # Optional LLM synthesis (strictly server-side and off by default)
    llm_provider: LLMProviderMode = "none"
    llm_api_key: SecretStr | None = None
    llm_base_url: str | None = None
    llm_model: str = "gpt-4o-mini"
    llm_timeout_seconds: float = Field(default=12.0, ge=2.0, le=60.0)

    def get_allowed_origins(self) -> list[str]:
        return [o.strip() for o in self.allowed_origins.split(",") if o.strip()]

    def secret_values(self) -> list[str]:
        """Return non-empty secret strings for defensive scrubbing."""
        values: list[str] = []
        for secret in (self.alpha_vantage_api_key, self.finnhub_api_key, self.llm_api_key):
            if secret is not None:
                raw = secret.get_secret_value().strip()
                if len(raw) >= 4:
                    values.append(raw)
        return values

    def has_alpha_vantage_key(self) -> bool:
        return bool(
            self.alpha_vantage_api_key
            and self.alpha_vantage_api_key.get_secret_value().strip()
        )

    def has_finnhub_key(self) -> bool:
        return bool(
            self.finnhub_api_key and self.finnhub_api_key.get_secret_value().strip()
        )

    def has_llm_config(self) -> bool:
        return bool(
            self.llm_provider == "openai_compatible"
            and self.llm_api_key
            and self.llm_api_key.get_secret_value().strip()
            and self.llm_base_url
            and self.llm_base_url.strip()
        )

    def safe_summary(self) -> dict[str, object]:
        """Safe diagnostic snapshot containing zero secrets."""
        return {
            "app_name": self.app_name,
            "app_env": self.app_env,
            "market_data_provider": self.market_data_provider,
            "alpha_vantage_configured": self.has_alpha_vantage_key(),
            "finnhub_configured": self.has_finnhub_key(),
            "llm_configured": self.has_llm_config(),
            "llm_provider": self.llm_provider,
            "cache_ttl_quote_seconds": self.cache_ttl_quote_seconds,
            "cache_ttl_history_seconds": self.cache_ttl_history_seconds,
            "client_rate_limit_rpm": self.client_rate_limit_rpm,
        }


def redact_secrets(text: str, secrets: list[str] | None = None) -> str:
    """Scrub known secret values from error messages or log strings."""
    if not text:
        return text
    cleaned = text
    candidates = secrets if secrets is not None else get_settings().secret_values()
    for secret in candidates:
        if secret and secret in cleaned:
            cleaned = cleaned.replace(secret, "[REDACTED]")
    # Also redact common query-string key patterns defensively
    for marker in ("apikey=", "api_key=", "token=", "authorization=bearer "):
        low = cleaned.lower()
        idx = low.find(marker)
        while idx != -1:
            start = idx + len(marker)
            end = start
            while end < len(cleaned) and cleaned[end] not in "& \t\r\n'\"":
                end += 1
            cleaned = cleaned[:start] + "[REDACTED]" + cleaned[end:]
            low = cleaned.lower()
            idx = low.find(marker, start + len("[REDACTED]"))
    return cleaned


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Load cached settings instance."""
    return Settings()


def reset_settings_cache() -> None:
    """Clear settings cache (used by tests after env changes)."""
    get_settings.cache_clear()
