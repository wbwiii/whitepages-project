"""Tests for the shared pipeline and a smoke test of the desktop window.

The API client and database are replaced with fakes, so nothing is billed or written.
"""

import contextlib

import pytest

from whitepages_scraper import pipeline
from whitepages_scraper.config import Settings
from whitepages_scraper.models import Address, Resident
from whitepages_scraper.scraper import WhitepagesQuotaError

SETTINGS = Settings(database_url="postgresql://fake", whitepages_api_key="k",
                    whitepages_api_base_url="https://api.example.test", whitepages_max_pages=1,
                    request_delay_seconds=0)
ADDRS = [Address(address1=f"{n} Main St", city="Springfield", state="IL") for n in (1, 2, 3)]
JANE = Resident(first_name="Jane", last_name="Doe", age=42, cell_phone="555-0100")


@pytest.fixture
def fake_backend(monkeypatch):
    """Fake API client + database. `state` records saves and the final run status."""
    state = {"saved": [], "status": None, "lookup": lambda a: [JANE]}

    class FakeClient:
        def __init__(self, settings): pass
        def login(self): pass
        def lookup(self, address): return state["lookup"](address)
        def close(self): pass

    monkeypatch.setattr(pipeline, "WhitepagesApiClient", FakeClient)
    monkeypatch.setattr(pipeline.db, "connect", lambda url: contextlib.nullcontext(object()))
    monkeypatch.setattr(pipeline.db, "start_run", lambda conn, label, total: 1)
    monkeypatch.setattr(pipeline.db, "save_results",
                        lambda conn, run_id, address, residents: state["saved"].append((address, residents)))
    monkeypatch.setattr(pipeline.db, "finish_run",
                        lambda conn, run_id, status, error=None: state.update(status=status))
    return state


def test_run_batch_saves_every_address_and_reports_progress(fake_backend):
    progress = []
    results = pipeline.run_batch(SETTINGS, "f.csv", ADDRS, on_progress=lambda *a: progress.append(a))
    assert len(results) == 3 and len(fake_backend["saved"]) == 3
    assert [p[0] for p in progress] == [1, 2, 3]
    assert fake_backend["status"] == "succeeded"


def test_run_batch_continues_past_a_failed_address(fake_backend):
    def lookup(address):
        if address is ADDRS[1]:
            raise RuntimeError("boom")
        return [JANE]
    fake_backend["lookup"] = lookup
    errors = []
    pipeline.run_batch(SETTINGS, "f.csv", ADDRS, on_progress=lambda d, t, a, r, err: errors.append(err))
    assert errors == [None, "boom", None]
    assert fake_backend["status"] == "succeeded"


def test_run_batch_cancel_marks_run_cancelled_and_keeps_done_work(fake_backend):
    done = []
    with pytest.raises(pipeline.Cancelled):
        pipeline.run_batch(SETTINGS, "f.csv", ADDRS, on_progress=lambda *a: done.append(a),
                           should_stop=lambda: len(done) >= 1)
    assert len(fake_backend["saved"]) == 1
    assert fake_backend["status"] == "cancelled"


def test_run_batch_stops_on_quota_error(fake_backend):
    def lookup(address):
        raise WhitepagesQuotaError("used up")
    fake_backend["lookup"] = lookup
    with pytest.raises(WhitepagesQuotaError):
        pipeline.run_batch(SETTINGS, "f.csv", ADDRS)
    assert fake_backend["status"] == "failed"


@pytest.fixture
def dialogs(monkeypatch):
    """Make pop-ups non-blocking: confirmations say yes, errors/warnings are recorded
    (so a test fails on them instead of hanging on an invisible dialog)."""
    from whitepages_scraper import gui

    shown = []
    monkeypatch.setattr(gui.messagebox, "askyesno", lambda *a, **k: True)
    monkeypatch.setattr(gui.messagebox, "showerror", lambda title, msg, **k: shown.append((title, msg)))
    monkeypatch.setattr(gui.messagebox, "showwarning", lambda title, msg, **k: shown.append((title, msg)))
    return shown


def test_single_run_tab_looks_up_then_saves_only_when_asked(monkeypatch, dialogs):
    tk = pytest.importorskip("tkinter")
    from whitepages_scraper import gui

    try:
        app = gui.App()
    except tk.TclError:
        pytest.skip("no display available")
    app.withdraw()

    saved = []
    monkeypatch.setattr(gui, "load_settings", lambda: SETTINGS)
    monkeypatch.setattr(gui.pipeline, "lookup_address", lambda settings, address: [JANE])
    monkeypatch.setattr(gui.pipeline, "save_lookup",
                        lambda settings, address, residents: saved.append((address, residents)))

    def pump(until, timeout=5.0):
        import time
        end = time.monotonic() + timeout
        while not until() and time.monotonic() < end:
            app.update()
            time.sleep(0.02)
        assert until(), "UI did not reach expected state"

    try:
        tab = app.nametowidget(app.winfo_children()[0].tabs()[0])
        for key, value in {"street": "123 Main St", "city": "Springfield", "state": "il"}.items():
            tab.fields[key].set(value)

        tab._look_up()
        pump(lambda: tab.table.get_children())
        assert tab.table.item(tab.table.get_children()[0])["values"][0] == "Jane Doe"
        assert tab.save_bar.winfo_manager() == "pack"  # save question is showing
        assert saved == []  # nothing saved until the user says so

        tab._save()
        pump(lambda: saved and tab.save_bar.winfo_manager() == "")
        (address, residents), = saved
        assert address.state == "IL" and residents == [JANE]
    finally:
        app.destroy()


def test_demo_mode_runs_csv_tab_without_api_or_database(monkeypatch, dialogs):
    tk = pytest.importorskip("tkinter")
    import types

    from whitepages_scraper import demo, gui

    monkeypatch.setattr(demo, "time", types.SimpleNamespace(sleep=lambda s: None))
    try:
        app = gui.App(demo=True)
    except tk.TclError:
        pytest.skip("no display available")
    app.withdraw()
    try:
        assert "DEMO" in app.title()
        tab = app.nametowidget(app.winfo_children()[0].tabs()[1])
        tab._addresses = ADDRS
        tab.path_var.set("sample.csv")
        tab._run()
        import time
        end = time.monotonic() + 5
        while "Done." not in tab.progress_label.cget("text") and time.monotonic() < end:
            app.update()
            time.sleep(0.02)
        assert dialogs == [], dialogs
        assert "Done." in tab.progress_label.cget("text")
        assert tab.progress.cget("value") == len(ADDRS)
    finally:
        app.destroy()
