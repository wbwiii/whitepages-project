"""Command-line entry point.

    wp-scrape init-db
    wp-scrape run data/addresses.xlsx
    wp-scrape run data/addresses.csv --dry-run
    wp-scrape lookup                      (prompts for the address)
    wp-scrape lookup --street "123 Main St" --city Seattle --state WA --zip 98101
    wp-scrape probe --street "123 Main St" --city Seattle --state WA --zip 98101
    wp-scrape run data/addresses.csv --excel results.xlsx   (also save the results to Excel)
    wp-scrape export residents.xlsx                         (save a database table to Excel)
    wp-scrape export all.xlsx --table residents --table scrape_runs
    wp-scrape export --list
"""

import argparse
import json
import logging
import sys
from datetime import datetime
from pathlib import Path

from . import db, excel, pipeline
from . import whitepages_mapping as mapping
from .config import load_settings
from .input_reader import InputFileError, read_addresses
from .models import Address, skipped_note
from .scraper import WhitepagesApiClient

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
        if not mapping.lives_at(record, address.address1):
            print(f"  - SKIPPED {pipeline.full_name(r)}: lives at {mapping.record_addresses(record)}")
            continue
        print(f"  - {pipeline.full_name(r)} | age {r.age} | home {r.home_phone} | cell {r.cell_phone} "
              f"| business {r.business_phone} | match {record.get('match_score')} by {record.get('matched_by')}")
    return 0


def cmd_ui(args: argparse.Namespace) -> int:
    from .gui import App  # imported here so the CLI never needs Tk unless asked

    App(demo=args.demo).mainloop()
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

    results: list = []
    try:
        pipeline.run_batch(load_settings(), str(args.input), unique,
                           on_progress=lambda _d, _t, address, residents, error:
                           results.append((address, list(residents), error)))
    finally:
        # Even a run that stopped early (quota, Ctrl+C) writes what it got.
        if args.excel and results:
            print(f"Saved results to {excel.save_lookups(args.excel, results)}")
    return 0


def cmd_lookup(args: argparse.Namespace) -> int:
    """Look up one manually entered address, save the residents, and print them."""
    try:
        address = _address_from_args_or_prompt(args)
    except ValueError as e:
        log.error("%s", e)
        return 2

    (residents,) = pipeline.run_batch(load_settings(), f"manual: {address.one_line()}", [address])

    print(f"\n{address.one_line()}: {len(residents)} resident(s) saved{skipped_note(residents)}")
    for r in residents:
        print(f"  - {pipeline.full_name(r)} | age {r.age} | home {r.home_phone} | cell {r.cell_phone} | business {r.business_phone}")
    if args.excel:
        print(f"Saved to {excel.save_lookups(args.excel, [(address, residents, None)])}")
    return 0


def cmd_export(args: argparse.Namespace) -> int:
    """Save database tables to an Excel file (one sheet per table)."""
    settings = load_settings()
    tables = pipeline.list_tables(settings)
    if args.list or not args.output:
        if not args.list:
            print("Give a file name to export to, e.g.  wp-scrape export residents.xlsx")
            print()
        print("Tables in the database:")
        for name, count in tables:
            print(f"  {name}  ({count} rows)")
        return 0 if args.list else 2
    names = args.table or ["residents"]
    unknown = sorted(set(names) - {name for name, _ in tables})
    if unknown:
        log.error("No such table: %s. Available: %s", ", ".join(unknown), ", ".join(n for n, _ in tables))
        return 2
    counts = pipeline.export_tables(settings, names, args.output)
    for name, count in counts.items():
        print(f"  {name}: {count} rows")
    print(f"Saved to {excel.excel_path(args.output)}")
    return 0


def _address_from_args_or_prompt(args: argparse.Namespace) -> Address:
    """Build an Address from the flags. If street, city or state is missing, prompt for
    every part that wasn't given (optional parts can be left blank)."""
    missing = [f"--{name}" for name in ("street", "city", "state") if getattr(args, name) is None]
    if missing and not sys.stdin.isatty():
        raise ValueError(f"Missing {', '.join(missing)} (and no terminal to prompt in)")

    def get(value: str | None, label: str, required: bool) -> str:
        if value is None and missing:
            value = input(f"{label}{'' if required else ' (optional)'}: ")
        value = (value or "").strip()
        if required and not value:
            raise ValueError(f"{label} is required")
        return value

    street = get(args.street, "Street", True)
    unit = get(args.unit, "Unit/Apt", False)
    city = get(args.city, "City", True)
    state = get(args.state, "State (2 letters)", True).upper()
    zip_code = get(args.zip, "Zip", False)

    if len(state) != 2 or not state.isalpha():
        raise ValueError(f"State must be a two-letter code like IL, got {state!r}")
    return Address(address1=street, address2=unit, city=city, state=state, zip_code=zip_code)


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
    p_run.add_argument("--excel", metavar="FILE", help="Also save the results to this Excel file")
    p_run.set_defaults(func=cmd_run)

    p_lookup = sub.add_parser("lookup", help="Look up one address you type in, save the residents to the "
                                             "database, and print them. Prompts for anything not given.")
    p_lookup.add_argument("--street")
    p_lookup.add_argument("--unit", help="Apartment/suite, appended to the street")
    p_lookup.add_argument("--city")
    p_lookup.add_argument("--state", help="Two-letter state code")
    p_lookup.add_argument("--zip")
    p_lookup.add_argument("--excel", metavar="FILE", help="Also save the results to this Excel file")
    p_lookup.set_defaults(func=cmd_lookup)

    p_export = sub.add_parser("export", help="Save database tables to an Excel file (one sheet per table)")
    p_export.add_argument("output", nargs="?", help="Excel file to write, e.g. residents.xlsx")
    p_export.add_argument("--table", action="append",
                          help="Table to export (repeat for several; default: residents)")
    p_export.add_argument("--list", action="store_true", help="Only list the tables and their row counts")
    p_export.set_defaults(func=cmd_export)

    p_probe = sub.add_parser("probe", help="Look up one address (one billed query), print results, "
                                           "save raw JSON to data/probes/. No database needed.")
    p_probe.add_argument("--street", required=True)
    p_probe.add_argument("--unit", help="Apartment/suite, appended to the street")
    p_probe.add_argument("--city", required=True)
    p_probe.add_argument("--state", required=True, help="Two-letter state code")
    p_probe.add_argument("--zip")
    p_probe.set_defaults(func=cmd_probe)

    p_ui = sub.add_parser("ui", help="Open the desktop window (same as the wp-scrape-ui command)")
    p_ui.add_argument("--demo", action="store_true",
                      help="Fake data: no API calls, no database, no .env needed")
    p_ui.set_defaults(func=cmd_ui)

    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s")
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
