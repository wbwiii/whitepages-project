"""Fake backend for trying the desktop window: `wp-scrape-ui --demo`.

Same function signatures as `pipeline`, but no API calls (nothing billed) and no
database access. Exporting tables writes a real .xlsx file, filled with fake rows. Results are made-up people, stable for a given address, with
short delays so the window behaves like a real run.
"""

import random
import time
from collections.abc import Callable, Sequence
from datetime import datetime, timedelta
from pathlib import Path

from . import excel
from .config import Settings
from .models import Address, LookupResult, Resident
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


DEMO_STREETS = ["100 Example St", "22 Sample Ave", "7 Demo Rd", "450 Placeholder Ln", "9 Mock Ct"]


def _demo_tables() -> dict[str, tuple[list[str], list[tuple]]]:
    now = datetime.now().replace(microsecond=0)
    resident_cols = ["id", "first_name", "middle_name", "last_name", "suffix", "address1", "address2",
                     "city", "state", "zip_code", "home_phone", "cell_phone", "business_phone", "age", "sex",
                     "created_at", "updated_at"]
    residents = []
    for street in DEMO_STREETS:
        address = Address(address1=street, city="Springfield", state="IL", zip_code="62701")
        for r in _fake_residents(address):
            residents.append((len(residents) + 1, r.first_name, r.middle_name, r.last_name, r.suffix,
                              street, None, "Springfield", "IL", "62701", r.home_phone, r.cell_phone,
                              r.business_phone, r.age, None, now, now))
    run_cols = ["id", "input_file", "started_at", "finished_at", "status", "addresses_total",
                "addresses_done", "residents_found", "error"]
    runs = [(1, "demo_addresses.csv", now - timedelta(days=1), now - timedelta(days=1, minutes=-3),
             "succeeded", 5, 5, len(residents), None),
            (2, "manual: 7 Demo Rd, Springfield, IL 62701", now, now, "succeeded", 1, 1, 2, None)]
    return {"residents": (resident_cols, residents), "scrape_runs": (run_cols, runs)}


def list_tables(settings: Settings) -> list[tuple[str, int]]:
    time.sleep(0.5)
    return [(name, len(rows)) for name, (_cols, rows) in _demo_tables().items()]


def export_tables(settings: Settings, tables: Sequence[str], path: str | Path) -> dict[str, int]:
    if not tables:
        raise ValueError("Choose at least one table to export.")
    time.sleep(0.5)
    data = _demo_tables()
    excel.write_workbook(path, [(t, *data[t]) for t in tables])
    return {t: len(data[t][1]) for t in tables}


def _fake_residents(address: Address) -> LookupResult:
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
    # Like the real API, sometimes neighbours come back too and are left out.
    return LookupResult(people, skipped_elsewhere=rng.choice([0, 0, 0, 1, 3]))
