# Changelog

## v0.1.0 (in progress)
- **Phase 1 — core + CLI:** SQLite database (`roots`, `files`, `scans`, `scan_errors`, `discs`, `disc_files`,
  `keep_overrides`, `file_ranked` view), BLAKE2b-256 hasher, incremental threaded scanner (skips unchanged
  files by size+mtime, flags vanished files `missing`, never marks an offline root's files missing, logs
  unreadable files to `scan_errors`, cancel leaves the DB consistent), headless CLI
  (`main.py --cli add-root|roots|scan|dupes`), 10 pytest tests.
- Nested scan roots are refused (a file would look like a duplicate of itself).
- Plan decisions: discs are **flat** (no folders), names > 250 chars truncated keeping the extension,
  collisions numbered Windows-style (`name (2).ext`).
- App icon generated with IconMaker (ember flame on a disc).
