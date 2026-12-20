# Desktop Video Browser

A Windows desktop application for browsing and playing video files, built with Python and PySide6.

## Overview

Split-pane interface: a file list panel on the left shows video files from a selected folder, and an embedded video player on the right lets you preview them instantly. Features a dark gray theme throughout.

## Features

- Explorer-style folder tree for navigating drives and folders, alongside the file list
- Browse video files in any folder
- Sort file list by name, date modified, or size (ascending/descending), remembered across restarts
- Click to play — video loads immediately in the right panel
- Info pane (ⓘ Info button or I key): the video's prompt, ComfyUI workflow settings (seed, steps, sampler, models, LoRAs), file and stream properties, and the raw metadata; copy the prompt or save the workflow as .json
- Play / Pause / Stop controls
- Drag-and-drop folder loading
- Click the folder path label to copy it; right-click a file for Copy Full Path / Copy File Name / Show in Explorer / Delete (with confirmation)
- Dark gray theme with blue accents
- Settings persistence (last folder, window geometry, pane widths, Info pane on/off and tab)
- Packaged as a portable Windows app folder (small EXE plus `_internal`)

## Tech Stack

- Python 3.10+
- PySide6 (Qt for Python)
- QtMultimedia for video playback
- PyInstaller for EXE packaging

## Requirements

```
Python 3.10+
PySide6
```

```bash
pip install PySide6
```

## Usage

```bash
python app.py
```

## Build EXE

From this folder, using the shared repo venv:

```bash
..\.venv\Scripts\python.exe -m PyInstaller VideoBrowser.spec --clean --noconfirm
```

The result is the folder `dist\VideoBrowser\`:

```
VideoBrowser.exe    small launcher plus the app's Python code
_internal\          Python, Qt and other runtime files
```

To install or update, close the app, then copy **both** the EXE and `_internal` to the install folder. Do not mix an EXE and an `_internal` from different builds. `settings.json` lives next to the EXE and is left alone.

## Recent Changes

- **1.4.3**: clicking a folder in the tree scrolls sideways to show it, like Explorer.
- **1.4.2**: the folder tree scrolls sideways (like the Explorer tree) so deep folder names are never cut off.
- **1.4.1**: scroll bars are now blue on a dark track, so they stand out.
- **1.4.0**: Info pane with the prompt, workflow settings, properties and raw metadata of the selected video.
- **1.3.4**: one-folder build for much faster startup; icon-only buttons have text labels. See [CHANGELOG.md](CHANGELOG.md).

## Roadmap

Ideas not yet built:

- Thumbnail previews in the file list
- Light theme toggle
- Multi-folder watch list
- Tagging system with a small SQLite index
- Video trimming or frame capture
- AI-powered video tagging / automatic scene detection

## Project Status

In development.
