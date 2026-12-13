# Changelog

All notable changes to File Rename Mover will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [3.8.0] - 2026-12-13

Safety ideas from the review, one section at a time: this is the "Safety" section (the three
items still open; stable numbers and true renames were done in 3.6.0).

### Added
- **Preview as a table.** Preview now opens a window with one row per file: Old name, New name and
  Status, with a coloured ● in front of the status (green: will be moved; amber: moved with
  something to know, e.g. `_2` added; grey: already named, left alone; red: will not be moved).
  Rows with a problem are listed first and highlighted. The summary above the table says how many
  files would move and where, how the numbering continues, and (for a move to another drive) how
  much room the files need and how much the drive has. The **Move and Rename** button on the table
  carries out exactly the rows shown, nothing is worked out afresh; a file that has changed since
  the preview simply fails on its own and is reported. When nothing can be moved, the button is
  greyed out and the reason is written under the table. The status list still gets the same lines
  as before.
- **Undo last run.** Every completed move is written to `Filemove_last_run.json` next to the EXE
  the moment it finishes (so a crash halfway still leaves an exact record). The new **Undo last
  run** button (greyed out when there is no run on record; its tooltip says what it would put back)
  asks first, then moves each file back under its old name, last file first, with the same
  never-replace move the run uses: a file whose old name is in use again is left where it is and
  reported, and stays on record so Undo can be tried again once the clash is cleared. Folders the
  run created are removed if undo leaves them empty. Undo can be cancelled, shows progress, and
  ends with a summary. A new run replaces the record of the one before it.
- **Free-space check.** For a move to another drive (checked by volume, not by drive letter), the
  size of the files that will move is added up and compared with the room on the destination drive
  before anything is copied. Too little room blocks the whole run, in Preview and in Move and
  Rename, with the sizes in plain words ("need 12.3 GB, only 4.1 GB free"). A move within one drive
  is a rename and needs no room, so it is not checked.

### Changed
- `FileRenamer.move_and_rename` is now `build_plan` + `run_plan(plan)`; the worker runs a given
  plan when it has one. 363 tests (31 new in `tests/test_safety.py`).

## [3.7.0] - 2026-12-13

Naming ideas from the review, one section at a time: this is the "Naming" section.

### Added
- **Insert item / Text… buttons** beside the Custom Pattern label. "Insert item" is a menu of every
  item (Counter, Counter with 3 digits, Year, Month, Day, Date, Time, Date and time, Original name,
  Base Name, Model, Seed); "Text…" asks for your own text and puts it in as `{alt_text"..."}`, so
  nobody has to type the quotes. Each goes in at the cursor, with a comma between it and its
  neighbours, in the style `{alt_text"Christmas"},{year},{month}`.
- **`{base}`** puts the Base Name box into a Custom Pattern (and the box is required when it is used).
- **`{counter:3}`** sets how many digits the counter has (1 to 12); `{counter}` stays six. The
  highest number already in the destination is read with the same number of digits, so a run with
  `IMG_{counter:3}` continues after `IMG_041.png` and ignores `IMG_000900.png`.
- **Counter starts at** box next to Pattern Type (numbering, datetime and custom). The first number
  given out; numbering still continues after the highest number already in the destination when
  that is higher, so a used number is never handed out again. Saved with the settings and in templates.
- **`{model}` and `{seed}`** read the ComfyUI metadata saved inside each file (PNG text chunk, or the
  `prompt` JSON inside WebP/JPEG/MP4 and the rest), with a cut-down copy of the ComfyUI Metadata
  Viewer's reader (`comfy_metadata.py`). `{model}` is the checkpoint or UNET loader's file name
  without folder or extension (`flux2_dev_fp8mixed`); `{seed}` is the first sampler's seed (KSampler,
  SamplerCustom, or the RandomNoise feeding one; a seed wired from another node is followed). A file
  without ComfyUI metadata, or without the value asked for, is left where it is and marked ✖ in
  Preview and the run with the reason in plain words; the rest of the batch carries on. The Example
  line shows `flux2_dev` and `123456789` because there is no real file to read.
- **Original name clean-up** (new "Original Name" section under Folder Organization, shown for the
  Prefix and Custom patterns): find and replace (capitals do not matter), letter case (as is, lower,
  UPPER, Title), and spaces to underscores. Applies wherever the file's own name is used (`{original}`
  and Prefix); the counter, dates, Base Name and alt text are never touched. The current clean-up is
  shown in words beside the button, and in the Example line. Saved with the settings and in templates.
- **"When a new name is already in use"** in Settings: *Use the next free name (adds _2, _3 ...)*,
  *Skip that file and tell me*, or *Move nothing until the pattern is changed*. It only matters for
  a pattern without a counter (Prefix, or DateTime with its counter off); a counter always moves on
  to the next free number. A file is never overwritten whatever is chosen.
- 58 new tests (`tests/test_naming.py`), 332 in all.

### Changed
- **A taken name now gets `_2` added by default** instead of the old mix (a name already in the
  destination was skipped, two files in one run wanting one name stopped the whole run). Preview and
  the run say "Trip_a.png was already in use, so _2 was added". Choose *Skip* or *Move nothing* in
  Settings for the old behaviour; *Move nothing* still offers to switch "Include counter" on.
- Settings dialog is taller (700×520) to hold the new choice. Menus, the spin box and the tool button
  are styled to match the theme.

## [3.6.0] - 2026-12-13

### Added
- **`{alt_text"..."}` in Custom Patterns.** Inserts the quoted text exactly as typed, e.g.
  `{alt_text"Christmas"},{year},{month},{alt_text"MMH3"}` -> `Christmas_2026_01_MMH3_000001.png`.
  The quoted text is never scanned for placeholders or commas, and is cleaned for file-name use:
  `/ \ : * ? " < > |` and control characters are removed (so it can never add a folder level or make
  an invalid name), as are leading/trailing dots and spaces. Listed in the hint under the
  Custom Pattern box (main window and Edit Template dialog).
- **Commas separate items in Custom Patterns.** A comma between items becomes an underscore and
  spaces around it are dropped (`{year}, {month}` -> `2026_01`).
- **A Custom Pattern always carries the counter.** If the pattern does not place `{counter}`
  itself, the counter is added to the end of the name, so no two files can be given the same name.
- **Item names are not case sensitive.** `{Year}`, `{YEAR}` and `{year}` are the same item: the
  name inside the braces is lower-cased while the pattern is read.
- **The Custom Pattern is checked while you type.** The hint line under the box is replaced by a
  plain description of what to fix: an unknown item, alt text without straight double quotes, a
  stray brace, a character a file name cannot contain, an empty box, a name Windows reserves.
  Preview, Move and Rename, Save Template and Edit Template refuse a pattern that cannot be used.
  What was typed is never altered (only alt text is cleaned up). The tooltip on the box lists
  every item with an example.
- **One plan for Preview and for the run** (`FileRenamer.build_plan()`). Every new name is decided
  for the whole batch before the first file moves. Preview lists that plan and Move and Rename
  carries out the same one, so the two cannot disagree. Preview also shows where the numbering
  continues, how many files are left alone, and marks every file that has a problem.
- **Automated tests** in `tests/` (run `python -m pytest`): 271 tests for the patterns, the plan,
  moving files, the window and the saved files. They work in a temporary folder and need no display.

- **A damaged settings or templates file is no longer silently replaced.** It is kept next to the
  original as `<name>.damaged_<date>_<time>` and a message at start-up says so. A templates file
  with some invalid entries loads the valid ones and keeps a copy of the file. Both files are now
  saved so that a failed save cannot leave half a file.

- **A copy to another drive keeps the original's "date created"** (Windows). The copy is a new file
  that Windows stamps with the time of the copy; the original's date is now put back before the
  file gets its final name. The modified date was always kept. If a destination refuses it, a
  single note in the status list says so and the file is still moved.

### Changed
- **Built as a one-folder app** (`FileRenameMover.exe` plus `_internal`) instead of a single-file EXE,
  so it starts faster. Settings and templates still sit next to the EXE.
- **Sorting by name is natural.** `cami2` comes before `cami10`. Files with the same date or size
  are ordered by name, so the order is the same every time.
- **Prefix always keeps the original name** (the leftover "keep original name" option is gone), and
  its Example line now shows the real result, e.g. `Vacation_IMG_4021.jpg`.
- **DateTime drop-down labels say what comes out**: `YYYY-MM-DD` and `YYYY-MM-DD_HH-MM-SS` are
  written with dashes, as before. Settings and templates saved with the old names
  (`YYYY_MM_DD`) still select the right format.
- **The Base Name box is only required where it is used.** A Custom Pattern that does not use the
  Base Name can leave it empty (it is still required with "Folder named after Base Name").
  Numbering, DateTime and Prefix still need it.
- **The "Default" folders in Settings are only changed in Settings.** Browsing, dropping a folder
  and closing the window now remember the folders as "last used" instead. The form starts with the
  default folder if one is set, otherwise with the last-used one.
- **Numbering continues for every pattern**, not only `Base_000001`. The app recognises the names
  its current pattern makes and continues after the highest number already in the destination.
  A number that is already taken is skipped instead of failing.
- **Same folder as source and destination: files that already fit the pattern are left alone.**
  Running again names only the new arrivals and continues the numbers. Nothing is renumbered and
  gaps are not closed.
- **Moving within one drive is a true rename**: instant, keeps the file's "date created", and
  works on read-only files. **Moving to another drive** writes the copy as `~frm_<id>.partial`,
  checks it (size, plus MD5 when hash verification is on), gives it its real name and only then
  deletes the original. A `.partial` file left by an interrupted run is reported in the status list.
- **Every run ends with a message** that says how many files were moved, left alone and not
  moved, with the first problem spelled out.
- **Closing the window during a run** asks "Stop after the current file and close?", finishes the
  file in hand and then closes by itself.
- **A pattern that would give several files one name** (DateTime with "Include counter" off)
  stops before anything moves and offers to switch the counter on.
- **A file whose date cannot be read** gets today's date, noted in the status list, and the batch
  carries on.
- **Icon-only buttons now have a short text label.** Buttons that showed only a symbol (↻, …, 🎲, 🗑 and so on) now read e.g. "↻ Refresh" or "Browse" in regular-weight, regular-size text; their fixed widths were dropped so they size to their label. Covers: the six folder Browse buttons (main window, Settings, Edit Template).

### Fixed
- **A Custom Pattern could hide or misplace files.** A colon wrote each file into a hidden NTFS
  alternate data stream, a slash added a folder level, an empty box produced `.png`, and a
  mistyped item was used as literal text. All of these are now refused before anything moves.
- **Only the first file was processed when a pattern gave several files the same name**; the rest
  failed with "already exists".
- **A second run into the same destination moved nothing** with Custom and DateTime patterns,
  because the scan only knew `Base_NNNNNN` names. A date in a name could also be read as a file
  number (`Base_20260115` made the next file `Base_20260116`), and one failed file made every
  later file in the run fail as well.
- **A run in which every file failed ended without a message**, and the Success message counted
  files that were only skipped as moved.
- **Closing the window during a run crashed the app** and could leave a file in both folders. A
  copy to another drive that was cut short could stay under its final name, full size but
  incomplete.
- **One file with an unreadable date** (for example before 1970) stopped the whole batch, and the
  pop-up said "No files were found to process".
- **A read-only file** was copied but its original could not be removed, leaving it in both folders.
- **Old settings files with local folder paths were tracked in the repository** (`config.json`,
  `main_config.json`, `main_templates.json`). They are no longer tracked and are ignored; the README
  sample layout uses a neutral base name.
- **A sub-folder whose name ends in the extension** was treated as a file.
- **Manage Templates re-applied a template over unsaved edits.** Editing, renaming, duplicating or
  deleting a template refreshed the list in a way that counted as choosing a template again, and
  the form was overwritten. The list now refreshes without touching the form.
- **The form needed a scroll bar at the default 1000×870 window** in DateTime mode (4 px too tall).
  The status list now asks for no more than its minimum height, so every pattern mode fits.
- **Drop-down boxes showed a small solid rectangle** instead of an arrow (the old CSS-border
  triangle does not render on a combo box). A real antialiased arrow image is drawn the first time it is needed and kept in the app's own
  folder (`combo_arrow_<colour>.png`) instead of being rewritten to the Windows temp folder each
  time a dialog opened.

## [3.5.1] - 2026-09-05

### Changed
- **Two-column form.** Extension and Base Name now sit side by side (example
  line spans both). Rename Pattern (left) and Folder Organization (right) share
  one row. The form is ~180 px shorter, so the Status box is no longer cut off
  at the default 1000×870 window.
- Status box now stretches to fill whatever height is left instead of a fixed
  150 px block with empty space under it.
- Shorter checkbox text ("Folder named after Base Name") and word-wrapped
  example/hint labels so nothing clips in a half-width column.

## [3.5.0] - 2026-09-05

### Added
- **Extension dropdown filled from the source folder.** The Extension box is now
  an editable dropdown. Whenever the Source Folder changes (browse, drag-and-drop,
  typing, template load, startup) the folder is scanned and the dropdown lists
  every extension found there, most common first, with a file count as tooltip.
  An empty Extension box auto-selects the most common one; a value you already
  typed is kept (and snapped to the matching entry, so `png` becomes `.png`). The label shows how many types were found and the status box
  logs a summary (`.mp4 ×12, .png ×3, …`).
- `FileScanner.get_extension_counts()` — non-recursive extension census.

### Changed
- Scan is debounced (350 ms) so typing a path by hand doesn't rescan per keystroke.

## [3.4.0] - 2026-09-05

### Added
- **Base Name folder option** — new checkbox under Folder Organization:
  "Create a folder named after the Base Name". When on, files land in
  `dest\[Base Name]\...` with any date organization created inside that folder,
  e.g. `dest\Sahara\2026\09\05\Sahara_000001.mp4`. Works with every structure
  including `flat` (which gives plain `dest\[Base Name]\`).
  - Saved in config (`base_name_folder`) and in templates; editable in the
    Edit Template dialog; shown in Manage Templates details.
  - Counter continuation scans only `dest\[Base Name]` when the option is on, so a
    large shared destination (NAS root) is not walked in full and files with the
    same base name elsewhere in the destination don't affect the numbering.
- **Preview button** — dry run that lists every planned move
  (`original → [Base Name]\yyyy\mm\dd\new_name`) in the status box without
  touching any files. Uses the same validation as Move and Rename.
- Folder Organization example line now updates live as you type the Base Name
  and toggle the checkbox.

### Changed
- `FolderOrganizer.get_destination_subfolder()` / `get_folder_structure_example()`
  take an optional `base_name_folder` argument.
- `FileRenamer.generate_preview()` now returns the relative destination path
  (subfolders included), not just the new filename.
- Input validation and option collection factored into
  `MainWindowQt._collect_operation()` shared by Preview and Move and Rename.
- Build spec excludes the shared venv's ML packages (torch, tensorflow, cv2, …)
  and PyQt5/PyQt6 so the EXE stays lean.

## [3.3.0] - 2026-06-21

### Added
- Progress bar wired to a QThread worker; UI stays responsive during operations
- Cancel button aborts after the current file completes
- Source/Destination fields accept folders dragged from Windows Explorer

## [2.1.4] - 2025-12-08

### Fixed
- Fixed filename formatting to remove trailing underscore before extension
  - NumberingPattern: `photo_000001.jpg` instead of `photo_000001_.jpg`
  - DateTimePattern: `photo_20251208_000001.jpg` instead of `photo_20251208_000001_.jpg`
  - PrefixPattern: `backup_file.jpg` instead of `backup_file_.jpg`
- Fixed preview generation to use current pattern strategy instead of hardcoded legacy format
- Preview now respects sorting configuration and all pattern types

### Added
- Comprehensive filename validation and sanitization
  - Path traversal protection (blocks `..` in filenames)
  - Invalid character detection (blocks `<>:"/\|?*`)
  - Reserved Windows name validation (blocks CON, PRN, AUX, NUL, COM1-9, LPT1-9)
- Enhanced extension validation with character checking
- Better error messages for validation failures

### Security
- Added protection against path traversal attacks
- Filename sanitization prevents directory traversal vulnerabilities
- Validates against Windows reserved filenames

## [2.1.1] - 2025-11-27

### Fixed
- Fixed SortBy enum conversion bug that caused "not a valid SortBy" error when using date_created or date_modified sorting
- Fixed folder path separators to use Windows backslashes (\\) instead of forward slashes (/) in UI examples
- Improved same-folder operation handling to properly distinguish between rename and move operations

### Added
- Added duplicate file checking to prevent overwriting existing files
- Added skip logic for files that already have the target name
- Enhanced status logging to show "Renamed:" vs "Moved:" for clarity

### Changed
- Improved error messages for file operation failures
- Better path handling for Windows-specific operations

## [2.1.0] - 2025-11-27

### Added
- **Custom Sorting Options**
  - Sort by: Name, Date Modified, Date Created, Size
  - Sort order: Ascending or Descending
- **Multiple Rename Patterns**
  - Numbering Pattern (simple sequential)
  - DateTime Pattern (various date/time formats)
  - Prefix Pattern (keep original names with prefix)
  - Custom Pattern (user-defined with placeholders)
- **Folder Organization**
  - Flat (no subfolders)
  - By Year (YYYY/)
  - By Year/Month (YYYY/MM/)
  - By Year/Month/Day (YYYY/MM/DD/)
  - By Date (YYYY-MM-DD/)
  - By Month (YYYY-MM/)
- New modules: `sorting.py`, `rename_patterns.py`, `folder_organization.py`
- Enhanced main window (main_window_v2.py) with all new controls
- Scrollable interface for better usability
- Live preview of rename patterns and folder structures
- Configuration persistence for all new settings

### Changed
- Window size increased to 900x750 to accommodate new features
- Enhanced FileRenamer class with pattern and sorting support
- Extended ConfigManager with new preference fields

## [2.0.0] - 2025-11-27

### Added
- Complete refactoring to object-oriented architecture
- Modular project structure with separate concerns
- `config.py` - Configuration management with JSON persistence
- `file_operations.py` - File handling business logic
  - FileValidator - Input validation
  - FileScanner - Directory scanning
  - FileRenamer - Move and rename operations
- `ui/` package for UI components
  - `main_window.py` - Main application window
  - `settings_dialog.py` - Settings dialog
  - `styles.py` - Theme management system
- Theme management with ThemeManager and DarkRedTheme
- Comprehensive error handling and validation
- Type hints and docstrings throughout codebase
- Preview functionality (generate_preview method)

### Changed
- Reorganized from single 445-line file to modular architecture
- Improved separation of UI and business logic
- Enhanced configuration system with defaults
- Better code maintainability and testability

### Maintained
- Backward compatibility with v1.2.4 configurations
- Original dark red theme and UI aesthetics
- All existing functionality preserved

## [1.2.4] - Previous Release

### Features
- Basic file rename and move functionality
- Sequential numbering with 6-digit counters
- Configuration persistence (source/dest folders, extension, rename pattern)
- Dark red theme UI
- Settings dialog for default folders
- Status logging
- Counter continuation from existing files

---

## Version Numbering

- **Major** (X.0.0): Breaking changes, major rewrites
- **Minor** (2.X.0): New features, backward compatible
- **Patch** (2.1.X): Bug fixes, minor improvements
