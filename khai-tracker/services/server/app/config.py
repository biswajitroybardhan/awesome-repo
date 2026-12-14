from __future__ import annotations

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Environment-driven settings.

    Only safe defaults live here. Real deployments must provide secrets through
    the environment (or a local, git-ignored .env file).
    """

    model_config = SettingsConfigDict(
        env_prefix="KHAI_TRACKER_",
        env_file=".env",
        extra="ignore",
    )

    environment: str = "development"
    database_url: str = "sqlite:///./khai_tracker.db"


settings = Settings()
