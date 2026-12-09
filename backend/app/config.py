from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=BASE_DIR / ".env", extra="ignore")

    app_env: str = "development"
    database_url: str = f"sqlite:///{(BASE_DIR / 'data' / 'app.db').as_posix()}"
    cors_origins: list[str] = ["http://localhost:5173", "http://localhost:5180", "http://localhost:4173"]
    manager_signup_code: str = "NW-MGR-2026"
    session_ttl_hours: int = 12
    login_max_failures: int = 5
    login_lockout_minutes: int = 15

    # storage
    storage_backend: str = "local"  # local | s3
    upload_dir: Path = BASE_DIR / "data" / "uploads"
    s3_endpoint_url: str = ""
    s3_bucket: str = "ap-documents"
    s3_access_key: str = ""
    s3_secret_key: str = ""
    s3_region: str = "us-east-1"
    max_upload_bytes: int = 20 * 1024 * 1024
    seed_demo_users: bool | None = None  # None = on in development, off in production
    signup_max_per_hour: int = 10  # per client address
    maintenance_seconds: int = 600  # how often due follow-ups are flagged and expired sessions purged

    # extraction
    ocr_engine: str = "rapidocr"  # rapidocr | none
    ocr_dpi: int = 200
    ocr_min_text_chars: int = 30
    ocr_max_concurrent: int = 2  # OCR is CPU-heavy: at most this many pages are read at once
    ocr_page_timeout_seconds: float = 45.0
    ocr_retries: int = 1  # extra attempts for a page whose OCR call failed
    extraction_isolation: str | None = None  # "process" = read untrusted files in a worker process; "inline" = in the API process. None = process in production, inline otherwise
    extraction_timeout_seconds: float = 90.0
    extraction_memory_mb: int = 4096  # per worker (Linux only); 0 = no cap
    clamav_host: str = ""  # set to scan every upload with ClamAV; empty = no scanning
    clamav_port: int = 3310

    # integrations (fake providers until keys are filled in .env)
    llm_provider: str = "fake"  # fake | anthropic
    anthropic_api_key: str = ""
    anthropic_model: str = "claude-sonnet-5-5"
    mail_provider: str = "fake"  # fake | gmail
    gmail_client_id: str = ""
    gmail_client_secret: str = ""
    gmail_refresh_token: str = ""
    gmail_sender: str = ""
    gmail_poll_seconds: int = 60
    mail_webhook_secret: str = ""  # shared secret for POST /mail/inbound

    seed_file: Path = BASE_DIR / "app" / "seed" / "workspace.seed.json"


settings = Settings()
