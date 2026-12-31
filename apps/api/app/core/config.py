from functools import lru_cache

from pydantic import field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_name: str = "codebase-intelligence-api"
    environment: str = "development"
    api_v1_str: str = "/api/v1"
    database_url: str = "postgresql+asyncpg://postgres:postgres@postgres:5432/rag"
    redis_url: str = "redis://redis:6379/0"
    rabbitmq_url: str = "amqp://guest:guest@rabbitmq:5672/"
    jwt_secret_key: str | None = None
    jwt_issuer: str = "codebase-intelligence-api"
    jwt_audience: str = "codebase-intelligence-client"
    access_token_minutes: int = 15
    refresh_token_days: int = 30
    allowed_origins: str = "http://localhost:3000"
    nvidia_nim_api_key: str | None = None
    mistral_api_key: str | None = None
    jina_api_key: str | None = None
    nvidia_nim_generation_model: str = "nvidia/nemotron-3.5-super-vl-120b-a12b"
    nvidia_nim_timeout_seconds: float = 60
    nvidia_nim_max_attempts: int = 2
    embedding_provider: str = "mistral"
    mistral_embedding_model: str = "mistral-embed"
    mistral_embedding_dimensions: int = 1024
    mistral_embedding_cost_per_million_usd: float | None = None
    mistral_timeout_seconds: float = 45
    mistral_max_attempts: int = 3
    jina_embedding_model: str = "jina-code-embeddings-0.5b"
    jina_embedding_dimensions: int = 896
    jina_timeout_seconds: float = 45
    jina_max_attempts: int = 3
    local_embedding_model: str = "local-hash-v1"
    local_embedding_dimensions: int = 1024
    eval_fixture_root: str | None = None
    ingestion_staging_dir: str = ".ingestion-staging"

    @field_validator("allowed_origins")
    @classmethod
    def validate_allowed_origins(cls, value: str) -> str:
        origins = [origin.strip().rstrip("/") for origin in value.split(",") if origin.strip()]
        if not origins or "*" in origins:
            raise ValueError("ALLOWED_ORIGINS must contain explicit origins and cannot include '*'")
        for origin in origins:
            if not origin.startswith(("http://", "https://")) or "://" not in origin:
                raise ValueError("ALLOWED_ORIGINS entries must be HTTP(S) origins")
            authority = origin.partition("://")[2]
            if not authority or any(char in authority for char in "/?#"):
                raise ValueError("ALLOWED_ORIGINS entries must not contain paths or queries")
        return ",".join(origins)

    @field_validator("mistral_embedding_dimensions")
    @classmethod
    def validate_embedding_dimensions(cls, value: int) -> int:
        if value <= 0:
            raise ValueError("MISTRAL_EMBEDDING_DIMENSIONS must be positive")
        return value

    @field_validator("local_embedding_dimensions")
    @classmethod
    def validate_local_embedding_dimensions(cls, value: int) -> int:
        if value <= 0:
            raise ValueError("LOCAL_EMBEDDING_DIMENSIONS must be positive")
        return value

    @model_validator(mode="after")
    def validate_auth_configuration(self) -> "Settings":
        if self.access_token_minutes <= 0 or self.refresh_token_days <= 0:
            raise ValueError("JWT token lifetimes must be positive")
        if self.jwt_secret_key and len(self.jwt_secret_key.encode("utf-8")) < 32:
            raise ValueError("JWT_SECRET_KEY must contain at least 32 UTF-8 bytes")
        if self.environment.casefold() == "production" and not self.jwt_secret_key:
            raise ValueError("JWT_SECRET_KEY is required in production")
        return self

    @property
    def cors_origins(self) -> list[str]:
        return self.allowed_origins.split(",")

    @property
    def secure_cookies(self) -> bool:
        return self.environment.casefold() == "production"

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        env_ignore_empty=True,
        extra="ignore",
    )


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
