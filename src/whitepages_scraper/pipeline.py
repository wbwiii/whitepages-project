"""Look up addresses and save residents: the shared core of the CLI and the desktop UI.

Nothing here prints or prompts; callers get progress through callbacks.
"""

import logging
import time
from collections.abc import Callable, Sequence
from pathlib import Path

from . import db, excel
from .config import Settings
from .models import Address, Resident
from .scraper import WhitepagesApiClient, WhitepagesFatalError

log = logging.getLogger(__name__)

# on_progress(done, total, address, residents, error_message_or_None)
ProgressCallback = Callable[[int, int, Address, list[Resident], str | None], None]


class Cancelled(Exception):
    """Raised by run_batch when should_stop() asked it to stop between addresses."""


def lookup_address(settings: Settings, address: Address) -> list[Resident]:
    """Look up one address without saving anything."""
    client = WhitepagesApiClient(settings)
    try:
        client.login()
        return client.lookup(address)
    finally:
        client.close()


def list_tables(settings: Settings) -> list[tuple[str, int]]:
    """(table name, row count) for each table in the database."""
    with db.connect(settings.database_url) as conn:
        return db.list_tables(conn)


def export_tables(settings: Settings, tables: Sequence[str], path: str | Path) -> dict[str, int]:
    """Save the chosen database tables to one Excel file, one sheet per table.
    Returns the number of rows written for each table."""
    if not tables:
        raise ValueError("Choose at least one table to export.")
    sheets, counts = [], {}
    with db.connect(settings.database_url) as conn:
        for table in tables:
            headers, rows = db.fetch_table(conn, table)
            sheets.append((table, headers, rows))
            counts[table] = len(rows)
    excel.write_workbook(path, sheets)
    return counts


def save_lookup(settings: Settings, address: Address, residents: list[Resident],
                label: str | None = None) -> None:
    """Save already-fetched residents for one address, recorded as its own scrape_runs row."""
    with db.connect(settings.database_url) as conn:
        run_id = db.start_run(conn, label or f"manual: {address.one_line()}", 1)
        try:
            db.save_results(conn, run_id, address, residents)
        except BaseException as e:
            db.finish_run(conn, run_id, "failed", repr(e))
            raise
        db.finish_run(conn, run_id, "succeeded")


def run_batch(
    settings: Settings,
    label: str,
    addresses: list[Address],
    on_progress: ProgressCallback | None = None,
    should_stop: Callable[[], bool] | None = None,
) -> list[list[Resident]]:
    """Look up each address, save its residents, and track the batch in scrape_runs.

    A failed lookup is logged and the batch carries on; a bad API key or exhausted
    quota stops the batch. If should_stop() returns True between addresses, the run
    is marked 'cancelled' and Cancelled is raised (addresses already done stay saved).
    Returns the residents found for each processed address, in order.
    """
    client = WhitepagesApiClient(settings)
    results: list[list[Resident]] = []
    total = len(addresses)
    with db.connect(settings.database_url) as conn:
        run_id = db.start_run(conn, label, total)
        try:
            client.login()
            for i, address in enumerate(addresses, start=1):
                if should_stop and should_stop():
                    raise Cancelled(f"Stopped after {i - 1} of {total} addresses")
                error = None
                try:
                    residents = client.lookup(address)
                except WhitepagesFatalError:
                    raise
                except Exception as e:
                    log.exception("Lookup failed for %s", describe(address))
                    residents, error = [], str(e)
                db.save_results(conn, run_id, address, residents)
                results.append(residents)
                log.info("[%d/%d] %s -> %d resident(s)", i, total, address.one_line(), len(residents))
                if on_progress:
                    on_progress(i, total, address, residents, error)
                if i < total:
                    _sleep(settings.request_delay_seconds, should_stop)
        except Cancelled as e:
            db.finish_run(conn, run_id, "cancelled", str(e))
            raise
        except BaseException as e:
            db.finish_run(conn, run_id, "failed", repr(e))
            raise
        finally:
            client.close()
        db.finish_run(conn, run_id, "succeeded")
    return results


def describe(address: Address) -> str:
    row = f"row {address.source_row}: " if address.source_row else ""
    return row + address.one_line()


def full_name(r: Resident) -> str:
    return " ".join(p for p in (r.first_name, r.middle_name, r.last_name, r.suffix) if p)


def _sleep(seconds: float, should_stop: Callable[[], bool] | None) -> None:
    """Sleep in short steps so a cancel request isn't stuck behind the delay."""
    end = time.monotonic() + seconds
    while (remaining := end - time.monotonic()) > 0:
        if should_stop and should_stop():
            return
        time.sleep(min(remaining, 0.2))
