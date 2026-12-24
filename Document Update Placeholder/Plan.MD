# Document Update Placeholder: Plan

## Purpose
Inject saved text snippets into a main body of text at named tags, so one section of a prompt can be swapped quickly (e.g. rotating bedroom scene descriptions inside a single prompt).

## Decisions (2026-10-30)
- Body keeps its `{{tag}}` markers; the rendered result shows in a separate output box.
- Many named tags, each with its own snippet list and active selection.
- Saved snippet library per tag with Next/Prev buttons.

## Stack and rules
- PyQt6, navy theme (TodoList v1.1.0 palette), fits 1920x1080.
- Config and data JSON saved next to the EXE (portable).
- README.md with Recent Changes, CHANGELOG.md, bump version before each build.
- Build with the shared venv using the PyInstaller exclude list. Deploy to `P:\Apps\AICoded\Document Update Placeholder\`.

## Layout
1. **Tags panel (top)**
   - Tag list, plus add/rename/delete tag.
   - For the selected tag: snippet list, snippet editor, Add/Update/Delete, Prev/Next.
2. **Main body box (middle)**
   - Template text containing `{{tag}}` markers.
   - Tags highlighted green when a snippet is active, red when missing or empty.
3. **Output box (bottom)**
   - Rendered result, read-only, with a Copy button.

## Core logic (`renderer.py`, pure and unit-tested)
- `render(body, selections) -> str` replaces `{{tag}}` with the active snippet.
- Unknown or empty tags are left as-is and reported as warnings.
- Tag names: letters, digits, underscore, dash.
- Replacement is a single pass, so snippet text containing `{{...}}` is not re-expanded.

## Persistence
- `data.json`: body text, tags -> {snippets[], active index}.
- Autosave on change; restore on launch.

## Phases
1. Renderer module and tests.
2. Main window with live render, tag highlighting and Copy.
3. Tag and snippet management with Prev/Next.
4. Persistence, icon, README, CHANGELOG, build and deploy.

## Open questions
- Tag syntax: `{{tag}}` assumed. Change if the prompts already use braces.
- Optional later: a "cycle all tags" button for one-click new variations, and a random-pick mode.
