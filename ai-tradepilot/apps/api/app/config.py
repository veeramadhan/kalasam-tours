from datetime import date
from ipaddress import ip_address
from re import fullmatch
from typing import Literal
from urllib.parse import urlsplit

from pydantic import Field, SecretStr, ValidationInfo, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import URL


class DatabaseSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="TRADEPILOT_", extra="ignore", hide_input_in_errors=True
    )

    environment: Literal["development", "test", "production"] = "development"
    runtime_mode: Literal["local", "scheduled-cloud"] = "local"
    postgres_sslmode: Literal["disable", "verify-full"] = "disable"
    postgres_sslrootcert: str = "system"
    postgres_pool: Literal["session", "transaction", "direct"] = "direct"
    postgres_host: str = "postgres"
    postgres_port: int = Field(default=5432, ge=1, le=65535)
    postgres_user: str = "tradepilot"
    postgres_database: str = "tradepilot"
    postgres_password: SecretStr = Field(min_length=20)

    @field_validator(
        "postgres_sslmode", "postgres_host", "postgres_user", "postgres_database",
        "postgres_password", "postgres_sslrootcert",
    )
    @classmethod
    def validate_database(cls, value, info: ValidationInfo):
        if (
            info.data.get("runtime_mode") == "scheduled-cloud"
            and info.data.get("environment") != "test"
        ):
            if info.field_name == "postgres_sslmode" and value != "verify-full":
                raise ValueError("scheduled-cloud requires verified PostgreSQL TLS")
            raw = value.get_secret_value() if isinstance(value, SecretStr) else value
            if not raw.strip():
                raise ValueError("scheduled-cloud requires complete PostgreSQL settings")
        return value

    @property
    def cloud(self) -> bool:
        return self.runtime_mode == "scheduled-cloud"

    @property
    def database_url(self) -> URL:
        return URL.create(
            "postgresql+psycopg",
            username=self.postgres_user,
            password=self.postgres_password.get_secret_value(),
            host=self.postgres_host,
            port=self.postgres_port,
            database=self.postgres_database,
        )


class Settings(DatabaseSettings):
    equity_dashboard_password: SecretStr | None = None
    local_background_workers: bool = True
    cloud_api_enabled: bool = False
    cloud_capture_quote: bool = False
    stock_scanner_enabled: bool = False
    stock_scanner_max_symbols: int = Field(default=50, ge=1, le=500)
    stock_scanner_concurrency: int = Field(default=6, ge=1, le=12)
    stock_scanner_rps: int = Field(default=8, ge=1, le=12)
    frontend_origin: str = "http://127.0.0.1:3000"
    redis_url: SecretStr = SecretStr("redis://redis:6379/0")
    market_provider: Literal["offline", "upstox"] = "offline"
    upstox_analytics_token: SecretStr | None = None
    upstox_analytics_expires_on: date | None = None
    market_stream_enabled: bool = True
    quote_max_age_seconds: int = Field(default=120, ge=10, le=3600)
    session_seconds: int = Field(default=28800, ge=60, le=86400)
    login_attempts: int = Field(default=8, ge=1, le=100)
    login_window_seconds: int = Field(default=300, ge=1, le=3600)

    telegram_enabled: bool = False
    telegram_bot_token: SecretStr | None = None
    telegram_chat_id: SecretStr | None = None

    @property
    def telegram_configured(self) -> bool:
        token = self.telegram_bot_token.get_secret_value() if self.telegram_bot_token else ""
        chat = self.telegram_chat_id.get_secret_value() if self.telegram_chat_id else ""
        return bool(
            fullmatch(r"[0-9]+:[A-Za-z0-9_-]+", token) and fullmatch(r"[1-9][0-9]{0,15}", chat)
        )

    ollama_base_url: str = "http://ollama:11434"
    ollama_model: str = Field(default="qwen3:4b", pattern=r"^[a-zA-Z0-9_.:/-]{1,80}$")
    ollama_timeout_seconds: int = Field(default=120, ge=5, le=240)
    ollama_context_tokens: int = Field(default=4096, ge=3072, le=8192)

    @field_validator("upstox_analytics_expires_on", mode="before")
    @classmethod
    def optional_expiry(cls, value):
        return None if value == "" else value

    @field_validator("frontend_origin")
    @classmethod
    def validate_frontend_origin(cls, origin: str, info: ValidationInfo) -> str:
        url = urlsplit(origin)
        secure_cookie = info.data.get("environment") == "production"
        if (
            url.scheme not in {"http", "https"}
            or not url.hostname
            or url.username is not None
            or url.path
            or url.query
            or url.fragment
            or any(character.isspace() or ord(character) < 32 for character in origin)
            or origin != f"{url.scheme}://{url.netloc}"
            or url.port == 0
        ):
            raise ValueError("frontend_origin must be a single HTTP(S) origin")
        if secure_cookie and url.scheme != "https":
            raise ValueError("production requires an HTTPS frontend origin")
        if (
            not secure_cookie
            and url.scheme == "http"
            and url.hostname not in {"127.0.0.1", "localhost", "::1"}
        ):
            raise ValueError("plain HTTP is limited to loopback")
        return origin

    @field_validator("cloud_api_enabled")
    @classmethod
    def validate_cloud_api(cls, enabled: bool, info: ValidationInfo) -> bool:
        if enabled and (
            info.data.get("runtime_mode") != "scheduled-cloud"
            or info.data.get("environment") not in ("production", "test")
        ):
            raise ValueError("cloud API requires scheduled-cloud and production settings")
        return enabled

    @field_validator("ollama_base_url")
    @classmethod
    def validate_ollama(cls, origin: str) -> str:
        ollama = urlsplit(origin)
        if (
            ollama.scheme != "http"
            or not ollama.hostname
            or ollama.username
            or ollama.password
            or ollama.path
            or ollama.query
            or ollama.fragment
        ):
            raise ValueError("ollama_base_url must be a private HTTP origin.")
        if ollama.hostname not in {"ollama", "localhost", "host.docker.internal"}:
            try:
                address = ip_address(ollama.hostname)
                if not (address.is_private or address.is_loopback) or address.is_unspecified:
                    raise ValueError
            except ValueError:
                raise ValueError("Use the private Docker Ollama service or a local IP.") from None
        return origin

    @property
    def secure_cookie(self) -> bool:
        return self.environment == "production"

    @property
    def cookie_name(self) -> str:
        return "__Host-tradepilot_session" if self.secure_cookie else "tradepilot_session"
