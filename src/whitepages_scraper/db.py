"""Postgres access: schema setup, run tracking and resident upserts."""

from pathlib import Path

import psycopg
from psycopg import sql

from .models import Address, Resident

SCHEMA_PATH = Path(__file__).resolve().parents[2] / "sql" / "schema.sql"

# Must match the expressions in residents_person_address_uq (sql/schema.sql).
_CONFLICT_TARGET = """(
    (lower(first_name)), (lower(coalesce(middle_name, ''))), (lower(last_name)), (lower(coalesce(suffix, ''))),
    (lower(address1)), (lower(coalesce(address2, ''))), (coalesce(zip_code, ''))
)"""

_UPSERT_RESIDENT = f"""
INSERT INTO residents (first_name, middle_name, last_name, suffix,
                       address1, address2, city, state, zip_code,
                       home_phone, cell_phone, business_phone, age, sex)
VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
ON CONFLICT {_CONFLICT_TARGET} DO UPDATE SET
    city           = EXCLUDED.city,
    state          = EXCLUDED.state,
    home_phone     = coalesce(EXCLUDED.home_phone, residents.home_phone),
    cell_phone     = coalesce(EXCLUDED.cell_phone, residents.cell_phone),
    business_phone = coalesce(EXCLUDED.business_phone, residents.business_phone),
    age            = coalesce(EXCLUDED.age, residents.age),
    sex            = coalesce(EXCLUDED.sex, residents.sex),
    updated_at     = now()
"""


def connect(database_url: str) -> psycopg.Connection:
    if not database_url:
        raise RuntimeError("DATABASE_URL is not set. Copy .env.example to .env and fill it in.")
    return psycopg.connect(database_url)


def init_schema(conn: psycopg.Connection) -> None:
    conn.execute(SCHEMA_PATH.read_text(encoding="utf-8"))
    conn.commit()


def start_run(conn: psycopg.Connection, input_file: str, total: int) -> int:
    row = conn.execute(
        "INSERT INTO scrape_runs (input_file, addresses_total) VALUES (%s, %s) RETURNING id",
        (input_file, total),
    ).fetchone()
    conn.commit()
    return row[0]


def finish_run(conn: psycopg.Connection, run_id: int, status: str, error: str | None = None) -> None:
    conn.execute(
        "UPDATE scrape_runs SET finished_at = now(), status = %s, error = %s WHERE id = %s",
        (status, error, run_id),
    )
    conn.commit()


def save_results(conn: psycopg.Connection, run_id: int, address: Address, residents: list[Resident]) -> None:
    """Store one address's residents in a single transaction."""
    with conn.transaction():
        for r in residents:
            conn.execute(
                _UPSERT_RESIDENT,
                (r.first_name, r.middle_name or None, r.last_name, r.suffix or None,
                 address.address1, address.address2 or None, address.city, address.state,
                 address.zip_code or None,
                 r.home_phone, r.cell_phone, r.business_phone, r.age, r.sex),
            )
        conn.execute(
            """
            UPDATE scrape_runs
            SET addresses_done = addresses_done + 1, residents_found = residents_found + %s
            WHERE id = %s
            """,
            (len(residents), run_id),
        )


def list_tables(conn: psycopg.Connection) -> list[tuple[str, int]]:
    """(table name, row count) for every ordinary table in the public schema."""
    names = [row[0] for row in conn.execute(
        "SELECT table_name FROM information_schema.tables "
        "WHERE table_schema = 'public' AND table_type = 'BASE TABLE' ORDER BY table_name"
    ).fetchall()]
    return [(name, conn.execute(sql.SQL("SELECT count(*) FROM {}").format(sql.Identifier(name))).fetchone()[0])
            for name in names]


def fetch_table(conn: psycopg.Connection, table: str) -> tuple[list[str], list[tuple]]:
    """(column names, rows) of a whole table, in id order when it has an id column."""
    if table not in {name for name, _ in list_tables(conn)}:
        raise ValueError(f"No table named {table!r} in the database.")
    cur = conn.execute(sql.SQL("SELECT * FROM {}").format(sql.Identifier(table)))
    headers = [col.name for col in cur.description]
    rows = cur.fetchall()
    if "id" in headers:
        i = headers.index("id")
        rows.sort(key=lambda r: (r[i] is None, r[i]))
    return headers, rows
