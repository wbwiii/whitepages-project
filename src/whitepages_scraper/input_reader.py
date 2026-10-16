"""Read addresses from a CSV or Excel (.xlsx) file.

Column headers are matched case-insensitively against the aliases below, so files
with "Street Address", "Zip Code", etc. work without renaming columns.
"""

import csv
from collections.abc import Iterable, Iterator
from pathlib import Path

from .models import Address

COLUMN_ALIASES: dict[str, set[str]] = {
    "address1": {"address1", "address 1", "address line 1", "street", "address", "street address"},
    "address2": {"address2", "address 2", "address line 2", "unit", "apt", "apartment", "suite"},
    "city": {"city", "town"},
    "state": {"state", "st", "province"},
    "zip_code": {"zip code", "zip", "zipcode", "postal", "postal code", "postcode"},
}
REQUIRED = ("address1", "city", "state")


class InputFileError(ValueError):
    pass


def read_addresses(path: str | Path) -> list[Address]:
    path = Path(path)
    if not path.exists():
        raise InputFileError(f"Input file not found: {path}")

    suffix = path.suffix.lower()
    if suffix == ".csv":
        rows = _read_csv(path)
    elif suffix in (".xlsx", ".xlsm"):
        rows = _read_xlsx(path)
    else:
        raise InputFileError(f"Unsupported file type '{suffix}'. Use .csv or .xlsx.")

    return list(_rows_to_addresses(rows))


def _read_csv(path: Path) -> Iterator[list[str]]:
    # utf-8-sig strips the BOM Excel adds when saving as CSV.
    with path.open(newline="", encoding="utf-8-sig") as f:
        yield from csv.reader(f)


def _read_xlsx(path: Path) -> Iterator[list[str]]:
    from openpyxl import load_workbook

    wb = load_workbook(path, read_only=True, data_only=True)
    try:
        for row in wb.active.iter_rows(values_only=True):
            yield ["" if v is None else str(v) for v in row]
    finally:
        wb.close()


def _map_header(header: list[str]) -> dict[str, int]:
    mapping: dict[str, int] = {}
    for idx, name in enumerate(header):
        cleaned = name.strip().lower().replace("_", " ")
        for field, aliases in COLUMN_ALIASES.items():
            if cleaned in aliases and field not in mapping:
                mapping[field] = idx
    missing = [f for f in REQUIRED if f not in mapping]
    if missing:
        raise InputFileError(f"Missing required column(s): {', '.join(missing)}. Found headers: {header}")
    return mapping


def _rows_to_addresses(rows: Iterable[list[str]]) -> Iterator[Address]:
    rows = iter(rows)
    header = next(rows, None)
    if header is None:
        raise InputFileError("Input file is empty.")
    cols = _map_header(header)

    def get(row: list[str], field: str) -> str:
        idx = cols.get(field)
        if idx is None or idx >= len(row):
            return ""
        value = row[idx].strip()
        # Excel stores numeric zips as floats ("12345.0") and drops leading zeros.
        if field == "zip_code" and value:
            if value.endswith(".0"):
                value = value[:-2]
            if value.isdigit() and len(value) < 5:
                value = value.zfill(5)
        return value

    for row_num, row in enumerate(rows, start=2):
        if not any(cell.strip() for cell in row):
            continue
        address = Address(
            address1=get(row, "address1"),
            address2=get(row, "address2"),
            city=get(row, "city"),
            state=get(row, "state"),
            zip_code=get(row, "zip_code"),
            source_row=row_num,
        )
        if not (address.address1 and address.city and address.state):
            raise InputFileError(f"Row {row_num} is missing address1, city or state: {row}")
        yield address
