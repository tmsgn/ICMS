"""Application settings loaded from environment variables via pydantic-settings."""

from __future__ import annotations

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

PLACEHOLDER_JWT_SECRETS = frozenset(
    {
        "",
        "change-me",
        "change-me-to-a-long-random-string",
        "secret",
        "dev-secret",
    }
)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    DATABASE_URL: str = Field(default="sqlite:///./icms.db")
    JWT_SECRET: str = Field(default="change-me-to-a-long-random-string")
    JWT_EXPIRE_MINUTES: int = Field(default=480, ge=1)
    ENVIRONMENT: str = Field(default="local")
    SOLVER_TIME_LIMIT_SECONDS: int = Field(default=120, ge=1)
    CORS_ORIGINS: str = Field(default="http://localhost:5173")
    MAX_UPLOAD_BYTES: int = Field(default=10 * 1024 * 1024, ge=1)
    IMPORT_PREVIEW_TTL_MINUTES: int = Field(default=60, ge=1)
    LOGIN_MAX_ATTEMPTS: int = Field(default=5, ge=1)
    LOGIN_WINDOW_MINUTES: int = Field(default=15, ge=1)

    @model_validator(mode="after")
    def _reject_placeholder_secret_outside_local(self) -> Settings:
        env = self.ENVIRONMENT.strip().lower()
        secret = self.JWT_SECRET.strip()
        if env != "local" and (
            secret.lower() in PLACEHOLDER_JWT_SECRETS
            or secret.lower().startswith("change-me")
            or len(secret) < 16
        ):
            raise ValueError(
                "JWT_SECRET must be set to a strong, non-placeholder secret "
                f"when ENVIRONMENT={self.ENVIRONMENT!r} (not 'local')."
            )
        return self

    @property
    def cors_origins_list(self) -> list[str]:
        return [origin.strip() for origin in self.CORS_ORIGINS.split(",") if origin.strip()]


settings = Settings()
