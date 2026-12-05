"""Command-line entry point.

    wp-scrape init-db
    wp-scrape run data/addresses.xlsx
    wp-scrape run data/addresses.csv --dry-run
    wp-scrape probe --street "123 Main St" --city Seattle --state WA --zip 98101
"""

import argparse
import json
import logging
import sys
import time
from datetime import datetime
from pathlib import Path

from . import db
from . import whitepages_mapping as mapping
from .config import load_settings
from .input_reader import InputFileError, read_addresses
from .models import Address
from .scraper import WhitepagesApiClient, WhitepagesFatalError

log = logging.getLogger("whitepages_scraper")

PROBE_DIR = Path("data") / "probes"


def cmd_probe(args: argparse.Namespace) -> int:
    """One billed API call for one address: print what we'd store and save the raw JSON."""
    address = Address(address1=args.street, address2=args.unit or "", city=args.city,
                      state=args.state, zip_code=args.zip or "")
    client = WhitepagesApiClient(load_settings())
    try:
        client.login()
        raw = client.search_page(address, page=1)
    finally:
        client.close()

    PROBE_DIR.mkdir(parents=True, exist_ok=True)
    out = PROBE_DIR / f"probe-{datetime.now():%Y%m%d-%H%M%S}.json"
    out.write_text(json.dumps(raw, indent=2), encoding="utf-8")

    records = mapping.extract_records(raw)
    meta = raw.get("metadata") if isinstance(raw, dict) else None
    print(f"Address:  {address.one_line()}")
    print(f"Results:  {len(records)} on this page; metadata: {meta}")
    print(f"Raw JSON: {out}")
    for record in records:
        r = mapping.to_resident(record)
        if r is None:
            print(f"  - SKIPPED {record.get('name')!r} (deceased={record.get('is_dead')})")
            continue
        name = " ".join(p for p in (r.first_name, r.middle_name, r.last_name, r.suffix) if p)
        print(f"  - {name} | age {r.age} | home {r.home_phone} | cell {r.cell_phone} "
              f"| business {r.business_phone} | match {record.get('match_score')} by {record.get('matched_by')}")
    return 0


def cmd_init_db(args: argparse.Namespace) -> int:
    settings = load_settings()
    with db.connect(settings.database_url) as conn:
        db.init_schema(conn)
    log.info("Schema created/updated.")
    return 0


def cmd_run(args: argparse.Namespace) -> int:
    try:
        addresses = read_addresses(args.input)
    except InputFileError as e:
        log.error("%s", e)
        return 2

    # De-duplicate while keeping file order.
    unique = list({a.key: a for a in addresses}.values())
    if args.limit:
        unique = unique[: args.limit]
    log.info("Read %d addresses (%d unique) from %s", len(addresses), len(unique), args.input)

    if args.dry_run:
        for a in unique:
            print(f"row {a.source_row}: {a.one_line()}")
        return 0

    settings = load_settings()
    scraper = WhitepagesApiClient(settings)
    with db.connect(settings.database_url) as conn:
        run_id = db.start_run(conn, str(args.input), len(unique))
        try:
            scraper.login()
            for i, address in enumerate(unique, start=1):
                try:
                    residents = scraper.lookup(address)
                except WhitepagesFatalError:
                    raise
                except Exception:
                    log.exception("Lookup failed for row %s: %s", address.source_row, address.one_line())
                    residents = []
                db.save_results(conn, run_id, address, residents)
                log.info("[%d/%d] %s -> %d resident(s)", i, len(unique), address.one_line(), len(residents))
                if i < len(unique):
                    time.sleep(settings.request_delay_seconds)
        except BaseException as e:
            db.finish_run(conn, run_id, "failed", repr(e))
            raise
        finally:
            scraper.close()
        db.finish_run(conn, run_id, "succeeded")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="wp-scrape", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("-v", "--verbose", action="store_true")
    sub = parser.add_subparsers(dest="command", required=True)

    p_init = sub.add_parser("init-db", help="Create tables in the configured Postgres database")
    p_init.set_defaults(func=cmd_init_db)

    p_run = sub.add_parser("run", help="Look up residents for every address in a CSV/XLSX file")
    p_run.add_argument("input", help="Path to a .csv or .xlsx file")
    p_run.add_argument("--dry-run", action="store_true", help="Only parse the file and print addresses")
    p_run.add_argument("--limit", type=int, help="Process at most N addresses (handy for testing)")
    p_run.set_defaults(func=cmd_run)

    p_probe = sub.add_parser("probe", help="Look up one address (one billed query), print results, "
                                           "save raw JSON to data/probes/. No database needed.")
    p_probe.add_argument("--street", required=True)
    p_probe.add_argument("--unit", help="Apartment/suite, appended to the street")
    p_probe.add_argument("--city", required=True)
    p_probe.add_argument("--state", required=True, help="Two-letter state code")
    p_probe.add_argument("--zip")
    p_probe.set_defaults(func=cmd_probe)

    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s")
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
