# whitepages-scraper

Reads a CSV or Excel file of addresses, looks up the residents at each address with
the Whitepages API, and stores them in Postgres.

Lookups use Whitepages Person Search v2 (`GET /v2/person/` with `street`, `city`,
`state_code`, `zipcode`); see the [API docs](https://api.whitepages.com/docs/documentation/person-search/search-by-address).
Every page of results is a billed query (up to 15 people per page, at most 10 pages per
address, capped by `WHITEPAGES_MAX_PAGES`), and so is a search that finds nobody. A run stops
on a bad API key or when the plan's query allowance is used up.

Mapping notes: the API returns one full-name string, which is split into first / middle /
last / suffix; it returns no sex/gender, so `sex` stays empty; `mobile` phones go to
`cell_phone`, `landline` to `home_phone`, `tollfree` to `business_phone`, and `voip` /
`unknown` fill whichever of home/cell is still empty. Deceased people are skipped.

Only people at the searched house: searches are sent with `strict_match=true` so the API
doesn't widen a no-match search to nearby addresses, and anyone whose current address has a
different house number or street name is dropped. People with no current address listed are
kept, because they can't be checked. `wp-scrape probe` shows which results were dropped and why.

## Setup (Windows / PowerShell)

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
copy .env.example .env   # then fill in DATABASE_URL and WHITEPAGES_API_KEY
wp-scrape init-db        # creates tables from sql/schema.sql
```

## Desktop window

```powershell
wp-scrape-ui        # or: wp-scrape ui
wp-scrape-ui --demo # try it with fake data: no API calls, no database, no .env needed
```

**Start menu and desktop icon:** after setup, run this once on each computer. It adds a
"Whitepages Lookup" shortcut to the Start menu and the desktop for the current user, with no
admin rights needed. Add `-NoDesktop` for the Start menu only, or `-Remove` to delete the
shortcuts. Run it again if the project folder moves.

```powershell
powershell -ExecutionPolicy Bypass -File scripts\install-shortcuts.ps1
```

In demo mode, `examples\sample_addresses.csv` is a ready-made file for the *Use CSV* tab.
For a step-by-step guide aimed at people using the window, see [docs/USER_GUIDE.md](docs/USER_GUIDE.md).

- **Single run**: type one address and press Look up. The residents are shown, and you're
  asked whether to save them. Nothing is written to the database unless you click
  *Save to database*.
- **Use CSV**: click *Browse...*, pick a `.csv` or `.xlsx`, then *Run all*. Each address is
  saved as it finishes; *Stop* ends the run after the current address (finished ones stay
  saved). *Only the first N* is handy for a cheap test run.
- **Save as Excel...** (on both tabs, once there are results) saves what was just looked up to
  an `.xlsx` file you choose: one row per person, with the searched address in front. Addresses
  where nobody was found, or the lookup failed, still get a row with a note. This works
  whether or not you saved to the database.
- **Export from database**: press *Load tables*, select one or more tables (`residents` is
  pre-selected), then *Export to Excel...*. Each table becomes its own sheet.

The window and the commands below share the same lookup/save code, so either works.

## Usage

```powershell
wp-scrape run data\addresses.xlsx --dry-run    # parse the file only, no scraping/DB
wp-scrape run data\addresses.xlsx --limit 5    # try a few addresses
wp-scrape run data\addresses.xlsx

wp-scrape lookup                               # single address: prompts for street, unit, city, state, zip
wp-scrape lookup --street "123 Main St" --city Springfield --state IL --zip 62701

wp-scrape run data\addresses.xlsx --excel results.xlsx  # also save the results to Excel
wp-scrape lookup --excel one.xlsx                        # same for a single address

wp-scrape export --list                                  # tables in the database, with row counts
wp-scrape export residents.xlsx                          # save the residents table to Excel
wp-scrape export everything.xlsx --table residents --table scrape_runs
```

`lookup` does the same thing as `run` for one address you type in: it fetches all result
pages, saves the residents to `residents`, logs a `scrape_runs` row (`input_file` is
`manual: <address>`), and prints who it found.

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
