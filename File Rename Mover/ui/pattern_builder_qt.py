"""Helpers for building a name without typing the items by hand

- PatternInsertBar: buttons that put {counter}, {year}, {original} ... or an
  {alt_text"..."} into a Custom Pattern box at the cursor
- NameCleanupRow / NameCleanupDialog: how a file's own name is cleaned up
  before it is used ({original} and the Prefix pattern)

Both the main window and the Edit Template dialog use them, so the two forms
behave the same.
"""

from typing import Callable, List, Optional, Tuple

from PySide6.QtCore import Qt, Signal, Slot
from PySide6.QtGui import QAction, QFont
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QGridLayout, QHBoxLayout, QInputDialog, QLabel,
    QLineEdit, QMenu, QPushButton, QToolButton, QVBoxLayout, QWidget
)

from name_cleanup import CASE_CHOICES, NameCleanup

# (menu label, what it inserts, example). A separator is written as None.
INSERT_ITEMS: List[Optional[Tuple[str, str, str]]] = [
    ("Counter", "{counter}", "000001, 000002, ..."),
    ("Counter with 3 digits", "{counter:3}", "001, 002, ...  (change the 3 to any number of digits up to 12)"),
    None,
    ("Year", "{year}", "2026"),
    ("Month", "{month}", "12"),
    ("Day", "{day}", "13"),
    ("Date", "{date}", "20261213"),
    ("Time", "{time}", "143005"),
    ("Date and time", "{datetime}", "20261213_143005"),
    None,
    ("Original name", "{original}", "the name the file has now"),
    ("Base Name", "{base}", "the Base Name box"),
    ("Model", "{model}", "the model the image was made with (ComfyUI metadata)"),
    ("Seed", "{seed}", "the seed the image was made with (ComfyUI metadata)"),
]


def small_button(text: str, tooltip: str = "") -> QPushButton:
    """A button in the smaller 'browse' style, so it fits on a label row."""
    button = QPushButton(text)
    button.setProperty("cssClass", "browse")
    button.setToolTip(tooltip)
    button.setFocusPolicy(Qt.NoFocus)   # a click must not take the cursor out of the box
    return button


class PatternInsertBar(QWidget):
    """
    'Insert item' (a menu of every item) and 'Text…' beside the Custom Pattern label

    Each inserts into the box at the cursor, so nobody has to type
    {alt_text"..."} or remember an item name. It sits on the label's own row,
    so the form is no taller than before.
    """

    def __init__(self, entry: QLineEdit, parent=None):
        super().__init__(parent)
        self.entry = entry
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)

        self.menu = QMenu(self)
        self.actions = {}
        for entry_spec in INSERT_ITEMS:
            if entry_spec is None:
                self.menu.addSeparator()
                continue
            label, item, example = entry_spec
            action = QAction(f"{label}    {item}", self)
            action.setToolTip(example)
            action.setStatusTip(example)
            action.triggered.connect(lambda _checked=False, value=item: self.insert(value))
            self.menu.addAction(action)
            self.actions[label] = action
        self.menu.setToolTipsVisible(True)

        self.insert_button = QToolButton()
        self.insert_button.setText("Insert item \u25BE")
        self.insert_button.setToolTip("Put an item into the pattern at the cursor")
        self.insert_button.setPopupMode(QToolButton.InstantPopup)
        self.insert_button.setMenu(self.menu)
        self.insert_button.setFocusPolicy(Qt.NoFocus)
        layout.addWidget(self.insert_button)

        self.text_button = small_button("Text\u2026", "Your own text, exactly as typed, put in as {alt_text\"...\"}")
        self.text_button.clicked.connect(self._insert_text)
        layout.addWidget(self.text_button)
        layout.addStretch()

    def insert(self, item: str) -> None:
        """
        Put an item into the box at the cursor

        A comma is put in front of it when it follows another item or text, so
        the parts come out separated by an underscore, in the style the hint
        shows: {alt_text"Christmas"},{year},{month}.
        """
        text = self.entry.text()
        start = self.entry.selectionStart() if self.entry.hasSelectedText() else self.entry.cursorPosition()
        end = start + len(self.entry.selectedText()) if self.entry.hasSelectedText() else start
        before, after = text[:start], text[end:]

        piece = item
        if before.strip() and not before.rstrip().endswith((",", "_", "-", ".", "{")):
            piece = "," + piece
        if after.strip() and not after.lstrip().startswith((",", "_", "-", ".", "}")):
            piece = piece + ","

        self.entry.setText(before + piece + after)
        self.entry.setCursorPosition(len(before) + len(piece))
        self.entry.setFocus()

    @Slot()
    def _insert_text(self) -> None:
        """Ask for the text and insert it as alt text, quotes and all"""
        text, ok = QInputDialog.getText(
            self, "Your own text",
            "Text to put into the name (it is used exactly as typed; the characters a\n"
            "file name cannot contain are removed):",
        )
        if not ok:
            self.entry.setFocus()
            return
        text = text.replace('"', "")
        if not text.strip():
            self.entry.setFocus()
            return
        self.insert(f'{{alt_text"{text}"}}')


class NameCleanupDialog(QDialog):
    """Find and replace, letter case and spaces for the file's own name"""

    def __init__(self, cleanup: NameCleanup, parent=None, stylesheet: str = "", sample: str = "IMG 4021 beach"):
        super().__init__(parent)
        self.setWindowTitle("Original name clean-up")
        self.setModal(True)
        if stylesheet:
            self.setStyleSheet(stylesheet)
        self.sample = sample
        self._build(cleanup)
        self._update_example()

    def _build(self, cleanup: NameCleanup) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(12)

        intro = QLabel(
            "Applied to the file's own name wherever it is used: the {original} item of a "
            "Custom Pattern and the Prefix pattern. The counter, dates and your own text are "
            "never changed."
        )
        intro.setWordWrap(True)
        layout.addWidget(intro)

        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(8)

        grid.addWidget(QLabel("Find:"), 0, 0)
        self.find_entry = QLineEdit(cleanup.find)
        self.find_entry.setToolTip("Plain text; capitals do not matter. Leave empty for no replacing.")
        grid.addWidget(self.find_entry, 0, 1)

        grid.addWidget(QLabel("Replace with:"), 1, 0)
        self.replace_entry = QLineEdit(cleanup.replace)
        self.replace_entry.setToolTip("Leave empty to remove the found text.")
        grid.addWidget(self.replace_entry, 1, 1)

        grid.addWidget(QLabel("Letter case:"), 2, 0)
        self.case_combo = QComboBox()
        self.case_combo.addItems(list(CASE_CHOICES))
        self.case_combo.setCurrentText(cleanup.case)
        grid.addWidget(self.case_combo, 2, 1)

        self.spaces_check = QCheckBox("Spaces to underscores")
        self.spaces_check.setChecked(cleanup.spaces_to_underscores)
        grid.addWidget(self.spaces_check, 3, 1)
        layout.addLayout(grid)

        self.example_label = QLabel()
        font = QFont("Arial", 9)
        font.setItalic(True)
        self.example_label.setFont(font)
        self.example_label.setWordWrap(True)
        layout.addWidget(self.example_label)

        for widget in (self.find_entry, self.replace_entry):
            widget.textChanged.connect(self._update_example)
        self.case_combo.currentTextChanged.connect(self._update_example)
        self.spaces_check.toggled.connect(self._update_example)

        buttons = QHBoxLayout()
        ok = QPushButton("OK")
        ok.clicked.connect(self.accept)
        buttons.addWidget(ok)
        clear = QPushButton("Clear all")
        clear.setToolTip("Use the original name exactly as it is")
        clear.clicked.connect(self._clear)
        buttons.addWidget(clear)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        buttons.addWidget(cancel)
        buttons.addStretch()
        layout.addLayout(buttons)
        self.resize(560, self.sizeHint().height())

    def cleanup(self) -> NameCleanup:
        """What the dialog says now"""
        return NameCleanup(
            find=self.find_entry.text(),
            replace=self.replace_entry.text(),
            case=self.case_combo.currentText(),
            spaces_to_underscores=self.spaces_check.isChecked(),
        )

    @Slot()
    def _clear(self) -> None:
        self.find_entry.clear()
        self.replace_entry.clear()
        self.case_combo.setCurrentText("as is")
        self.spaces_check.setChecked(False)

    @Slot()
    def _update_example(self) -> None:
        self.example_label.setText(f'Example: "{self.sample}"  →  "{self.cleanup().apply(self.sample)}"')


class NameCleanupRow(QWidget):
    """A button that opens the clean-up dialog, with the current clean-up in words beside it"""

    changed = Signal()

    def __init__(self, parent=None, stylesheet: Optional[Callable[[], str]] = None):
        super().__init__(parent)
        self._cleanup = NameCleanup()
        self._stylesheet = stylesheet
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        self.button = small_button(
            "Original name clean-up…",
            "Find and replace, letter case and spaces for the file's own name ({original} and Prefix)",
        )
        self.button.setFocusPolicy(Qt.StrongFocus)
        self.button.clicked.connect(self.edit)
        layout.addWidget(self.button)
        self.summary = QLabel()
        self.summary.setProperty("cssClass", "italic")
        font = QFont("Arial", 9)
        font.setItalic(True)
        self.summary.setFont(font)
        layout.addWidget(self.summary, 1)
        self._show()

    def cleanup(self) -> NameCleanup:
        return self._cleanup

    def set_cleanup(self, cleanup: NameCleanup) -> None:
        self._cleanup = cleanup
        self._show()
        self.changed.emit()

    def _show(self) -> None:
        self.summary.setText(f"Clean-up: {self._cleanup.describe()}")

    @Slot()
    def edit(self) -> None:
        dialog = NameCleanupDialog(self._cleanup, self, self._stylesheet() if self._stylesheet else "")
        if dialog.exec() == QDialog.Accepted:
            self.set_cleanup(dialog.cleanup())
