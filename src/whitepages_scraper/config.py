"""Settings loaded from environment variables (and a local .env file)."""

import os
from dataclasses import dataclass

from dotenv import load_dotenv


@dataclass(frozen=True)
class Settings:
    database_url: str
    whitepages_api_key: str
    whitepages_api_base_url: str
    whitepages_max_pages: int
    request_delay_seconds: float


def load_settings() -> Settings:
    load_dotenv()
    return Settings(
        database_url=os.getenv("DATABASE_URL", ""),
        whitepages_api_key=os.getenv("WHITEPAGES_API_KEY", ""),
        whitepages_api_base_url=os.getenv("WHITEPAGES_API_BASE_URL", "https://api.whitepages.com"),
        whitepages_max_pages=int(os.getenv("WHITEPAGES_MAX_PAGES", "10")),
        request_delay_seconds=float(os.getenv("REQUEST_DELAY_SECONDS", "1")),
    )
