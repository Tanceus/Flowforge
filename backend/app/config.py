"""Runtime settings loaded from the environment."""

from typing import Literal

from pydantic import ValidationInfo, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

PUBLIC_JWT_SECRET = "dev-only-change-me"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "postgresql+psycopg://flowforge:flowforge@localhost:5432/flowforge"
    redis_url: str = "redis://localhost:6379/0"
    # Declared before jwt_secret, because that validator reads it.
    app_env: Literal["development", "production"] = "production"
    jwt_secret: str = ""
    jwt_expire_minutes: int = 60 * 24
    cors_origins: str = "http://localhost:5173,http://localhost:18080"
    testing: bool = False
    # Tests join the execution thread so results are deterministic.
    # Docker and local runs return immediately and finish on a background thread.
    sync_execution: bool = False
    execution_join_timeout: float = 30

    @field_validator("jwt_secret")
    @classmethod
    def refuse_public_secret(cls, value: str, info: ValidationInfo) -> str:
        if not value:
            raise ValueError("Set JWT_SECRET")
        if value == PUBLIC_JWT_SECRET and info.data.get("app_env") != "development":
            raise ValueError("JWT_SECRET is the public example value. Change it, or set APP_ENV=development")
        return value

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    @property
    def bcrypt_rounds(self) -> int:
        return 4 if self.testing else 12


settings = Settings()
