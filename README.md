# whitepages-scraper

Reads a CSV or Excel file of addresses, looks up the residents at each address on
Whitepages, and stores them in Postgres.

> Status: input parsing, database layer, and CLI are in place. The Whitepages
> login/lookup in `src/whitepages_scraper/scraper.py` is still a stub.

## Setup (Windows / PowerShell)

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
copy .env.example .env   # then fill in DATABASE_URL and Whitepages credentials
wp-scrape init-db        # creates tables from sql/schema.sql
```

## Usage

```powershell
wp-scrape run data\addresses.xlsx --dry-run    # parse the file only, no scraping/DB
wp-scrape run data\addresses.xlsx --limit 5    # try a few addresses
wp-scrape run data\addresses.xlsx
```

## Input file

First row must be headers. Required: `Address1`, `City`, `State`. Optional: `Address2`, `Zip_Code`.
Common variants such as `Street Address`, `Apt`, `Zip` are recognized
(see `COLUMN_ALIASES` in `input_reader.py`). Only the first sheet of an `.xlsx` is read.

## Database

`residents` — one row per person per address:

`first_name, middle_name, last_name, suffix, address1, address2, city, state, zip_code,
home_phone, cell_phone, business_phone, age, sex` (+ `id`, `created_at`, `updated_at`)

Re-running a file updates existing people (matched on name + address1/address2 + zip) instead
of duplicating them; a blank phone/age/sex from a later run doesn't overwrite a known value.

`scrape_runs` — one row per run, with counts and errors.

## Tests

```powershell
pytest
```
