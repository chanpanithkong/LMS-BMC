from functools import lru_cache
from typing import List, Optional
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    APP_NAME: str = "Loan Management System"
    APP_VERSION: str = "1.0.0"
    API_V1_PREFIX: str = "/api/v1"
    ENVIRONMENT: str = "development"
    TZ: str = "Asia/Phnom_Penh"

    # Default to local SQLite async for instant zero-config local dev; overridden by DATABASE_URL in Docker/Prod
    DATABASE_URL: str = "sqlite+aiosqlite:///./lms_dev.db"

    JWT_SECRET_KEY: str = "lms_dev_only_secret_change_in_production_min_32_chars"
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 15
    REFRESH_TOKEN_EXPIRE_DAYS: int = 7

    CORS_ORIGINS: List[str] = [
        "http://localhost:3000",
        "http://127.0.0.1:3000",
        "http://localhost:8080",
        "http://127.0.0.1:8080",
        "http://localhost:3001",
        "http://127.0.0.1:3001",
        "http://localhost",
    ]

    DEFAULT_EXCHANGE_RATE_KHR: float = 4050.0
    DEFAULT_VAT_RATE_PCT: float = 10.0
    KHR_ROUNDING_STEP: int = 100
    CASH_CLOSING_TOLERANCE_USD: float = 2.00

    UPLOAD_DIR: str = "./uploads"
    MINIO_ENDPOINT: str = ""
    MINIO_ACCESS_KEY: str = ""
    MINIO_SECRET_KEY: str = ""

    ENABLE_BACKGROUND_WORKER: bool = True
    HOUSEKEEPING_INTERVAL_SECONDS: int = 300

    # Phase 6 hardening (NFR-SEC). None = decided by ENVIRONMENT (on in production).
    MFA_ENFORCED: Optional[bool] = None
    MFA_REQUIRED_ROLES: List[str] = ["SUPER_ADMIN", "SYSADMIN", "OWNER", "ACCT", "BRMGR", "CREDAPPR", "AUDITOR"]
    LOGIN_RATE_PER_MIN: int = 10        # per client IP (NFR-SEC-007)
    RESET_RATE_PER_15MIN: int = 5       # per client IP
    EXPORT_RATE_PER_HOUR: int = 20      # per user
    PAYMENT_RATE_PER_MIN: int = 120     # per user, money-moving commands
    ENABLE_API_DOCS: Optional[bool] = None
    BACKUP_DIR: str = "./backups"
    PUBLIC_APP_URL: str = "http://localhost:3000"

    # Phase 7 backlog
    EOD_SCHEDULE_ENABLED: bool = False   # run end of day automatically from the background worker
    PORTAL_TOKEN_MINUTES: int = 30        # borrower portal session (phone + one-time code)
    PORTAL_OTP_PER_IP_PER_HOUR: int = 20
    PORTAL_VERIFY_PER_MIN: int = 30       # code checks per client IP (the account itself locks after 10 wrong codes)
    GATEWAY_RUN_AS: str = "acct"         # user recorded on repayments the payment gateway posts automatically
    GATEWAY_RATE_PER_MIN: int = 600       # webhook calls per client IP
    EOD_SCHEDULE_TIME: str = "23:30"     # local time (TZ); before it the scheduler closes yesterday, after it today
    EOD_RUN_AS: str = "acct"             # active user recorded on scheduled runs (audit trail)
    EOD_RETRY_MINUTES: int = 60          # after a failed scheduled run, wait this long before trying again
    RATE_LIMIT_BACKEND: str = "memory"   # memory | database (shared counters for several API workers)
    REFRESH_TOKEN_IN_BODY: Optional[bool] = None  # None = off in production: the refresh token travels only in the HttpOnly cookie
    COOKIE_SECURE: Optional[bool] = None          # None = on in production

    @property
    def is_production(self) -> bool:
        return self.ENVIRONMENT.lower() in ("production", "prod")

    @property
    def mfa_enforced(self) -> bool:
        return self.is_production if self.MFA_ENFORCED is None else bool(self.MFA_ENFORCED)

    @property
    def api_docs_enabled(self) -> bool:
        return (not self.is_production) if self.ENABLE_API_DOCS is None else bool(self.ENABLE_API_DOCS)

    def production_problems(self) -> List[str]:
        """Settings that must not reach production (NFR-SEC-010); start-up refuses them there."""
        out = []
        if "dev_only" in self.JWT_SECRET_KEY or "change" in self.JWT_SECRET_KEY.lower() or len(self.JWT_SECRET_KEY) < 32:
            out.append("JWT_SECRET_KEY is the development default or shorter than 32 characters")
        if self.DATABASE_URL.startswith("sqlite"):
            out.append("DATABASE_URL points to SQLite; production uses PostgreSQL")
        if any(o.startswith("http://") and "localhost" not in o and "127.0.0.1" not in o for o in self.CORS_ORIGINS):
            out.append("CORS_ORIGINS contains a non-TLS origin")
        import os
        if not os.environ.get("FIELD_ENCRYPTION_KEY"):
            out.append("FIELD_ENCRYPTION_KEY is not set (ID numbers would be encrypted with the JWT key)")
        if self.MFA_ENFORCED is False:
            out.append("MFA_ENFORCED is switched off")
        return out


@lru_cache
def get_settings() -> Settings:
    return Settings()
