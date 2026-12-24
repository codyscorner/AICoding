# File Hash Dedupe

A desktop application that finds and removes duplicate files based on content hash (MD5 or BLAKE2b), using a SQLite hash cache.

## Features

- **SQLite Hash Cache**: every file's full path, size, modified time and hash is stored in `FileHashDedupe_hashes.db` next to the EXE; a rescan only hashes files that are new or changed since the last run
- **Duplicates Decided in SQL**: every copy of a hash gets a rank with `ROW_NUMBER() OVER (PARTITION BY hash ORDER BY <keep rule>)` - rank 1 is kept, every rank above 1 is moved or deleted (the same method as Burn List Creator)
- **Fast Parallel Hashing**: Configurable parallel workers for high-speed file hashing
- **Content-Based Detection**: Identifies duplicates by file content, not just filename
- **Two Dedupe Modes**: Move duplicates to a `Dupes` subfolder, or permanently delete them
- **Recursive Scanning**: Option to scan subdirectories (recycle bins and System Volume Information always skipped)
- **File Types**: dedupe only Images, Videos, Data... (presets shared with Burn List Creator / FolderSync / File Copy Move Manager) plus custom masks
- **Maximum File Size**: skip files larger than a set size (default 100 MB) so big model files are never hashed
- **Progress Tracking**: Real-time progress bar and status log
- **Cancellable + Resumable**: cancel at any time (or close / crash); the next run continues from the step it reached

## Usage

1. **Select Source Folder**: Browse to the folder to scan for duplicates
2. **Configure Options**:
   - Check "Search subfolders recursively" if needed
   - Check "Permanently delete duplicates" to skip the Dupes folder and delete directly
3. **Click "Find Duplicates"** to begin processing

### Output — Move Mode (default)

- First occurrence of each unique file stays in place (primary)
- Duplicates are moved to `Source Folder/Dupes/` - **only one copy of each unique content is kept there**; any further copies (including ones matching a file already in Dupes from an earlier run) are deleted
- Review the Dupes folder and delete when satisfied

### Output — Permanent Delete Mode

- First occurrence of each unique file stays in place (primary)
- All duplicates are permanently deleted — **cannot be undone**
- A confirmation dialog is shown before processing begins

### Clean Dupes Folder

- Press **Clean Dupes Folder** to dedupe the `Dupes` folder itself: one copy of each identical file stays, the rest are permanently deleted (you confirm, then review the list)

## Building Executable

```bash
pip install pyinstaller
pyinstaller FileHashDedupe.spec --clean --noconfirm
```

## Version History

### v1.5.2
- **Dupes keeps one copy per hash**: in Move mode only the first duplicate of each content is moved into `Dupes`; extra copies are deleted instead of piling up. The kept original is untouched, so nothing is lost. Applies to Compare mode too
- **No re-reading of Dupes**: a file moved into `Dupes` keeps its cached hash (the database row is re-pointed to the new path instead of being forgotten), so later runs check "does Dupes already have this?" with a database lookup and read no files. Dupes files the cache has never seen (made by older versions) are hashed once - only same-size ones - and cached. The recursive-scan cache prune leaves the `Dupes` rows alone
- **Clean Dupes Folder button**: one click to fix an existing `Dupes` folder - scans every file in it (size limit and file types ignored), shows the review list, then permanently deletes all but one copy of each identical file (read-only flag cleared). Uses the source folder's `Dupes` (the target folder's in compare mode)
- Tests updated + 3 new (36 total)

### v1.5.1
- **Read-only files**: Windows refuses to delete a file with the read-only attribute ("Access is denied", WinError 5) even when nothing has it open - common on copies from CDs / old backup disks. New option "Clear read-only flag" (next to Permanently delete) removes the flag just before each duplicate is deleted; no admin rights needed for files you own. The scan checks the duplicate groups and the review screen says how many of the files to delete are read-only. Moving to Dupes was never affected (a same-drive move is a rename)
- **Resume after cancel / crash**: the run in progress and the step it reached (listing, hashing, review, applying) are kept in the database (schema v3: `listing`, `walk_queue`, `job` tables). Listing is checkpointed every few seconds, hashes every 500 files, and moved/deleted files leave the cache in batches. Find Duplicates on the same folder(s) continues from that step instead of starting over; at launch the app offers Resume / Not Now / Discard
- **Safety when applying**: a duplicate is only moved/deleted if its size and modified time still match the scan and its kept copy still exists; otherwise it is skipped and logged
- 10 new tests (33 total)

### v1.5.0
- New File Types box: tick Images / Videos / Audio / Documents / Data / Archives / Code (the same presets as Burn List Creator, FolderSync and File Copy Move Manager, in `filetypes.py`) and/or type extra masks (`*.psd, blend`). Only those types are hashed and deduped - AI model files and anything else unticked are ignored. Nothing ticked = every type, as before
- The type filter is a SQL function (`type_ok(path)`) in the same queries as the size limit, so switching types never throws away cached hashes
- "Which files need hashing" query rewritten with two narrow temp tables: ~16 s -> ~2 s on a million-file drive
- Status log reports how many files were ignored for type and for size

### v1.4.2
- Recycle bins (`$RECYCLE.BIN`, `RECYCLER`) and `System Volume Information` are never scanned; rows already in the hash cache from those folders are removed when the database opens (schema v2)
- New option "Skip files larger than ___ MB" (on, 100 MB by default): bigger files (models, .safetensors, disk images) are not hashed and never moved or deleted. The limit is applied in the SQL queries, so those files stay listed and any cached hashes for them are kept for when the limit is raised
- Status log reports how many files were ignored for size

### v1.4.1
- Options rows no longer overlap or clip at 125-150% Windows display scaling: the window's minimum height now comes from its layout instead of a hard-coded 760 px, so it can't be shrunk below what the controls need
- More space between Options rows (16 px) and a taller Clear Cache button

### v1.4.0
- Scan rewritten on SQLite (`hash_db.py`): pass 1 lists every file (one row per full path), the size pre-filter runs as a SQL query, pass 2 hashes only candidates without a cached hash, and duplicates are picked with `ROW_NUMBER()` - rank 1 kept, rank > 1 removed
- Hash cache persists between runs, per algorithm (MD5 and BLAKE2b cached separately); a file whose size or modified time changed is re-hashed; moved/deleted duplicates and files that vanished are dropped from the cache
- Cancelling mid-hash keeps every hash finished so far - the next scan picks up where it stopped
- Changing the keep rule in the review screen is a single SQL re-rank
- Compare mode refuses overlapping folders (target inside reference or the other way round), which used to make every target file match itself
- Options box: new "Hash cache" line (cached hashes / files) with a Clear Cache button
- Review screen: compare mode now shows the kept reference (A) file at the top of each group; groups are listed largest files first; dialog is larger and builds faster on big result sets
- Long paths (> 260 chars) handled for hashing, moving and deleting
- First test suite: `tests/test_hasher.py` (16 tests)

### v1.3.1
- Options box spaced out: rows no longer get squeezed together when the window is short — the box keeps its natural height and the Status log shrinks instead
- Hash algorithm / Keep dropdowns are now styled (they were collapsing to thin bars), and the workers spinbox is taller and wider
- Window minimum height raised to 760 px (still fits a 1080p screen)

### v1.3.0
- Preview/review screen before any move or delete — shows every duplicate group with the chosen primary highlighted; keep rule (First alphabetical / Oldest / Newest / Shortest path) can be changed live in the dialog to recompute the survivor without re-hashing
- Size pre-filter pass — files are only hashed if another file shares their exact size, skipping the hash for files that can't possibly have a duplicate (big speed win on large folders)
- Hash algorithm choice: MD5 (default) or BLAKE2b, both stdlib — no new dependency
- CSV report option — writes `dedupe_report_<timestamp>.csv` (group hash, role, path, size, action) alongside the run
- Compare two folders mode — dedupe Folder B against Folder A without ever touching A; matches are found by content hash and only removed from B

### v1.2.0
- Added permanent delete mode — skip Dupes folder and delete duplicates directly
- Fixed UI freeze when processing large duplicate sets (throttled status logging + capped message queue drain per tick)

### v1.1.0
- Configurable hashing worker count
- Config persistence across sessions

### v1.0.0
- Initial release

## Future Enhancements

- [x] Preview/review screen before delete — pick which copy survives (keep oldest/newest/shortest path rules)
- [x] Size pre-filter pass (only hash same-size files — big speed win)
- [x] BLAKE2b option, faster than MD5 (stdlib, no added dependency — chosen instead of xxHash/BLAKE3 to avoid new packages)
- [x] CSV report of duplicate groups
- [x] Compare two folders mode (dedupe B against A without touching A)
