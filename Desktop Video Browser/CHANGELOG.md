# Changelog — Desktop Video Browser

## [1.4.3] — 2026-12-20

### Changed
- **The folder tree scrolls sideways to the folder you pick, like Explorer.** Clicking a folder, arrowing to one with the keyboard, or opening a folder from the file list now scrolls the tree left or right so that folder's arrow, icon and name are in view (it starts one indent from the left edge). A folder that already fits on screen doesn't move the view.

## [1.4.2] — 2026-12-20

### Changed
- **The folder tree scrolls sideways, like the Windows Explorer tree.** Deep folders used to be squeezed to the panel width and cut off with "..." (e.g. "ComfyUI_windows_porta..."). Now the tree is as wide as its widest open folder name, and a horizontal scroll bar appears at the bottom whenever that is wider than the panel. Scrolling is smooth (per pixel), not a column at a time.

## [1.4.1] — 2026-12-18

### Changed
- **Scroll bars are easy to see now.** They used to be a mid-gray handle on an almost identical gray track, so they nearly disappeared against the file list. The handle is now the app's blue accent (lighter on hover, full blue while dragging) on a near-black track with a thin border, and the bar is a little wider (14 px instead of 10). Applies to every scroll bar: file list, folder tree and the Info pane.

## [1.4.0] — 2026-12-18

### Added
- **Info pane: the prompt, workflow settings and properties of the selected video.** A fourth pane on the right of the player, shown or hidden with the new **ⓘ Info** button in the player toolbar or the **I** key (remembered across restarts, as are the selected tab and the pane widths). Four tabs:
  - **Prompt**: the prompt exactly as written, plus the negative prompt, under a one-line summary (seed, steps, CFG, sampler, frames @ fps, LoRA count). Videos from other tools (clipfly and the like) show their Title / Comment / Description text instead. **Copy Prompt** copies the positive prompt(s).
  - **Settings**: the ComfyUI workflow broken down: video (size, length, frame rate, format, CRF), each sampler (seed, steps, CFG, sampler, scheduler, denoise), models (diffusion model, text encoder, VAE), LoRAs with strength, model sampling shift, input images, and a collapsed "Other node settings" group listing every remaining node input.
  - **Properties**: file (name, folder, size, modified, created), video (container, duration, resolution and aspect ratio, codec, frame rate, approximate frame count, bitrate, HDR), audio (codec, bitrate) and every text tag in the file.
  - **Raw**: every tag plus the full ComfyUI JSON, pretty-printed. **Copy All**, and **Save Workflow...** writes the workflow to a .json file you can drop into ComfyUI (the UI-format workflow when the video has one, otherwise the API-format prompt).
  - Right-click any Settings/Properties row for Copy Value / Copy Setting and Value; hover a row for its full value.
- Finds ComfyUI metadata however it was saved: the MP4 comment tag written by VHS Video Combine and Video Creator, the separate `prompt` / `workflow` keys written by ComfyUI's own Save Video node, and (by a byte scan) MKV/WebM and other containers.
- Parsing reuses the ComfyUI Metadata Viewer's parser (copied into `core/comfy_metadata.py`), so link-following, math-expression frame counts and the "other settings" catch-all behave the same in both apps.

### Notes
- MP4/MOV tags are read from the `moov` box only (a few KB, even when it sits at the end of a large file), on a background thread, so arrowing through a folder stays smooth. Technical details come from the player itself, which already has the file open.

## [1.3.4] — 2026-11-25

### Changed
- **Much faster startup: the app is now a one-folder build.** `VideoBrowser.exe` is small and loads its runtime files from the `_internal` folder beside it, instead of unpacking about 642 MB to the Temp folder at every launch. In testing with v1.3.3 the window appeared in about 0.6 s (one-file build: 7.2 s). `settings.json` stays next to the EXE.
- **Icon-only buttons now have a short text label.** Buttons that showed only a symbol (↻, …, 🎲, 🗑 and so on) now read e.g. "↻ Refresh" or "Browse" in regular-weight, regular-size text; their fixed widths were dropped so they size to their label. Covers: the player's ▶ Play / ⏸ Pause, ■ Stop and ⛶ Full screen.

## [1.3.3] — 2026-10-17

### Added
- Right-click a folder in the tree for "Open in Explorer" (opens that folder in a Windows Explorer window, e.g. to copy its files to a thumb drive) and "Copy Folder Path". Acts on the folder under the cursor without changing the current selection or reloading the file list.

## [1.3.2] — 2026-10-17

### Fixed
- "Open Folder..." now opens its dialog in the folder highlighted in the tree view. It previously passed no start directory, so Windows fell back to the process's working directory — in the built EXE, the EXE's own folder. Falls back to the currently loaded folder if nothing is highlighted.

## [1.3.1] — 2026-09-07

### Added
- "Delete" added to the file list's right-click context menu. Prompts with a confirmation dialog ("This action cannot be undone") before removing the file from disk. If the file being deleted is the one currently loaded in the player, the player releases it first so Windows doesn't block the delete with a file-lock error.

## [1.3.0] — 2026-09-07

### Added
- Sort dropdown above the file list: Name (A-Z/Z-A), Date Modified (Newest/Oldest), Size (Largest/Smallest). Selected sort mode persists across restarts.
- Click the folder path label at the bottom of the file list to copy the current folder path to the clipboard (brief "Copied!" confirmation); right-click it for a "Copy Folder Path" menu item too.
- Right-click a file in the list for a context menu: Copy Full Path, Copy File Name, Show in Explorer (selects the file in a Windows Explorer window).

## [1.2.0] — 2026-09-05

### Added
- Explorer-style folder tree navigation pane (`ui/folder_tree_panel.py`) on the left side of the window, backed by `QFileSystemModel`/`QTreeView`. Shows every drive, expands/collapses like Windows Explorer, and supports native arrow-key navigation between sibling and parent folders.
- Folder tree stays in sync with the file list and the "Open Folder..." button/drag-and-drop: selecting a folder in the tree loads it into the file list, and opening a folder any other way expands and highlights it in the tree. The last-opened folder is restored and highlighted in the tree on startup.

### Changed
- Flattened project layout: moved app.py, version.py, settings.json, core/, ui/, assets/, and the PyInstaller spec out of the nested `video_browser/` subfolder into the project root, matching the layout of every other project in the repo. Removed the now-empty `video_browser/` folder.
- Fixed icon-path lookups in app.py and ui/main_window.py that assumed the old nesting depth.
- Window default size increased to 1450×750 to fit the new three-pane layout (tree / file list / player).

### Fixed
- Settings persistence, the window icon, and the dark theme stylesheet were all resolved via `__file__`, which points into PyInstaller's temporary extraction folder in the built EXE rather than the EXE's real folder — so `settings.json` was never actually saved anywhere permanent, and the icon/stylesheet loads were silently failing. Added `core/paths.py` with `get_app_dir()` (EXE's own folder, for persistent settings) and `resource_path()` (bundled read-only resources), and bundled `app_icon.ico`/`ui/dark_theme.qss` as PyInstaller data files so they're actually included in the build.
- The folder tree could silently overwrite the remembered last-opened folder on startup: `QFileSystemModel`/`QTreeView` sometimes set their own "current" row (e.g. the drive the app happens to be running from) once the drive list finishes populating, and the tree was treating that the same as a real user click. It now only reports a folder change on an actual mouse click or arrow-key press, not on Qt's own internal selection changes.
- The EXE's own icon (`assets/icons/app.ico`) was a 19-byte placeholder stub, not a real icon — PyInstaller's icon conversion failed on it. Replaced with a real copy of the working `app_icon.ico`.
- Added the standard ML-package exclude list to the PyInstaller build (spec and `build_exe.bat`) so packages from the shared venv (torch, pandas, etc.) never leak into this app's EXE.

## [1.1.0] — 2026-06-21

### Added
- Seek/progress slider with scrub support (click or drag to jump to any position)
- Volume slider in the toolbar (0–100%)
- Keyboard shortcuts: Left/Right arrows to seek ±10s, M to mute/unmute
- More supported formats: .webm, .wmv, .flv, .m4v, .ts
- Full dark theme (replaced placeholder QSS with complete widget coverage)
- .gitignore to exclude build/dist artifacts and __pycache__

---

## [1.0.0] — 2026-06-10

### Added
- Initial release
- Split-pane layout: file list (left) + embedded video player (right)
- Play / Pause / Stop / Fullscreen controls
- Drag-and-drop folder loading
- Settings persistence (last folder, window geometry)
- Dark gray theme
- PyInstaller EXE build script
