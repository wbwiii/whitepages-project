"""Write lookup results and database tables to .xlsx files that open in Excel."""

import re
from collections.abc import Iterable, Sequence
from datetime import date, datetime
from pathlib import Path
from typing import Any

from .models import Address, Resident

LOOKUP_HEADERS = ("Address1", "Address2", "City", "State", "Zip_Code",
                  "First_Name", "Middle_Name", "Last_Name", "Suffix", "Age",
                  "Home_Phone", "Cell_Phone", "Business_Phone", "Note")

MAX_COLUMN_WIDTH = 50
SHEET_NAME_BAD_CHARS = re.compile(r"[\[\]:*?/\\]")

# One looked-up address: what was searched, who was found, and the error if it failed.
LookupRow = tuple[Address, Sequence[Resident], str | None]
Sheet = tuple[str, Sequence[str], Iterable[Sequence[Any]]]


def lookup_rows(results: Iterable[LookupRow]) -> list[tuple]:
    """One row per person; an address with nobody (or a failed lookup) still gets a row."""
    rows = []
    for address, residents, error in results:
        where = (address.address1, address.address2 or None, address.city, address.state,
                 address.zip_code or None)
        if error:
            rows.append(where + (None,) * 8 + (f"Lookup failed: {error}",))
            continue
        if not residents:
            rows.append(where + (None,) * 8 + ("No residents found",))
            continue
        for r in residents:
            rows.append(where + (r.first_name, r.middle_name, r.last_name, r.suffix, r.age,
                                 r.home_phone, r.cell_phone, r.business_phone, None))
    return rows


def save_lookups(path: str | Path, results: Iterable[LookupRow]) -> Path:
    """Save lookup results to one sheet. Returns the path written."""
    return write_workbook(path, [("Residents", LOOKUP_HEADERS, lookup_rows(results))])


def excel_path(path: str | Path) -> Path:
    """The path actually written: .xlsx is added when the name doesn't end in it."""
    path = Path(path)
    return path if path.suffix.lower() == ".xlsx" else path.with_suffix(".xlsx")


def write_workbook(path: str | Path, sheets: Sequence[Sheet]) -> Path:
    """Write each (name, headers, rows) as a sheet with a bold, frozen header row."""
    from openpyxl import Workbook
    from openpyxl.styles import Font

    path = excel_path(path)
    wb = Workbook()
    wb.remove(wb.active)
    used: set[str] = set()
    for name, headers, rows in sheets:
        ws = wb.create_sheet(_sheet_name(name, used))
        ws.append(list(headers))
        for cell in ws[1]:
            cell.font = Font(bold=True)
        widths = [len(str(h)) for h in headers]
        for row in rows:
            values = [_cell_value(v) for v in row]
            ws.append(values)
            for i, v in enumerate(values[: len(widths)]):
                if v is not None:
                    widths[i] = max(widths[i], len(str(v)))
        for i, width in enumerate(widths, start=1):
            ws.column_dimensions[ws.cell(row=1, column=i).column_letter].width = min(width + 2, MAX_COLUMN_WIDTH)
        ws.freeze_panes = "A2"
        if headers:
            ws.auto_filter.ref = ws.dimensions
    if not wb.worksheets:
        wb.create_sheet("Empty")
    path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(path)
    return path


def _cell_value(value: Any) -> Any:
    """Excel can't store time zones; show timestamps in local time without one."""
    if isinstance(value, datetime) and value.tzinfo is not None:
        return value.astimezone().replace(tzinfo=None)
    if isinstance(value, (str, int, float, bool, date)) or value is None:
        return value
    return str(value)  # Decimal, UUID, JSON, etc.


def _sheet_name(name: str, used: set[str]) -> str:
    """Excel sheet names: max 31 chars, no []:*?/\\ and unique (case-insensitive)."""
    base = SHEET_NAME_BAD_CHARS.sub("_", name).strip() or "Sheet"
    candidate, n = base[:31], 2
    while candidate.lower() in used:
        suffix = f" ({n})"
        candidate, n = base[: 31 - len(suffix)] + suffix, n + 1
    used.add(candidate.lower())
    return candidate
