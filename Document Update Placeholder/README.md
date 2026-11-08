# Document Update Placeholder

Inject saved text snippets into a main body of text at `{{tag}}` markers, so one section of a prompt can be swapped quickly (for example rotating bedroom scene descriptions inside a single prompt).

## How it works
1. Type your main body and put `{{tag}}` where text should be injected, e.g. `A cosy {{scene}}, lit by {{lighting}}.`
2. Create each tag with the **Add Tag** button (typing in the body never creates tags).
3. To place a tag in the body: type `{{` and pick from the pop-up list, or put the cursor where you want it and double-click the tag in the Tags list.
4. Select a tag and add snippets (scene descriptions). Give each an optional **name** (e.g. `Luxury Modern Winter Retreat`) to find it quickly in the list; the name is never included in the result. Edit the text on the right. Or copy an AI reply that has several titled scenarios and click **Import from Paste...** to add them all at once, titles as names.
5. The **Result** box updates live. **Copy Result** puts it on the clipboard.
6. **Prev / Next** steps one tag through its snippets. **Next Scene for ALL Tags** advances every tag at once (wraps around).

The body always keeps its `{{tag}}` markers; the result is shown separately, so you can swap as often as you like.

## Details
- Tag names: letters, digits, underscore, dash. Spaces inside the braces are allowed (`{{ scene }}`).
- Tags with no snippet stay as `{{tag}}` in the result and show red in the body; filled tags show green.
- Snippet text is inserted as-is and never re-expanded, even if it contains `{{...}}`.
- Everything saves automatically to `data.json` next to the EXE (portable, no %APPDATA%).

## Run / test / build
- Run: double-click `run.bat` (or `python main.py`)
- Tests: `python -m unittest` (renderer logic)
- Build + deploy: `build_document_update_placeholder.bat`

## Recent Changes
- **v1.3.0** - Import from Paste: split a pasted AI reply into named snippets.
- **v1.2.0** - Optional snippet names (list label only, not injected).
- **v1.1.0** - Tag pop-up when typing `{{`; double-click a tag to insert it at the cursor.
- **v1.0.1** - Tags are created only via Add Tag; typing in the body no longer adds tags to the list.
- **v1.0.0** - First version: tags, snippet library with Prev/Next, live render, copy, next-for-all, autosave.
