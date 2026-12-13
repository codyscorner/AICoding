# File Rename Mover

A PySide6 (Qt6) desktop app that batch-renames files with sequential numbering and moves them into an organized destination tree, with a dry-run preview, templates, and a dark red theme.

**Current version: 3.8.0**

## Features

- **Sequential renaming** — `Base Name_000001.ext`; numbering continues after the highest number already in the destination, whichever pattern is used
- **Extension dropdown from the source folder** — pick a source folder and the Extension box lists every extension actually in it, most common first, file counts on hover (still editable)
- **Base Name folder** — optional `dest\[Base Name]\year\month\day` layout; any date organization is created inside the Base Name folder
- **Folder organization** — flat, `YYYY`, `YYYY\MM`, `YYYY\MM\DD`, `YYYY-MM-DD`, or `YYYY-MM`, driven by each file's modified date
- **Rename patterns** — numbering, datetime (six formats, optional counter), prefix (adds your text in front of each file's own name), or custom with `{counter}`, `{counter:3}`, `{date}`, `{time}`, `{datetime}`, `{year}`, `{month}`, `{day}`, `{original}`, `{base}`, `{model}`, `{seed}` and `{alt_text"your text"}`; "Insert item" and "Text…" buttons put them in for you
- **`{model}` and `{seed}` from ComfyUI metadata** — read from the prompt ComfyUI saves inside every output file (PNG, WebP, JPEG, MP4 …); a file without it is left alone and the reason shown
- **Counter starts at** — the first number given out (numbering still continues after the highest number already in the destination)
- **Original name clean-up** — find and replace, letter case, spaces to underscores, for the Prefix pattern and `{original}`
- **When a new name is already in use** (Settings) — add `_2`, `_3` … (default), skip the file, or move nothing; a file is never overwritten
- **Custom patterns that cannot go wrong** — item names are not case sensitive, a comma between items becomes an underscore, a counter is always added so no two files get the same name, and the pattern is checked while you type (a character a file name cannot contain, an unknown item or an empty box is explained under the box and nothing runs until it is fixed)
- **Sorting** — by name, date modified, date created, or size; ascending or descending
- **Preview (dry run)** — a table with one row per file (Old name, New name, Status with a coloured ●), problem rows first and highlighted; its own **Move and Rename** button carries out exactly the rows shown; the status list gets the same plan as `original → [Base Name]\yyyy\mm\dd\new_name`
- **Undo last run** — every completed move is written to `Filemove_last_run.json` next to the EXE as it happens; the button puts the files back under their old names (last first, never replacing a file), removes the empty folders the run made, and keeps on record anything it could not put back so it can be tried again
- **Free-space check** — a move to another drive is refused before anything is copied when the files need more room than the destination drive has
- **Run it again any time** — with the same folder as source and destination, files that already fit the pattern are left alone and only new arrivals are named
- **Threaded operation** — progress bar, per-file status, Cancel button; UI stays responsive; closing the window mid-run asks first, finishes the current file, then closes
- **Safe moves** — a true rename within one drive (instant, keeps "date created"); to another drive (or a network share) the file is copied under a temporary name, given the original's "date created" and checked, and only then is the original deleted; optional hash check of every copy in Settings; never overwrites an existing file; nothing moves at all if the pattern would give a bad or duplicate name
- **Always tells you what happened** — every run ends with a count of files moved, left alone and not moved, and the first problem in plain words
- **Templates** — save, load, edit, duplicate, and manage named configurations; last template is remembered
- **Drag-and-drop** — drop a folder from Explorer onto the Source or Destination field
- **Two-column form** — Extension | Base Name, Sort by | Order, Rename Pattern | Folder Organization; the Status box fills the remaining height and fits a 1000×870 window
- **Portable** — one self-contained folder (`FileRenameMover.exe` plus `_internal`); settings and templates are stored next to the EXE

## Screenshot layout

```
Templates          [dropdown]                 [Load] [Save] [Manage]
Source Folder      [path                                       ] [...]
Destination Folder [path                                       ] [...]
Extension          [.mp4 ▾]        Base Name   [Vacation]
                   Example: Vacation_000001.mp4
Sorting Options    Sort by [name ▾]            Order [asc ▾]
Rename Pattern     Pattern Type [numbering ▾]  Folder Organization  Organize into [year_month_day ▾]
                                               [x] Folder named after Base Name
                                               Example: dest_folder\Vacation\2025\11\27\
[Preview] [Move and Rename] [Cancel] [Undo last run] [Settings]
Status             (fills the rest of the window)
```

## Requirements

- Windows 10/11
- Python 3.10+ with PySide6 (`pip install PySide6`)
- PyInstaller for building the EXE (`pip install pyinstaller`)

## Running from Source

```
python main.py
```

or double-click `File Rename Mover.bat`.

## Building the EXE

From the project folder, using the repo's `.venv` (it has PySide6 and PyInstaller):

```
..\.venv\Scripts\pyinstaller.exe --noconfirm --clean FileRenameMover.spec
```

The app lands in `dist\FileRenameMover\` (a one-folder build: `FileRenameMover.exe` plus `_internal`). Bump `VERSION` in `main.py`, `CHANGELOG.md`, and this README before every build. The whole folder is deployed to `P:\Apps\AICoded\File Rename Mover\`.

## Files next to the EXE

| File | Purpose |
|------|---------|
| `Filemove_config.json` | Default and last-used folders, extension, base name, pattern, counter start, original-name clean-up, sorting, folder organization, Base Name folder flag, hash verification, name-clash choice |
| `Filemove_templates.json` | Saved templates |
| `Filemove_last_run.json` | The moves of the last run, for Undo last run; removed once everything is put back |
| `combo_arrow_<colour>.png` | The drop-down arrow, drawn once |

The first two are created on first run. If one is ever damaged it is kept as `<name>.damaged_<date>_<time>` and the app tells you; it is never silently replaced.

## Project layout

```
File Rename Mover/
├── main.py                        # Entry point, VERSION
├── config.py                      # ConfigManager (JSON next to the EXE)
├── json_files.py                  # Safe reading / atomic writing of the JSON files
├── templates.py                   # TemplateManager
├── file_operations.py             # FileValidator, FileScanner, FileRenamer (plan, run, undo; free-space check)
├── undo_log.py                    # The last run's moves, written as they happen, for Undo last run
├── rename_patterns.py             # Numbering / DateTime / Prefix / Custom patterns
├── comfy_metadata.py              # {model} and {seed}: the ComfyUI prompt saved inside a file
├── name_cleanup.py                # Original-name clean-up (find/replace, case, spaces)
├── filename_rules.py              # What Windows accepts as a file name
├── file_dates.py                  # A file's date, with a fallback when it cannot be read
├── sorting.py                     # FileSorter
├── folder_organization.py         # FolderOrganizer (date tree + Base Name folder)
├── tests/                         # pytest suite: patterns, plan, moving, window
├── ui/
│   ├── main_window_qt.py          # Main window, ExtensionCombo, RenameWorker + UndoWorker threads
│   ├── preview_dialog_qt.py       # The Preview table with its own Move and Rename button
│   ├── settings_dialog_qt.py      # Default folders, hash verification, name-clash choice
│   ├── pattern_builder_qt.py      # Insert item / Text… buttons, clean-up dialog
│   ├── save_template_dialog_qt.py
│   ├── edit_template_dialog_qt.py
│   ├── manage_templates_dialog_qt.py
│   └── styles_qt.py               # DarkRedTheme QSS
├── FileRenameMover.spec           # PyInstaller spec (excludes unused Qt modules and ML packages)
└── CHANGELOG.md                   # Per-version change log
```

## How the counter works

Before anything moves, the whole batch is planned. The destination and its sub-folders are scanned for names the current pattern makes (`Base Name_000001.ext` for numbering, `Christmas_2026_01_MMH3_000001.png` for the custom pattern `{alt_text"Christmas"},{year},{month},{alt_text"MMH3"}`, and so on) and numbering resumes after the highest number found. The counter is always six digits, so a date in a name is never taken for a number. If a name is already in use, the next free number is used instead.

When source and destination are the same folder, files that already fit the pattern are left alone: running again only names the new arrivals. Nothing is renumbered and gaps are not closed.

A custom pattern always carries the counter. If you do not place `{counter}` yourself it is added to the end of the name.

With **Folder named after Base Name** on, only `dest\[Base Name]` is scanned, so a large shared destination such as a NAS root is not walked in full and other folders with the same base name do not affect numbering.

## Tests

```
python -m pytest
```

363 tests cover the patterns, the plan, moving files, the window, the saved files, the naming features, the Preview table, Undo and the free-space check. They create their own files in a temporary folder and run without a display.

## Recent Changes

Full history in [CHANGELOG.md](CHANGELOG.md).

### 3.8.0 — 2026-12-13
- Preview is a table (Old name, New name, Status ●) with problem rows first; its Move and Rename button runs exactly what is shown
- Undo last run: moves are logged to `Filemove_last_run.json` as they happen; the button puts them back, never replacing a file, and removes empty folders the run made
- Free-space check before a move to another drive; too little room blocks the run with the sizes in plain words
- 363 tests

### 3.7.0 — 2026-12-13
- Custom Pattern: "Insert item" menu and "Text…" button put any item or your own text in at the cursor; new items `{base}`, `{counter:3}` (1 to 12 digits), `{model}` and `{seed}` (from the ComfyUI metadata inside the file; a file without it is left alone and the reason shown)
- "Counter starts at" box; "Original name clean-up" (find/replace, case, spaces → `_`) for Prefix and `{original}`; both saved in templates
- Settings: "When a new name is already in use" — add `_2` (new default), skip the file, or move nothing
- A copy of this list is in the review page; 332 tests

### 3.6.0 — 2026-12-13
- Custom Pattern: new `{alt_text"text"}` item inserts your own text, e.g. `{alt_text"Christmas"},{year},{month},{alt_text"MMH3"}` gives `Christmas_2026_01_MMH3_000001.png`; characters that are illegal in file names or would add a folder level (`/ \ : * ? " < > |`) are stripped from the text
- Custom Pattern: a comma between items now becomes an underscore (spaces around the comma are dropped)
- Custom Pattern: a counter is always added (at the end, unless you place `{counter}`), so no two files can get the same name; item names are not case sensitive (`{Year}` = `{year}`)
- Custom Pattern is checked while you type and a pattern that cannot be a file name is refused before anything moves (a colon used to hide files, a slash added a folder level)
- Preview and Move and Rename share one plan worked out for the whole batch first; numbering continues for every pattern, and a second run into the same destination works
- Same folder as source and destination: files that already fit the pattern are left alone, only new arrivals are named
- Moving within one drive is a true rename (instant, keeps "date created", read-only files work); to another drive the copy gets a temporary name until it is complete and checked, and keeps the original's "date created" (Windows)
- Every run ends with a message (moved / left alone / not moved); closing the window mid-run no longer crashes, it asks and stops after the current file
- A file with an unreadable date no longer stops the batch (today's date is used); DateTime with "Include counter" off stops before moving anything if several files would get one name
- The form fits the 1000×870 window in every pattern mode
- 271 automated tests (`python -m pytest`)
- Sorting by name is natural (`cami2` before `cami10`); Prefix always keeps the original name and its Example is exact; DateTime labels with dashes now show dashes
- Base Name is only required when it is used (a Custom Pattern can leave it empty); the Default folders in Settings are no longer overwritten by browsing, dropping or closing
- A damaged settings or templates file is kept aside and reported instead of silently replaced; Manage Templates no longer overwrites unsaved edits
- Drop-down boxes show a real arrow instead of a small solid rectangle
- Icon-only buttons now have a short text label (Browse and similar)

### 3.5.1 — 2026-09-05
- Two-column form: Extension | Base Name, and Rename Pattern | Folder Organization, in the same label-over-field style as Sort by | Order
- Status box stretches to fill the remaining window height; the form fits 1000×870 in every pattern mode
- Shorter "Folder named after Base Name" checkbox text; example and hint labels word-wrap

### 3.5.0 — 2026-09-05
- Extension box is an editable dropdown filled from the source folder (most common first, counts on hover); rescans on any source path change, debounced 350 ms
- Empty Extension box auto-selects the most common extension; a typed value is kept and snapped to the matching entry

### 3.4.0 — 2026-09-05
- "Folder named after Base Name" option: `dest\[Base Name]\year\month\day`; saved in config and templates, editable in Edit Template
- Counter scan limited to `dest\[Base Name]` when the option is on
- Preview button: dry run listing `original → new relative path`
- Folder example line follows the Base Name text live
- Build spec excludes the shared venv's ML packages

### 3.3.0 — 2026-06-21
- Threaded progress bar with Cancel; drag-and-drop folders from Explorer

## Icon

`app_icon.ico` is embedded in the EXE and always shows on the running window and taskbar. On some Windows systems Explorer still shows the generic EXE icon even though PyInstaller reports "Copying icon to EXE". This is a known PyInstaller quirk, not a build error. If it bothers you, re-stamp the icon after building:

- **Resource Hacker** (GUI): open `FileRenameMover.exe`, Action → Replace Icon, pick `app_icon.ico`, save.
- **rcedit** (command line):

```
rcedit.exe FileRenameMover.exe --set-icon app_icon.ico
```

## License

MIT — see `LICENSE`.
