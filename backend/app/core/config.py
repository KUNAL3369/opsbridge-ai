from functools import lru_cache
from typing import Literal
from urllib.parse import urlparse

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings for OpsBridge AI."""

    app_name: str = "OpsBridge AI"
    app_env: str = "development"
    app_host: str = "127.0.0.1"
    app_port: int = 8000
    cors_origins: str = "http://localhost:5173"

    postgres_db: str = "opsbridge"
    postgres_user: str = "opsbridge"
    postgres_password: str = "opsbridge_dev_password"
    postgres_host: str = "127.0.0.1"
    postgres_port: int = 5434
    database_url: str | None = None
    test_database_url: str | None = None
    db_echo: bool = False
    db_pool_pre_ping: bool = True

    llm_provider: str | None = None
    llm_model: str | None = None
    llm_api_key: SecretStr | None = None
    llm_base_url: str | None = None
    llm_timeout_seconds: float = Field(default=30.0, gt=0.0, le=120.0)
    llm_max_retries: int = Field(default=2, ge=0, le=3)
    llm_max_input_chars: int = Field(default=6000, ge=100, le=50000)

    embedding_provider: str | None = None
    embedding_model: str | None = None
    embedding_api_key: SecretStr | None = None
    embedding_base_url: str | None = None
    embedding_dimensions: int = Field(default=1536, ge=1, le=4096)
    embedding_batch_size: int = Field(default=32, ge=1, le=256)
    embedding_timeout_seconds: float = Field(default=30.0, gt=0.0, le=120.0)
    embedding_max_retries: int = Field(default=2, ge=0, le=3)

    knowledge_storage_dir: str = "storage/knowledge"
    knowledge_max_file_size_bytes: int = Field(
        default=10 * 1024 * 1024,
        ge=1024,
        le=50 * 1024 * 1024,
    )
    knowledge_max_pdf_pages: int = Field(default=200, ge=1, le=2000)
    knowledge_max_docx_uncompressed_bytes: int = Field(
        default=50 * 1024 * 1024,
        ge=1024 * 1024,
        le=200 * 1024 * 1024,
    )
    knowledge_chunk_size_tokens: int = Field(default=800, ge=50, le=4000)
    knowledge_chunk_overlap_tokens: int = Field(default=120, ge=0, le=1000)
    knowledge_search_top_k_default: int = Field(default=5, ge=1, le=50)
    knowledge_search_top_k_max: int = Field(default=20, ge=1, le=100)
    knowledge_search_min_similarity: float = Field(default=0.0, ge=-1.0, le=1.0)

    execution_stale_after_seconds: int = Field(default=300, ge=10, le=86400)

    session_cookie_name: str = "opsbridge_session"
    csrf_cookie_name: str = "opsbridge_csrf"
    csrf_header_name: str = "X-CSRF-Token"
    session_cookie_secure: bool | None = None
    session_cookie_samesite: Literal["lax", "strict", "none"] = "lax"
    session_absolute_ttl_hours: int = Field(default=168, ge=1, le=720)
    session_idle_ttl_minutes: int = Field(default=480, ge=5, le=10080)
    auth_password_min_length: int = Field(default=12, ge=8, le=128)
    auth_max_failed_attempts: int = Field(default=5, ge=2, le=20)
    auth_lockout_minutes: int = Field(default=15, ge=1, le=1440)
    auth_ip_rate_limit_attempts: int = Field(default=20, ge=3, le=500)
    auth_ip_rate_limit_window_seconds: int = Field(default=300, ge=10, le=3600)
    auth_allowed_origins: str | None = None

    model_config = SettingsConfigDict(
        env_file=(".env", "../.env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    @model_validator(mode="after")
    def validate_knowledge_and_auth_settings(self) -> "Settings":
        if self.knowledge_chunk_overlap_tokens >= self.knowledge_chunk_size_tokens:
            raise ValueError(
                "knowledge_chunk_overlap_tokens must be smaller than knowledge_chunk_size_tokens"
            )
        if self.knowledge_search_top_k_default > self.knowledge_search_top_k_max:
            raise ValueError(
                "knowledge_search_top_k_default cannot exceed knowledge_search_top_k_max"
            )
        if (
            self.app_env.strip().lower() == "production"
            and self.session_cookie_secure is False
        ):
            raise ValueError(
                "session_cookie_secure cannot be false when app_env is production"
            )
        if (
            self.session_cookie_samesite == "none"
            and not self.effective_session_cookie_secure
        ):
            raise ValueError(
                "session_cookie_samesite='none' requires secure cookies"
            )
        return self

    @property
    def effective_session_cookie_secure(self) -> bool:
        """Return whether session/CSRF cookies require HTTPS."""
        if self.session_cookie_secure is not None:
            return self.session_cookie_secure
        return self.app_env.strip().lower() not in {
            "development",
            "dev",
            "test",
            "testing",
            "local",
        }

    @property
    def cors_origins_list(self) -> list[str]:
        """Return configured CORS origins as a cleaned list."""
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    @property
    def effective_allowed_origins(self) -> frozenset[str]:
        """Return normalized allowed origins (scheme://host[:port]) for strict Origin checks."""
        raw_values = (
            [o.strip() for o in self.auth_allowed_origins.split(",") if o.strip()]
            if self.auth_allowed_origins
            else self.cors_origins_list
        )
        normalized: set[str] = set()
        for raw in raw_values:
            parsed = urlparse(raw)
            if parsed.scheme and parsed.netloc:
                normalized.add(f"{parsed.scheme.lower()}://{parsed.netloc.lower()}")
        return frozenset(normalized)

    @property
    def effective_database_url(self) -> str:
        """Return explicit DATABASE_URL or build one from POSTGRES_* settings."""
        if self.database_url:
            return self.database_url
        return (
            f"postgresql+psycopg://{self.postgres_user}:{self.postgres_password}"
            f"@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"
        )

    @property
    def effective_test_database_url(self) -> str:
        """Return explicit TEST_DATABASE_URL or build one targeting opsbridge_test."""
        if self.test_database_url:
            return self.test_database_url
        return (
            f"postgresql+psycopg://{self.postgres_user}:{self.postgres_password}"
            f"@{self.postgres_host}:{self.postgres_port}/opsbridge_test"
        )


@lru_cache
def get_settings() -> Settings:
    """Return a cached Settings instance."""
    return Settings()
