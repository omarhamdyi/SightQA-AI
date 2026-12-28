"""Application configuration loaded from environment variables and `.env`."""

from __future__ import annotations

from pydantic_settings import BaseSettings, SettingsConfigDict

DEFAULT_JWT_SECRET = "change-me-in-production-visionflow-secret-key"


class Settings(BaseSettings):
    """Runtime settings for SightQA services."""

    env: str = "development"
    database_url: str = "postgresql+psycopg://visionflow:visionflow@localhost:5439/visionflow"
    redis_url: str = "redis://localhost:6379/0"
    rabbitmq_url: str = "amqp://guest:guest@localhost:5672/"
    inference_grpc_target: str = "localhost:50051"
    storage_dir: str = "storage"
    uploads_dir: str = "uploads"
    cooldown_seconds: int = 120
    gloves_confidence_threshold: float = 0.45
    telegram_bot_token: str = ""
    telegram_chat_id: str = ""
    alert_webhook_url: str = ""
    log_level: str = "INFO"
    jwt_secret_key: str = DEFAULT_JWT_SECRET
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = 60

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


settings = Settings()


def validate_production_secrets() -> None:
    """Fail fast in production if the default JWT secret is still configured."""
    if settings.env.lower() == "production" and settings.jwt_secret_key == DEFAULT_JWT_SECRET:
        raise RuntimeError("ENV=production requires a non-default JWT_SECRET_KEY")
