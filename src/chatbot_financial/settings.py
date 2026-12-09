from functools import lru_cache
from typing import Final
from zoneinfo import ZoneInfo

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

APP_TIMEZONE = ZoneInfo("America/Sao_Paulo")
GROQ_STRICT_STRUCTURED_OUTPUT_MODELS: Final[frozenset[str]] = frozenset(
    {
        "openai/gpt-oss-20b",
        "openai/gpt-oss-120b",
        "qwen/qwen3.8-27b",
        "meta-models/muse-spark-open",
    }
)


def supports_groq_strict_structured_output(model_name: str) -> bool:
    return model_name in GROQ_STRICT_STRUCTURED_OUTPUT_MODELS


class Settings(BaseSettings):
    database_url: str
    telegram_bot_token: SecretStr
    telegram_webhook_secret: SecretStr
    processing_stale_after_seconds: int = Field(default=300, gt=0)
    groq_api_key: SecretStr
    groq_guardrail_model: str = "qwen/qwen3.8-27b"
    groq_extractor_model: str = "openai/gpt-oss-20b"

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore
