# Burn List Creator — Build Plan

A Windows desktop app that scans one or more folders/drives, hashes every file into a local
SQLite database, finds duplicates by content, and produces a **deduplicated burn list** split
into disc-sized sets (DVD / DVD-DL / Blu-ray / BD-DL) so an archive can be burned with no
duplicate files.

**Status (2026-10-20): all five phases built; v1.0.1 EXE deployed.** Still untested: a real disc burn (no burner
attached) and verifying an actual optical disc. Verified on a real 15.9 GB / 11,441-file library (B:\Pictures).

Feed this file to VS Code / Claude Code as the build spec. Build phase by phase; each phase
ends with something runnable and an acceptance check.

---

## 1. Goals and non-goals

**Goals**
- Hash large folder trees quickly, and *incrementally* (rescans only re-hash changed files).
- Keep ALL copies in the database (backups may contain 3-4 copies of the same image — that is fine);
  only the burn list is deduplicated.
- Pick one canonical copy per hash using user-controlled priority rules.
- Split the deduplicated set into discs that fit the chosen media, with a safety margin.
- Export per-disc output the user can burn with Windows' built-in burner / ImgBurn / etc.
- Remember what has already been burned so the *next* archive skips it.
- Verify a burned disc against the database.

**Non-goals**
- No burning engine inside the app (v1). It stages files / writes lists; the user's burn tool burns.
- No deleting or modifying source files. Ever. The app is read-only against sources.

---

## 2. Stack and project rules (match the rest of the repo)

- **Python + PyQt6**, single-file portable EXE via PyInstaller.
- **SQLite** via stdlib `sqlite3` (needs >= 3.25 for window functions; Python 3.8+ bundles this).
  Assert `sqlite3.sqlite_version_info >= (3, 25)` at startup.
- Source folder: `P:\AI\VideCoding\Burn_List_Creator\`
- Deploy EXE to: `P:\Apps\AICoded\Burn List Creator\BurnListCreator.exe` (folder name with spaces, like the
  other apps). Overwrite in place; keep the replaced EXE as `BurnListCreator_<YYYYMMDD_HHMMSS>.exe.bak`,
  never overwrite a .bak. New app = also create a Desktop + Start Menu shortcut on first deploy.
- **Config and DB live next to the EXE** (portable): `settings.json`, `burnlist.db`. Never `%APPDATA%`.
  In dev (not frozen) use the project folder. Resolve with `sys.frozen` / `sys.executable`.
- **Dark charcoal theme** for this app (user choice 2026-10-20, instead of the repo's usual navy):
  `ui/theme.py` `COLORS` (bg `#17181c`, ember-orange accent `#ff6a2b` to match the icon), Fusion style
  (native Windows paints per-cell selection frames). Do not use purple.
- Status readouts = solid light text with a coloured `●` dot in front, never tinted text.
- **Fit 1920x1080**: split long forms into two equal columns; verify with an offscreen `grab()`.
- Every project keeps `README.md` (with a "Recent Changes" section) and `CHANGELOG.md`.
  Commit both. No `README.txt`, no `PROJECT_SUMMARY.md`.
- **Bump the version (main.py + README + CHANGELOG) before every EXE build.** Start at `0.1.0`.
- **Build with the shared `.venv`** and the standard `--exclude-module` list (torch, tensorflow, etc.),
  otherwise the EXE balloons ~10x. Don't name any local module after a PyPI package that has a
  PyInstaller contrib hook (e.g. do not name a file `workflow.py`).
- `*.spec` is gitignored in this repo.
- Icon: generate through the IconMaker pipeline (3-part wiring: icon file, spec, window icon).

---

## 3. Architecture

Keep the core free of Qt so it is testable and usable from a CLI.

```
Burn_List_Creator/
  main.py                 # entry, version, theme, single-instance, sqlite version check
  core/
    db.py                 # connection, schema, migrations (PRAGMA user_version), queries
    hasher.py             # file hashing (BLAKE2b), quick-hash, chunk reader
    scanner.py            # walk + incremental hash engine (thread pool), cancel, progress
    planner.py            # dedupe ranking, exclusions, bin packing into discs
    exporter.py           # stage/copy, lists, manifests, scripts
    verifier.py           # hash a mounted disc and compare to the DB
    media.py              # media presets and capacities
    paths.py              # exe-relative paths, long-path (\\?\) helpers
  ui/
    main_window.py        # tabs
    sources_tab.py
    scan_tab.py
    duplicates_tab.py
    burnset_tab.py
    discs_tab.py          # history of burned discs + verify
    settings_dialog.py
    theme.py
  tests/                  # pytest, temp dirs, no GUI
  README.md  CHANGELOG.md  PLAN.md
```

**Threading rules**
- Scanning/hashing/verify run in worker threads (`QThread` + a Qt-free engine class with a
  `progress_cb` and a `threading.Event` cancel flag).
- Hashing uses `ThreadPoolExecutor` (hashlib releases the GIL on large buffers). Default workers = 4,
  configurable (spinning disks do better with 1-2; SSD/NVMe with more). **One DB writer** only:
  workers return results via a queue, a single thread batches INSERT/UPDATEs.
- **Never emit file byte counts through `pyqtSignal(int)`** — it overflows at 2 GB (this bit
  Style Randomizer / Video Creator). Use `pyqtSignal(object)` or `float` for byte counts.

---

## 4. Database schema (SQLite)

Set on connect: `PRAGMA journal_mode=WAL; PRAGMA synchronous=NORMAL; PRAGMA foreign_keys=ON;`
Track schema version with `PRAGMA user_version` and a migration list in `db.py`.

```sql
CREATE TABLE roots (
    id        INTEGER PRIMARY KEY,
    path      TEXT NOT NULL UNIQUE,       -- absolute scan root, e.g. D:\Backups\Image1
    label     TEXT,                       -- friendly name
    priority  INTEGER NOT NULL DEFAULT 100, -- lower = preferred as the canonical copy
    enabled   INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE files (
    id         INTEGER PRIMARY KEY,
    root_id    INTEGER NOT NULL REFERENCES roots(id) ON DELETE CASCADE,
    relpath    TEXT NOT NULL,             -- relative to root
    size       INTEGER NOT NULL,
    mtime_ns   INTEGER NOT NULL,
    hash       TEXT,                      -- NULL until computed (hex BLAKE2b-256)
    hashed_at  TEXT,
    last_seen  INTEGER NOT NULL,          -- scan_id that last saw it
    missing    INTEGER NOT NULL DEFAULT 0,-- file vanished since last scan
    UNIQUE(root_id, relpath)
);
CREATE INDEX idx_files_hash ON files(hash);
CREATE INDEX idx_files_size ON files(size);

CREATE TABLE scans (
    id INTEGER PRIMARY KEY, started TEXT, finished TEXT,
    files_seen INTEGER, files_hashed INTEGER, bytes_hashed INTEGER, errors INTEGER
);

CREATE TABLE scan_errors (            -- unreadable files, permission, path too long
    scan_id INTEGER, root_id INTEGER, relpath TEXT, message TEXT
);

CREATE TABLE discs (                  -- one row per burned (or planned) disc
    id INTEGER PRIMARY KEY, label TEXT NOT NULL, media TEXT, created TEXT,
    kind TEXT NOT NULL DEFAULT 'Archive',     -- disc SET: Videos / Images / Documents / Archive ...
    status TEXT NOT NULL DEFAULT 'planned',   -- planned | staged | burned | verified
    verified_at TEXT, notes TEXT
);

CREATE TABLE disc_files (             -- the canonical file chosen for each hash on a disc
    disc_id INTEGER REFERENCES discs(id) ON DELETE CASCADE,
    hash TEXT NOT NULL,
    file_id INTEGER REFERENCES files(id),
    size INTEGER NOT NULL,
    disc_path TEXT NOT NULL,          -- FLAT filename on the disc (no folders), <= 250 chars
    PRIMARY KEY (disc_id, hash)
);
CREATE INDEX idx_disc_files_hash ON disc_files(hash);
```

**Ranking view** (a view, not a stored flag, so it can never go stale):

```sql
CREATE TABLE keep_overrides (         -- user's "make this the kept copy"
    hash    TEXT PRIMARY KEY,
    file_id INTEGER NOT NULL REFERENCES files(id) ON DELETE CASCADE
);

CREATE VIEW file_ranked AS
SELECT f.*, r.priority AS root_priority, r.path AS root_path,
       ROW_NUMBER() OVER (
           PARTITION BY f.hash
           ORDER BY COALESCE(k.file_id = f.id, 0) DESC,      -- override wins
                    r.priority ASC, f.mtime_ns ASC, length(f.relpath) ASC, f.relpath ASC
       ) AS dup_rank,
       COUNT(*) OVER (PARTITION BY f.hash) AS copies
FROM files f
JOIN roots r ON r.id = f.root_id
LEFT JOIN keep_overrides k ON k.hash = f.hash
WHERE f.hash IS NOT NULL AND f.missing = 0 AND r.enabled = 1;
```

If the overridden file goes missing or its root is disabled, it drops out of the view and ranking
falls back to the normal order automatically.

`dup_rank = 1` is the file to archive. Filter it in an outer query/CTE (window results can't be
used in the same-level `WHERE`).

"Already archived" = a hash present in `disc_files` whose disc status is `burned` or `verified`.

---

## 5. Hashing and scanning rules

- **Algorithm:** `hashlib.blake2b(digest_size=32)`, 4 MB chunk reads (`readinto` a reusable buffer).
  Store lowercase hex. Put the algorithm name in a `meta` table / settings so it can change later.
- **Two passes (user design):** *Pass 1 (list)* walks every root and writes one `files` row per full
  path (`UNIQUE(root_id, relpath)` = a path can never be listed twice); new files get `hash NULL`.
  *Pass 2 (hash)* then works through the rows with `hash IS NULL`, one file at a time, and fills the
  hash in. The DB is the work queue, so a cancelled/crashed scan loses nothing: the next scan
  re-lists cheaply and hashes only what is still NULL. Unhashed rows never reach `file_ranked`.
- **Incremental:** in pass 1, if `(size, mtime_ns)` match the DB row, keep its hash and just update
  `last_seen`. If they differ, set `hash = NULL` (the old hash is stale) so pass 2 redoes it.
- **File-type masks (same convention as FolderSync / File Copy Move Manager):** presets are
  `name -> comma-separated wildcards` (All Files, Archives, Audio, Code, Data, Documents, Images,
  Videos, plus "Other" = anything in no preset); a mask is `*.mp4, *.mkv` or bare `mp4, mov`; blank =
  all files. Presets live in `settings.json` (`presets`) so they can be edited. `scan_include`
  limits what pass 1 lists/hashes (skip hashing what you'll never burn); the planner filters again
  with `only`, so one full scan can feed a Videos disc, an Images disc and a Documents disc.
  Narrowing `scan_include` later marks the no-longer-matching rows missing; widening it brings them
  back (hashes are kept).
- **Size pre-filter (optional speed mode, default OFF):** only full-hash files whose size is shared
  with at least one other file. Files with a unique size cannot be duplicates, but they STILL need a
  hash if they are going to be burned/verified — so in this mode hash them lazily at export time.
  Keep default = hash everything; it is simpler and the cache makes rescans cheap.
- **Walking:** `os.scandir` recursive, do not follow symlinks/junctions (avoid loops). Use the
  `\\?\` long-path prefix for paths over 240 chars.
- **Exclusions** (Settings, one pattern per line, `fnmatch`): defaults `Thumbs.db`, `desktop.ini`,
  `$RECYCLE.BIN`, `System Volume Information`, `*.tmp`. Plus optional min-size and max-size filters.
- **Missing files:** after a scan of a root, rows not seen this scan get `missing=1` (kept, not deleted,
  so history/disc references survive). Rows come back to `missing=0` if they reappear.
  **Guard:** only mark missing for a root that was reachable AND fully scanned. If the root path does
  not exist (unplugged drive) or the scan was cancelled, leave every row alone and report the root
  as "offline" — otherwise one unplugged drive would flag its whole tree missing.
- **Errors** (access denied, locked, path too long, read error mid-file) go to `scan_errors`; the scan
  continues. Show an error count with a "view errors" button.
- **Progress:** files done / total (after an initial fast count pass), bytes done, MB/s, ETA, current
  file. Cancel must stop within about a second and leave the DB consistent (commit per batch of ~500).

---

## 6. Dedupe and disc planning

**Canonical selection:** `dup_rank = 1` from `file_ranked`. Priority order is user-editable in the
Sources tab (drag rows or priority spinbox) — e.g. "Master" first so the burn list prefers it.

**Skip already burned:** checkbox "Exclude files already on a burned disc" (default ON) — drop any
hash that exists in `disc_files` for a `burned`/`verified` disc. This is what makes incremental
archives possible.

**Disc sets by file type:** `plan --only Videos` (or any presets/masks) builds a separate set; its
discs get `kind = Videos` and labels `Videos_<date>_NN`. Re-planning replaces only the `planned`
discs *of the same kind*, so planning Images never discards an unexported Videos plan. The
already-archived/staged exclusion is by hash across all kinds, so a file never lands on two discs.
The type filter is applied to the canonical (kept) copy's file name.

**Re-planning:** building a plan first deletes any older `planned` discs of that kind (and their `disc_files`).
`staged` discs (exported but not yet marked burned) are *reserved*: their hashes are excluded from
the new plan by default, so exporting twice never puts the same file on two discs. The Discs tab
lets the user delete a staged disc to release its files.

**Media presets** (`media.py`), usable bytes after a safety margin (default 2%, configurable, plus a
fixed filesystem overhead allowance per file/dir of ~4 KB):

| Preset | Nominal | Notes |
|---|---|---|
| DVD-5 | 4.7 GB (4,700,000,000 B) | |
| DVD-9 (DL) | 8.5 GB (8,540,000,000 B) | |
| BD-25 | 25 GB (25,025,000,000 B) | |
| BD-50 (DL) | 50 GB (50,050,000,000 B) | |
| Custom | user bytes | |

**Splitting algorithm:** first-fit-decreasing bin packing by file size across discs (cheap, good
enough). Files bigger than one disc are reported as "too large for media" and listed, not silently
dropped. (No "keep folders together" option: discs are flat, so packing is always per file.)

**Disc layout on the disc: FLAT.** This is an archive, not an organised copy. Every file goes in the
disc root with **no folders** (so path length can never break the 255-char limit). Source structure
is NOT preserved on the disc; the manifest is what maps a disc name back to its original path.

Disc filename rules, applied in `planner.py` (`make_disc_name()`), in this order:
1. Start from the source file's own name (basename only, no folders).
2. Replace characters illegal on Windows/UDF (`< > : " / \ | ? *` and control chars) with `_`;
   strip trailing dots/spaces; prefix `_` to reserved names (`CON`, `PRN`, `NUL`, `COM1`...).
3. **Truncate to 250 characters total, keeping the extension**: shorten the stem, never cut the
   extension. (If the extension alone is absurdly long, truncate the whole name at 250.)
4. **Collisions** (compared case-insensitively, across the whole disc) are numbered the way Windows
   numbers copies: the first file keeps the plain name (`IMG_0001.jpg`), the next becomes
   `IMG_0001 (2).jpg`, then `IMG_0001 (3).jpg`, and so on. Take the lowest number whose name is
   unused on that disc. The stem is shortened first, if needed, so ` (N).ext` still fits in <= 250.
   Assignment order is deterministic (sort by root priority, relpath) so re-exporting the same plan
   gives the same names. Check collisions *after* truncation, so two long names that truncate to
   the same 250 chars also get numbered.
5. The result is stored in `disc_files.disc_path`; the original source path and original (untruncated)
   name stay in the manifest, so nothing is lost.

Because names are flat and deduped by hash, the same name never needs to appear twice on one disc
unless two *different* files share a basename — which rule 4 handles deterministically.

---

## 7. Export outputs (per disc, in a chosen output folder)

For disc `Archive_2026-10-20_01`:
- `Archive_..._01\` — **staging folder** with the files copied (default) so the user drags it into
  the burn tool. Copy with progress, MB/s, ETA, cancel. **Hash while copying** (one read pass): the
  copy's BLAKE2b must equal the DB hash. A mismatch means the source changed since the scan —
  flag it, delete the bad copy, leave the disc `planned` (not staged), and don't silently ship it;
  a rescan refreshes the row. Re-exporting an interrupted disc resumes: files already in the folder
  with the right hash are kept. Check free space on the output
  drive before starting. The planner reserves a few MB per disc for `MANIFEST.csv`.
- `Archive_..._01_files.txt` — plain list of source paths to burn.
- `Archive_..._01_manifest.csv` — `hash, size, disc_path, original_name, source_path`
  (`original_name` = untruncated, unsanitised name, so renamed/truncated files are traceable).
  Written `utf-8-sig` so Excel shows non-ASCII names correctly.
- `Archive_..._01_skipped_duplicates.csv` — every duplicate NOT burned and which kept file it
  duplicates (so a restore can reconstruct all names).
- `Archive_..._01.sha256`-style checksum file (BLAKE2b list) **also written onto the disc root**
  as `MANIFEST.csv` so the disc is self-verifying later.
- Optional: `.bat` / robocopy script as an alternative to the staging copy.

Writing the export also creates the `discs` + `disc_files` rows with status `staged`. The user
marks a disc `burned` manually after burning (button), which is what makes "skip already burned" kick in.

---

## 8. UI (tabs, navy theme)

1. **Sources** — table of roots (path, label, priority, enabled). Add folder / drive (multi-add),
   remove, reorder. Two-column compact layout.
2. **Scan** — Start / Cancel, "Rescan all", per-root rescan; progress bar, files, MB/s, ETA, current
   file, error count. Status line = `●` dot + text.
3. **Duplicates** — summary tiles: total files, unique hashes, duplicate files, GB reclaimable.
   Table of duplicate groups (hash short form, copies, size, paths); expanding a group shows every
   copy with the kept one marked. Right-click: open containing folder, copy path, "make this the
   kept copy" (writes a per-hash override table `keep_overrides(hash, file_id)` used by the ranking).
4. **Burn Set** — choose **file types** (preset dropdown + mask box, same widgets as FolderSync),
   media, margin, exclusion options → **Build plan**. Shows disc-by-disc
   breakdown (files, GB used, % full), too-large list, totals, and how many duplicates are skipped.
   **Export selected disc / all discs** button with output folder picker.
5. **Discs** — history of discs (label, media, status, date, file count). Buttons: mark burned,
   **Verify disc…** (pick the drive/folder), delete plan (planned/staged only).
6. **Settings** (dialog) — worker count, chunk size, exclusions, safety margin, default media,
   default output folder, hash algorithm (read-only for now).

Must fit 1080p; tables get sortable headers and a type-to-filter box (match other apps).

---

## 9. Verify disc

Pick a mounted disc (or any folder). Read `MANIFEST.csv` from its root, re-hash each listed file on
the disc, compare to the stored hash, report OK / MISSING / MISMATCH counts and list failures. On
success set the disc status to `verified` and stamp `verified_at`. Run in a worker thread with the
same progress/cancel behaviour.

---

## 10. Build phases (do in order)

**Phase 1 — Core + CLI (no GUI)**
- `paths.py`, `db.py` (schema, migrations, view incl. `keep_overrides`), `hasher.py`, `scanner.py`.
- Tiny CLI in `main.py --cli`: `add-root`, `scan`, `dupes`, `plan`.
- Tests: temp dir with known duplicate files -> correct hashes, correct `dup_rank`, rescan skips
  unchanged files, changed file re-hashes, deleted file flagged `missing`, unreadable file lands in
  `scan_errors`, scan cancel leaves a consistent DB.
- *Accept:* scanning two folders with planted duplicates yields the right duplicate groups and a
  rescan hashes zero bytes.

**Phase 2 — Planner + exporter**
- `media.py`, `planner.py` (ranking query, exclusions, already-burned filter, first-fit-decreasing),
  `exporter.py` (staging copy, lists, manifest, skipped-duplicates CSV, disc rows).
- Tests: bin packing never exceeds capacity; every unique hash appears exactly once across discs;
  oversize file reported; manifest round-trips. `make_disc_name()`: 300-char name -> exactly <=250
  with extension intact; three different files named `IMG_0001.jpg` -> `IMG_0001.jpg`, `IMG_0001 (2).jpg`, `IMG_0001 (3).jpg`; a 250-char name that collides -> stem shortened so `(2)` still fits in 250; two long names
  that truncate identically -> distinct names; illegal chars / reserved names / trailing dots fixed;
  case-only collisions (`A.JPG` vs `a.jpg`) separated; all names on a disc unique case-insensitively.
- *Accept:* CLI `plan` + `export` on a test tree produces correct per-disc folders and manifests.

**Phase 3 — GUI shell**
- Navy theme, tabs, Sources + Scan tabs wired to the engine with threaded progress.
- *Accept:* add a drive, scan it, see live MB/s + ETA, cancel works, UI never freezes.

**Phase 4 — Duplicates + Burn Set + Discs tabs**
- Duplicate groups browser with keep-override, plan builder UI, export UI, disc history,
  mark-burned.
- *Accept:* full workflow from the UI: scan -> review dupes -> pick BD-25 -> export -> mark burned
  -> next plan excludes those files.

**Phase 5 — Verify, polish, ship**
- Verify disc, scan-errors viewer, Settings dialog, long-path handling pass, 1080p offscreen check.
- README.md (+ Recent Changes), CHANGELOG.md, icon via IconMaker, bump version, PyInstaller build
  with `.venv` + excludes, deploy to `P:\Apps\AICoded\Burn_List_Creator\`, keep timestamped `.bak`.
- *Accept:* EXE runs standalone from the deploy folder, creates `settings.json` and `burnlist.db`
  next to itself, completes the full workflow on a real folder.

---

## 11. Decisions already made (don't re-ask)

- Keep duplicates in the DB; dedupe only at plan time, via a **view** with `ROW_NUMBER()`.
- BLAKE2b-256 over SHA-256 (faster, in stdlib).
- App never burns and never modifies sources; it stages + lists.
- Config and DB are portable, next to the EXE.
- **Discs are flat** (no folders). Names over 250 chars are truncated keeping the extension; name
  collisions are numbered Windows-style (`name (2).ext`). The manifest maps disc names back to source paths.

## 12. Open questions for the user (defaults chosen if unanswered)

- Default canonical-copy preference: **root priority, then oldest mtime** (changeable).
- Preferred burn tool for the staging folder: assume Windows built-in "Burn to disc" / ImgBurn.
- Want an optional **fast mode** (size pre-filter) on by default? Default: **off**.
