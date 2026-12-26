"""Application configuration loaded from environment variables and `.env`."""

from __future__ import annotations

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime settings for VisionFlow services."""

    database_url: str = "postgresql+psycopg://visionflow:visionflow@localhost:5439/visionflow"
    log_level: str = "INFO"
    jwt_secret_key: str = "change-me-in-production-visionflow-secret-key"
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = 60

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


settings = Settings()
