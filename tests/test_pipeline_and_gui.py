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


def test_single_run_tab_shows_only_people_at_the_house_number(monkeypatch, dialogs):
    """Real API client against a fake server that also returns a neighbour."""
    tk = pytest.importorskip("tkinter")
    import httpx

    from whitepages_scraper import gui
    from whitepages_scraper.scraper import WhitepagesApiClient

    def server(request):
        def person(name, street):
            return {"id": None, "name": name, "is_dead": False, "phones": [],
                    "current_addresses": [{"address": f"{street}, Springfield, IL 62701"}]}
        return httpx.Response(200, json={
            "results": [person("Jane Doe", "123 Main St"), person("Ned Neighbour", "125 Main St")],
            "metadata": {"result_count": 2, "page": 1, "page_size": 15}})

    monkeypatch.setattr(gui.pipeline, "WhitepagesApiClient",
                        lambda settings: WhitepagesApiClient(settings, transport=httpx.MockTransport(server)))
    monkeypatch.setattr(gui, "load_settings", lambda: SETTINGS)

    try:
        app = gui.App()
    except tk.TclError:
        pytest.skip("no display available")
    app.withdraw()
    try:
        tab = app.nametowidget(app.winfo_children()[0].tabs()[0])
        for key, value in {"street": "123 Main St", "city": "Springfield", "state": "IL"}.items():
            tab.fields[key].set(value)
        tab._look_up()

        import time
        end = time.monotonic() + 5
        while not tab.table.get_children() and time.monotonic() < end:
            app.update()
            time.sleep(0.02)

        rows = [tab.table.item(i)["values"][0] for i in tab.table.get_children()]
        assert rows == ["Jane Doe"]
        assert "1 at other addresses left out" in tab.status.cget("text")
        assert dialogs == []
    finally:
        app.destroy()


def test_demo_window_saves_excel_from_every_tab(monkeypatch, dialogs, tmp_path):
    """Single run, CSV run and database export each write an .xlsx the user picked."""
    tk = pytest.importorskip("tkinter")
    import time
    import types

    from openpyxl import load_workbook

    from whitepages_scraper import demo, gui

    monkeypatch.setattr(demo, "time", types.SimpleNamespace(sleep=lambda s: None))
    chosen = []
    monkeypatch.setattr(gui.filedialog, "asksaveasfilename",
                        lambda **kw: chosen.append(kw["initialfile"]) or str(tmp_path / f"out{len(chosen)}.xlsx"))
    try:
        app = gui.App(demo=True)
    except tk.TclError:
        pytest.skip("no display available")
    app.withdraw()

    def pump(until):
        end = time.monotonic() + 5
        while not until() and time.monotonic() < end:
            app.update()
            time.sleep(0.02)
        assert until(), "UI did not reach expected state"

    try:
        single, csv_tab, export = (app.nametowidget(t) for t in app.winfo_children()[0].tabs())

        # Single run: button is off until there are results, then saves them.
        assert "disabled" in single.excel_button.state()
        for key, value in {"street": "123 Main St", "city": "Springfield", "state": "IL"}.items():
            single.fields[key].set(value)
        single._look_up()
        pump(lambda: "disabled" not in single.excel_button.state())
        single._save_excel()
        assert chosen[0].startswith("123 Main St ")
        rows = list(load_workbook(tmp_path / "out1.xlsx").active.iter_rows(values_only=True))
        assert rows[0][0] == "Address1" and rows[1][0] == "123 Main St"
        assert "Saved to" in single.status.cget("text")

        # CSV: every address in the run ends up in the file (people, or a note).
        csv_tab._addresses = ADDRS
        csv_tab.path_var.set("sample.csv")
        csv_tab._run()
        pump(lambda: "disabled" not in csv_tab.excel_button.state())
        csv_tab._save_excel()
        rows = list(load_workbook(tmp_path / "out2.xlsx").active.iter_rows(values_only=True))
        assert {r[0] for r in rows[1:]} == {a.address1 for a in ADDRS}

        # Export tab: load the table list, export the selected tables.
        assert "disabled" in export.export_button.state()
        export._load()
        pump(lambda: export.listbox.size() == 2)
        assert export._selected() == ["residents"]  # pre-selected
        export._select_all()
        export._export()
        pump(lambda: "Saved" in export.status.cget("text"))
        assert load_workbook(tmp_path / "out3.xlsx").sheetnames == ["residents", "scrape_runs"]
        assert dialogs == [], dialogs
    finally:
        app.destroy()
