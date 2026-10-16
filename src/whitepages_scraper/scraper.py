"""Whitepages lookup.

Placeholder until we know how login and the address search page work. The rest of
the pipeline only depends on the `ResidentSource` interface, so the real
implementation (browser automation, HTTP, or an official API) can drop in here.
"""

from typing import Protocol

from .config import Settings
from .models import Address, Resident


class ResidentSource(Protocol):
    def login(self) -> None: ...

    def lookup(self, address: Address) -> list[Resident]: ...

    def close(self) -> None: ...


class WhitepagesScraper:
    def __init__(self, settings: Settings):
        self.settings = settings

    def login(self) -> None:
        if not (self.settings.whitepages_username and self.settings.whitepages_password):
            raise RuntimeError("WHITEPAGES_USERNAME / WHITEPAGES_PASSWORD are not set in .env")
        raise NotImplementedError("Whitepages login not implemented yet")

    def lookup(self, address: Address) -> list[Resident]:
        raise NotImplementedError("Whitepages address lookup not implemented yet")

    def close(self) -> None:
        pass
