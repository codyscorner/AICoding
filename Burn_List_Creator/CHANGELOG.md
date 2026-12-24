# Changelog

## v1.0.3
- **Fixed: the taskbar showed a generic icon** instead of the ember-on-disc icon (the title bar was fine). The EXE
  set an explicit AppUserModelID (`AICoded.BurnListCreator`) that neither the Start Menu nor the Desktop shortcut
  carries, so Windows had no icon source for that taskbar identity. The explicit ID is now only set when running
  from source (python.exe); the frozen EXE keeps its default path-based identity, so the taskbar uses the EXE's
  embedded icon and groups with its shortcuts / pins.
- **One-folder build** (repo standard since 2026-11-25): `BurnListCreator.exe` + `_internal\` instead of one big
  self-extracting EXE - starts much faster (no unpack to %TEMP% on every launch). The build script backs up both
  the EXE and `_internal` with a timestamp; `burnlist.db` / `settings.json` next to the EXE are untouched.

## v1.0.2
- **Scan tab: Results section** (user request). The empty space under *Hashing* is now **Results — what would be
  burned**, and the small last-scan line from the window bottom moved into it. It shows: files scanned, duplicate
  copies left off the discs (count + size), files already on burned/staged discs, **Eligible to burn** (unique
  files, minus anything already on a disc, with total size), and *Would fill about* — a size-based estimate of how
  many DVD-5 / DVD-9 / BD-25 / BD-50 that is. Below it a **by-file-type table** (Images, Videos, Documents, … from
  the Settings presets) so you can see what each separate disc set would hold.
  The numbers come from `planner.eligible_summary()`, which uses the same rules as Build Plan, and refresh after a
  scan, when a disc is staged/burned/deleted, when sources are enabled/disabled, and after Settings changes.
- Fixed: a deferred startup refresh could hit an already-closed database and abort the app if the window was closed
  in the first instant (found by the new test run; the refresh now ignores a closed database).
- 70 tests.

## v1.0.1
- **Junk file dates** (user's rule): a file whose timestamp SQLite can't store (e.g. the max Windows date, year
  ~30800, on 3 pictures in B:\Pictures) is recorded with the **current date** the first time it is listed, so it
  works and its copy on a disc gets a sane date. It then counts as unchanged while its size is unchanged, so
  it is not re-hashed on every scan. Replaces the v1.0.0 clamp (which would have dated copies 2262).
- Verified on a real library (B:\Pictures, 11,441 files / 15.9 GB across 10 top-level folders, 6 levels deep):
  scan 1m58s at ~150 MB/s, 810 duplicate copies found (1.71 GB), the whole de-duplicated library (14.19 GB)
  fits on one BD-25, a 1 GB test disc exported + verified clean, and tampering was detected.

## v1.0.0
- **Phase 5 — verify, settings, polish, first EXE:**
  - **Verify Disc…** (Discs tab): re-reads every file on a mounted disc or staging folder and compares it with
    the disc's `MANIFEST.csv` (and with the database, so the wrong disc can't pass). Reports MISSING /
    DAMAGED / extra files, with progress, MB/s and Cancel on a worker thread. A clean check of a *burned* disc
    marks it `verified` (+ timestamp); checking the staging folder before burning changes nothing.
  - **Settings…** (button in the tab bar): hash workers, chunk size, never-list patterns, min/max file size,
    default disc / margin / output folder, skip-burned / skip-staged defaults, and an editable list of
    file-type presets (`Name = *.ext, *.ext`). Two-column layout, validated before saving.
  - **Long paths:** end-to-end test (scan -> plan -> export -> verify) over paths past 260 characters and a
    255-character file name; everything already went through `long_path()`.
  - **Bug found with real data (B:\Pictures, 11,441 files / 14.8 GB):** files stamped with the maximum Windows
    timestamp (year ~30800) overflowed SQLite's 64-bit integer and crashed the whole scan (fixed in 1.0.1).
  - `build_burnlist.bat [nopause]` rewritten: runs the tests, builds with the shared `.venv`, deploys to
    `P:\Apps\AICoded\Burn List Creator\`, keeps a timestamped `.bak`, returns a proper exit code.
  - 66 tests.

## v0.1.0 (development phases, never released)
- **Phase 4 — Duplicates, Burn Set, Discs tabs:**
  - **Duplicates:** summary tiles (files scanned, unique, duplicate copies, space freed), expandable groups
    loaded on demand (top 5,000 by reclaimable space), type-to-filter (name/folder/hash), sortable;
    right-click a copy -> *Make this the kept copy* (saved in `keep_overrides`) / *Use the automatic choice* /
    *Open containing folder* / *Copy path*.
  - **Burn Set:** file-type mask + presets, disc size (DVD-5/9, BD-25/50, Custom GB), safety margin,
    skip-burned / skip-staged options, output folder; **Build Plan** saves it as `planned` discs and shows the
    disc-by-disc breakdown, the files on the selected disc and a "too large for one disc" list;
    **Export Selected / All Discs** run on a worker thread with progress, MB/s, ETA and Cancel.
  - **Discs:** history of every disc (set, media, status, files, size, created, staged-in folder), *Mark
    Burned* (with confirmation), *Not Burned (undo)*, *Open Folder*, *Delete Plan* (planned/staged only);
    sortable + filter + file list of the selected disc.
  - Scans and exports lock each other out; closing mid-job asks first.
  - DB migration v2: `discs.folder`. Shared `ui/tables.py` (table model, tiles, mask picker).
  - 49 tests incl. the full UI workflow (scan -> dupes -> keep override -> plan -> export -> mark burned
    -> next plan skips those files).
- **Phase 3 — GUI shell:** dark charcoal theme with ember-orange accent (`ui/theme.py`); **Sources** tab
  (add folder / add drive menu, remove, priority up/down + inline edit, enabled checkbox, per-source
  Files / Unhashed / Size, sortable columns, type-to-filter); **Scan** tab (Start / Cancel, scan all or
  one source, file-type mask + presets like FolderSync, worker count, live listing count, progress bar,
  MB/s, time left, elapsed, current file, error count + "View Errors" dialog); scan runs on a
  `QThread` (progress via `pyqtSignal(object)`, never `int`); Sources locks while scanning; footer
  summary; single-instance window; taskbar icon identity; remembered mask/worker settings.
- Scanner emits a live file count while listing a large drive.
- 45 tests (6 offscreen GUI smoke tests incl. cancel + resume).
- **Phase 2 — planner + exporter:** `media.py` presets (DVD-5/9, BD-25/50, Custom) with safety margin,
  4 KB per-file overhead and a fixed manifest reserve; `planner.py` (ranking query, exclusions,
  already-burned/staged filter, first-fit-decreasing packing, too-large list, `make_disc_name()`);
  `exporter.py` (hash-while-copy staging, `MANIFEST.csv` on the disc, `_manifest.csv`, `_files.txt`,
  `_skipped_duplicates.csv`, resume on re-export, free-space check); CLI `plan|export|discs|mark-burned|delete-disc`.
- **Two-pass scan** (user design): pass 1 lists every path into the DB, pass 2 hashes the rows still
  NULL one at a time. Cancel/crash loses nothing; a changed file's stale hash is cleared immediately.
- **File-type masks + disc sets:** presets/masks in the FolderSync / File Copy Move Manager style
  (`*.mp4, *.mkv`, bare `mp4`, Images/Videos/Documents/...). `scan --only` limits what is hashed,
  `plan --only Videos` builds a separate disc set (`discs.kind`); replanning one kind never discards another.
- 39 pytest tests.
- **Phase 1 — core + CLI:** SQLite database (`roots`, `files`, `scans`, `scan_errors`, `discs`, `disc_files`,
  `keep_overrides`, `file_ranked` view), BLAKE2b-256 hasher, incremental threaded scanner (skips unchanged
  files by size+mtime, flags vanished files `missing`, never marks an offline root's files missing, logs
  unreadable files to `scan_errors`, cancel leaves the DB consistent), headless CLI
  (`main.py --cli add-root|roots|scan|dupes`), 10 pytest tests.
- Nested scan roots are refused (a file would look like a duplicate of itself).
- Plan decisions: discs are **flat** (no folders), names > 250 chars truncated keeping the extension,
  collisions numbered Windows-style (`name (2).ext`).
- App icon generated with IconMaker (ember flame on a disc).
