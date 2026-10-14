"""Runtime settings loaded from the environment."""

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "postgresql+psycopg://flowforge:flowforge@localhost:5432/flowforge"
    redis_url: str = "redis://localhost:6379/0"
    jwt_secret: str = "dev-only-change-me"
    jwt_expire_minutes: int = 60 * 24
    cors_origins: str = "http://localhost:5173,http://localhost:18080"
    testing: bool = False
    # Tests join the execution thread so results are deterministic.
    # Docker and local runs return immediately and finish on a background thread.
    sync_execution: bool = False
    execution_join_timeout: float = 30

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    @property
    def bcrypt_rounds(self) -> int:
        return 4 if self.testing else 12


settings = Settings()
