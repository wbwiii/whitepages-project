"""Tests for saving lookups and database tables to Excel."""

from datetime import datetime, timezone

import pytest
from openpyxl import load_workbook

from whitepages_scraper import cli, demo, excel, pipeline
from whitepages_scraper.config import Settings
from whitepages_scraper.models import Address, Resident

HOUSE = Address(address1="123 Main St", address2="Apt 4", city="Springfield", state="IL", zip_code="62701")
EMPTY = Address(address1="9 Elm St", city="Springfield", state="IL")
JANE = Resident(first_name="Jane", middle_name="Q", last_name="Doe", age=42, cell_phone="555-0100")
JOHN = Resident(first_name="John", last_name="Doe", home_phone="555-0101")
SETTINGS = Settings(database_url="postgresql://fake", whitepages_api_key="k",
                    whitepages_api_base_url="", whitepages_max_pages=1, request_delay_seconds=0)


def read(path, sheet=None):
    wb = load_workbook(path)
    ws = wb[sheet] if sheet else wb.active
    return [list(r) for r in ws.iter_rows(values_only=True)]


def test_save_lookups_writes_one_row_per_person_and_notes_empty_or_failed(tmp_path):
    out = excel.save_lookups(tmp_path / "results", [
        (HOUSE, [JANE, JOHN], None), (EMPTY, [], None), (EMPTY, [], "timeout")])

    assert out.suffix == ".xlsx" and out.exists()
    header, jane, john, empty, failed = read(out)
    assert header == list(excel.LOOKUP_HEADERS)
    assert jane == ["123 Main St", "Apt 4", "Springfield", "IL", "62701",
                    "Jane", "Q", "Doe", None, 42, None, "555-0100", None, None]
    assert john[5:8] == ["John", None, "Doe"] and john[10] == "555-0101"
    assert empty[0] == "9 Elm St" and empty[-1] == "No residents found"
    assert failed[-1] == "Lookup failed: timeout"


def test_workbook_handles_timezones_sheet_names_and_odd_values(tmp_path):
    from decimal import Decimal
    when = datetime(2026, 12, 8, 15, 30, tzinfo=timezone.utc)
    out = excel.write_workbook(tmp_path / "t.xlsx", [
        ("a/b:c", ["id", "at", "amount"], [(1, when, Decimal("2.50"))]),
        ("A/B:C", ["x"], []),
    ])
    wb = load_workbook(out)
    assert wb.sheetnames == ["a_b_c", "A_B_C (2)"]
    _header, (row_id, at, amount) = [list(r) for r in wb["a_b_c"].iter_rows(values_only=True)]
    assert row_id == 1 and at == when.astimezone().replace(tzinfo=None) and amount == "2.50"


def test_export_tables_writes_one_sheet_per_table(monkeypatch, tmp_path):
    import contextlib
    data = {"residents": (["id", "first_name"], [(2, "John"), (1, "Jane")]),
            "scrape_runs": (["id", "status"], [(1, "succeeded")])}
    monkeypatch.setattr(pipeline.db, "connect", lambda url: contextlib.nullcontext(object()))
    monkeypatch.setattr(pipeline.db, "fetch_table", lambda conn, t: data[t])

    counts = pipeline.export_tables(SETTINGS, ["residents", "scrape_runs"], tmp_path / "db.xlsx")

    assert counts == {"residents": 2, "scrape_runs": 1}
    assert read(tmp_path / "db.xlsx", "residents") == [["id", "first_name"], [2, "John"], [1, "Jane"]]
    assert read(tmp_path / "db.xlsx", "scrape_runs") == [["id", "status"], [1, "succeeded"]]


def test_export_needs_a_table():
    with pytest.raises(ValueError):
        pipeline.export_tables(SETTINGS, [], "x.xlsx")


def test_demo_export_writes_a_real_file(monkeypatch, tmp_path):
    monkeypatch.setattr(demo, "time", type("T", (), {"sleep": staticmethod(lambda s: None)}))
    assert {name for name, _ in demo.list_tables(demo.SETTINGS)} == {"residents", "scrape_runs"}
    counts = demo.export_tables(demo.SETTINGS, ["scrape_runs"], tmp_path / "demo.xlsx")
    assert counts == {"scrape_runs": 2}
    assert read(tmp_path / "demo.xlsx")[0][:2] == ["id", "input_file"]


@pytest.fixture
def cli_db(monkeypatch):
    exported = []
    monkeypatch.setattr(cli, "load_settings", lambda: SETTINGS)
    monkeypatch.setattr(cli.pipeline, "list_tables", lambda s: [("residents", 2), ("scrape_runs", 1)])
    monkeypatch.setattr(cli.pipeline, "export_tables",
                        lambda s, tables, path: exported.append((tables, path)) or {t: 1 for t in tables})
    return exported


def test_cli_export_defaults_to_residents(cli_db, capsys):
    assert cli.main(["export", "out.xlsx"]) == 0
    assert cli_db == [(["residents"], "out.xlsx")]
    assert "Saved to out.xlsx" in capsys.readouterr().out


def test_cli_export_several_tables_and_rejects_unknown(cli_db):
    assert cli.main(["export", "all", "--table", "residents", "--table", "scrape_runs"]) == 0
    assert cli_db == [(["residents", "scrape_runs"], "all")]
    assert cli.main(["export", "x.xlsx", "--table", "nope"]) == 2


def test_cli_export_list(cli_db, capsys):
    assert cli.main(["export", "--list"]) == 0
    out = capsys.readouterr().out
    assert "residents  (2 rows)" in out and "scrape_runs  (1 rows)" in out
    assert cli_db == []


def test_cli_lookup_excel(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(cli, "load_settings", lambda: SETTINGS)
    monkeypatch.setattr(cli.pipeline, "run_batch", lambda settings, label, addresses: [[JANE]])
    out = tmp_path / "one.xlsx"
    assert cli.main(["lookup", "--street", "123 Main St", "--city", "Springfield", "--state", "IL",
                     "--excel", str(out)]) == 0
    assert read(out)[1][5:8] == ["Jane", "Q", "Doe"]


def test_cli_run_excel_includes_failed_addresses(monkeypatch, tmp_path):
    csv = tmp_path / "in.csv"
    csv.write_text("Address1,City,State\n123 Main St,Springfield,IL\n9 Elm St,Springfield,IL\n")

    def fake_run_batch(settings, label, addresses, on_progress=None):
        on_progress(1, 2, addresses[0], [JANE], None)
        on_progress(2, 2, addresses[1], [], "boom")
        return [[JANE], []]

    monkeypatch.setattr(cli, "load_settings", lambda: SETTINGS)
    monkeypatch.setattr(cli.pipeline, "run_batch", fake_run_batch)
    out = tmp_path / "run.xlsx"
    assert cli.main(["run", str(csv), "--excel", str(out)]) == 0
    rows = read(out)
    assert rows[1][5] == "Jane" and rows[2][-1] == "Lookup failed: boom"
