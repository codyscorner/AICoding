# File Finder — Rebuild Specification

**Audience:** an AI coding assistant (e.g. Claude Code) rebuilding this app from scratch.
**Goal:** build a desktop app that does what File Finder v1.2.1 does: a fast Windows file-search tool that searches whole drives with live results. Build it to match the current app first; optional improvements are listed separately at the end.

---

## 1. What the app is

A single-window Windows desktop app that searches recursively through every drive (or chosen folders) for files. It matches either the **file name** or the **file's text content**. Results appear in the list as they're found. Users can filter results, open them, delete them, export them and save searches as presets.

| Item | Value |
|---|---|
| Language | Python 3.10+ (original built on 3.12) |
| GUI | PyQt6 |
| Dependencies | `PyQt6` only, plus the standard library (`os`, `re`, `csv`, `json`, `string`, `fnmatch`, `subprocess`, `datetime`, `pathlib`) |
| Platform | Windows only (uses drive letters, `os.startfile`, `explorer /select`) |
| Source layout | one file: `finder.py`, plus `app_icon.ico` |
| Packaging | PyInstaller, windowed (no console) |
| Window title | `File Finder v{VERSION}` |
| Window size | 960 × 720 |

---

## 2. Architecture

```
finder.py
├── VERSION = "1.2.1"
├── CONTENT_MAX_BYTES = 2_000_000
├── get_presets_file() -> Path          # presets JSON lives next to the EXE/script
├── _read_text_snippet(path) -> str|None
├── class SearchThread(QThread)         # all disk scanning happens here
│     signals: file_found(str), status_update(str), search_finished()
└── class FileFinderApp(QMainWindow)    # UI, presets, context menu, export, styling
```

**Threading rule:** the scan runs in a `QThread` subclass. It talks to the UI only through signals, and never touches a widget directly. Stopping works by setting a flag (`is_running = False`) that the scan loop checks on every directory entry. The UI then calls `thread.wait()`.

---

## 3. Search engine (`SearchThread`)

### Constructor parameters
| Param | Type | Meaning |
|---|---|---|
| `search_term` | str | the text to match |
| `search_mode` | `"contains"` / `"wildcard"` / `"regex"` | how to match |
| `file_types` | list[str] | extensions; normalise each one with `.lower().strip().lstrip('.')`, drop blanks, store as a set |
| `min_size_mb` | int | 0 = no minimum; convert to bytes (`× 1024 × 1024`) |
| `max_size_mb` | int | 0 = no maximum |
| `date_after` | datetime or None | inclusive lower bound on modified time |
| `date_before` | datetime or None | inclusive upper bound on modified time |
| `content_search` | bool | match the file's text instead of its name |
| `root_folders` | list[str] | empty = all drives |

### Matching (`_text_matches(text)`)
Every mode is **case-insensitive**:
- **contains**: `term.lower() in text.lower()`
- **wildcard**: `fnmatch.fnmatch(text.lower(), pattern.lower())`. Note that this matches the **whole** name, so `report` alone won't match `report.pdf`; the user types `*report*`.
- **regex**: `re.compile(term, re.IGNORECASE).search(text)` (a search, not a full match)

Prepare the lowered term or compiled regex once, in the constructor.

### Choosing roots
- If `root_folders` is set, use them.
- Otherwise, use every drive letter A–Z where `os.path.exists('X:')` is true. This picks up local **and mapped network** drives.
- Run **`os.path.normpath(root)`** on each root before scanning (see §7, gotcha 1).
- Before each root, emit `status_update("Scanning X:\...")`.
- At the end, emit `"Search complete."` (only if not cancelled), then always emit `search_finished`.

### Recursive scan (`scan_directory(path)`)
Use `os.scandir` with manual recursion. For each entry:
1. Return immediately if `is_running` is false.
2. Directory (`is_dir(follow_symlinks=False)`): recurse. **Don't follow symlinks or junctions**, to avoid loops.
3. File (`is_file(follow_symlinks=False)`), with filters applied in this order:
   1. **Name or content match.** With content search on, read the snippet (below) and skip the file if it's `None` or doesn't match. Otherwise match `entry.name`.
   2. **Size.** `entry.stat().st_size` against min and max.
   3. **Extension.** `Path(name).suffix.lower().lstrip('.')` must be in the set (if the set isn't empty).
   4. **Date.** `datetime.fromtimestamp(st_mtime)` against after and before.
   5. On a match, emit `file_found(os.path.normpath(entry.path))`.
4. Wrap each entry in `try/except (PermissionError, OSError): continue`, and wrap the whole `scandir` call in `try/except: pass`. Protected system folders must never stop a search.

### Content-search snippet (`_read_text_snippet`)
- Open in binary mode and read at most `CONTENT_MAX_BYTES` (2,000,000) bytes.
- If the data contains a NUL byte (`b'\x00'`), treat the file as binary and return `None`.
- Otherwise return `data.decode('utf-8', errors='ignore')`.
- Return `None` on `OSError` or `PermissionError`.

---

## 4. UI layout (top to bottom)

Main layout: `QVBoxLayout`, spacing 6, margins (10, 8, 10, 8).

**Row 1: search**
- `QLineEdit` with placeholder "Enter search criteria..." (stretch 1). Pressing Enter starts or stops the search.
- `QComboBox` mode, fixed width 130, items: `Contains`, `Wildcard (*?)`, `Regex`. Tooltip:
  ```
  Contains: simple substring match
  Wildcard: use * and ? (e.g. *.jpg, report_?.txt)
  Regex: full regular expression (e.g. ^report_\d+\.pdf$)
  ```
- `QPushButton` labelled "Search". It changes to "Stop" while a search runs, so the same button starts and cancels.

**Row 2: scope**
- `QCheckBox` "Search entire computer (all drives)", **checked by default**.
- `QListWidget` of root folders: fixed height 50, extended selection, stretch 1.
- "Add Folder" button opens `QFileDialog.getExistingDirectory`, starting in the home folder. It normalises the path and ignores duplicates.
- "Remove" button removes the selected roots.
- The list and both buttons are **disabled while the checkbox is checked**.

**Row 3: filters** (left to right, then a stretch)
- "Types:" `QLineEdit`, width 130, placeholder `.jpg .png .pdf`, tooltip "Space or comma-separated extensions. Empty = all types." Split with `re.split(r'[\s,]+', text)`.
- "Min MB:" `QSpinBox`, range 0–999999, width 70.
- "Max MB:" `QSpinBox`, range 0–999999, width 70, tooltip "0 = no upper limit".
- `QCheckBox` "After:" plus a `QDateEdit` (calendar popup, format `yyyy-MM-dd`, default today minus 1 year, width 105). The date picker is enabled only when its checkbox is checked.
- `QCheckBox` "Before:" plus a `QDateEdit` (default today), with the same enable rule.
- `QCheckBox` "Search file contents", tooltip:
  ```
  Match the search term against each file's text content instead of its name.
  Binary files are skipped automatically. Only the first ~2MB of each file is searched.
  ```

**Row 4: presets**
- "Preset:" `QComboBox` (width 180, names sorted alphabetically), then the buttons **Load**, **Save As...** and **Delete**, then a stretch.

**Results:** a `QListWidget` that fills the remaining space. Each row is one full path.

**Bottom bar:**
- Status `QLabel` (stretch 1), starting text "Ready".
- "Export CSV" button, **disabled until a search finishes with at least one result**.
- Count label "Files found: N", right-aligned.

---

## 5. Behaviour details

### Starting or stopping a search (`toggle_search`)
1. **If a search is running:** call `stop()` then `wait()`, set the button back to "Search", set the status to "Search cancelled.", and return.
2. **Empty term:** show a warning "Please enter a search term." and stop.
3. **"Entire computer" unchecked and no roots added:** show the warning "Add at least one root folder, or check 'Search entire computer'."
4. **Regex mode:** test-compile the regex first. If it fails, show `QMessageBox.critical("Invalid Regex", "Invalid regular expression:\n{error}")` and don't start the search.
5. **Dates:** "After" becomes 00:00:00 on that day and "Before" becomes 23:59:59, so both ends are inclusive.
6. Clear the results and count, disable Export, set the button to "Stop" and the status to "Initializing search...", then start the thread.
7. On each `file_found`: append the path to the list widget **and** to a `self.results` Python list, then update the count.
8. On `search_finished`: set the button to "Search" and enable Export if there are results.

### Clicking a result
A left-click copies the full path to the clipboard. The status bar shows `Copied: <path>`.

### Right-click menu on a result
Shown only when the click lands on an item:
- **Open**: `os.startfile(path)`. Show an error box if it fails.
- **Open Containing Folder**: `subprocess.run(f'explorer /select,"{normpath}"')`. This must be passed as **one raw string**, not an argv list (see §7, gotcha 2).
- **Copy Path**
- a separator
- **Delete File**: warning box "Permanently delete this file?\n\n{path}", Yes/No with **No as the default**. On Yes, call `os.remove`, take the row out of the list and out of `self.results`, update the count, and set the status to `Deleted: <path>`.

### Presets
- The file sits **next to the program**:
  - Frozen EXE: `<exe folder>/<exe stem>_presets.json` (e.g. `FileFinder_presets.json`)
  - From source: `<script folder>/<script stem>_presets.json` (e.g. `finder_presets.json`)
  - Detect a frozen build with `getattr(sys, 'frozen', False)` and `sys.executable`.
- Format: a JSON object mapping each preset name to its settings, written with `indent=2`:
  ```json
  {
    "Big videos": {
      "search_term": "*.mp4",
      "mode": "Wildcard (*?)",
      "file_types": "",
      "min_size_mb": 500,
      "max_size_mb": 0,
      "after_enabled": false,
      "after_date": "2025-12-07",
      "before_enabled": false,
      "before_date": "2026-12-07",
      "content_search": false,
      "search_all_drives": true,
      "root_folders": []
    }
  }
  ```
  (`mode` stores the combo box's display text.)
- **Save As...** asks for a name with `QInputDialog.getText`, trims it, and ignores an empty name. A preset with the same name is overwritten. The combo box then selects the new preset.
- **Load** fills in every field using `.get()` with defaults, so older or partial presets still load. Dates are applied only if `QDate.fromString(..., "yyyy-MM-dd").isValid()`. Root folders go through `normpath` when loaded. Set the roots **before** setting `search_all_drives`, so the enable/disable state comes out right.
- **Delete** asks "Delete preset 'X'?" with No as the default.
- A missing or corrupt presets file loads as `{}`, and save errors are ignored without a message.

### Export
- `QFileDialog.getSaveFileName` with filter `CSV Files (*.csv);;Text Files (*.txt)`.
- `.txt`: one path per line, UTF-8.
- Anything else is saved as CSV, with `.csv` added to the name if it's missing. Use `newline=''` and UTF-8. Columns: `File Name, Full Path, Size (bytes), Modified`, where Modified is `%Y-%m-%d %H:%M:%S`. Re-read each file's size and date with `os.stat` at export time; if that fails, leave size and modified blank.
- Status: `Exported N results to: <filename>`.

---

## 6. Visual theme (dark green)

Apply this as one `setStyleSheet` on the main window:

| Element | Colours |
|---|---|
| Window background / text | `#0f2916` / `#e8f5e9`, font Segoe UI 13px |
| Inputs (LineEdit, SpinBox, ComboBox, DateEdit) | bg `#1b4324`, border `#2e7d32`, radius 4px, padding 5px; focus border `#4caf50` |
| Disabled inputs | bg `#122b18`, text `#3d6b41`, border `#1b4324` |
| Buttons | bg `#2e7d32`, white bold text, padding 6px 16px, radius 4px; hover `#388e3c`; pressed `#1b5e20`; disabled bg `#1b3a1e` / text `#4a7a4d` |
| Lists | bg `#14361d`, border `#2e7d32`; item padding 5px with a bottom border `#1b4324`; selected `#2e7d32`; hover `#1b4324` |
| Menus / combo popups | bg `#1b4324`, selected `#2e7d32` |
| Labels / checkboxes | `#a5d6a7`, 12px; checkbox indicator 14px, border `#2e7d32`, checked fill `#2e7d32` |

Set the window icon from `app_icon.ico` on **both** the `QApplication` and the main window, if the file exists.

---

## 7. Gotchas (bugs already fixed; don't bring them back)

1. **Mixed path separators.** Qt dialogs return `P:/dir`, and `os.scandir` then adds `\name`, which gives `P:/dir\sub\file.txt`. Explorer's `/select` quietly fails on such paths and opens the default folder instead. **Fix:** apply `os.path.normpath` to roots before scanning, to every emitted result, to folders from "Add Folder", and to roots loaded from presets.
2. **`explorer /select` quoting.** Passing `['explorer', '/select,', path]` as a list lets Python's argument quoting split the switch from the path. Pass a **single command string**: `subprocess.run(f'explorer /select,"{path}"')`.
3. **Cancelling.** Check the stop flag inside the per-entry loop, not just once per directory. Otherwise Stop can hang while a huge folder is being listed.
4. **Symlinks and junctions.** Always use `follow_symlinks=False`. Windows has junction loops (e.g. `Application Data` in user profiles).
5. **Build size.** If the build machine's Python has heavy packages installed (torch, numpy, etc.), PyInstaller may bundle them. Build from a **clean venv with only PyQt6 and PyInstaller**, or add an exclude list (the original excluded torch, tensorflow, cv2, scipy, pandas, matplotlib, PIL, numpy, onnx and similar).

---

## 8. Packaging

```bash
python -m venv .venv
.venv\Scripts\activate
pip install PyQt6 pyinstaller
pyinstaller --noconsole --name FileFinder --icon app_icon.ico --add-data "app_icon.ico;." finder.py
```

- The original produced a single-file EXE (`--onefile`). A **one-folder build** (the default, without `--onefile`) **starts much faster**: about 0.6 s compared with about 7 s for a similar PyQt app. One-folder is recommended; ship the whole `dist\FileFinder\` folder.
- The presets JSON is written next to the EXE, so the install folder must be writable. Don't put it in `Program Files`.

---

## 9. Acceptance checklist

- [ ] A name search for a common term across all drives shows results live, and the UI stays responsive.
- [ ] Stop cancels quickly, and the status shows "Search cancelled.".
- [ ] Wildcard `*.pdf` matches PDFs only; `report` without `*` matches only a file named exactly `report`.
- [ ] Invalid regex `([` shows an error box and no search starts.
- [ ] Types `.jpg, png` (mixed separators, with and without a dot) filters correctly.
- [ ] Min/Max MB and After/Before dates filter correctly; Before includes the whole chosen day.
- [ ] Content search finds a word inside a `.txt` file and skips `.exe`/`.png` files.
- [ ] Unchecking "entire computer" with no folders added shows the warning.
- [ ] Open Containing Folder opens Explorer **with the file selected**, including for a folder added via "Add Folder".
- [ ] Delete asks first (No is the default) and removes the row and updates the count.
- [ ] Presets survive an app restart; Load restores every field, including roots and the scope checkbox.
- [ ] CSV export has the 4 columns; TXT export has one path per line.
- [ ] Export is disabled until a search finishes with results.
- [ ] The built EXE runs with no console window and shows the icon.

---

## 10. Optional improvements (only if asked; not in the original)

These are ideas for a work setting. **Build the original behaviour first.**
- **Delete to the Recycle Bin** instead of deleting permanently (`send2trash` package or `SHFileOperationW`). This is safer on shared machines.
- **An option to skip network drives** in "entire computer" mode (`GetDriveTypeW` to keep only `DRIVE_FIXED`). Scanning mapped shares can be very slow.
- **Batched result updates:** collect paths and flush them to the list every ~100 ms. Emitting one signal per file can slow the UI on very large result sets.
- **A results table** (`QTableWidget`) with Name / Folder / Size / Modified columns that can be sorted.
- **Content-search encodings:** the original decodes only UTF-8, so UTF-16 text files (which contain NUL bytes) are treated as binary and skipped.
- **Excluded folders** (e.g. `C:\Windows`, `$Recycle.Bin`, `node_modules`) to speed up whole-drive searches.
