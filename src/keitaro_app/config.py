import os
from dataclasses import dataclass, field
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from dotenv import load_dotenv
from sqlalchemy.engine import make_url

ADMIN_API_PATH = "/admin_api/v1"


def database_url() -> str:
    """Load and validate the PostgreSQL connection URL from the environment."""
    load_dotenv()
    url = os.environ.get("DATABASE_URL", "")
    if not url or make_url(url).drivername != "postgresql+psycopg":
        raise ValueError("DATABASE_URL must use postgresql+psycopg")
    return url


@dataclass(frozen=True)
class Settings:
    """Server settings for Keitaro, PostgreSQL and reporting."""

    tracker_url: str = field(metadata={"description": "Tracker base URL without the Admin API path."})
    api_key: str = field(repr=False, metadata={"description": "Server-side Keitaro Admin API key."})
    database_url: str = field(
        repr=False, metadata={"description": "SQLAlchemy PostgreSQL URL using the psycopg driver."}
    )
    report_timezone: str = field(
        default="Europe/Moscow", metadata={"description": "IANA time zone for daily click reports."}
    )

    @classmethod
    def from_env(cls) -> "Settings":
        """Load settings and normalize a tracker or Admin API URL to the tracker base URL."""
        load_dotenv()
        url = os.environ.get("KEITARO_URL", "").strip().rstrip("/")
        parsed = urlsplit(url)
        if (
            parsed.scheme not in {"http", "https"}
            or not parsed.hostname
            or (parsed.username or parsed.password or parsed.query or parsed.fragment)
        ):
            raise ValueError("KEITARO_URL must be an HTTP(S) tracker base URL")
        key = os.environ.get("KEITARO_API_KEY", "").strip()
        if not key:
            raise ValueError("KEITARO_API_KEY is required")
        timezone = os.environ.get("KEITARO_REPORT_TIMEZONE", "Europe/Moscow")
        ZoneInfo(timezone)
        return cls(url.removesuffix(ADMIN_API_PATH), key, database_url(), timezone)
