# Burn List Creator

Scans one or more folders/drives, hashes every file into a local SQLite database, finds duplicates by
content, and builds a **deduplicated, disc-sized burn list** (DVD / DVD-DL / Blu-ray / BD-DL) so an
archive can be burned with no duplicate files. It never modifies source files and does not burn —
it stages files and writes lists for Windows' burner / ImgBurn.

**Current version: 1.0.3** — all five build phases done (scan, dedupe, plan, export, verify, settings). Full spec: [PLAN.md](PLAN.md).

## Design in brief
- All copies stay in the database; only the burn list is deduplicated (a view ranks copies per hash;
  lowest root priority, then oldest mtime wins; per-hash overrides supported).
- **Discs are flat** (no folders). File names over 250 characters are truncated (extension kept) and
  name collisions are numbered like Windows copies: `IMG_0001.jpg`, `IMG_0001 (2).jpg`, …
  A manifest maps every disc name back to its source path.
- Two-pass scan: pass 1 lists every file path into the database, pass 2 hashes the rows still
  waiting, one at a time. A cancelled scan resumes where it stopped, and a rescan only re-hashes
  files whose size or modified time changed.
- File-type masks (Images, Videos, Documents, ... or `*.psd, mp4`) let one scan feed separate
  Video / Picture / Document disc sets.
- Portable: `settings.json` and `burnlist.db` live next to the EXE (project folder in dev).

## Usage (GUI)
`python main.py` opens the app (dark charcoal theme). **Sources:** add folders/drives and set their
priority (lowest number = the copy that gets burned). **Scan:** pick a file-type mask (or a preset like
Videos/Images) and press Start Scan; progress, MB/s and time left are live, Cancel is safe and the next
scan resumes. **Duplicates:** see each group of identical files and right-click to choose which copy is kept.
**Burn Set:** pick file types (e.g. Videos), disc size and an output folder, press Build Plan, then Export;
each disc becomes a flat staging folder + `MANIFEST.csv` you burn with Windows or ImgBurn. **Discs:** mark a
disc burned afterwards so the next plan skips its files; build separate Video / Image / Document sets.
**Verify Disc…** re-reads a burned disc (or the staging folder) against its `MANIFEST.csv`; a clean check of a
burned disc marks it *verified*. **Settings…** (top right) holds hash workers, ignore patterns, size filters,
disc/margin/output defaults and the file-type presets.

## Usage (CLI)
```
python main.py --cli add-root "D:\Backups\Image1" --label Master --priority 10
python main.py --cli add-root "E:\OldDrive" --priority 50
python main.py --cli scan
python main.py --cli dupes
python main.py --cli roots
```
Separate discs by file type (presets like FolderSync: Images, Videos, Documents, Audio, ...; or masks `*.psd, mp4`):
```
python main.py --cli scan --only "Videos, Images"        # only list/hash these types (optional)
python main.py --cli plan --only Videos --media BD-25 --save
python main.py --cli export --out D:\Staging             # copies flat disc folders + manifests
python main.py --cli mark-burned 1                        # after burning; later plans skip those files
python main.py --cli discs
```
Run the tests: `..\.venv\Scripts\python.exe -m pytest -q`

## Build
`build_burnlist.bat` (uses the shared `.venv`, runs the tests, builds a one-folder app, deploys
`BurnListCreator.exe` + `_internal\` to `P:\Apps\AICoded\Burn List Creator\`, keeps timestamped backups of both).
Bump the version first.

## Recent Changes
### v1.0.3
- Fixed the generic taskbar icon (the EXE no longer sets an explicit AppUserModelID; it uses its embedded icon).
- One-folder build (`BurnListCreator.exe` + `_internal\`) for a much faster start.

### v1.0.2
- Scan tab **Results** section: files scanned, duplicates left off, already on discs, **eligible to burn** (count + size
  after deduping), estimated disc counts per media, and a by-file-type table. Refreshes automatically.

### v1.0.1
- First release: full GUI (Sources, Scan, Duplicates, Burn Set, Discs; charcoal theme), two-pass scanner, file-type
  masks, planner, exporter, **verify disc**, **settings dialog**, long-path support, CLI, 66 tests, icon, EXE build.
  Tested on a real 14.8 GB / 11,441-file picture folder (found + fixed a junk-timestamp crash). See [CHANGELOG.md](CHANGELOG.md).
