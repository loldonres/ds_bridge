from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings loaded from environment / .env file."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # General
    app_env: str = "development"
    app_host: str = "0.0.0.0"
    app_port: int = 8000
    log_level: str = "INFO"
    cors_origins: str = "http://localhost:5173,http://localhost:3000"

    # Database
    database_url: str = "sqlite+aiosqlite:///./data/bridge.db"
    redis_url: str = ""

    # Security
    jwt_secret: str = "change-me-to-random-64-char-string"
    jwt_expire_minutes: int = 720
    # Valid Fernet key for local development. MUST be replaced in production.
    encryption_key: str = "MDEyMzQ1Njc4OWFiY2RlZjAxMjM0NTY3ODlhYmNkZWY="

    # Initial administrator
    admin_email: str = "admin@example.com"
    admin_password: str = "change-me-strong-password"

    # Playwright / Bridge
    deepseek_base_url: str = "https://chat.deepseek.com"
    playwright_headless: bool = True
    max_queue_size: int = 50
    queue_timeout_seconds: float = 60.0
    default_session_cooldown_seconds: float = 2.0
    generation_timeout_seconds: float = 120.0
    # Global request caps shared by all API clients and the Telegram bot.
    # They protect the DeepSeek account from anti-fraud restrictions.
    global_rate_limit_rpm: int = 20
    global_rate_limit_rph: int = 200
    global_rate_limit_rpd: int = 500
    selectors_path: str = ""

    @property
    def cors_origins_list(self) -> list[str]:
        return [item.strip() for item in self.cors_origins.split(",") if item.strip()]

    @property
    def is_sqlite(self) -> bool:
        return self.database_url.startswith("sqlite")


@lru_cache
def get_settings() -> Settings:
    return Settings()
