"""Plain data types shared by the reader, scraper and database layers."""

import re
from dataclasses import dataclass


def _norm(value: str | None) -> str:
    return re.sub(r"\s+", " ", (value or "").strip()).upper()


@dataclass(frozen=True)
class Address:
    address1: str
    city: str
    state: str
    zip_code: str = ""
    address2: str = ""
    source_row: int | None = None  # row number in the input file, for error messages

    @property
    def key(self) -> str:
        """Normalized key used to de-duplicate addresses in the input file."""
        zip5 = _norm(self.zip_code)[:5]
        return "|".join([_norm(self.address1), _norm(self.address2), _norm(self.city), _norm(self.state), zip5])

    def one_line(self) -> str:
        street = f"{self.address1} {self.address2}".strip()
        return f"{street}, {self.city}, {self.state} {self.zip_code}".strip()


@dataclass
class Resident:
    first_name: str
    last_name: str
    middle_name: str | None = None
    suffix: str | None = None
    home_phone: str | None = None
    cell_phone: str | None = None
    business_phone: str | None = None
    age: int | None = None
    sex: str | None = None
