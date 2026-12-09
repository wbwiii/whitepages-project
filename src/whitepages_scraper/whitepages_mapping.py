"""Translate Whitepages Person Search v2 JSON into our `Resident` records.

Shapes follow the official OpenAPI schema (https://api.whitepages.com/openapi.json),
`PersonSearchV2ResponseDto`:

    {"results": [PersonSearchResultDto, ...],
     "metadata": {"result_count": 432, "page": 1, "page_size": 15}}

Each result has `id`, `name` (one full-name string), `is_dead`, `age`, and
`phones: [{"number", "type", "score"}]` among other fields. Unknown fields are
ignored, as the docs recommend, so additive API changes won't break parsing.
"""

import re
from typing import Any

from .models import Resident

# PhoneNumberTypeEnum: mobile, landline, voip, tollfree, unknown.
# voip/unknown aren't clearly home or cell, so they only fill an empty slot.
PHONE_TYPE_COLUMNS = {
    "mobile": "cell_phone",
    "landline": "home_phone",
    "tollfree": "business_phone",
}
UNTYPED_FILL_ORDER = ("home_phone", "cell_phone")

SUFFIXES = {"JR", "SR", "II", "III", "IV", "V", "VI"}


def extract_records(response: dict[str, Any] | list[Any]) -> list[dict[str, Any]]:
    """Return the raw person records in one page of a search response."""
    # Some doc examples show a bare list; the schema says {"results": [...]}. Accept both.
    records = response if isinstance(response, list) else response.get("results")
    if not isinstance(records, list):
        return []
    return [r for r in records if isinstance(r, dict)]


def has_more_pages(response: dict[str, Any] | list[Any]) -> bool | None:
    """True/False from `metadata.result_count`, or None if the response has no metadata."""
    meta = response.get("metadata") if isinstance(response, dict) else None
    if not isinstance(meta, dict):
        return None
    try:
        return int(meta["result_count"]) > int(meta["page"]) * int(meta["page_size"])
    except (KeyError, TypeError, ValueError):
        return None


def provider_id(record: dict[str, Any]) -> str | None:
    """The Whitepages person ID (e.g. "P1234567890"); null for rare unresolved records."""
    value = record.get("id")
    return str(value) if value else None


DIRECTIONALS = {"N", "S", "E", "W", "NE", "NW", "SE", "SW",
                "NORTH", "SOUTH", "EAST", "WEST", "NORTHEAST", "NORTHWEST", "SOUTHEAST", "SOUTHWEST"}


def street_signature(street: str) -> tuple[str, str] | None:
    """(house number, first word of the street name) for "123 N Main St" -> ("123", "MAIN").

    Street-type words (St/Street, Ave/Avenue) are ignored because the API and the
    input file often spell them differently. Returns None without a house number.
    """
    words = re.sub(r"[^\w\s-]", " ", street.upper()).split()
    if not words or not words[0][0].isdigit():
        return None
    number = words[0]
    rest = [w for w in words[1:] if w not in DIRECTIONALS]
    return number, (rest[0] if rest else "")


def record_addresses(record: dict[str, Any]) -> list[str]:
    """The street line ("123 Main St") of each current address on a person record."""
    lines = []
    for entry in record.get("current_addresses") or []:
        text = entry.get("address") if isinstance(entry, dict) else entry
        if isinstance(text, str) and text.strip():
            lines.append(text.split(",")[0].strip())
    return lines


def lives_at(record: dict[str, Any], street: str) -> bool:
    """True if one of the person's current addresses has the searched house number and street.

    Person search widens the search when nobody matches exactly, so it can return
    neighbours on the same street. A record with no current address can't be
    checked and is kept.
    """
    wanted = street_signature(street)
    lines = record_addresses(record)
    if wanted is None or not lines:
        return True
    number, name = wanted
    for line in lines:
        got = street_signature(line)
        if got and got[0] == number and (not name or not got[1] or got[1] == name):
            return True
    return False


def to_resident(record: dict[str, Any]) -> Resident | None:
    """Map one person record to a Resident.

    Returns None for records we don't store: deceased people, and names that
    can't be split into at least a first and last name.
    """
    if record.get("is_dead") is True:
        return None
    parts = split_name(record.get("name"))
    if parts is None:
        return None
    first, middle, last, suffix = parts

    age = record.get("age")
    resident = Resident(
        first_name=first,
        last_name=last,
        middle_name=middle,
        suffix=suffix,
        age=age if isinstance(age, int) and not isinstance(age, bool) else None,
        sex=None,  # Person Search v2 doesn't return sex/gender.
    )
    _assign_phones(resident, record.get("phones") or [])
    return resident


def split_name(full_name: Any) -> tuple[str, str | None, str, str | None] | None:
    """Split "John Robert Smith Jr" into (first, middle, last, suffix).

    The API returns one full-name string. Anything between the first and last
    word is treated as the middle name. Returns None if there's no last name.
    """
    if not isinstance(full_name, str):
        return None
    words = full_name.replace(",", " ").split()
    suffix = None
    if len(words) > 2 and words[-1].rstrip(".").upper() in SUFFIXES:
        suffix = words.pop().rstrip(".")
    if len(words) < 2:
        return None
    first, last = words[0], words[-1]
    middle = " ".join(words[1:-1]) or None
    return first, middle, last, suffix


def _assign_phones(resident: Resident, phones: list[Any]) -> None:
    """Fill home/cell/business phone. Phones arrive ordered by strength, so the first
    number seen for each column is kept."""
    untyped: list[str] = []
    for phone in phones:
        if not isinstance(phone, dict):
            continue
        number = " ".join(str(phone.get("number") or "").split())
        if not number:
            continue
        column = PHONE_TYPE_COLUMNS.get(str(phone.get("type") or "").lower())
        if column is None:
            untyped.append(number)
        elif getattr(resident, column) is None:
            setattr(resident, column, number)

    for number in untyped:
        if number in (resident.home_phone, resident.cell_phone, resident.business_phone):
            continue
        for column in UNTYPED_FILL_ORDER:
            if getattr(resident, column) is None:
                setattr(resident, column, number)
                break
