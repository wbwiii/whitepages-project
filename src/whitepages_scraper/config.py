"""Settings loaded from environment variables (and a local .env file)."""

import os
from dataclasses import dataclass

from dotenv import load_dotenv


@dataclass(frozen=True)
class Settings:
    database_url: str
    whitepages_username: str
    whitepages_password: str
    whitepages_base_url: str
    request_delay_seconds: float


def load_settings() -> Settings:
    load_dotenv()
    return Settings(
        database_url=os.getenv("DATABASE_URL", ""),
        whitepages_username=os.getenv("WHITEPAGES_USERNAME", ""),
        whitepages_password=os.getenv("WHITEPAGES_PASSWORD", ""),
        whitepages_base_url=os.getenv("WHITEPAGES_BASE_URL", "https://www.whitepages.com"),
        request_delay_seconds=float(os.getenv("REQUEST_DELAY_SECONDS", "5")),
    )
