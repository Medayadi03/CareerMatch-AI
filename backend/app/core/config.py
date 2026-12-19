from typing import Literal

from pydantic import Field, field_validator, model_validator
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
    # 2 requests at once: ~22 tokens/s each (measured 2026-12-12), so a 1 500-token answer
    # needs ~70 s; at 60 s, long sections were dropped (6 timeouts in one search).
    llm_request_timeout_seconds: float = Field(default=120, gt=0, le=300)
    llm_max_parallel: int = Field(default=1, ge=1, le=8)  # match OLLAMA_NUM_PARALLEL
    llm_cache_entries: int = Field(default=512, ge=0, le=10_000)  # 0 disables caching
    # Multi-level cache (app/cache): L1 memory, L2 local Redis, L3 disk for public data.
    # User's choice (2026-12-08): CV-derived values expire from Redis after 1 hour at most.
    redis_url: str | None = Field(default=None, pattern=r"^redis://[a-z0-9.-]+:\d{1,5}/\d{1,2}$")
    cache_ttl_seconds: int = Field(default=3600, gt=0, le=3600)
    # Offer extraction holds no CV data (the offer's text only): 24 h in memory and Redis,
    # never on disk (user's choice 2026-12-12). CV-derived values keep the 1-hour limit.
    offer_cache_ttl_seconds: int = Field(default=86_400, gt=0, le=86_400)
    cache_disk_dir: str | None = None
    # Analysed CVs kept in the local PostgreSQL until replaced or deleted (user's choice
    # 2026-12-09). Unset: memory only, the CV expires after result_store_ttl_seconds.
    database_url: str | None = Field(default=None, pattern=r"^postgresql://\S+$")
    embedding_cache_entries: int = Field(default=4096, ge=0, le=100_000)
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
    # Every image offer is also read by a local VLM (user's choice, 2026-12-07); its text is
    # cross-checked by Tesseract. None = Tesseract alone (the VLM is skipped).
    vision_model: Literal["qwen2.5vl:3b"] | None = "qwen2.5vl:3b"
    vision_timeout_seconds: float = Field(default=120, gt=0, le=600)
    # Semantic matching (3.2): local embeddings through Ollama, model chosen by the user.
    embedding_model: Literal["bge-m3"] = "bge-m3"
    embedding_timeout_seconds: float = Field(default=60, gt=0, le=300)
    # Skill judge (app/matching/skill_judge.py): reranks and filters extracted terms
    # outside the taxonomy, with bge-m3 vectors. False = taxonomy rules alone.
    skill_judge_enabled: bool = True
    # Internship search agent (app/search): the candidate chooses how many offers are
    # analysed in detail (5 to 30, user's request 2026-12-09); this is the ceiling. Also the
    # pfebooks.com feed timeout.
    search_analyse_max: int = Field(default=30, ge=1, le=30)
    # Local catalogue of public offers extracted ahead (user's choice 2026-12-12): PostgreSQL
    # when DATABASE_URL is set, memory otherwise. The background worker is off by default
    # (tests, CI); compose turns it on. It waits whenever a candidate uses the model.
    catalog_ingestion: bool = False
    catalog_feed_seconds: int = Field(default=3600, ge=600, le=86_400)
    catalog_retention_days: int = Field(default=21, ge=1, le=90)
    # Subject documents (a company's catalogue of PFE subjects): longer than a CV or an offer,
    # and often scanned (user's request 2026-12-17: 120 pages; a 120-page scan is 15-40 MB).
    subject_pdf_max_pages: int = Field(default=120, ge=1, le=200)
    subject_pdf_max_bytes: int = Field(default=50 * 1024 * 1024, gt=0, le=100 * 1024 * 1024)
    subject_pdf_max_characters: int = Field(default=600_000, gt=0, le=2_000_000)
    subject_parse_timeout_seconds: float = Field(default=60, gt=0, le=300)
    # Scanned pages read by Tesseract (local, no model): off only to keep CI fast if needed.
    subject_ocr: bool = True
    # Local model pointing at subject/domain lines when the layout rules hesitate (ADR-051)
    subject_structure_agent: bool = True
    # Local model naming the role of offer headings outside the vocabulary (ADR-052):
    # CV x Offre (text, PDF, screenshot), offer search and catalogue subjects.
    offer_role_agent: bool = True
    # Second agent checking every extraction, discussion with the extractor (ADR-055).
    offer_review_agent: bool = True
    # spaCy model reading the grammar of offers (ADR-053); '' = rules only. Already installed.
    offer_nlp_model: str = "fr_core_news_sm"
    # Load it at start-up (about 7-9 s) so the first offer does not wait; off in tests.
    offer_nlp_warm_up: bool = True
    pfebooks_timeout_seconds: float = Field(default=20, gt=0, le=60)
    # Built student site (frontend/dist), served on / by the same container. Absent folder
    # (tests, local backend without a build): the API runs alone.
    web_dir: str | None = "/app/web"
    # Accounts (docs/AUTH.md, user's request 2026-12-10): every feature needs a signed-in
    # candidate. False only in tests (fixed local user); refused in any other environment.
    auth_required: bool = True
    session_hours: int = Field(default=12, ge=1, le=72)
    remember_days: int = Field(default=30, ge=1, le=90)
    # True when the site is served over HTTPS (the cookie is then never sent in clear).
    cookie_secure: bool = False

    @field_validator("vision_model", "redis_url", "cache_disk_dir", "database_url", mode="before")
    @classmethod
    def empty_means_none(cls, value: object) -> object:
        return None if isinstance(value, str) and value.strip().lower() in {"", "none"} else value

    @model_validator(mode="after")
    def auth_off_only_in_tests(self) -> "Settings":
        if not self.auth_required and self.app_env != "test":
            raise ValueError("AUTH_REQUIRED=false is only allowed with APP_ENV=test")
        return self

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
