# Using the Whitepages Resident Lookup window

The window finds the people who live at an address and can save them to the database
or to an Excel file.

## Opening it

Click **Start** and type **Whitepages Lookup**, or double-click the **Whitepages Lookup** icon
on the desktop. You can right-click it and choose *Pin to Start* or *Pin to taskbar*.

No icon? Whoever set up the program can add it by running
`powershell -ExecutionPolicy Bypass -File scripts\install-shortcuts.ps1` in the project folder.
You can also open PowerShell in the project folder and run `.venv\Scripts\Activate.ps1`,
then `wp-scrape-ui`.

**Trying it out first:** run `wp-scrape-ui --demo`. The title bar says **DEMO**: everything
works, but the people are made up, nothing is charged, and nothing goes into the database.

> **Lookups cost money.** Every real lookup is a billed Whitepages query, even when it
> finds nobody. An address with many residents (such as an apartment building) can use
> more than one query.

The window has three tabs.

---

## 1. Single run: look up one address

1. Fill in **Street**, **City** and **State** (two letters, such as `IL`). **Unit / Apt** and
   **Zip** are optional. A zip code makes the search more accurate.
2. Click **Look up**, or press Enter.
3. The people found are listed with their age and phone numbers.
   - Sometimes Whitepages also returns neighbours. They are left out automatically, and the
     message says so, for example "(3 at other addresses left out)".
4. Choose what to do with the results:
   - **Save to database** adds them to the database.
   - **Don't save** keeps them out of the database.
   - **Save as Excel…** saves them to a file on this computer. You can do this whether or
     not you saved to the database.

**Clear** empties the form so you can start again.

---

## 2. Use CSV: look up a whole list

1. Click **Browse…** and pick your address file (`.csv` or `.xlsx`). It needs columns named
   **Address1**, **City** and **State**. **Address2** and **Zip_Code** are optional.
   - The window shows how many addresses it found. Duplicate rows are skipped.
2. *(Optional)* To test cheaply, type a number in **Only the first ___ addresses**.
3. Click **Run all** and confirm.
   - **The results go straight into the database** as each address finishes. You are not
     asked to confirm each one.
   - The progress bar and the log show each address and how many people were found.
   - **Stop** finishes the current address and then stops. Addresses already done stay saved.
4. When the run ends, click **Save as Excel…** to keep a copy of the results. The file has one
   row per person. Addresses where nobody was found, or where the lookup failed, are listed
   with a note.

---

## 3. Export from database: download saved data

1. Click **Load tables**. You'll see each table in the database and how many rows it has.
   - **residents** holds the people that have been saved.
   - **scrape_runs** is a history of each lookup or file run.
2. Select the tables you want. `residents` is selected for you. Ctrl+click picks several, and
   **Select all** picks every table.
3. Click **Export to Excel…** and choose where to save. Each table becomes its own sheet.

---

## Excel files

- The top row has the column names. It stays visible when you scroll, and it has filter
  arrows for sorting and filtering.
- **Close the file in Excel before saving over it.** Otherwise Windows blocks the save and the
  window tells you to close it.

## If something goes wrong

| Message or problem | What to do |
| --- | --- |
| "WHITEPAGES_API_KEY is not set" | The `.env` file is missing the API key. Ask whoever set up the program. |
| "Couldn't connect to the database" / "DATABASE_URL is not set" | Check that the database computer is on and reachable, and that `.env` has the right `DATABASE_URL`. |
| "No tables yet" on the Export tab | The database is empty. Run `wp-scrape init-db` once. |
| A run stops with a quota or "Limit Exceeded" error | The Whitepages plan's monthly allowance is used up. |
| "Can't read that file" | Check that the file has Address1, City and State columns. |
