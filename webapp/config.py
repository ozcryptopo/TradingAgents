"""Settings for the hosted dashboard, read from the environment.

Every value has a TA_WEB_ prefix so it cannot collide with the TRADINGAGENTS_*
settings that control the analysis itself.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path

_HEX_COLOR = re.compile(r"^#[0-9a-fA-F]{6}$")


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


def _env_int(name: str, default: int, low: int, high: int) -> int:
    raw = _env(name)
    if not raw:
        return default
    value = int(raw)
    if not low <= value <= high:
        raise ValueError(f"{name} must be between {low} and {high}, got {value}")
    return value


def _env_bool(name: str, default: bool) -> bool:
    raw = _env(name).lower()
    if not raw:
        return default
    if raw in ("1", "true", "yes", "on"):
        return True
    if raw in ("0", "false", "no", "off"):
        return False
    raise ValueError(f"{name} must be true or false, got {raw!r}")


def _color(name: str, default: str) -> str:
    value = _env(name, default)
    if not _HEX_COLOR.fullmatch(value):
        raise ValueError(f"{name} must be a hex color like #1f6feb, got {value!r}")
    return value


@dataclass(frozen=True)
class Brand:
    """White-label branding shown on every page and in emails."""

    name: str = "AI Market Research"
    tagline: str = "Multi-agent AI research reports"
    logo_url: str = ""
    primary_color: str = "#1f6feb"
    accent_color: str = "#0b1f3a"
    support_email: str = ""
    company_name: str = ""

    @classmethod
    def from_env(cls) -> Brand:
        logo = _env("TA_WEB_BRAND_LOGO_URL")
        if logo and not (logo.startswith("https://") or logo.startswith("/static/")):
            raise ValueError("TA_WEB_BRAND_LOGO_URL must start with https:// or /static/")
        return cls(
            name=_env("TA_WEB_BRAND_NAME", cls.name),
            tagline=_env("TA_WEB_BRAND_TAGLINE", cls.tagline),
            logo_url=logo,
            primary_color=_color("TA_WEB_BRAND_PRIMARY_COLOR", cls.primary_color),
            accent_color=_color("TA_WEB_BRAND_ACCENT_COLOR", cls.accent_color),
            support_email=_env("TA_WEB_BRAND_SUPPORT_EMAIL"),
            company_name=_env("TA_WEB_BRAND_COMPANY_NAME"),
        )


@dataclass(frozen=True)
class Settings:
    secret_key: str
    data_dir: Path
    base_url: str = ""
    secure_cookies: bool = True
    max_concurrent_runs: int = 2
    run_timeout_minutes: int = 60
    daily_run_hour_utc: int = 13
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_from: str = ""
    brand: Brand = field(default_factory=Brand)

    @property
    def db_path(self) -> Path:
        return self.data_dir / "dashboard.sqlite3"

    @property
    def runs_dir(self) -> Path:
        return self.data_dir / "runs"

    @property
    def email_enabled(self) -> bool:
        return bool(self.smtp_host and self.smtp_from)

    @classmethod
    def from_env(cls) -> Settings:
        secret = _env("TA_WEB_SECRET_KEY")
        if len(secret) < 32:
            raise ValueError(
                "TA_WEB_SECRET_KEY must be set to a random value of at least 32 characters "
                "(the installer generates one; or run: python -c \"import secrets; "
                "print(secrets.token_urlsafe(48))\")"
            )
        default_dir = Path.home() / ".tradingagents" / "web"
        return cls(
            secret_key=secret,
            data_dir=Path(_env("TA_WEB_DATA_DIR") or default_dir),
            base_url=_env("TA_WEB_BASE_URL").rstrip("/"),
            secure_cookies=_env_bool("TA_WEB_SECURE_COOKIES", True),
            max_concurrent_runs=_env_int("TA_WEB_MAX_CONCURRENT_RUNS", 2, 1, 32),
            run_timeout_minutes=_env_int("TA_WEB_RUN_TIMEOUT_MINUTES", 60, 5, 600),
            daily_run_hour_utc=_env_int("TA_WEB_DAILY_RUN_HOUR_UTC", 13, 0, 23),
            smtp_host=_env("TA_WEB_SMTP_HOST"),
            smtp_port=_env_int("TA_WEB_SMTP_PORT", 587, 1, 65535),
            smtp_user=_env("TA_WEB_SMTP_USER"),
            smtp_password=_env("TA_WEB_SMTP_PASSWORD"),
            smtp_from=_env("TA_WEB_SMTP_FROM"),
            brand=Brand.from_env(),
        )
