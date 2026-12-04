from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file="../.env", extra="ignore")

    app_env: Literal["development", "test", "production"] = "development"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"
    cors_origins: list[str] = ["http://localhost:5173", "http://127.0.0.1:5173"]
    pdf_max_bytes: int = Field(default=10 * 1024 * 1024, gt=0)
    pdf_max_pages: int = Field(default=20, gt=0)
    pdf_max_characters: int = Field(default=200_000, gt=0)
    pdf_timeout_seconds: float = Field(default=15, gt=0)
    upload_timeout_seconds: float = Field(default=30, gt=0)
    pdf_max_concurrent: int = Field(default=2, ge=1, le=8)
    ollama_url: Literal["http://127.0.0.1:11434", "http://ollama:11434"] = "http://127.0.0.1:11434"
    # The instruct tag is the only one measured end-to-end (no hidden thinking tokens).
    ollama_model: Literal["qwen3:4b", "qwen3:4b-instruct", "qwen3:8b"] = "qwen3:4b-instruct"
    hybrid_timeout_seconds: float = Field(default=180, gt=0, le=600)
    hybrid_max_characters: int = Field(default=12000, gt=0, le=20000)
    ner_model: Literal["fr_core_news_sm"] = "fr_core_news_sm"
    # Sectioned LLM extraction (mode=llm). One bounded call per CV section.
    llm_request_timeout_seconds: float = Field(default=60, gt=0, le=300)
    llm_max_parallel: int = Field(default=1, ge=1, le=8)  # match OLLAMA_NUM_PARALLEL
    llm_cache_entries: int = Field(default=512, ge=0, le=10_000)  # 0 disables caching
    # Escalation tier for sections the primary model fails (None = single model).
    llm_fallback_model: Literal["qwen3:8b", "qwen2.5-coder:7b"] | None = None
    llm_prompt_style: Literal["static", "per_task"] = "static"
    # Recent analyses kept in memory only, for GET /api/v1/cv/{id}/details (0 disables).
    result_store_entries: int = Field(default=16, ge=0, le=256)
    result_store_ttl_seconds: float = Field(default=1800, gt=0, le=86_400)
    offer_max_characters: int = Field(default=20_000, gt=0, le=200_000)
    # Offers given as images (screenshots): local Tesseract OCR, isolated child process.
    ocr_languages: str = Field(default="fra+eng", pattern=r"^[a-z_]{3,8}(\+[a-z_]{3,8}){0,3}$")
    ocr_timeout_seconds: float = Field(default=30, gt=0, le=120)
    # Built student site (frontend/dist), served on / by the same container. Absent folder
    # (tests, local backend without a build): the API runs alone.
    web_dir: str | None = "/app/web"

    @field_validator("cors_origins")
    @classmethod
    def restrict_origins(cls, origins: list[str]) -> list[str]:
        from urllib.parse import urlsplit

        for origin in origins:
            parsed = urlsplit(origin)
            if (
                parsed.scheme not in {"http", "https"}
                or not parsed.hostname
                or parsed.username
                or parsed.password
                or parsed.path
                or parsed.query
                or parsed.fragment
                or "*" in origin
            ):
                raise ValueError("CORS origins must be explicit HTTP(S) origins without paths")
        return origins
