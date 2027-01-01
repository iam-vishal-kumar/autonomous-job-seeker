"""Application settings. Every value comes from the environment or a .env file."""

from functools import lru_cache
from pathlib import Path
from typing import Annotated, Literal

from pydantic import field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parents[2]
CsvList = Annotated[list[str], NoDecode]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(BACKEND_DIR.parent / ".env", BACKEND_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    environment: Literal["development", "test", "production"] = "development"
    log_level: str = "INFO"
    log_json: bool = False

    database_url: str = "postgresql+psycopg://careersync:careersync@127.0.0.1:5432/careersync"
    redis_url: str = "redis://127.0.0.1:6379/0"

    # Secrets have no usable default: the app refuses to start without them.
    jwt_secret: str = ""
    mcp_token_secret: str = ""
    encryption_key: str = ""

    access_token_minutes: int = 15
    refresh_token_days: int = 14
    cookie_secure: bool = False

    frontend_url: str = "http://localhost:3000"
    # Where OAuth providers send the browser back to. Goes through the frontend/nginx origin.
    public_api_url: str = "http://localhost:3000"
    cors_origins: CsvList = ["http://localhost:3000"]
    trust_proxy_headers: bool = False

    rate_limit_per_minute: int = 240
    auth_rate_limit_per_minute: int = 10

    upload_dir: Path = BACKEND_DIR / "var" / "uploads"
    max_upload_mb: int = 5

    # Claude
    anthropic_api_key: str = ""
    anthropic_model: str = "claude-opus-5-6"
    anthropic_effort: Literal["low", "medium", "high", "xhigh", "max"] = "medium"
    anthropic_base_url: str = ""
    anthropic_timeout_seconds: float = 180.0
    anthropic_enable_fallbacks: bool = True

    # Job sources
    greenhouse_boards: CsvList = ["gitlab", "stripe", "databricks", "figma"]
    lever_sites: CsvList = ["palantir"]
    ashby_boards: CsvList = ["linear", "notion", "ramp"]
    adzuna_app_id: str = ""
    adzuna_app_key: str = ""
    adzuna_country: str = "in"
    usajobs_email: str = ""
    usajobs_api_key: str = ""
    # JSON object: {"board_token": "job_board_api_key"} - issued by the employer that owns the board.
    greenhouse_submit_keys: dict[str, str] = {}

    # OAuth
    google_client_id: str = ""
    google_client_secret: str = ""
    microsoft_client_id: str = ""
    microsoft_client_secret: str = ""
    microsoft_tenant: str = "common"

    # MCP
    mcp_transport: Literal["stdio", "http"] = "stdio"
    mcp_http_base_url: str = "http://127.0.0.1:8100"
    # Where users' own MCP clients connect, if that differs from the address inside the network.
    mcp_public_url: str = ""
    mcp_token_minutes: int = 10
    mcp_allowed_hosts: CsvList = ["127.0.0.1:*", "localhost:*"]

    # Agents
    agent_node_timeout_seconds: int = 300
    agent_max_attempts: int = 3
    agent_max_tool_turns: int = 8
    approval_expiry_days: int = 7

    @field_validator(
        "cors_origins", "greenhouse_boards", "lever_sites", "ashby_boards", "mcp_allowed_hosts", mode="before"
    )
    @classmethod
    def _split_csv(cls, value):
        if isinstance(value, str):
            return [part.strip() for part in value.split(",") if part.strip()]
        return value

    @model_validator(mode="after")
    def _check_secrets(self):
        for name in ("jwt_secret", "mcp_token_secret", "encryption_key"):
            value = getattr(self, name)
            if len(value) < 32 or value.startswith("change-me"):
                raise ValueError(
                    f"{name.upper()} must be set to a random value of at least 32 characters. "
                    "Generate all secrets with: python scripts/generate_env.py"
                )
        if self.jwt_secret == self.mcp_token_secret:
            raise ValueError("JWT_SECRET and MCP_TOKEN_SECRET must be different")
        if self.environment == "production":
            if not self.cookie_secure:
                raise ValueError("COOKIE_SECURE must be true in production")
            if "*" in self.cors_origins:
                raise ValueError("CORS_ORIGINS must not contain * in production")
            if ":careersync@" in self.database_url:
                raise ValueError("Change the default database password in production")
        return self

    @property
    def ai_configured(self) -> bool:
        return bool(self.anthropic_api_key)

    @property
    def psycopg_dsn(self) -> str:
        """The same database as a plain libpq URL (used by the LangGraph checkpointer)."""
        return self.database_url.replace("postgresql+psycopg://", "postgresql://", 1)


@lru_cache
def get_settings() -> Settings:
    return Settings()
