-- Schema for the Whitepages resident scraper.
-- Safe to re-run: every statement is idempotent.
-- Identifiers are unquoted, so Postgres stores them lowercase (First_Name -> first_name).

CREATE TABLE IF NOT EXISTS scrape_runs (
    id              BIGSERIAL PRIMARY KEY,
    input_file      TEXT        NOT NULL,
    started_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    finished_at     TIMESTAMPTZ,
    status          TEXT        NOT NULL DEFAULT 'running',  -- running | succeeded | failed
    addresses_total INTEGER     NOT NULL DEFAULT 0,
    addresses_done  INTEGER     NOT NULL DEFAULT 0,
    residents_found INTEGER     NOT NULL DEFAULT 0,
    error           TEXT
);

CREATE TABLE IF NOT EXISTS residents (
    id             BIGSERIAL PRIMARY KEY,
    First_Name     TEXT        NOT NULL,
    Middle_Name    TEXT,
    Last_Name      TEXT        NOT NULL,
    Suffix         TEXT,
    Address1       TEXT        NOT NULL,
    Address2       TEXT,
    City           TEXT        NOT NULL,
    State          TEXT        NOT NULL,
    Zip_Code       TEXT,
    Home_Phone     TEXT,
    Cell_Phone     TEXT,
    Business_Phone TEXT,
    Age            INTEGER,
    Sex            TEXT,
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at     TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- One row per person per address; re-running a file updates instead of duplicating.
CREATE UNIQUE INDEX IF NOT EXISTS residents_person_address_uq ON residents (
    lower(First_Name), lower(coalesce(Middle_Name, '')), lower(Last_Name), lower(coalesce(Suffix, '')),
    lower(Address1), lower(coalesce(Address2, '')), coalesce(Zip_Code, '')
);

CREATE INDEX IF NOT EXISTS residents_last_name_idx ON residents (Last_Name);
