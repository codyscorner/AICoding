# Burn List Creator

Scans one or more folders/drives, hashes every file into a local SQLite database, finds duplicates by
content, and builds a **deduplicated, disc-sized burn list** (DVD / DVD-DL / Blu-ray / BD-DL) so an
archive can be burned with no duplicate files. It never modifies source files and does not burn —
it stages files and writes lists for Windows' burner / ImgBurn.

**Current version: 0.1.0** (Phase 1 of 5: core + CLI; GUI not built yet). Full spec: [PLAN.md](PLAN.md).

## Design in brief
- All copies stay in the database; only the burn list is deduplicated (a view ranks copies per hash;
  lowest root priority, then oldest mtime wins; per-hash overrides supported).
- **Discs are flat** (no folders). File names over 250 characters are truncated (extension kept) and
  name collisions are numbered like Windows copies: `IMG_0001.jpg`, `IMG_0001 (2).jpg`, …
  A manifest maps every disc name back to its source path.
- Incremental: a rescan only re-hashes files whose size or modified time changed.
- Portable: `settings.json` and `burnlist.db` live next to the EXE (project folder in dev).

## Usage (Phase 1, CLI)
```
python main.py --cli add-root "D:\Backups\Image1" --label Master --priority 10
python main.py --cli add-root "E:\OldDrive" --priority 50
python main.py --cli scan
python main.py --cli dupes
python main.py --cli roots
```
Run the tests: `..\.venv\Scripts\python.exe -m pytest -q`

## Build
`build_burnlist.bat` (uses the shared `.venv`, runs the tests, builds, deploys to
`P:\Apps\AICoded\Burn List Creator\`, keeps a timestamped `.bak`). Bump the version first.

## Recent Changes
### v0.1.0 (in progress)
- Phase 1: database, hasher, incremental scanner, CLI, tests, icon. See [CHANGELOG.md](CHANGELOG.md).
