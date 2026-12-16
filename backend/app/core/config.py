from typing import List, Optional
from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import model_validator
from dotenv import load_dotenv
import os
import secrets
import logging

logger = logging.getLogger("researchgap.config")

BASE_DIR = Path(__file__).resolve().parent.parent.parent
env_file_path = BASE_DIR / ".env"
if env_file_path.exists():
    load_dotenv(dotenv_path=env_file_path, override=True)

_INSECURE_PLACEHOLDER_KEYS = {
    "",
    "default_secret_key_change_in_production_12345",
    "super_secret_jwt_key_change_this_for_production_2026",
    "production_secret_key_change_me",
    "changeme",
    "secret",
}

class Settings(BaseSettings):
    PROJECT_NAME: str = "ResearchLens.ai"
    VERSION: str = "1.0.0"
    API_V1_STR: str = "/api/v1"
    ENVIRONMENT: str = "development"  # "development" | "staging" | "production"
    DEMO_MODE: bool = False  # Must be explicitly enabled; never active by default

    SECRET_KEY: str = ""
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60 * 24 * 7  # 7 days

    # CORS (Explicit origins required when allow_credentials=True)
    BACKEND_CORS_ORIGINS: List[str] = [
        "http://localhost:3000",
        "http://127.0.0.1:3000",
        "http://localhost:3005",
        "http://127.0.0.1:3005",
    ]

    # Database
    DATABASE_URL: str = "sqlite:///./research_platform.db"

    # External APIs
    SERPAPI_API_KEY: Optional[str] = None
    SEMANTIC_SCHOLAR_API_KEY: Optional[str] = None
    SCOPUS_API_KEY: Optional[str] = None
    PAPERSWITHCODE_API_KEY: Optional[str] = None
    UNPAYWALL_EMAIL: str = "research-doi@researchlens.ai"

    # Models & AI Providers
    AI_PROVIDER: str = "openai"  # "openai" | "gemini" | "groq" | "ollama" | "cloudflare"
    OPENAI_API_KEY: Optional[str] = None
    LLM_MODEL: str = "gpt-4o-mini"
    OPENAI_MODEL: str = "gpt-4o-mini"

    # Google Gemini
    GEMINI_API_KEY: Optional[str] = None
    GEMINI_MODEL: str = "gemini-1.5-flash"

    # Groq (Ultra-fast free LLaMA 3.3)
    GROQ_API_KEY: Optional[str] = None
    GROQ_MODEL: str = "llama-3.3-70b-versatile"

    # Cloudflare Workers AI (Free tier: 10,000 Neurons/day)
    CLOUDFLARE_ACCOUNT_ID: Optional[str] = None
    CLOUDFLARE_API_TOKEN: Optional[str] = None
    CLOUDFLARE_MODEL: str = "@cf/meta/llama-3.1-8b-fast-v2"

    # Ollama
    OLLAMA_BASE_URL: str = "http://localhost:11434"
    OLLAMA_MODEL: str = "llama3:latest"
    EXTRACTION_LLM_MODEL: str = "gpt-4o-mini"
    EMBEDDING_MODEL_NAME: str = "BAAI/bge-small-en-v1.5"
    USE_LOCAL_EMBEDDINGS: bool = True

    # Upload & Storage
    UPLOAD_DIR: str = "./storage/uploads"
    MAX_UPLOAD_SIZE_MB: int = 50

    # Neon Object Storage / S3 Bucket Settings (Optional)
    NEON_OBJECT_STORAGE_ENDPOINT: Optional[str] = None
    NEON_OBJECT_STORAGE_BUCKET: Optional[str] = None
    NEON_OBJECT_STORAGE_ACCESS_KEY: Optional[str] = None
    NEON_OBJECT_STORAGE_SECRET_KEY: Optional[str] = None
    NEON_OBJECT_STORAGE_REGION: str = "auto"

    @model_validator(mode="after")
    def validate_security_settings(self) -> "Settings":
        env = (self.ENVIRONMENT or "development").strip().lower()
        key = (self.SECRET_KEY or "").strip()

        if env == "production":
            if key in _INSECURE_PLACEHOLDER_KEYS or len(key) < 32:
                raise ValueError(
                    "Production configuration error: SECRET_KEY must be set to a strong non-default value (>= 32 characters)."
                )
            if self.DEMO_MODE:
                raise ValueError("Production configuration error: DEMO_MODE cannot be enabled in production.")
            if "*" in self.BACKEND_CORS_ORIGINS:
                raise ValueError("Production configuration error: Wildcard '*' CORS origin is disallowed.")
        else:
            if not key:
                # Generate ephemeral per-process cryptographic key for unconfigured local runs
                self.SECRET_KEY = secrets.token_urlsafe(32)
                logger.warning("SECRET_KEY not configured; generated ephemeral development key.")
            elif key in _INSECURE_PLACEHOLDER_KEYS:
                logger.warning("Using non-production placeholder SECRET_KEY in %s mode.", env)

        return self

    model_config = SettingsConfigDict(
        case_sensitive=True,
        env_file=".env",
        extra="ignore",
    )

settings = Settings()

# Ensure upload directory exists
os.makedirs(settings.UPLOAD_DIR, exist_ok=True)
