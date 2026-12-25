"""Application settings, loaded from environment / .env."""
from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parents[2]
REPO_DIR = BACKEND_DIR.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(str(REPO_DIR / ".env"), str(BACKEND_DIR / ".env")),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # ---- app ----
    app_name: str = "Twiggy Genie API"
    environment: str = "development"
    debug: bool = False
    api_prefix: str = "/api"

    # ---- security ----
    secret_key: str = "dev-insecure-change-me"
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 60 * 24 * 7
    password_min_length: int = 8

    # ---- database ----
    database_url: str = f"sqlite:///{BACKEND_DIR / 'twiggy.db'}"
    sql_echo: bool = False

    @field_validator("database_url", mode="before")
    @classmethod
    def _normalise_database_url(cls, value):
        """Accept the connection string exactly as a host hands it over.

        Render (and Heroku) give `postgresql://user:pass@host/db`. SQLAlchemy
        needs a driver in the scheme, so it is added here instead of asking
        whoever deploys to edit the string by hand — a step that is easy to get
        subtly wrong (a trimmed password looks identical until auth fails).
        """
        if not isinstance(value, str):
            return value
        url = value.strip().strip('"').strip("'")
        if url.startswith("postgres://"):
            url = "postgresql+psycopg://" + url[len("postgres://"):]
        elif url.startswith("postgresql://"):
            url = "postgresql+psycopg://" + url[len("postgresql://"):]
        return url

    # ---- dataset ----
    dataset_dir: str = str(REPO_DIR / "dataset")

    # ---- delivery model ----
    # Deterministic ETA = prep_minutes + distance/speed + base handling time.
    delivery_speed_kmph: float = 30.0
    delivery_base_minutes: float = 3.0
    default_prep_minutes: int = 15

    # ---- commerce rules ----
    taxes_rate: float = 0.05          # 5% GST on food
    delivery_fee: float = 29.0
    free_delivery_threshold: float = 499.0
    high_value_approval_threshold: float = 2000.0
    confirmation_ttl_seconds: int = 900
    enforce_open_hours: bool = True

    # ---- orders ----
    order_simulator_enabled: bool = True
    order_simulator_tick_seconds: int = 20
    order_simulator_speed: float = 1.0   # >1 = faster demo lifecycle

    # ---- llm / agent ----
    llm_provider: str = "offline"       # offline | openai | sarvam | anthropic | gemini
    llm_api_key: str = ""
    llm_model: str = ""   # empty -> provider default (see agent/llm.py DEFAULT_MODELS)
    llm_base_url: str = ""
    llm_timeout_seconds: float = 45.0
    agent_max_tool_iterations: int = 8

    # ---- mcp ----
    mcp_host: str = "0.0.0.0"
    mcp_port: int = 8001
    mcp_path: str = "/mcp"
    mcp_public_url: str = "http://localhost:8001/mcp"
    # Hosts the Streamable HTTP transport will answer for (DNS-rebinding guard).
    # Entries ending in ":*" match any port (SDK convention). Add your public
    # hostname here when deploying, e.g. "twiggy-mcp.onrender.com".
    mcp_allowed_hosts: str = (
        "localhost,localhost:*,127.0.0.1,127.0.0.1:*,testserver,0.0.0.0,0.0.0.0:*"
    )
    mcp_allowed_origins: str = "http://localhost:3000,http://localhost:8001"

    # ---- cors ----
    cors_origins: str = "http://localhost:3000,http://127.0.0.1:3000"

    @field_validator("secret_key")
    @classmethod
    def _warn_default_secret(cls, v: str) -> str:
        return v

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def is_sqlite(self) -> bool:
        return self.database_url.startswith("sqlite")

    @property
    def llm_enabled(self) -> bool:
        return self.llm_provider != "offline" and bool(self.llm_api_key)


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()

# Fail fast in production if the secret is still the development default.
if settings.environment == "production" and settings.secret_key.startswith("dev-insecure"):
    raise RuntimeError(
        "SECRET_KEY must be set to a strong random value when ENVIRONMENT=production"
    )

os.environ.setdefault("TZ", "Asia/Kolkata")
