"""Fake backend for trying the desktop window: `wp-scrape-ui --demo`.

Same function signatures as `pipeline`, but no API calls (nothing billed) and no
database writes. Results are made-up people, stable for a given address, with
short delays so the window behaves like a real run.
"""

import random
import time
from collections.abc import Callable

from .config import Settings
from .models import Address, Resident
from .pipeline import Cancelled, ProgressCallback

SETTINGS = Settings(database_url="", whitepages_api_key="demo", whitepages_api_base_url="",
                    whitepages_max_pages=1, request_delay_seconds=0)

FIRST = ["James", "Mary", "Robert", "Patricia", "Michael", "Linda", "David", "Susan", "Maria", "Kevin"]
MIDDLE = ["A", "L", "Marie", "J", None, None, None]
LAST = ["Sample", "Example", "Demo", "Testerson", "Placeholder", "Mockford"]


def lookup_address(settings: Settings, address: Address) -> list[Resident]:
    time.sleep(1.0)
    return _fake_residents(address)


def save_lookup(settings: Settings, address: Address, residents: list[Resident],
                label: str | None = None) -> None:
    time.sleep(0.5)


def run_batch(settings: Settings, label: str, addresses: list[Address],
              on_progress: ProgressCallback | None = None,
              should_stop: Callable[[], bool] | None = None) -> list[list[Resident]]:
    results = []
    for i, address in enumerate(addresses, start=1):
        if should_stop and should_stop():
            raise Cancelled(f"Stopped after {i - 1} of {len(addresses)} addresses")
        time.sleep(0.6)
        rng = random.Random(address.key)
        error = "Demo: simulated network error" if rng.random() < 0.1 else None
        residents = [] if error else _fake_residents(address)
        results.append(residents)
        if on_progress:
            on_progress(i, len(addresses), address, residents, error)
    return results


def _fake_residents(address: Address) -> list[Resident]:
    rng = random.Random(address.key)  # same address -> same fake people
    last = rng.choice(LAST)
    people = []
    firsts = rng.sample(FIRST, rng.choice([0, 1, 2, 2, 3, 4]))  # distinct names, like the real dedupe
    for first in firsts:
        phone = lambda: f"(555) 555-{rng.randint(0, 9999):04d}"  # noqa: E731
        people.append(Resident(
            first_name=first, middle_name=rng.choice(MIDDLE), last_name=last,
            age=rng.choice([None, *range(19, 90)]),
            cell_phone=phone() if rng.random() < 0.8 else None,
            home_phone=phone() if rng.random() < 0.5 else None,
            business_phone=phone() if rng.random() < 0.15 else None,
        ))
    return people
