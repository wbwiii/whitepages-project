"""Desktop window for the resident lookup (Tkinter, ships with Python).

    wp-scrape-ui        (or: wp-scrape ui)
    wp-scrape-ui --demo (fake data: no API calls, no database, no .env needed)

Two tabs:
  Single run - type one address, see who lives there, then choose whether to save.
  Use CSV    - pick a CSV/XLSX file and look up every address in it (saved as it goes).

All API and database work runs on a background thread so the window stays
responsive; results are handed back to the Tk thread through a queue.
"""

import argparse
import ctypes
import logging
import queue
import sys
import threading
import tkinter as tk
from collections.abc import Callable
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from tkinter import font as tkfont

from . import pipeline
from .config import Settings, load_settings
from .input_reader import InputFileError, read_addresses
from .models import Address, Resident

# (key, heading, width at 100% display scaling, stretches with the window)
RESIDENT_COLUMNS = (("name", "Name", 230, True), ("age", "Age", 50, False), ("home", "Home phone", 135, True),
                    ("cell", "Cell phone", 135, True), ("business", "Business phone", 135, True))


def _enable_sharp_text_on_windows() -> None:
    """Tell Windows this app handles display scaling itself, so text isn't bitmap-stretched (blurry)."""
    if sys.platform != "win32":
        return
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)  # per-monitor-unaware "system DPI aware"
    except (AttributeError, OSError):
        pass


class App(tk.Tk):
    def __init__(self, demo: bool = False) -> None:
        _enable_sharp_text_on_windows()
        super().__init__()
        self.demo = demo
        # The backend does the lookups and saves: the real pipeline, or fakes for --demo.
        if demo:
            from . import demo as demo_backend
            self.backend = demo_backend
        else:
            self.backend = pipeline
        self.title("Whitepages Resident Lookup" + ("  [DEMO: fake data, no API calls, nothing saved]"
                                                   if demo else ""))
        self.scale = scale = self.winfo_fpixels("1i") / 96  # 1.0 at 100% display scaling, 2.0 at 200%
        self.geometry(f"{int(820 * scale)}x{int(600 * scale)}")
        self.minsize(int(700 * scale), int(480 * scale))
        # Treeview rows don't grow with the font on their own; size them from the font.
        linespace = tkfont.nametofont("TkDefaultFont").metrics("linespace")
        ttk.Style(self).configure("Treeview", rowheight=int(linespace * 1.35))
        self._ui_queue: queue.Queue[Callable[[], None]] = queue.Queue()

        notebook = ttk.Notebook(self)
        notebook.pack(fill="both", expand=True, padx=10, pady=10)
        notebook.add(SingleRunTab(notebook, self), text="  Single run  ")
        notebook.add(CsvTab(notebook, self), text="  Use CSV  ")

        self.after(100, self._drain_ui_queue)

    def settings(self) -> Settings:
        """Read .env fresh each time, so fixing it doesn't need a restart. Demo mode needs no .env."""
        return self.backend.SETTINGS if self.demo else load_settings()

    def on_ui_thread(self, fn: Callable[[], None]) -> None:
        """Schedule fn on the Tk thread (safe to call from a worker thread)."""
        self._ui_queue.put(fn)

    def run_in_background(self, work: Callable[[], object], on_done: Callable[[object], None],
                          on_error: Callable[[Exception], None]) -> None:
        def target() -> None:
            try:
                result = work()
            except Exception as e:  # reported to the user via on_error
                logging.getLogger(__name__).exception("Background task failed")
                self.on_ui_thread(lambda e=e: on_error(e))
            else:
                self.on_ui_thread(lambda: on_done(result))

        threading.Thread(target=target, daemon=True).start()

    def _drain_ui_queue(self) -> None:
        while True:
            try:
                fn = self._ui_queue.get_nowait()
            except queue.Empty:
                break
            fn()
        self.after(100, self._drain_ui_queue)


class SingleRunTab(ttk.Frame):
    def __init__(self, parent: ttk.Notebook, app: App) -> None:
        super().__init__(parent, padding=12)
        self.app = app
        self._pending: tuple[Address, list[Resident]] | None = None

        form = ttk.LabelFrame(self, text="Address", padding=10)
        form.pack(fill="x")
        self.fields: dict[str, tk.StringVar] = {}
        layout = [("street", "Street *", 0, 0, 3), ("unit", "Unit / Apt", 0, 4, 1),
                  ("city", "City *", 1, 0, 1), ("state", "State *", 1, 2, 1), ("zip", "Zip", 1, 4, 1)]
        for key, label, row, col, span in layout:
            ttk.Label(form, text=label).grid(row=row, column=col, sticky="w", padx=(0, 4), pady=3)
            var = tk.StringVar()
            entry = ttk.Entry(form, textvariable=var, width=8 if key in ("state", "zip") else 18)
            entry.grid(row=row, column=col + 1, columnspan=span, sticky="ew", padx=(0, 12), pady=3)
            entry.bind("<Return>", lambda _e: self._look_up())
            self.fields[key] = var
        form.columnconfigure(1, weight=1)  # only the City/Street column grows

        actions = ttk.Frame(self)
        actions.pack(fill="x", pady=(10, 4))
        self.lookup_button = ttk.Button(actions, text="Look up", command=self._look_up)
        self.lookup_button.pack(side="left")
        ttk.Button(actions, text="Clear", command=self._clear).pack(side="left", padx=6)
        self.status = ttk.Label(actions, text="Enter an address and press Look up.")
        self.status.pack(side="left", padx=10)

        self.table = make_resident_table(self, app.scale)

        # Shown after a lookup that found people: asks whether to save them.
        self.save_bar = ttk.Frame(self, padding=(0, 8, 0, 0))
        self.save_question = ttk.Label(self.save_bar, font=("Segoe UI", 10, "bold"))
        self.save_question.pack(side="left")
        ttk.Button(self.save_bar, text="Don't save", command=self._discard).pack(side="right")
        self.save_button = ttk.Button(self.save_bar, text="Save to database", command=self._save)
        self.save_button.pack(side="right", padx=6)

    def _address_from_form(self) -> Address:
        values = {k: v.get().strip() for k, v in self.fields.items()}
        missing = [name for name, key in (("Street", "street"), ("City", "city"), ("State", "state"))
                   if not values[key]]
        if missing:
            raise ValueError(f"Please fill in: {', '.join(missing)}")
        state = values["state"].upper()
        if len(state) != 2 or not state.isalpha():
            raise ValueError(f"State must be a two-letter code like IL (got {values['state']!r}).")
        return Address(address1=values["street"], address2=values["unit"], city=values["city"],
                       state=state, zip_code=values["zip"])

    def _look_up(self) -> None:
        if str(self.lookup_button["state"]) == "disabled":
            return
        try:
            address = self._address_from_form()
        except ValueError as e:
            messagebox.showwarning("Missing information", str(e), parent=self)
            return

        self._hide_save_bar()
        fill_resident_table(self.table, [])
        self.lookup_button.state(["disabled"])
        self.status.config(text=f"Looking up {address.one_line()} ...")
        self.app.run_in_background(
            lambda: self.app.backend.lookup_address(self.app.settings(), address),
            on_done=lambda residents: self._show_results(address, residents),
            on_error=self._lookup_failed,
        )

    def _show_results(self, address: Address, residents: list[Resident]) -> None:
        self.lookup_button.state(["!disabled"])
        fill_resident_table(self.table, residents)
        if not residents:
            self.status.config(text=f"No residents found at {address.one_line()}.")
            return
        self.status.config(text=f"Found {len(residents)} resident(s) at {address.one_line()}.")
        self._pending = (address, residents)
        self.save_question.config(text=f"Save these {len(residents)} resident(s) to the database?")
        self.save_button.state(["!disabled"])
        self.save_bar.pack(fill="x")

    def _lookup_failed(self, error: Exception) -> None:
        self.lookup_button.state(["!disabled"])
        self.status.config(text="Lookup failed.")
        messagebox.showerror("Lookup failed", str(error), parent=self)

    def _save(self) -> None:
        if not self._pending:
            return
        address, residents = self._pending
        self.save_button.state(["disabled"])
        self.status.config(text="Saving ...")
        self.app.run_in_background(
            lambda: self.app.backend.save_lookup(self.app.settings(), address, residents),
            on_done=lambda _r: self._saved(len(residents)),
            on_error=self._save_failed,
        )

    def _saved(self, count: int) -> None:
        self._hide_save_bar()
        self.status.config(text=f"Saved {count} resident(s) to the database.")

    def _save_failed(self, error: Exception) -> None:
        self.save_button.state(["!disabled"])
        self.status.config(text="Save failed. Results are still here; you can try again.")
        messagebox.showerror("Save failed", str(error), parent=self)

    def _discard(self) -> None:
        self._hide_save_bar()
        self.status.config(text="Results not saved.")

    def _hide_save_bar(self) -> None:
        self._pending = None
        self.save_bar.pack_forget()

    def _clear(self) -> None:
        for var in self.fields.values():
            var.set("")
        fill_resident_table(self.table, [])
        self._hide_save_bar()
        self.status.config(text="Enter an address and press Look up.")


class CsvTab(ttk.Frame):
    def __init__(self, parent: ttk.Notebook, app: App) -> None:
        super().__init__(parent, padding=12)
        self.app = app
        self._addresses: list[Address] = []
        self._stop = threading.Event()

        picker = ttk.LabelFrame(self, text="Address file (.csv or .xlsx)", padding=10)
        picker.pack(fill="x")
        self.path_var = tk.StringVar()
        ttk.Entry(picker, textvariable=self.path_var, state="readonly").pack(side="left", fill="x", expand=True)
        ttk.Button(picker, text="Browse...", command=self._browse).pack(side="left", padx=(8, 0))

        self.file_info = ttk.Label(self, text="Choose a file. It needs Address1, City and State columns "
                                              "(Address2 and Zip_Code are optional).")
        self.file_info.pack(fill="x", pady=(8, 4))

        controls = ttk.Frame(self)
        controls.pack(fill="x", pady=4)
        ttk.Label(controls, text="Only the first").pack(side="left")
        self.limit_var = tk.StringVar()
        ttk.Entry(controls, textvariable=self.limit_var, width=6).pack(side="left", padx=4)
        ttk.Label(controls, text="addresses (blank = all)").pack(side="left")
        self.cancel_button = ttk.Button(controls, text="Stop", command=self._cancel, state="disabled")
        self.cancel_button.pack(side="right")
        self.run_button = ttk.Button(controls, text="Run all", command=self._run, state="disabled")
        self.run_button.pack(side="right", padx=6)

        self.progress = ttk.Progressbar(self, mode="determinate")
        self.progress.pack(fill="x", pady=(8, 2))
        self.progress_label = ttk.Label(self, text="")
        self.progress_label.pack(fill="x")

        log_frame = ttk.Frame(self)
        log_frame.pack(fill="both", expand=True, pady=(6, 0))
        self.log = tk.Text(log_frame, height=12, wrap="none", state="disabled", font=("Consolas", 9))
        scroll = ttk.Scrollbar(log_frame, command=self.log.yview)
        self.log.configure(yscrollcommand=scroll.set)
        self.log.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")

    def _browse(self) -> None:
        path = filedialog.askopenfilename(
            parent=self, title="Choose the address file",
            filetypes=[("Address files", "*.csv *.xlsx *.xlsm"), ("CSV", "*.csv"), ("Excel", "*.xlsx *.xlsm"),
                       ("All files", "*.*")])
        if not path:
            return
        try:
            addresses = read_addresses(path)
        except InputFileError as e:
            self._addresses = []
            self.run_button.state(["disabled"])
            messagebox.showerror("Can't read that file", str(e), parent=self)
            return
        self._addresses = list({a.key: a for a in addresses}.values())  # de-dupe, keep order
        self.path_var.set(path)
        dupes = len(addresses) - len(self._addresses)
        self.file_info.config(text=f"{len(self._addresses)} address(es) to look up"
                                   + (f" ({dupes} duplicate row(s) skipped)" if dupes else "") + ".")
        self.run_button.state(["!disabled" if self._addresses else "disabled"])

    def _selected_addresses(self) -> list[Address]:
        text = self.limit_var.get().strip()
        if not text:
            return self._addresses
        if not text.isdigit() or int(text) < 1:
            raise ValueError("'Only the first' must be a whole number, or blank for all.")
        return self._addresses[: int(text)]

    def _run(self) -> None:
        try:
            addresses = self._selected_addresses()
        except ValueError as e:
            messagebox.showwarning("Check the limit", str(e), parent=self)
            return
        if not messagebox.askyesno(
                "Start lookup?",
                f"Look up {len(addresses)} address(es) and save the residents to the database?\n\n"
                "Each address costs at least one billed Whitepages query.", parent=self):
            return

        self._stop.clear()
        self.run_button.state(["disabled"])
        self.cancel_button.state(["!disabled"])
        self.progress.configure(maximum=len(addresses), value=0)
        self.progress_label.config(text=f"0 of {len(addresses)} done")
        self._clear_log()
        # Read everything the worker needs now: Tk widgets/variables must only be touched
        # from the main thread.
        path = self.path_var.get()
        settings = self.app.settings()
        self._write_log(f"Starting {len(addresses)} address(es) from {Path(path).name}")

        totals = {"residents": 0, "failed": 0}

        def on_progress(done: int, total: int, address: Address, residents: list[Resident],
                        error: str | None) -> None:
            totals["residents"] += len(residents)
            totals["failed"] += bool(error)
            line = (f"[{done}/{total}] {address.one_line()} -> "
                    + (f"FAILED: {error}" if error else f"{len(residents)} resident(s)"))
            self.app.on_ui_thread(lambda: self._progress(done, total, line))

        self.app.run_in_background(
            lambda: self.app.backend.run_batch(settings, path, addresses,
                                               on_progress=on_progress, should_stop=self._stop.is_set),
            on_done=lambda _r: self._finished(f"Done. {totals['residents']} resident(s) saved"
                                              + (f"; {totals['failed']} address(es) failed." if totals["failed"]
                                                 else ".")),
            on_error=lambda e: self._finished(
                f"Stopped. {totals['residents']} resident(s) saved before stopping."
                if isinstance(e, pipeline.Cancelled) else f"Run failed: {e}",
                error=None if isinstance(e, pipeline.Cancelled) else e),
        )

    def _progress(self, done: int, total: int, line: str) -> None:
        self.progress.configure(value=done)
        self.progress_label.config(text=f"{done} of {total} done")
        self._write_log(line)

    def _finished(self, message: str, error: Exception | None = None) -> None:
        self.run_button.state(["!disabled"])
        self.cancel_button.state(["disabled"])
        self._write_log(message)
        self.progress_label.config(text=message)
        if error is not None:
            messagebox.showerror("Run failed", str(error), parent=self)

    def _cancel(self) -> None:
        self._stop.set()
        self.cancel_button.state(["disabled"])
        self._write_log("Stopping after the current address ...")

    def _write_log(self, line: str) -> None:
        self.log.configure(state="normal")
        self.log.insert("end", line + "\n")
        self.log.see("end")
        self.log.configure(state="disabled")

    def _clear_log(self) -> None:
        self.log.configure(state="normal")
        self.log.delete("1.0", "end")
        self.log.configure(state="disabled")


def make_resident_table(parent: tk.Misc, scale: float) -> ttk.Treeview:
    frame = ttk.Frame(parent)
    frame.pack(fill="both", expand=True, pady=(6, 0))
    table = ttk.Treeview(frame, columns=[c[0] for c in RESIDENT_COLUMNS], show="headings", height=10)
    for key, heading, width, stretch in RESIDENT_COLUMNS:
        table.heading(key, text=heading, anchor="w")
        table.column(key, width=int(width * scale), minwidth=int(width * scale * 0.6), anchor="w",
                     stretch=stretch)
    scroll = ttk.Scrollbar(frame, command=table.yview)
    table.configure(yscrollcommand=scroll.set)
    table.pack(side="left", fill="both", expand=True)
    scroll.pack(side="right", fill="y")
    return table


def fill_resident_table(table: ttk.Treeview, residents: list[Resident]) -> None:
    table.delete(*table.get_children())
    for r in residents:
        table.insert("", "end", values=(pipeline.full_name(r), r.age or "", r.home_phone or "",
                                        r.cell_phone or "", r.business_phone or ""))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="wp-scrape-ui", description="Open the resident lookup window.")
    parser.add_argument("--demo", action="store_true",
                        help="Try the window with fake data: no API calls, no database, no .env needed")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    App(demo=args.demo).mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
