from functools import lru_cache
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="APP_",
        env_file=BACKEND_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "Vehicle Claim Assessment API"
    environment: Literal["local", "test", "production"] = "local"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    database_url: SecretStr | None = None
    database_ssl: bool = False
    database_ssl_ca: str | None = None
    jwt_secret: SecretStr | None = None
    llm_api_key: SecretStr | None = None
    tavily_api_key: SecretStr | None = None
    llm_base_url: str = "https://api.openai.com/v1"
    claim_intake_model: str = "gemini-2.5-flash"
    damage_assessment_model: str = "qwen.qwen3-vl-235b-a22b"
    policy_extraction_model: str = "gemini-2.5-flash-lite"
    policy_interpretation_model: str = "claude-sonnet-5"
    estimate_extraction_model: str = "gemini-2.5-flash"
    estimate_validation_model: str = "claude-sonnet-5"
    market_estimation_model: str = "claude-sonnet-5"
    fraud_analysis_model: str = "claude-sonnet-5"
    investigator_model: str = "claude-sonnet-5"
    agent_trace_enabled: bool = False
    jwt_issuer: str = "vehicle-claim-assessment-api"
    jwt_audience: str = "vehicle-claim-assessment-client"
    jwt_expiration_minutes: int = Field(default=30, gt=0, le=1440)
    evidence_storage_path: Path = BACKEND_ROOT / "data" / "evidence"
    cors_allowed_origins: str = "http://localhost:4200,http://127.0.0.1:4200"
    insurer_api_base_url: str | None = None
    insurer_api_key: SecretStr | None = None
    strict_policy_verification: bool = False

    @field_validator("insurer_api_base_url")
    @classmethod
    def validate_insurer_api_base_url(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip().rstrip("/")
        if not stripped:
            return None
        parsed = urlsplit(stripped)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise ValueError("APP_INSURER_API_BASE_URL must be a valid HTTP(S) URL.")
        return stripped

    @field_validator("database_url")
    @classmethod
    def validate_database_url(cls, value: SecretStr | None) -> SecretStr | None:
        if value is not None and not value.get_secret_value().startswith("mysql+asyncmy://"):
            raise ValueError("APP_DATABASE_URL must use the mysql+asyncmy:// scheme")
        return value

    @field_validator("cors_allowed_origins")
    @classmethod
    def validate_cors_allowed_origins(cls, value: str) -> str:
        origins = [origin.strip().rstrip("/") for origin in value.split(",") if origin.strip()]
        if not origins or "*" in origins:
            raise ValueError("APP_CORS_ALLOWED_ORIGINS must contain explicit HTTP(S) origins.")
        for origin in origins:
            parsed = urlsplit(origin)
            if (
                parsed.scheme not in {"http", "https"}
                or not parsed.netloc
                or parsed.path
                or parsed.username
                or parsed.password
                or parsed.query
                or parsed.fragment
            ):
                raise ValueError("Each CORS origin must be an origin without a path.")
        return ",".join(origins)

    @property
    def cors_origins(self) -> list[str]:
        return [origin for origin in self.cors_allowed_origins.split(",") if origin]


@lru_cache
def get_settings() -> Settings:
    return Settings()
