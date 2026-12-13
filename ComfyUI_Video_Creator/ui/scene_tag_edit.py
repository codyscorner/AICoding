"""Prompt editor whose right-click menu can drop a ``{{tag}}`` marker in.

The standard Undo / Cut / Copy / Paste menu gets a **🎬 Scenes** submenu that
lists every tag in the scene library. Picking one replaces the selection (or
inserts at the caret) with ``{{tag}}``. When text was selected it is not thrown
away: it is saved as a scene of that tag (unless the tag already has one with
the same text) and made the current scene, so the prompt still sends exactly
what it did before — only now through the marker. **＋ New tag…** asks for a
name, creates the tag and does the same.
"""

from __future__ import annotations

from PyQt6.QtGui import QContextMenuEvent
from PyQt6.QtWidgets import QInputDialog, QMessageBox, QTextEdit

PARAGRAPH_SEP = " "            # what selectedText() uses for a newline


class SceneTagEdit(QTextEdit):
    def __init__(self, scenes=None, parent=None):
        super().__init__(parent)
        self.scenes = scenes          # a scenes.SceneLibrary, or None for a plain editor
        self.setAcceptRichText(False)

    # ------------------------------------------------------------ menu
    def contextMenuEvent(self, event: QContextMenuEvent) -> None:
        menu = self.createStandardContextMenu(event.pos())
        if self.scenes is not None:
            menu.addSeparator()
            self._add_scene_menu(menu)
        menu.exec(event.globalPos())

    def selected_text(self) -> str:
        return self.textCursor().selectedText().replace(PARAGRAPH_SEP, "\n").strip()

    def _add_scene_menu(self, menu) -> None:
        lib = self.scenes
        sel = self.selected_text()
        sub = menu.addMenu("🎬 Replace selection with scene tag" if sel else "🎬 Insert scene tag")
        if sel:
            hint = sub.addAction("The selected text is kept as a scene of the tag you pick")
            hint.setEnabled(False)
            sub.addSeparator()
        tags = lib.tags()
        for tag in tags:
            n = len(lib.snippets(tag))
            act = sub.addAction(f"{{{{{tag}}}}}    ({n} scene{'s' if n != 1 else ''})")
            act.triggered.connect(lambda _c, t=tag: self.insert_tag(t))
        if tags:
            sub.addSeparator()
        new = sub.addAction("＋ New tag…" + ("  (selected text becomes its first scene)" if sel else ""))
        new.triggered.connect(self.new_tag)

    # --------------------------------------------------------- actions
    def insert_tag(self, tag: str) -> None:
        """Replace the selection (or insert at the caret) with ``{{tag}}``,
        saving any selected text as a scene of that tag first."""
        lib = self.scenes
        if lib is None or not lib.has(tag):
            return
        sel = self.selected_text()
        if sel:
            idx = next((i for i, s in enumerate(lib.snippets(tag)) if s["text"].strip() == sel), -1)
            if idx < 0:
                lib.add_snippet(tag, "", sel)
                idx = len(lib.snippets(tag)) - 1
            lib.set_current(tag, idx)
        self.textCursor().insertText(f"{{{{{tag}}}}}")       # insertText replaces a selection
        self.setFocus()

    def new_tag(self) -> None:
        lib = self.scenes
        if lib is None:
            return
        name, ok = QInputDialog.getText(self, "New scene tag", "Tag name (letters, digits, _ or -):")
        if not ok:
            return
        name = name.strip()
        if not lib.add_tag(name):
            QMessageBox.information(self, "New scene tag", "That name is invalid or already exists.")
            return
        self.insert_tag(name)
