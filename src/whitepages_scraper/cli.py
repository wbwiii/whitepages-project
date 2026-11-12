"""Command-line entry point.

    wp-scrape init-db
    wp-scrape run data/addresses.xlsx
    wp-scrape run data/addresses.csv --dry-run
"""

import argparse
import logging
import sys
import time

from . import db
from .config import load_settings
from .input_reader import InputFileError, read_addresses
from .scraper import WhitepagesApiClient, WhitepagesFatalError

log = logging.getLogger("whitepages_scraper")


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

    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s")
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
