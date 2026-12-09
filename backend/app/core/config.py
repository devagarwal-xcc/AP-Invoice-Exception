"""Application settings, read from environment variables (prefix ``AP_``) or ``backend/.env``."""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict

from app import __version__

BACKEND_DIR = Path(__file__).resolve().parents[2]
DEFAULT_DATABASE_URL = f"sqlite:///{(BACKEND_DIR / 'data' / 'ap.db').as_posix()}"
# Sample documents for testing uploads (10 scenarios, 26 files; regenerate with npm run samples).
DEFAULT_SAMPLES_DIR = BACKEND_DIR / "app" / "seed" / "sample-docs"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="AP_", env_file=".env", extra="ignore")

    app_name: str = "AP Invoice Exception API"
    version: str = __version__
    environment: str = "development"
    api_v1_prefix: str = "/api/v1"
    cors_origins: list[str] = ["http://localhost:5173", "http://localhost:4173"]
    # SQLAlchemy URL. SQLite file in backend/data/ for local development; Postgres in production,
    # e.g. postgresql+psycopg://user:password@host:5432/ap
    database_url: str = DEFAULT_DATABASE_URL
    database_echo: bool = False
    # Demo-only commands (reset to the seed, "Process new invoice" samples). Turn off outside demos.
    demo_mode: bool = True

    # Documents (phase 6). Uploaded files are kept on disk under upload_dir (git-ignored).
    upload_dir: Path = BACKEND_DIR / "data" / "uploads"
    samples_dir: Path = DEFAULT_SAMPLES_DIR
    max_upload_mb: int = 20
    # OCR for scans and photos: "auto" uses PaddleOCR when installed (in this Python, or the one in ocr_python),
    # "off" never runs OCR. Everything runs on this machine; no document is sent to a cloud service.
    ocr_engine: Literal["auto", "off"] = "auto"
    ocr_python: str | None = None  # e.g. C:/ocr-venv/Scripts/python.exe (a Python 3.12 venv with requirements-ocr.txt)
    ocr_lang: str = "en"
    ocr_timeout_seconds: int = 180


@lru_cache
def get_settings() -> Settings:
    return Settings()
