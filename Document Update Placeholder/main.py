"""Document Update Placeholder - inject saved text snippets into a body at {{tag}} spots."""
import json
import os
import sys

import re

from PyQt6.QtCore import QStringListModel, Qt
from PyQt6.QtGui import QColor, QIcon, QFont, QSyntaxHighlighter, QTextCharFormat
from PyQt6.QtWidgets import (
    QApplication, QCompleter, QDialog, QLineEdit, QHBoxLayout, QInputDialog, QLabel, QListWidget,
    QListWidgetItem, QMainWindow, QMessageBox, QPlainTextEdit, QPushButton, QSplitter, QVBoxLayout, QWidget,
)

from renderer import TAG_RE, find_tags, parse_scenarios, render

VERSION = "1.3.1"
APP_NAME = "Document Update Placeholder"

COLORS = {
    "bg": "#0a1428", "bg_mid": "#0e1d38", "card": "#132a4d", "fg": "#e3ecff",
    "fg_dim": "#8ea3c8", "accent": "#2f6fed", "accent_hi": "#4d88ff",
    "accent2": "#7fb3ff", "ok": "#2ecc71", "danger": "#ff8a80",
    "border": "#2a5298", "line": "#1d3a6b",
}

STYLESHEET = f"""
QMainWindow, QWidget {{ background-color: {COLORS['bg']}; color: {COLORS['fg']};
    font-family: "Segoe UI"; font-size: 10pt; }}
QLabel {{ background: transparent; }}
QLabel#header {{ color: {COLORS['accent2']}; font-weight: bold; font-size: 11pt; }}
QLabel#status {{ color: {COLORS['fg_dim']}; }}
QPlainTextEdit, QListWidget {{ background-color: {COLORS['bg_mid']}; border: 1px solid {COLORS['line']};
    border-radius: 4px; padding: 4px; selection-background-color: {COLORS['accent']}; }}
QListWidget::item {{ padding: 4px; }}
QListWidget::item:selected {{ background-color: {COLORS['accent']}; color: white; }}
QPushButton {{ background-color: {COLORS['card']}; border: 1px solid {COLORS['border']};
    border-radius: 4px; padding: 5px 12px; }}
QPushButton:hover {{ background-color: {COLORS['accent']}; }}
QPushButton:disabled {{ color: {COLORS['fg_dim']}; border-color: {COLORS['line']}; }}
QSplitter::handle {{ background-color: {COLORS['line']}; }}
"""


def app_dir() -> str:
    """Folder holding the EXE (or this script) - settings live here, not in %APPDATA%."""
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.abspath(__file__))


DATA_FILE = os.path.join(app_dir(), "data.json")

DEFAULT_BODY = ""


class TagHighlighter(QSyntaxHighlighter):
    """Colours {{tag}} markers green when they have a snippet, red when they don't."""

    def __init__(self, doc):
        super().__init__(doc)
        self.filled: set[str] = set()

    def highlightBlock(self, text):
        for m in TAG_RE.finditer(text):
            fmt = QTextCharFormat()
            fmt.setForeground(QColor(COLORS["ok"] if m.group(1) in self.filled else COLORS["danger"]))
            fmt.setFontWeight(QFont.Weight.Bold)
            self.setFormat(m.start(), m.end() - m.start(), fmt)


def norm_snippet(s) -> dict:
    """Accept a plain string (older data.json) or a {name, text} dict."""
    if isinstance(s, dict):
        return {"name": str(s.get("name", "")), "text": str(s.get("text", ""))}
    return {"name": "", "text": str(s)}


def snip_label(i: int, s: dict) -> str:
    """List label: the snippet's name if it has one, else the first line of its text."""
    label = s["name"].strip()
    if not label:
        label = s["text"].strip().splitlines()[0] if s["text"].strip() else "(empty)"
    return f"{i + 1}. {label[:70]}"


OPEN_TAG_RE =re.compile(r"\{\{([A-Za-z0-9_-]*)$")   # an unfinished "{{par" right before the cursor


class BodyEdit(QPlainTextEdit):
    """Body editor: typing '{{' pops up the existing tags; insert_tag() drops one at the cursor.

    It never creates tags - it only offers the ones made with the Add Tag button.
    """

    def __init__(self):
        super().__init__()
        self._names: list[str] = []
        self._model = QStringListModel(self)
        self._completer = QCompleter(self._model, self)
        self._completer.setWidget(self)
        self._completer.setCompletionMode(QCompleter.CompletionMode.PopupCompletion)
        self._completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self._completer.activated.connect(self._complete_with)

    def set_tag_names(self, names: list[str]):
        if names != self._names:         # don't reset the model (and popup) on every keystroke
            self._names = list(names)
            self._model.setStringList(self._names)

    def insert_tag(self, name: str):
        """Insert {{name}} at the cursor (replacing any selection) and return focus to the body."""
        self.textCursor().insertText("{{" + name + "}}")
        self.setFocus()

    def _open_prefix(self):
        cur = self.textCursor()
        before = cur.block().text()[:cur.positionInBlock()]
        return OPEN_TAG_RE.search(before)

    def _complete_with(self, name: str):
        m = self._open_prefix()
        cur = self.textCursor()
        if m:
            cur.movePosition(cur.MoveOperation.Left, cur.MoveMode.KeepAnchor, len(m.group(0)))
        cur.insertText("{{" + name + "}}")
        self.setTextCursor(cur)

    def keyPressEvent(self, e):
        popup = self._completer.popup()
        if popup.isVisible() and e.key() in (
                Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Tab, Qt.Key.Key_Escape, Qt.Key.Key_Backtab):
            e.ignore()                   # the completer handles pick / dismiss
            return
        super().keyPressEvent(e)
        if not (e.text() or e.key() in (Qt.Key.Key_Backspace, Qt.Key.Key_Delete)):
            return                       # bare modifier / arrow keys: leave the popup alone
        m = self._open_prefix()
        if not (m and self._names):
            popup.hide()
            return
        self._completer.setCompletionPrefix(m.group(1))
        if self._completer.completionCount() == 0:
            popup.hide()
            return
        popup.setCurrentIndex(self._completer.completionModel().index(0, 0))
        rect = self.cursorRect()
        rect.setWidth(popup.sizeHintForColumn(0) + popup.verticalScrollBar().sizeHint().width() + 20)
        self._completer.complete(rect)


class ImportDialog(QDialog):
    """Paste an AI reply; see the snippets it contains; untick any you don't want."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Import snippets from pasted text")
        self.resize(900, 700)
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel("Paste the AI reply below. Numbered titles (1. Title, **2. Title**, "
                             "Option 3: Title) become snippet names; the text under each is the snippet."))
        self.paste = QPlainTextEdit()
        self.paste.setPlaceholderText("Paste here...")
        self.paste.textChanged.connect(self._reparse)
        lay.addWidget(self.paste, 3)
        self.count = QLabel("")
        self.count.setObjectName("status")
        lay.addWidget(self.count)
        self.found = QListWidget()
        lay.addWidget(self.found, 2)
        row = QHBoxLayout()
        row.addStretch()
        self.ok = QPushButton("Import")
        self.ok.clicked.connect(self.accept)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        row.addWidget(self.ok)
        row.addWidget(cancel)
        lay.addLayout(row)
        self.found.itemChanged.connect(self._update_count)
        self._snips: list[dict] = []
        clip = QApplication.clipboard().text()
        if clip.strip():                       # the usual flow: copy the AI reply, open this
            self.paste.setPlainText(clip)
        else:
            self._reparse()

    def _reparse(self):
        self._snips = parse_scenarios(self.paste.toPlainText())
        self.found.blockSignals(True)
        self.found.clear()
        for s in self._snips:
            first = " ".join(s["text"].split())[:80]
            it = QListWidgetItem(f"{s['name'] or '(no name)'}  -  {first}")
            it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            it.setCheckState(Qt.CheckState.Checked)
            self.found.addItem(it)
        self.found.blockSignals(False)
        self._update_count()

    def _update_count(self):
        n = len(self.selected())
        self.count.setText(f"{n} of {len(self._snips)} snippet(s) will be imported.")
        self.ok.setEnabled(n > 0)

    def selected(self) -> list[dict]:
        return [s for i, s in enumerate(self._snips)
                if self.found.item(i).checkState() == Qt.CheckState.Checked]


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"{APP_NAME} v{VERSION}")
        self.resize(1200, 860)
        self.tags: dict[str, dict] = {}   # name -> {"snippets": [str], "active": int}
        self._loading = False
        self._build_ui()
        self._load()
        self._refresh_all()

    # ---------- UI ----------
    def _build_ui(self):
        root = QWidget()
        self.setCentralWidget(root)
        outer = QVBoxLayout(root)

        split = QSplitter(Qt.Orientation.Vertical)
        outer.addWidget(split, 1)

        # Top: tag list + snippet editor
        top = QWidget()
        tl = QHBoxLayout(top)
        tl.setContentsMargins(0, 0, 0, 0)

        left = QVBoxLayout()
        left.addWidget(self._header("Tags (double-click = insert in body)"))
        self.tag_list = QListWidget()
        self.tag_list.setToolTip("Double-click a tag to insert {{tag}} at the cursor in the main body")
        self.tag_list.currentRowChanged.connect(self._on_tag_selected)
        self.tag_list.itemDoubleClicked.connect(
            lambda it: self.body.insert_tag(it.data(Qt.ItemDataRole.UserRole)))
        left.addWidget(self.tag_list, 1)
        row = QHBoxLayout()
        self.btn_add_tag = QPushButton("Add Tag")
        self.btn_add_tag.clicked.connect(self._add_tag)
        self.btn_del_tag = QPushButton("Delete Tag")
        self.btn_del_tag.clicked.connect(self._delete_tag)
        row.addWidget(self.btn_add_tag)
        row.addWidget(self.btn_del_tag)
        left.addLayout(row)
        self.btn_advance_all = QPushButton("Next Scene for ALL Tags")
        self.btn_advance_all.clicked.connect(self._advance_all)
        left.addWidget(self.btn_advance_all)
        tl.addLayout(left, 1)

        mid = QVBoxLayout()
        mid.addWidget(self._header("Snippets for selected tag"))
        self.snip_list = QListWidget()
        self.snip_list.currentRowChanged.connect(self._on_snippet_selected)
        mid.addWidget(self.snip_list, 1)
        row = QHBoxLayout()
        self.btn_prev = QPushButton("◀ Prev")
        self.btn_prev.clicked.connect(lambda: self._step(-1))
        self.btn_next = QPushButton("Next ▶")
        self.btn_next.clicked.connect(lambda: self._step(1))
        self.btn_new_snip = QPushButton("New Snippet")
        self.btn_new_snip.clicked.connect(self._new_snippet)
        self.btn_del_snip = QPushButton("Delete Snippet")
        self.btn_del_snip.clicked.connect(self._delete_snippet)
        for b in (self.btn_prev, self.btn_next, self.btn_new_snip, self.btn_del_snip):
            row.addWidget(b)
        mid.addLayout(row)
        self.btn_import = QPushButton("Import from Paste…")
        self.btn_import.setToolTip("Paste an AI reply with several titled scenarios and add them all as named snippets")
        self.btn_import.clicked.connect(self._import_snippets)
        mid.addWidget(self.btn_import)
        tl.addLayout(mid, 1)

        right = QVBoxLayout()
        right.addWidget(self._header("Snippet name (list label only - not in the result)"))
        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText("Optional name, e.g. Luxury Modern Winter Retreat")
        self.name_edit.textChanged.connect(self._on_name_changed)
        right.addWidget(self.name_edit)
        right.addWidget(self._header("Snippet text (injected at the tag)"))
        self.editor = QPlainTextEdit()
        self.editor.textChanged.connect(self._on_editor_changed)
        right.addWidget(self.editor, 1)
        tl.addLayout(right, 2)
        split.addWidget(top)

        # Middle: body template
        bw = QWidget()
        bl = QVBoxLayout(bw)
        bl.setContentsMargins(0, 0, 0, 0)
        bl.addWidget(self._header("Main body (put {{tag}} where text should be injected)"))
        self.body = BodyEdit()
        self.highlighter = TagHighlighter(self.body.document())
        self.body.textChanged.connect(self._on_body_changed)
        bl.addWidget(self.body, 1)
        split.addWidget(bw)

        # Bottom: output
        ow = QWidget()
        ol = QVBoxLayout(ow)
        ol.setContentsMargins(0, 0, 0, 0)
        head = QHBoxLayout()
        head.addWidget(self._header("Result"))
        head.addStretch()
        self.btn_copy = QPushButton("Copy Result")
        self.btn_copy.clicked.connect(self._copy)
        head.addWidget(self.btn_copy)
        ol.addLayout(head)
        self.output = QPlainTextEdit()
        self.output.setReadOnly(True)
        ol.addWidget(self.output, 1)
        split.addWidget(ow)

        split.setSizes([300, 280, 280])
        self.status = QLabel("")
        self.status.setObjectName("status")
        outer.addWidget(self.status)

    def _header(self, text):
        lbl = QLabel(text)
        lbl.setObjectName("header")
        return lbl

    # ---------- data ----------
    def _load(self):
        body, tags = DEFAULT_BODY, {}
        try:
            with open(DATA_FILE, "r", encoding="utf-8") as f:
                d = json.load(f)
            body = d.get("body", body)
            for name, t in d.get("tags", {}).items():
                snips = [norm_snippet(s) for s in t.get("snippets", [])]
                tags[name] = {"snippets": snips, "active": min(int(t.get("active", 0)), max(len(snips) - 1, 0))}
        except FileNotFoundError:
            pass
        except (OSError, ValueError, AttributeError) as e:
            QMessageBox.warning(self, APP_NAME, f"Could not read {DATA_FILE}:\n{e}\nStarting fresh.")
        self.tags = tags
        self._loading = True
        self.body.setPlainText(body)
        self._loading = False

    def _save(self):
        d = {"body": self.body.toPlainText(), "tags": self.tags}
        try:
            tmp = DATA_FILE + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(d, f, indent=2, ensure_ascii=False)
            os.replace(tmp, DATA_FILE)
        except OSError as e:
            self.status.setText(f"Save failed: {e}")

    def _active_text(self, name):
        t = self.tags[name]
        return t["snippets"][t["active"]]["text"] if t["snippets"] else ""

    def _current_tag(self):
        item = self.tag_list.currentItem()
        return item.data(Qt.ItemDataRole.UserRole) if item else None

    # ---------- refresh ----------
    def _refresh_all(self, keep_tag=None):
        keep_tag = keep_tag or self._current_tag()
        self.body.set_tag_names(sorted(self.tags))
        self._loading = True
        self.tag_list.clear()
        in_body = set(find_tags(self.body.toPlainText()))
        for name in sorted(self.tags):
            n = len(self.tags[name]["snippets"])
            mark = "" if name in in_body else "  (not in body)"
            self.tag_list.addItem(f"{name}  [{n}]{mark}")
            it = self.tag_list.item(self.tag_list.count() - 1)
            it.setData(Qt.ItemDataRole.UserRole, name)
            if name == keep_tag:
                self.tag_list.setCurrentRow(self.tag_list.count() - 1)
        if self.tag_list.currentRow() < 0 and self.tag_list.count():
            self.tag_list.setCurrentRow(0)
        self._loading = False
        self._refresh_snippets()
        self._refresh_output()

    def _refresh_snippets(self):
        self._loading = True
        self.snip_list.clear()
        name = self._current_tag()
        self.editor.setPlainText("")
        self.name_edit.setText("")
        if name:
            t = self.tags[name]
            for i, s in enumerate(t["snippets"]):
                self.snip_list.addItem(snip_label(i, s))
            if t["snippets"]:
                self.snip_list.setCurrentRow(t["active"])
                cur = t["snippets"][t["active"]]
                self.editor.setPlainText(cur["text"])
                self.name_edit.setText(cur["name"])
        self._loading = False
        has = bool(name)
        n = len(self.tags[name]["snippets"]) if has else 0
        self.btn_del_tag.setEnabled(has)
        self.btn_new_snip.setEnabled(has)
        self.btn_import.setEnabled(has)
        self.btn_del_snip.setEnabled(n > 0)
        self.btn_prev.setEnabled(n > 1)
        self.btn_next.setEnabled(n > 1)
        self.editor.setEnabled(has)
        self.name_edit.setEnabled(has)

    def _refresh_output(self):
        values = {n: self._active_text(n) for n in self.tags}
        text, missing = render(self.body.toPlainText(), values)
        self.output.setPlainText(text)
        filled = {n for n, v in values.items() if v}
        if filled != self.highlighter.filled:
            self.highlighter.filled = filled
            # rehighlight() re-fires the body's textChanged, so keep our handler out of it
            was, self._loading = self._loading, True
            self.highlighter.rehighlight()
            self._loading = was
        self.status.setText(
            ("Missing snippet for: " + ", ".join(missing)) if missing else "All tags filled.")

    # ---------- handlers ----------
    def _on_body_changed(self):
        if self._loading:
            return
        self._save()
        self._refresh_all()

    def _on_tag_selected(self, _row):
        if not self._loading:
            self._refresh_snippets()

    def _on_snippet_selected(self, row):
        name = self._current_tag()
        if self._loading or not name or row < 0:
            return
        self.tags[name]["active"] = row
        snip = self.tags[name]["snippets"][row]
        self._loading = True
        self.editor.setPlainText(snip["text"])
        self.name_edit.setText(snip["name"])
        self._loading = False
        self._save()
        self._refresh_output()

    def _on_editor_changed(self):
        name = self._current_tag()
        if self._loading or not name:
            return
        t = self.tags[name]
        created = self._ensure_snippet(t)
        t["snippets"][t["active"]]["text"] = self.editor.toPlainText()
        self._after_snippet_edit(name, t, created, self.editor)

    def _on_name_changed(self):
        name = self._current_tag()
        if self._loading or not name:
            return
        t = self.tags[name]
        created = self._ensure_snippet(t)
        t["snippets"][t["active"]]["name"] = self.name_edit.text()
        self._after_snippet_edit(name, t, created, self.name_edit)

    def _ensure_snippet(self, t) -> bool:
        """Typing into name/text with no snippet yet creates the first one."""
        if t["snippets"]:
            return False
        t["snippets"].append({"name": "", "text": ""})
        t["active"] = 0
        return True

    def _after_snippet_edit(self, name, t, created, focus_widget):
        self._save()
        if created:
            self._refresh_all(keep_tag=name)   # tag counter + snippet list change
            focus_widget.setFocus()
            return
        # Hot path while typing: touch only the one list row so the cursor survives.
        self._loading = True
        self.snip_list.item(t["active"]).setText(snip_label(t["active"], t["snippets"][t["active"]]))
        self._loading = False
        self._refresh_output()

    def _step(self, delta, name=None):
        name = name or self._current_tag()
        if not name:
            return
        t = self.tags[name]
        if t["snippets"]:
            t["active"] = (t["active"] + delta) % len(t["snippets"])
        self._save()
        self._refresh_all(keep_tag=name)

    def _advance_all(self):
        for name in self.tags:
            if len(self.tags[name]["snippets"]) > 1:
                t = self.tags[name]
                t["active"] = (t["active"] + 1) % len(t["snippets"])
        self._save()
        self._refresh_all()

    def _new_snippet(self):
        name = self._current_tag()
        if not name:
            return
        t = self.tags[name]
        t["snippets"].append({"name": "", "text": ""})
        t["active"] = len(t["snippets"]) - 1
        self._save()
        self._refresh_all(keep_tag=name)
        self.name_edit.setFocus()

    def _import_snippets(self):
        name = self._current_tag()
        if not name:
            return
        dlg = ImportDialog(self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        t = self.tags[name]
        have = {s["text"].strip() for s in t["snippets"]}
        first_new = len(t["snippets"])
        skipped = 0
        for s in dlg.selected():
            if s["text"].strip() in have:      # re-pasting the same reply must not double everything
                skipped += 1
                continue
            t["snippets"].append(dict(s))
            have.add(s["text"].strip())
        added = len(t["snippets"]) - first_new
        if added:
            t["active"] = first_new
        self._save()
        self._refresh_all(keep_tag=name)
        msg = f"Imported {added} snippet(s) into '{name}'."
        if skipped:
            msg += f" Skipped {skipped} already present."
        self.status.setText(msg)

    def _delete_snippet(self):
        name = self._current_tag()
        if not name or not self.tags[name]["snippets"]:
            return
        t = self.tags[name]
        del t["snippets"][t["active"]]
        t["active"] = max(0, min(t["active"], len(t["snippets"]) - 1))
        self._save()
        self._refresh_all(keep_tag=name)

    def _add_tag(self):
        name, ok = QInputDialog.getText(self, "Add Tag", "Tag name (letters, digits, _ or -):")
        name = name.strip()
        if not ok or not name:
            return
        if not TAG_RE.fullmatch("{{" + name + "}}"):
            QMessageBox.warning(self, APP_NAME, "Use only letters, digits, underscore or dash.")
            return
        self.tags.setdefault(name, {"snippets": [], "active": 0})
        self._save()
        self._refresh_all(keep_tag=name)

    def _delete_tag(self):
        name = self._current_tag()
        if not name:
            return
        n = len(self.tags[name]["snippets"])
        if QMessageBox.question(self, APP_NAME, f"Delete tag '{name}' and its {n} snippet(s)?"
                                ) != QMessageBox.StandardButton.Yes:
            return
        del self.tags[name]
        self._save()
        self._refresh_all()

    def _copy(self):
        QApplication.clipboard().setText(self.output.toPlainText())
        self.status.setText("Result copied to clipboard.")


def _icon_path() -> str:
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, "app_icon.ico")


def main():
    if sys.platform == "win32":
        import ctypes   # own taskbar identity so the icon isn't grouped under python.exe
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("AICoded.DocumentUpdatePlaceholder")
    app = QApplication(sys.argv)
    app.setWindowIcon(QIcon(_icon_path()))
    app.setStyleSheet(STYLESHEET)
    win = MainWindow()
    win.setWindowIcon(QIcon(_icon_path()))
    win.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
