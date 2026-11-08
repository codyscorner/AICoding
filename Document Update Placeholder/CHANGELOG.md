# Changelog

## v1.3.1 - 2026-10-30
- New app icon (emerald braces around a text scroll). Shown on the EXE, the window title bar and the taskbar (own taskbar identity, not grouped under Python).

## v1.3.0 - 2026-10-30
- **Import from Paste...** button: paste an AI reply with several titled scenarios and add them all as named snippets in one go. The dialog opens pre-filled from the clipboard and lists what it found with a checkbox each, so an intro line or closing chatter can be unticked. Numbered titles (`1. Title`, `**2. Title**`, `### 3. Title`, `Option 4: Title`) become the snippet name; the text under each is the snippet. Numbered points inside a scenario's own text are not mistaken for titles. Re-importing the same reply skips snippets already present.
- Parser lives in renderer.py (`parse_scenarios`) with tests.

## v1.2.0 - 2026-10-30
- Snippets can have an optional name (e.g. the title an AI gave a scenario). The name labels the snippet in the list and is NEVER included in the result. Unnamed snippets still show their first line.
- Snippets are now stored as {name, text}. Older data.json files with plain-string snippets load unchanged as unnamed snippets.

## v1.1.0 - 2026-10-30
- Typing {{ in the main body pops up a list of your existing tags (filters as you type; Enter/Tab picks, Esc dismisses).
- Double-click a tag in the Tags list to insert {{tag}} at the cursor in the main body.
- Neither path creates tags; they only use tags made with Add Tag.

## v1.0.1 - 2026-10-30
- Tags are now created ONLY with the Add Tag button. Typing {{tag}} in the body no longer adds tags to the list (typing a tag out letter by letter was filling it with junk like B, Be, Bed).
- Tags in the body with no matching tag in the list stay unreplaced and show red.
- Fresh start now has an empty body and no tags.

## v1.0.0 - 2026-10-30
- First version. `{{tag}}` substitution with a saved snippet list per tag.
- Body keeps its markers; rendered result shown in a separate box with Copy.
- Prev/Next per tag, plus "Next Scene for ALL Tags".
- Tags typed into the body are created automatically; red/green tag highlighting.
- Autosave to `data.json` next to the EXE.
- Renderer unit tests (`test_renderer.py`).
