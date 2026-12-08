"""Tests for `wp-scrape lookup` (single manually entered address)."""

import io

import pytest

from whitepages_scraper import cli
from whitepages_scraper.models import Resident


@pytest.fixture
def saved(monkeypatch):
    """Replace the API + database step; record what would have been looked up."""
    calls = []

    def fake_run_batch(settings, label, addresses):
        calls.append((label, addresses))
        return [[Resident(first_name="Jane", last_name="Doe", age=42, cell_phone="555-0100")]]

    monkeypatch.setattr(cli.pipeline, "run_batch", fake_run_batch)
    return calls


def fake_stdin(monkeypatch, answers: str, tty: bool):
    stream = io.StringIO(answers)
    stream.isatty = lambda: tty
    monkeypatch.setattr("sys.stdin", stream)


def test_lookup_with_flags(saved, monkeypatch, capsys):
    fake_stdin(monkeypatch, "", tty=False)
    code = cli.main(["lookup", "--street", "123 Main St", "--unit", "Apt 4", "--city", "Springfield",
                     "--state", "il", "--zip", "62701"])

    assert code == 0
    ((label, (address,)),) = saved
    assert (address.address1, address.address2, address.city, address.state, address.zip_code) == \
        ("123 Main St", "Apt 4", "Springfield", "IL", "62701")
    assert label == "manual: 123 Main St Apt 4, Springfield, IL 62701"
    assert "Jane Doe | age 42" in capsys.readouterr().out


def test_lookup_prompts_for_everything_when_flags_missing(saved, monkeypatch):
    # street, unit (blank), city, state, zip (blank)
    fake_stdin(monkeypatch, "9 Oak Ave\n\nBoston\nMA\n\n", tty=True)
    assert cli.main(["lookup"]) == 0
    ((_, (address,)),) = saved
    assert (address.address1, address.address2, address.city, address.state, address.zip_code) == \
        ("9 Oak Ave", "", "Boston", "MA", "")


def test_lookup_rejects_bad_state(saved, monkeypatch):
    fake_stdin(monkeypatch, "", tty=False)
    assert cli.main(["lookup", "--street", "1 Elm St", "--city", "Portland", "--state", "Oregon"]) == 2
    assert saved == []


def test_lookup_without_terminal_requires_flags(saved, monkeypatch):
    fake_stdin(monkeypatch, "", tty=False)
    assert cli.main(["lookup", "--street", "1 Elm St"]) == 2
    assert saved == []
