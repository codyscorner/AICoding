"""Enhanced main window UI with advanced features for File Rename Mover application (PySide6 version)"""

from PySide6.QtWidgets import (
    QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QLabel,
    QLineEdit, QPushButton, QComboBox, QCheckBox, QListWidget,
    QScrollArea, QFrame, QFileDialog, QMessageBox, QSizePolicy,
    QProgressBar, QApplication, QSpinBox
)
from PySide6.QtCore import Qt, Slot, QThread, Signal, QTimer, QSize
from PySide6.QtGui import QFont, QIcon, QCloseEvent
import html
import os
from pathlib import Path
from typing import List, Optional, Callable

from config import ConfigManager
from file_operations import (
    FileOperationResult, FileRenamer, FileScanner, RenamePlan, RunOutcome, UndoOutcome,
    IN_DEST, IN_RUN, NAME_CLASH_NUMBER
)
from undo_log import UndoLog, FILE_NAME as UNDO_FILE_NAME
from ui.preview_dialog_qt import PreviewDialog
from ui.styles_qt import ThemeManager
from sorting import SortBy, SortOrder
from rename_patterns import PatternType, DateTimeFormat, PatternFactory, CustomPattern, datetime_label
from name_cleanup import NameCleanup
from ui.pattern_builder_qt import NameCleanupRow, PatternInsertBar
from folder_organization import FolderStructure, FolderOrganizer
from templates import TemplateManager


class FolderDropLineEdit(QLineEdit):
    """QLineEdit that accepts folder drag-and-drop from Windows Explorer."""

    folder_dropped = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAcceptDrops(True)

    def _accepts(self, event) -> bool:
        if not event.mimeData().hasUrls():
            return False
        urls = event.mimeData().urls()
        return len(urls) == 1 and Path(urls[0].toLocalFile()).is_dir()

    def dragEnterEvent(self, event):
        if self._accepts(event):
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragMoveEvent(self, event):
        if self._accepts(event):
            event.acceptProposedAction()
        else:
            event.ignore()

    def dropEvent(self, event):
        if self._accepts(event):
            path = str(Path(event.mimeData().urls()[0].toLocalFile()))
            self.setText(path)
            self.folder_dropped.emit(path)
            event.acceptProposedAction()
        else:
            event.ignore()


class ExtensionCombo(QComboBox):
    """
    Editable extension picker.

    Behaves like the QLineEdit it replaces (``text()``, ``setText()``,
    ``textChanged``) so the rest of the window doesn't care, but its dropdown is
    filled with the extensions actually present in the source folder.
    """

    textChanged = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setEditable(True)
        self.setInsertPolicy(QComboBox.NoInsert)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.lineEdit().setPlaceholderText("e.g. .mp4  (pick a source folder to list what's in it)")
        self.editTextChanged.connect(self.textChanged.emit)

    def text(self) -> str:
        return self.currentText()

    def setText(self, value: str) -> None:
        self.setEditText(value or "")

    def set_extensions(self, counts: list) -> None:
        """
        Replace the dropdown items with ``[(ext, count), ...]``, keeping whatever
        is typed in the edit box. If the box is empty, the most common extension
        is selected.
        """
        current = self.currentText().strip()
        self.blockSignals(True)
        try:
            self.clear()
            for ext, count in counts:
                self.addItem(ext)
                idx = self.count() - 1
                plural = "file" if count == 1 else "files"
                self.setItemData(idx, f"{count} {plural}", Qt.ToolTipRole)
            self.setEditText(current)
        finally:
            self.blockSignals(False)

        if not current and counts:
            self.setCurrentIndex(0)  # emits editTextChanged -> textChanged
        elif current:
            # Snap to the matching item so the dropdown highlights it
            for i in range(self.count()):
                if self.itemText(i).lower() == current.lower() or self.itemText(i).lower() == '.' + current.lower():
                    self.setCurrentIndex(i)
                    break


class StatusList(QListWidget):
    """
    The status list: it takes all the height the form has left over.

    A plain list asks for 192 px, and the scroll area round the form treats
    that wish as a need. With the taller pattern sections (datetime, custom)
    the form then came out a few pixels taller than the window and grew a
    scroll bar. Asking for no more than the minimum keeps the form inside the
    window; the list still stretches to fill whatever room there is.
    """

    def sizeHint(self) -> QSize:
        return QSize(256, self.minimumHeight())


class RenameWorker(QThread):
    """Worker thread for file rename/move operations."""

    status_updated = Signal(str)
    progress_updated = Signal(int, int, str)
    operation_finished = Signal(object)  # RunOutcome

    def __init__(
        self,
        source_folder: str,
        dest_folder: str,
        extension: str,
        base_name: str,
        rename_pattern,
        sort_by,
        sort_order,
        folder_structure,
        verify_hash: bool,
        base_name_folder: bool = False,
        counter_start: int = 1,
        name_clash: str = NAME_CLASH_NUMBER,
        plan: Optional[RenamePlan] = None,
        undo_log: Optional[UndoLog] = None,
        parent=None,
    ):
        super().__init__(parent)
        self._counter_start = counter_start
        self._name_clash = name_clash
        self._plan = plan              # a plan already shown in the Preview: run it as it stands
        self._undo_log = undo_log
        self._source_folder = source_folder
        self._dest_folder = dest_folder
        self._extension = extension
        self._base_name = base_name
        self._rename_pattern = rename_pattern
        self._sort_by = sort_by
        self._sort_order = sort_order
        self._folder_structure = folder_structure
        self._verify_hash = verify_hash
        self._base_name_folder = base_name_folder
        self._cancelled = False

    def cancel(self):
        self._cancelled = True

    def run(self):
        file_renamer = FileRenamer(
            status_callback=lambda msg: self.status_updated.emit(msg),
            progress_callback=lambda c, t, f: self.progress_updated.emit(c, t, f),
            cancel_check=lambda: self._cancelled,
            rename_pattern=self._rename_pattern,
            sort_by=self._sort_by,
            sort_order=self._sort_order,
            folder_structure=self._folder_structure,
            verify_hash=self._verify_hash,
            base_name_folder=self._base_name_folder,
            counter_start=self._counter_start,
            name_clash=self._name_clash,
            undo_log=self._undo_log,
        )
        try:
            if self._plan is not None:
                outcome = file_renamer.run_plan(self._plan)
            else:
                outcome = file_renamer.move_and_rename(
                    self._source_folder,
                    self._dest_folder,
                    self._extension,
                    self._base_name,
                )
        except Exception as e:
            # move_and_rename reports its own errors; this is only a safety net
            self.status_updated.emit(f"Error: {e}")
            outcome = RunOutcome(stopped=str(e))
        self.operation_finished.emit(outcome)


class UndoWorker(QThread):
    """Worker thread that puts the files of the last run back."""

    status_updated = Signal(str)
    progress_updated = Signal(int, int, str)
    undo_finished = Signal(object)  # UndoOutcome

    def __init__(self, undo_log: UndoLog, parent=None):
        super().__init__(parent)
        self._undo_log = undo_log
        self._cancelled = False

    def cancel(self):
        self._cancelled = True

    def run(self):
        renamer = FileRenamer(
            status_callback=lambda msg: self.status_updated.emit(msg),
            progress_callback=lambda c, t, f: self.progress_updated.emit(c, t, f),
            cancel_check=lambda: self._cancelled,
        )
        try:
            outcome = renamer.undo(self._undo_log)
        except Exception as e:
            self.status_updated.emit(f"Error: {e}")
            outcome = UndoOutcome()
            outcome.results.append(FileOperationResult(False, "undo", error_message=str(e)))
        self.undo_finished.emit(outcome)


class MainWindowQt(QMainWindow):
    """Enhanced main application window with advanced features (PySide6 version)"""

    # The made-up file name the Example line is worked out from
    EXAMPLE_ORIGINAL = "IMG_4021"

    def __init__(self, config_manager: ConfigManager, version: str, template_manager: TemplateManager):
        """
        Initialize enhanced main window

        Args:
            config_manager: Configuration manager instance
            version: Application version string
            template_manager: Template manager instance
        """
        super().__init__()

        self.config = config_manager
        self.version = version
        self.template_manager = template_manager

        # Initialize theme
        self.theme = ThemeManager('dark_red')
        self.colors = self.theme.get_all_colors()
        self.fonts = self.theme.get_all_fonts()

        self._worker: Optional[RenameWorker] = None
        self._undo_worker: Optional[UndoWorker] = None
        self._preview_dialog: Optional[PreviewDialog] = None
        # The record of the last run lives next to the settings file (next to the EXE)
        self.undo_log = UndoLog(Path(config_manager.config_path).parent / UNDO_FILE_NAME)
        self._pending_config: dict = {}
        self._close_when_done = False  # the user asked to close while files were still moving
        self._close_question: Optional[QMessageBox] = None  # "stop and close?" while it is on screen

        # Set up window
        self.setWindowTitle(f"File Rename Mover (V-{self.version})")
        self.setMinimumSize(1000, 870)
        self.resize(1000, 870)

        # Apply stylesheet
        self.setStyleSheet(self.theme.get_stylesheet())

        # Build UI
        self._setup_ui()

        # Load initial values from config
        self._load_from_config()

        # Connect signals
        self._connect_signals()

        # Update examples
        self._update_example()
        self._update_folder_example()

        # A damaged settings or templates file is reported once the window is up
        QTimer.singleShot(0, self._show_load_warnings)

    @Slot()
    def _show_load_warnings(self) -> None:
        """Tell the user when the settings or templates file could not be read"""
        for manager in (self.config, self.template_manager):
            warning = getattr(manager, "load_warning", None)
            if warning:
                manager.load_warning = None
                self.add_status(warning.splitlines()[0])
                QMessageBox.warning(self, "A saved file was damaged", warning)

    def _setup_ui(self) -> None:
        """Set up the main UI components"""
        # Central widget with scroll area
        central_widget = QWidget()
        self.setCentralWidget(central_widget)

        main_layout = QVBoxLayout(central_widget)
        main_layout.setContentsMargins(0, 0, 0, 0)

        # Scroll area for the form
        scroll_area = QScrollArea()
        scroll_area.setWidgetResizable(True)
        scroll_area.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        scroll_area.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)

        # Container widget for scrollable content
        scroll_content = QWidget()
        scroll_layout = QVBoxLayout(scroll_content)
        scroll_layout.setContentsMargins(15, 10, 15, 10)
        scroll_layout.setSpacing(10)

        # Templates section (at the top for easy access)
        self._create_templates_section(scroll_layout)

        # Source and Destination folders
        self._create_folder_inputs(scroll_layout)

        # Extension and Base Name
        self._create_basic_inputs(scroll_layout)

        # Sorting options
        self._create_sorting_section(scroll_layout)

        # Rename pattern (left) and Folder organization (right) side by side
        # Each column lives in a container whose width hint is ignored, so the two
        # stretch factors split the row exactly 50/50 no matter how long a label is.
        two_col = QHBoxLayout()
        two_col.setSpacing(20)
        pattern_box = QWidget()
        pattern_box.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        pattern_col = QVBoxLayout(pattern_box)
        pattern_col.setContentsMargins(0, 0, 0, 0)
        pattern_col.setSpacing(10)
        self._create_pattern_section(pattern_col)
        pattern_col.addStretch()
        folder_box = QWidget()
        folder_box.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        folder_col = QVBoxLayout(folder_box)
        folder_col.setContentsMargins(0, 0, 0, 0)
        folder_col.setSpacing(10)
        self._create_folder_organization_section(folder_col)
        folder_col.addStretch()
        two_col.addWidget(pattern_box, 1)
        two_col.addWidget(folder_box, 1)
        scroll_layout.addLayout(two_col)

        # Buttons
        self._create_buttons(scroll_layout)

        # Status listbox — takes every remaining pixel instead of a trailing stretch
        self._create_status_listbox(scroll_layout)

        scroll_area.setWidget(scroll_content)
        main_layout.addWidget(scroll_area)

    def _create_section_title(self, text: str) -> QLabel:
        """Create a section title label"""
        label = QLabel(text)
        label.setProperty("cssClass", "section-title")
        font = QFont("Arial", 12)
        font.setBold(True)
        label.setFont(font)
        return label

    def _create_italic_label(self, text: str = "") -> QLabel:
        """Create an italic label for examples"""
        label = QLabel(text)
        label.setProperty("cssClass", "italic")
        font = QFont("Arial", 9)
        font.setItalic(True)
        label.setFont(font)
        return label

    def _create_templates_section(self, parent_layout: QVBoxLayout) -> None:
        """Create templates section for saving/loading presets"""
        # Title
        parent_layout.addWidget(self._create_section_title("Templates"))

        # Controls row
        controls_layout = QHBoxLayout()

        # Template dropdown
        self.template_combo = QComboBox()
        self.template_combo.addItems(self.template_manager.get_template_names())
        self.template_combo.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.template_combo.currentTextChanged.connect(self._load_template)
        controls_layout.addWidget(self.template_combo)

        # Load button
        self.load_template_btn = QPushButton("Load")
        self.load_template_btn.clicked.connect(self._load_template)
        controls_layout.addWidget(self.load_template_btn)

        # Save button
        self.save_template_btn = QPushButton("Save")
        self.save_template_btn.clicked.connect(self._save_template)
        controls_layout.addWidget(self.save_template_btn)

        # Manage button
        self.manage_templates_btn = QPushButton("Manage")
        self.manage_templates_btn.clicked.connect(self._manage_templates)
        controls_layout.addWidget(self.manage_templates_btn)

        parent_layout.addLayout(controls_layout)

        # Add spacing after section
        parent_layout.addSpacing(10)

    def _create_folder_inputs(self, parent_layout: QVBoxLayout) -> None:
        """Create source and destination folder inputs"""
        # Source Folder
        parent_layout.addWidget(QLabel("Source Folder:"))
        source_layout = QHBoxLayout()
        self.source_entry = FolderDropLineEdit()
        self.source_entry.folder_dropped.connect(self._on_source_dropped)
        source_layout.addWidget(self.source_entry)
        self.source_browse_btn = QPushButton("Browse")
        self.source_browse_btn.setProperty("cssClass", "browse")
        self.source_browse_btn.clicked.connect(self._browse_source)
        source_layout.addWidget(self.source_browse_btn)
        parent_layout.addLayout(source_layout)

        # Destination Folder
        parent_layout.addWidget(QLabel("Destination Folder:"))
        dest_layout = QHBoxLayout()
        self.dest_entry = FolderDropLineEdit()
        self.dest_entry.folder_dropped.connect(self._on_dest_dropped)
        dest_layout.addWidget(self.dest_entry)
        self.dest_browse_btn = QPushButton("Browse")
        self.dest_browse_btn.setProperty("cssClass", "browse")
        self.dest_browse_btn.clicked.connect(self._browse_destination)
        dest_layout.addWidget(self.dest_browse_btn)
        parent_layout.addLayout(dest_layout)

    def _create_basic_inputs(self, parent_layout: QVBoxLayout) -> None:
        """Create extension and base name inputs"""
        # Extension
        row = QHBoxLayout()
        row.setSpacing(20)

        # Extension (left)
        ext_col = QVBoxLayout()
        self.ext_label = QLabel("Extension:")
        ext_col.addWidget(self.ext_label)
        self.ext_entry = ExtensionCombo()
        self.ext_entry.setToolTip("Extensions found in the source folder, most common first. You can also type one.")
        ext_col.addWidget(self.ext_entry)
        row.addLayout(ext_col, 1)

        # Base name (right)
        name_col = QVBoxLayout()
        name_col.addWidget(QLabel("Base Name:"))
        self.rename_entry = QLineEdit()
        name_col.addWidget(self.rename_entry)
        row.addLayout(name_col, 1)

        parent_layout.addLayout(row)

        # Example label spans both columns
        self.example_label = self._create_italic_label()
        parent_layout.addWidget(self.example_label)

    def _create_sorting_section(self, parent_layout: QVBoxLayout) -> None:
        """Create sorting options section"""
        parent_layout.addWidget(self._create_section_title("Sorting Options"))

        # Sort by and order in one row
        sort_layout = QHBoxLayout()

        # Sort by
        sort_by_layout = QVBoxLayout()
        sort_by_layout.addWidget(QLabel("Sort by:"))
        self.sort_by_combo = QComboBox()
        self.sort_by_combo.addItems(["name", "date_modified", "date_created", "size"])
        sort_by_layout.addWidget(self.sort_by_combo)
        sort_layout.addLayout(sort_by_layout)

        # Sort order
        sort_order_layout = QVBoxLayout()
        sort_order_layout.addWidget(QLabel("Order:"))
        self.sort_order_combo = QComboBox()
        self.sort_order_combo.addItems(["asc", "desc"])
        sort_order_layout.addWidget(self.sort_order_combo)
        sort_layout.addLayout(sort_order_layout)

        parent_layout.addLayout(sort_layout)

    def _create_pattern_section(self, parent_layout: QVBoxLayout) -> None:
        """Create rename pattern options section"""
        parent_layout.addWidget(self._create_section_title("Rename Pattern"))

        # Pattern type (left) and where the counter starts (right), on one row
        type_row = QHBoxLayout()
        type_row.setSpacing(12)
        type_col = QVBoxLayout()
        type_col.addWidget(QLabel("Pattern Type:"))
        self.pattern_type_combo = QComboBox()
        self.pattern_type_combo.addItems(["numbering", "datetime", "prefix", "custom"])
        self.pattern_type_combo.currentTextChanged.connect(self._on_pattern_type_changed)
        type_col.addWidget(self.pattern_type_combo)
        type_row.addLayout(type_col, 3)

        self.counter_start_widget = QWidget()
        start_col = QVBoxLayout(self.counter_start_widget)
        start_col.setContentsMargins(0, 0, 0, 0)
        start_col.addWidget(QLabel("Counter starts at:"))
        self.counter_start_spin = QSpinBox()
        self.counter_start_spin.setRange(1, 999_999_999)
        self.counter_start_spin.setValue(1)
        self.counter_start_spin.setToolTip(
            "The first number given out. Numbering still continues after the highest number "
            "already in the destination when that is higher."
        )
        start_col.addWidget(self.counter_start_spin)
        type_row.addWidget(self.counter_start_widget, 2)
        parent_layout.addLayout(type_row)

        # Datetime options frame (shown when datetime pattern selected)
        self.datetime_options_widget = QWidget()
        datetime_layout = QVBoxLayout(self.datetime_options_widget)
        datetime_layout.setContentsMargins(0, 5, 0, 0)

        datetime_layout.addWidget(QLabel("DateTime Format:"))
        self.datetime_format_combo = QComboBox()
        self.datetime_format_combo.addItems([fmt.label for fmt in DateTimeFormat])
        datetime_layout.addWidget(self.datetime_format_combo)

        self.include_counter_check = QCheckBox("Include counter")
        self.include_counter_check.setChecked(True)
        datetime_layout.addWidget(self.include_counter_check)

        self.datetime_options_widget.setVisible(False)
        parent_layout.addWidget(self.datetime_options_widget)

        # Custom pattern frame (shown when custom pattern selected)
        self.custom_pattern_widget = QWidget()
        custom_layout = QVBoxLayout(self.custom_pattern_widget)
        custom_layout.setContentsMargins(0, 5, 0, 0)

        # The label shares its row with the insert buttons, so they cost no height
        self.custom_pattern_entry = QLineEdit()
        self.insert_bar = PatternInsertBar(self.custom_pattern_entry)
        label_row = QHBoxLayout()
        label_row.setSpacing(12)
        label_row.addWidget(QLabel("Custom Pattern:"))
        label_row.addWidget(self.insert_bar, 1)
        custom_layout.addLayout(label_row)
        # Doubles as the place where a problem with the pattern is shown while
        # typing, so it always keeps room for two lines and the form never jumps.
        self.custom_hint_label = self._create_italic_label(CustomPattern.HINT)
        self.custom_hint_label.setWordWrap(True)
        self.custom_hint_label.setAlignment(Qt.AlignLeft | Qt.AlignTop)
        self.custom_hint_label.setMinimumHeight(self.custom_hint_label.fontMetrics().lineSpacing() * 2)
        self.custom_hint_label.setToolTip(CustomPattern.HELP)
        custom_layout.addWidget(self.custom_hint_label)
        self.custom_pattern_entry.setText("{counter}")
        self.custom_pattern_entry.setToolTip(CustomPattern.HELP)
        custom_layout.addWidget(self.custom_pattern_entry)

        self.custom_pattern_widget.setVisible(False)
        parent_layout.addWidget(self.custom_pattern_widget)

    def _create_folder_organization_section(self, parent_layout: QVBoxLayout) -> None:
        """Create folder organization section"""
        parent_layout.addWidget(self._create_section_title("Folder Organization"))

        # Folder structure
        parent_layout.addWidget(QLabel("Organize into:"))
        self.folder_structure_combo = QComboBox()
        self.folder_structure_combo.addItems([
            "flat", "year", "year_month", "year_month_day", "date", "month"
        ])
        self.folder_structure_combo.currentTextChanged.connect(self._update_folder_example)
        parent_layout.addWidget(self.folder_structure_combo)

        # Base-name folder option: dest\[Base Name]\year\month\day
        self.base_name_folder_check = QCheckBox("Folder named after Base Name")
        self.base_name_folder_check.setToolTip(
            "Files are moved into dest\\[Base Name]\\year\\month\\day.\n"
            "Any date organization above is created inside the Base Name folder."
        )
        self.base_name_folder_check.stateChanged.connect(self._update_folder_example)
        self.base_name_folder_check.stateChanged.connect(self._update_example)
        parent_layout.addWidget(self.base_name_folder_check)

        # Example label
        self.folder_example_label = self._create_italic_label()
        self.folder_example_label.setWordWrap(True)
        parent_layout.addWidget(self.folder_example_label)

        # Clean-up of the file's own name. It lives in this (shorter) column so
        # the form grows no taller; shown only for the patterns that use the name.
        self.cleanup_section = QWidget()
        cleanup_layout = QVBoxLayout(self.cleanup_section)
        cleanup_layout.setContentsMargins(0, 0, 0, 0)
        cleanup_layout.setSpacing(10)
        cleanup_layout.addWidget(self._create_section_title("Original Name"))
        self.cleanup_row = NameCleanupRow(stylesheet=self.theme.get_stylesheet)
        cleanup_layout.addWidget(self.cleanup_row)
        self.cleanup_section.setVisible(False)
        parent_layout.addWidget(self.cleanup_section)

    def _create_buttons(self, parent_layout: QVBoxLayout) -> None:
        """Create action buttons"""
        button_layout = QHBoxLayout()

        self.preview_button = QPushButton("Preview")
        self.preview_button.setToolTip("Dry run: list what would be moved and renamed without touching any files")
        self.preview_button.clicked.connect(self._preview)
        button_layout.addWidget(self.preview_button)

        self.move_button = QPushButton("Move and Rename")
        self.move_button.clicked.connect(self._move_and_rename)
        button_layout.addWidget(self.move_button)

        self.cancel_button = QPushButton("Cancel")
        self.cancel_button.setEnabled(False)
        self.cancel_button.clicked.connect(self._cancel_operation)
        button_layout.addWidget(self.cancel_button)

        self.undo_button = QPushButton("Undo last run")
        self.undo_button.clicked.connect(self._undo_last_run)
        button_layout.addWidget(self.undo_button)
        self._refresh_undo_button()

        self.settings_button = QPushButton("Settings")
        self.settings_button.clicked.connect(self._open_settings)
        button_layout.addWidget(self.settings_button)

        button_layout.addStretch()
        parent_layout.addLayout(button_layout)

    def _create_status_listbox(self, parent_layout: QVBoxLayout) -> None:
        """Create status listbox with progress bar"""
        parent_layout.addWidget(QLabel("Status:"))

        # Progress bar (initially hidden)
        self.progress_bar = QProgressBar()
        self.progress_bar.setMinimum(0)
        self.progress_bar.setMaximum(100)
        self.progress_bar.setValue(0)
        self.progress_bar.setVisible(False)
        self.progress_bar.setTextVisible(True)
        self.progress_bar.setFormat("%v / %m files (%p%)")
        parent_layout.addWidget(self.progress_bar)

        # Progress label
        self.progress_label = QLabel("")
        self.progress_label.setVisible(False)
        progress_font = QFont("Arial", 9)
        progress_font.setItalic(True)
        self.progress_label.setFont(progress_font)
        parent_layout.addWidget(self.progress_label)

        self.status_listbox = StatusList()
        self.status_listbox.setMinimumHeight(150)
        self.status_listbox.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        parent_layout.addWidget(self.status_listbox, 1)

        # Initial status message
        self.add_status("Ready to move and rename files...")

    def _load_from_config(self) -> None:
        """Load values from configuration"""
        self._show_starting_folders()
        self.ext_entry.setText(self.config.get("last_extension", ""))
        self.rename_entry.setText(self.config.get("last_rename_to", ""))

        # Sorting
        sort_by = self.config.get("sort_by", "name")
        idx = self.sort_by_combo.findText(sort_by)
        if idx >= 0:
            self.sort_by_combo.setCurrentIndex(idx)

        sort_order = self.config.get("sort_order", "asc")
        idx = self.sort_order_combo.findText(sort_order)
        if idx >= 0:
            self.sort_order_combo.setCurrentIndex(idx)

        # Pattern
        pattern_type = self.config.get("pattern_type", "numbering")
        idx = self.pattern_type_combo.findText(pattern_type)
        if idx >= 0:
            self.pattern_type_combo.setCurrentIndex(idx)

        datetime_format = self.config.get("datetime_format", "YYYYMMDD")
        idx = self.datetime_format_combo.findText(datetime_label(datetime_format))
        if idx >= 0:
            self.datetime_format_combo.setCurrentIndex(idx)

        self.include_counter_check.setChecked(self.config.get("include_counter", True))
        self.custom_pattern_entry.setText(self.config.get("custom_pattern", "{counter}"))
        self.counter_start_spin.setValue(self._as_counter_start(self.config.get("counter_start", 1)))
        self.cleanup_row.set_cleanup(NameCleanup.from_dict(self.config.get("name_cleanup")))

        # Folder structure
        folder_structure = self.config.get("folder_structure", "flat")
        idx = self.folder_structure_combo.findText(folder_structure)
        if idx >= 0:
            self.folder_structure_combo.setCurrentIndex(idx)
        self.base_name_folder_check.setChecked(bool(self.config.get("base_name_folder", False)))

        # Restore last selected template in the dropdown (without loading it)
        last_template = self.config.get("last_template", "")
        if last_template:
            idx = self.template_combo.findText(last_template)
            if idx >= 0:
                # Block the signal so it doesn't trigger _load_template and overwrite the
                # config-restored settings we just applied above
                self.template_combo.blockSignals(True)
                self.template_combo.setCurrentIndex(idx)
                self.template_combo.blockSignals(False)

        # Update visibility
        self._on_pattern_type_changed()

    def _connect_signals(self) -> None:
        """Connect UI signals to slots"""
        # Source folder -> refresh extension dropdown (debounced so typing a path
        # doesn't scan on every keystroke; browse/drop/template/config all funnel
        # through the same textChanged signal)
        self._ext_scan_timer = QTimer(self)
        self._ext_scan_timer.setSingleShot(True)
        self._ext_scan_timer.setInterval(350)
        self._ext_scan_timer.timeout.connect(self._refresh_extension_list)
        self.source_entry.textChanged.connect(self._ext_scan_timer.start)
        self._refresh_extension_list()

        # Text changes that update example
        self.ext_entry.textChanged.connect(self._update_example)
        self.rename_entry.textChanged.connect(self._update_example)
        self.rename_entry.textChanged.connect(self._update_folder_example)
        self.datetime_format_combo.currentTextChanged.connect(self._update_example)
        self.include_counter_check.stateChanged.connect(self._update_example)
        self.custom_pattern_entry.textChanged.connect(self._update_example)
        self.counter_start_spin.valueChanged.connect(self._update_example)
        self.cleanup_row.changed.connect(self._update_example)

    @staticmethod
    def _as_counter_start(value) -> int:
        """A saved start number as an int, 1 when it is missing or odd."""
        try:
            return max(1, int(value))
        except (TypeError, ValueError):
            return 1

    @Slot()
    def _browse_source(self) -> None:
        """Handle source folder browse button"""
        initial_dir = self.source_entry.text() or self._starting_folder("source")
        folder = QFileDialog.getExistingDirectory(
            self,
            "Select Source Folder",
            initial_dir
        )
        if folder:
            self.source_entry.setText(folder)
            self.config.set("last_source_folder", folder)
            self.config.save()
            self.add_status(f"Source folder selected: {folder}")

    @Slot()
    def _browse_destination(self) -> None:
        """Handle destination folder browse button"""
        initial_dir = self.dest_entry.text() or self._starting_folder("destination")
        folder = QFileDialog.getExistingDirectory(
            self,
            "Select Destination Folder",
            initial_dir
        )
        if folder:
            self.dest_entry.setText(folder)
            self.config.set("last_destination_folder", folder)
            self.config.save()
            self.add_status(f"Destination folder selected: {folder}")

    @Slot()
    def _on_pattern_type_changed(self) -> None:
        """Handle pattern type change"""
        pattern_type = self.pattern_type_combo.currentText()

        # Hide all pattern-specific frames
        self.datetime_options_widget.setVisible(False)
        self.custom_pattern_widget.setVisible(False)

        # Show relevant frame
        if pattern_type == "datetime":
            self.datetime_options_widget.setVisible(True)
        elif pattern_type == "custom":
            self.custom_pattern_widget.setVisible(True)
        self.counter_start_widget.setVisible(pattern_type != "prefix")
        self.cleanup_section.setVisible(pattern_type in ("prefix", "custom"))

        self._update_example()

    @Slot()
    def _refresh_extension_list(self) -> None:
        """Fill the Extension dropdown with the extensions present in the source folder"""
        folder = self.source_entry.text().strip()
        if not folder or not os.path.isdir(folder):
            self.ext_entry.set_extensions([])
            self.ext_label.setText("Extension:")
            return

        counts = FileScanner.get_extension_counts(folder)
        self.ext_entry.set_extensions(counts)

        if counts:
            kinds = len(counts)
            self.ext_label.setText(f"Extension:  ({kinds} type{'s' if kinds != 1 else ''} found in source)")
            summary = ", ".join(f"{ext} \u00d7{n}" for ext, n in counts[:8])
            if kinds > 8:
                summary += f", \u2026 +{kinds - 8} more"
            self.add_status(f"Source folder contains: {summary}")
        else:
            self.ext_label.setText("Extension:  (no files found in source)")

    def _custom_pattern_problems(self) -> List[str]:
        """What is wrong with the Custom Pattern box right now ([] when it is not in use or fine)."""
        if self.pattern_type_combo.currentText() != "custom":
            return []
        return CustomPattern.check(self.custom_pattern_entry.text())

    def _update_custom_hint(self, problems: List[str]) -> None:
        """Show the first problem with the pattern in place of the hint, or the hint when all is well."""
        if not problems:
            self.custom_hint_label.setTextFormat(Qt.PlainText)
            self.custom_hint_label.setText(CustomPattern.HINT)
            return

        text = problems[0]
        if len(problems) > 1:
            text += f"  (+{len(problems) - 1} more)"
        # Solid light text behind a coloured dot: tinted text sinks into the dark theme
        self.custom_hint_label.setTextFormat(Qt.RichText)
        self.custom_hint_label.setText(
            f'<span style="color:#ffb300;">&#9679;</span> '
            f'<span style="color:{self.colors["input_fg"]};">{html.escape(text)}</span>'
        )

    @Slot()
    def _update_example(self) -> None:
        """Update the example filename as user types"""
        try:
            problems = self._custom_pattern_problems()
            self._update_custom_hint(problems)

            base_name = self.rename_entry.text().strip()
            extension = self.ext_entry.text().strip()

            if not extension.startswith('.') and extension:
                extension = '.' + extension

            if problems:
                self.example_label.setText("Example: (fix the Custom Pattern first)")
                return

            # Create pattern
            pattern_type = PatternType(self.pattern_type_combo.currentText())
            pattern = self._create_pattern(pattern_type)

            if not base_name and self._base_name_needed(pattern):
                self.example_label.setText("")
                return

            # Generate the example from a made-up original file, so the
            # parts that come from a file's own name show what they will be
            example_filename = pattern.generate_filename(
                base_name,
                extension,
                self.counter_start_spin.value() if pattern.has_counter else 1,
                f"{self.EXAMPLE_ORIGINAL}{extension}"
            )

            self.example_label.setText(f"Example: {example_filename}")
        except Exception:
            self.example_label.setText("")

    def _base_name_needed(self, pattern) -> bool:
        """The Base Name box must be filled in when a name or a folder is built from it"""
        return pattern.uses_base_name or self.base_name_folder_check.isChecked()

    @Slot()
    def _update_folder_example(self) -> None:
        """Update the folder organization example"""
        try:
            structure = FolderStructure(self.folder_structure_combo.currentText())
            base_name_folder = None
            if self.base_name_folder_check.isChecked():
                base_name_folder = self.rename_entry.text().strip() or "[Base Name]"
            example = FolderOrganizer.get_folder_structure_example(structure, base_name_folder)
            self.folder_example_label.setText(f"Example: {example}")
        except Exception:
            self.folder_example_label.setText("")

    def _create_pattern(self, pattern_type: PatternType):
        """Create rename pattern from UI settings"""
        pattern = self._create_bare_pattern(pattern_type)
        pattern.cleanup = self.cleanup_row.cleanup()
        return pattern

    def _create_bare_pattern(self, pattern_type: PatternType):
        """The pattern the form describes, before the original-name clean-up is attached"""
        if pattern_type == PatternType.NUMBERING:
            return PatternFactory.create_pattern(PatternType.NUMBERING)

        elif pattern_type == PatternType.DATETIME:
            dt_format = DateTimeFormat.from_label(self.datetime_format_combo.currentText())
            return PatternFactory.create_pattern(
                PatternType.DATETIME,
                datetime_format=dt_format,
                include_counter=self.include_counter_check.isChecked(),
                use_file_date=True
            )

        elif pattern_type == PatternType.PREFIX:
            return PatternFactory.create_pattern(
                PatternType.PREFIX,
                prefix=self.rename_entry.text().strip()
            )

        elif pattern_type == PatternType.CUSTOM:
            return PatternFactory.create_pattern(
                PatternType.CUSTOM,
                pattern_string=self.custom_pattern_entry.text()
            )

        else:
            return PatternFactory.create_pattern(PatternType.NUMBERING)

    @Slot()
    def _open_settings(self) -> None:
        """Open the settings dialog"""
        from ui.settings_dialog_qt import SettingsDialogQt
        dialog = SettingsDialogQt(self, self)
        dialog.exec()

    def _collect_operation(self) -> Optional[dict]:
        """
        Read and validate every input the operation needs.

        Shows an error dialog and returns None when something is missing or invalid.
        """
        source_folder = self.source_entry.text().strip()
        dest_folder = self.dest_entry.text().strip()
        extension = self.ext_entry.text().strip()
        base_name = self.rename_entry.text().strip()

        if not source_folder:
            QMessageBox.critical(self, "Error", "Please select a source folder")
            return None
        if not dest_folder:
            QMessageBox.critical(self, "Error", "Please select a destination folder")
            return None
        if not extension:
            QMessageBox.critical(self, "Error", "Please enter a file extension")
            return None
        # The Base Name is only asked for when the names (or the base-name
        # folder) are built from it; a Custom Pattern can do without it.
        try:
            name_pattern = self._create_pattern(PatternType(self.pattern_type_combo.currentText()))
            base_name_needed = self._base_name_needed(name_pattern)
        except ValueError:
            base_name_needed = True
        if not base_name and base_name_needed:
            QMessageBox.critical(self, "Error", "Please enter a base name")
            return None

        # Pre-validate before spinning up the thread so errors surface as dialogs
        from file_operations import FileValidator
        try:
            FileValidator.validate_folder_exists(source_folder)
            FileValidator.validate_extension(extension)
            if base_name:
                FileValidator.validate_rename_pattern(base_name)
        except ValueError as e:
            QMessageBox.critical(self, "Validation Error", str(e))
            return None

        # A Custom Pattern is checked before anything runs. What was typed is
        # never altered here: the user is told what to fix instead.
        problems = self._custom_pattern_problems()
        if problems:
            QMessageBox.critical(
                self,
                "Custom Pattern",
                "The Custom Pattern cannot be used yet:\n\n" + "\n\n".join(problems)
                + "\n\nNothing has been moved.",
            )
            return None

        try:
            pattern_type = PatternType(self.pattern_type_combo.currentText())
            pattern = self._create_pattern(pattern_type)
            sort_by_value = self.sort_by_combo.currentText()
            sort_by = {
                "name": SortBy.NAME,
                "date_modified": SortBy.DATE_MODIFIED,
                "date_created": SortBy.DATE_CREATED,
                "size": SortBy.SIZE,
            }.get(sort_by_value, SortBy.NAME)
            sort_order = (
                SortOrder.ASCENDING if self.sort_order_combo.currentText() == "asc"
                else SortOrder.DESCENDING
            )
            folder_structure = FolderStructure(self.folder_structure_combo.currentText())
        except ValueError as e:
            QMessageBox.critical(self, "Validation Error", str(e))
            return None

        return {
            "source_folder": source_folder,
            "dest_folder": dest_folder,
            "extension": extension,
            "base_name": base_name,
            "rename_pattern": pattern,
            "sort_by": sort_by,
            "sort_order": sort_order,
            "folder_structure": folder_structure,
            "verify_hash": self.config.get("verify_hash", False),
            "base_name_folder": self.base_name_folder_check.isChecked(),
            "counter_start": self.counter_start_spin.value(),
            "name_clash": self.config.get("name_clash", NAME_CLASH_NUMBER),
        }

    @Slot()
    def _preview(self) -> None:
        """Dry run: list the planned moves in the status box without touching files."""
        op = self._collect_operation()
        if op is None:
            return

        renamer = FileRenamer(
            rename_pattern=op["rename_pattern"],
            sort_by=op["sort_by"],
            sort_order=op["sort_order"],
            folder_structure=op["folder_structure"],
            base_name_folder=op["base_name_folder"],
            counter_start=op["counter_start"],
            name_clash=op["name_clash"],
        )
        try:
            # The very plan Move and Rename would carry out
            plan = renamer.build_plan(
                op["source_folder"], op["dest_folder"], op["extension"], op["base_name"]
            )
        except Exception as e:
            QMessageBox.critical(self, "Preview Error", str(e))
            return

        self.status_listbox.clear()
        if not plan.items:
            self.add_status(f"Preview: no '{plan.extension}' files found in source folder")
            QMessageBox.information(
                self, "No Files", f"No '{plan.extension}' files were found in the source folder."
            )
            return

        for line in self._describe_plan(plan):
            self.add_status(line)
        self.add_status("Preview only — nothing has been moved.")
        self.status_listbox.scrollToTop()

        # The table: old name, new name, status, with a Move and Rename button
        # that carries out this very plan
        dialog = PreviewDialog(plan, self.theme, self)
        dialog.run_requested.connect(lambda: self._start_run(op, plan))
        dialog.finished.connect(self._on_preview_closed)
        self._preview_dialog = dialog
        dialog.open()

        if plan.blocking_reason:
            self._explain_blocked(plan.blocking_reason, plan, preview=True)

    @Slot()
    def _on_preview_closed(self) -> None:
        dialog = self._preview_dialog
        self._preview_dialog = None
        if dialog is not None:
            dialog.deleteLater()

    @staticmethod
    def _describe_plan(plan: RenamePlan) -> List[str]:
        """Status-list lines for a plan: problems first, then every planned move."""
        lines = []
        moves = plan.moves
        total = len(plan.items)
        if plan.blocking_reason:
            stuck = len(plan.invalid) + len(plan.clashes)
            lines.append(
                f"Preview: nothing would be moved. {stuck} of {total} file(s) have a problem "
                f"with their new name, marked ✖ below"
            )
        elif (
            moves
            and not any(item.subfolder for item in moves)
            and FileRenamer._same_folder(plan.source_folder, plan.dest_folder)
        ):
            lines.append(f"Preview: {len(moves)} of {total} file(s) would be renamed in {plan.dest_folder}")
        else:
            lines.append(f"Preview: {len(moves)} of {total} file(s) would be moved to {plan.dest_folder}")
        if plan.highest_existing > 0:
            lines.append(
                f"  Numbering continues at {plan.highest_existing + 1} "
                f"(highest already in the destination: {plan.highest_existing})"
            )
        if plan.kept:
            lines.append(f"  {len(plan.kept)} file(s) already fit the pattern and would be left alone")

        for item in plan.invalid:
            lines.append(f"  ✖ {item.source_name} → {item.shown_path}   (Windows cannot use this name: {item.note})")
        for item in plan.clashes:
            lines.append(f"  ✖ {item.source_name} → {item.shown_path}   ({item.note or IN_RUN})")
        for item in plan.taken:
            lines.append(f"  ✖ {item.source_name} → {item.shown_path}   ({item.note or IN_DEST})")
        for item in plan.errors:
            lines.append(f"  ✖ {item.source_name}   ({item.note})")

        for item in moves:
            note = f"   ({item.note})" if item.note else ""
            lines.append(f"  {item.source_name} → {item.shown_path}{note}")
        return lines

    def _explain_blocked(self, reason: str, plan: Optional[RenamePlan], preview: bool = False) -> None:
        """
        Tell the user why nothing can be moved, and offer the one-click fix when there is one.

        Several files getting one name can only happen with the datetime pattern
        when its counter is switched off (numbering and custom always count).
        """
        title = "Nothing would be moved" if preview else "Nothing was moved"
        can_add_counter = (
            plan is not None
            and bool(plan.clashes)
            and self.pattern_type_combo.currentText() == "datetime"
            and not self.include_counter_check.isChecked()
        )
        if can_add_counter:
            reply = QMessageBox.question(
                self,
                title,
                f"{reason}\n\nNothing has been moved.\n\n"
                f"Turn on \"Include counter\" so every file gets its own name?",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.Yes,
            )
            if reply == QMessageBox.Yes:
                self.include_counter_check.setChecked(True)
                self.add_status("\"Include counter\" switched on. Press Preview or Move and Rename again.")
                if self._preview_dialog is not None:
                    self._preview_dialog.reject()   # its table no longer matches the form
            return

        QMessageBox.critical(self, title, f"{reason}\n\nNothing has been moved.")

    @Slot()
    def _move_and_rename(self) -> None:
        """Handle move and rename operation — starts a background worker thread."""
        op = self._collect_operation()
        if op is None:
            return
        self._start_run(op)

    def _start_run(self, op: dict, plan: Optional[RenamePlan] = None) -> None:
        """
        Start the worker that moves the files

        With ``plan`` given (from the Preview's own Move and Rename button) the
        worker carries out that plan as it stands; otherwise it works one out.
        """
        if self._worker is not None or self._undo_worker is not None:
            return
        source_folder = op["source_folder"]
        dest_folder = op["dest_folder"]
        extension = op["extension"]
        base_name = op["base_name"]
        pattern = op["rename_pattern"]
        sort_by = op["sort_by"]
        sort_order = op["sort_order"]
        folder_structure = op["folder_structure"]
        verify_hash = op["verify_hash"]

        # Snapshot config values to save when the worker finishes
        self._pending_config = {
            "last_extension": extension,
            "last_rename_to": base_name,
            "sort_by": self.sort_by_combo.currentText(),
            "sort_order": self.sort_order_combo.currentText(),
            "pattern_type": self.pattern_type_combo.currentText(),
            "datetime_format": self.datetime_format_combo.currentText(),
            "include_counter": self.include_counter_check.isChecked(),
            "folder_structure": self.folder_structure_combo.currentText(),
            "base_name_folder": self.base_name_folder_check.isChecked(),
            "custom_pattern": self.custom_pattern_entry.text(),
            "counter_start": self.counter_start_spin.value(),
            "name_cleanup": self.cleanup_row.cleanup().to_dict(),
        }

        self.add_status("Starting move and rename operation...")
        self.progress_bar.setMaximum(0)
        self.progress_bar.setValue(0)
        self.progress_bar.setVisible(True)
        self.progress_label.setText("")
        self.progress_label.setVisible(True)
        self.move_button.setEnabled(False)
        self.preview_button.setEnabled(False)
        self.undo_button.setEnabled(False)
        self.cancel_button.setEnabled(True)

        self._worker = RenameWorker(
            source_folder=source_folder,
            dest_folder=dest_folder,
            extension=extension,
            base_name=base_name,
            rename_pattern=pattern,
            sort_by=sort_by,
            sort_order=sort_order,
            folder_structure=folder_structure,
            verify_hash=verify_hash,
            base_name_folder=op["base_name_folder"],
            counter_start=op["counter_start"],
            name_clash=op["name_clash"],
            plan=plan,
            undo_log=self.undo_log,
        )
        self._worker.status_updated.connect(self.add_status)
        self._worker.progress_updated.connect(self._on_worker_progress)
        self._worker.operation_finished.connect(self._on_worker_finished)
        self._worker.start()

    def add_status(self, message: str) -> None:
        """Add a status message to the listbox"""
        self.status_listbox.addItem(message)
        self.status_listbox.scrollToBottom()

    @Slot(int, int, str)
    def _on_worker_progress(self, current: int, total: int, filename: str) -> None:
        self.progress_bar.setMaximum(total)
        self.progress_bar.setValue(current)
        self.progress_label.setText(f"Processing: {filename}")

    @property
    def _busy(self) -> bool:
        """True while files are being moved, or put back."""
        return self._worker is not None or self._undo_worker is not None

    @Slot()
    def _cancel_operation(self) -> None:
        running = self._worker or self._undo_worker
        if running:
            running.cancel()
            self.cancel_button.setEnabled(False)
            self.add_status("Cancelling operation...")

    @Slot(object)
    def _on_worker_finished(self, outcome: RunOutcome) -> None:
        # run() returns right after reporting. Make sure the thread has really
        # ended before the last reference to it is dropped: destroying a QThread
        # that is still running takes the whole application down.
        worker = self._worker
        if worker is not None:
            worker.wait()
        self._worker = None

        # The run is over, so a "stop and close?" question still on screen has
        # nothing left to ask. It is taken away and counts as a No.
        if self._close_question is not None:
            self._close_question.reject()

        self._buttons_idle()

        for key, value in self._pending_config.items():
            self.config.set(key, value)
        self.config.save()

        self._show_outcome(outcome)

        if self._close_when_done:
            self._close_when_done = False
            self.close()

    def _buttons_idle(self) -> None:
        """Nothing is running: every button back to its resting state."""
        self.progress_bar.setVisible(False)
        self.progress_label.setVisible(False)
        self.move_button.setEnabled(True)
        self.preview_button.setEnabled(True)
        self.cancel_button.setEnabled(False)
        self._refresh_undo_button()

    # ── undo ─────────────────────────────────────────────────────────────────

    def _refresh_undo_button(self) -> None:
        """Undo is only offered when there is a run on record."""
        log = self.undo_log
        self.undo_button.setEnabled(bool(log))
        if log:
            self.undo_button.setToolTip(log.describe())
        else:
            self.undo_button.setToolTip("There is no run to undo")

    @Slot()
    def _undo_last_run(self) -> None:
        """Put the files of the last run back where they came from, after asking."""
        if self._worker is not None or self._undo_worker is not None:
            return
        log = self.undo_log
        if not log:
            self._refresh_undo_button()
            QMessageBox.information(self, "Undo last run", "There is no run to undo.")
            return

        reply = QMessageBox.question(
            self,
            "Undo last run",
            f"{log.describe()}\n\n"
            "Each file is moved back under its old name. A file whose old name is "
            "in use again is left where it is and reported.\n\nPut them back?",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if reply != QMessageBox.Yes:
            return

        self.status_listbox.clear()
        self.add_status("Undoing the last run...")
        self.progress_bar.setMaximum(0)
        self.progress_bar.setValue(0)
        self.progress_bar.setVisible(True)
        self.progress_label.setText("")
        self.progress_label.setVisible(True)
        self.move_button.setEnabled(False)
        self.preview_button.setEnabled(False)
        self.undo_button.setEnabled(False)
        self.cancel_button.setEnabled(True)

        self._undo_worker = UndoWorker(log)
        self._undo_worker.status_updated.connect(self.add_status)
        self._undo_worker.progress_updated.connect(self._on_worker_progress)
        self._undo_worker.undo_finished.connect(self._on_undo_finished)
        self._undo_worker.start()

    @Slot(object)
    def _on_undo_finished(self, outcome: UndoOutcome) -> None:
        worker = self._undo_worker
        if worker is not None:
            worker.wait()
        self._undo_worker = None
        if self._close_question is not None:
            self._close_question.reject()
        self._buttons_idle()

        put_back, failed = outcome.put_back, outcome.failed
        counts = [f"Put back: {put_back}"]
        if failed:
            counts.append(f"Not put back: {failed}")
        if outcome.removed_dirs:
            counts.append(f"Empty folders removed: {len(outcome.removed_dirs)}")
        summary = "\n".join(counts)

        if outcome.cancelled:
            QMessageBox.information(
                self, "Undo stopped",
                f"Stopped at your request.\n\n{summary}\n\n"
                f"{len(outcome.remaining)} file(s) are still in the destination; "
                "Undo last run will put the rest back.",
            )
        elif failed == 0:
            QMessageBox.information(self, "Undo complete", summary)
        else:
            first = outcome.first_error or "see the status list"
            QMessageBox.warning(
                self, "Undo completed with errors",
                f"{summary}\n\nFirst problem:\n{first}\n\n"
                "The files not put back stay on record, so Undo last run can be tried again "
                "once the problem is cleared.",
            )

        if self._close_when_done:
            self._close_when_done = False
            self.close()

    def _show_outcome(self, outcome: RunOutcome) -> None:
        """Tell the user how the run ended. Every run ends with a message, whatever happened."""
        if outcome.blocked:
            self._explain_blocked(outcome.blocked, outcome.plan)
            return

        moved, kept, failed = outcome.moved, outcome.kept, outcome.failed
        counts = [f"Moved and renamed: {moved}"]
        if kept:
            counts.append(f"Already named, left alone: {kept}")
        if failed:
            counts.append(f"Not moved: {failed}")
        summary = "\n".join(counts)
        untouched = "Files that were not reached have not been touched."

        if outcome.stopped:
            QMessageBox.critical(
                self,
                "The run stopped early",
                f"The run stopped because of an error:\n{outcome.stopped}\n\n{summary}\n\n{untouched}",
            )
        elif outcome.cancelled:
            self.add_status("Operation cancelled.")
            QMessageBox.information(
                self,
                "Stopped",
                f"Stopped at your request.\n\n{summary}\n\n{untouched}",
            )
        elif outcome.found == 0:
            extension = outcome.plan.extension if outcome.plan else self.ext_entry.text().strip()
            QMessageBox.information(
                self, "No Files", f"No '{extension}' files were found in the source folder."
            )
        elif failed == 0 and moved == 0:
            QMessageBox.information(
                self,
                "Nothing to do",
                f"All {kept} file(s) already fit the pattern, so nothing was renamed.",
            )
        elif failed == 0:
            QMessageBox.information(self, "Success", summary)
        else:
            first = outcome.first_error or "see the status list"
            text = f"{summary}\n\nFirst problem:\n{first}\n\nThe status list shows every file that was not moved."
            if moved > 0:
                QMessageBox.warning(self, "Completed with errors", text)
            else:
                QMessageBox.critical(self, "No files were moved", text)

    @Slot(str)
    def _on_source_dropped(self, folder: str) -> None:
        self.config.set("last_source_folder", folder)
        self.config.save()
        self.add_status(f"Source folder selected: {folder}")

    @Slot(str)
    def _on_dest_dropped(self, folder: str) -> None:
        self.config.set("last_destination_folder", folder)
        self.config.save()
        self.add_status(f"Destination folder selected: {folder}")

    def _starting_folder(self, which: str) -> str:
        """
        The folder the form starts with: the default chosen in Settings, or,
        when none is chosen, the one used last time. Browsing, dropping and
        closing only change the "last" folders, never the defaults.
        """
        return (self.config.get(f"default_{which}_folder", "")
                or self.config.get(f"last_{which}_folder", ""))

    def _show_starting_folders(self) -> None:
        self.source_entry.setText(self._starting_folder("source"))
        self.dest_entry.setText(self._starting_folder("destination"))

    def update_from_config(self) -> None:
        """Update UI fields from configuration (called after Settings is saved)"""
        self._show_starting_folders()

    def _get_current_settings(self) -> dict:
        """Get all current UI settings as a dictionary"""
        return {
            "default_source_folder": self.source_entry.text(),
            "default_destination_folder": self.dest_entry.text(),
            "last_extension": self.ext_entry.text(),
            "last_rename_to": self.rename_entry.text(),
            "sort_by": self.sort_by_combo.currentText(),
            "sort_order": self.sort_order_combo.currentText(),
            "pattern_type": self.pattern_type_combo.currentText(),
            "datetime_format": self.datetime_format_combo.currentText(),
            "include_counter": self.include_counter_check.isChecked(),
            "folder_structure": self.folder_structure_combo.currentText(),
            "base_name_folder": self.base_name_folder_check.isChecked(),
            "custom_pattern": self.custom_pattern_entry.text(),
            "counter_start": self.counter_start_spin.value(),
            "name_cleanup": self.cleanup_row.cleanup().to_dict(),
        }

    def _apply_settings(self, settings: dict) -> None:
        """Apply settings dictionary to UI"""
        if "default_source_folder" in settings:
            self.source_entry.setText(settings["default_source_folder"] or "")
        if "default_destination_folder" in settings:
            self.dest_entry.setText(settings["default_destination_folder"] or "")
        if "last_extension" in settings:
            self.ext_entry.setText(settings["last_extension"] or "")
        if "last_rename_to" in settings:
            self.rename_entry.setText(settings["last_rename_to"] or "")

        if "sort_by" in settings:
            idx = self.sort_by_combo.findText(settings["sort_by"] or "name")
            if idx >= 0:
                self.sort_by_combo.setCurrentIndex(idx)

        if "sort_order" in settings:
            idx = self.sort_order_combo.findText(settings["sort_order"] or "asc")
            if idx >= 0:
                self.sort_order_combo.setCurrentIndex(idx)

        if "pattern_type" in settings:
            idx = self.pattern_type_combo.findText(settings["pattern_type"] or "numbering")
            if idx >= 0:
                self.pattern_type_combo.setCurrentIndex(idx)

        if "datetime_format" in settings:
            idx = self.datetime_format_combo.findText(datetime_label(settings["datetime_format"] or "YYYYMMDD"))
            if idx >= 0:
                self.datetime_format_combo.setCurrentIndex(idx)

        if "include_counter" in settings:
            self.include_counter_check.setChecked(settings.get("include_counter", True))

        if "folder_structure" in settings:
            idx = self.folder_structure_combo.findText(settings["folder_structure"] or "flat")
            if idx >= 0:
                self.folder_structure_combo.setCurrentIndex(idx)

        if "base_name_folder" in settings:
            self.base_name_folder_check.setChecked(bool(settings.get("base_name_folder", False)))

        if "custom_pattern" in settings:
            self.custom_pattern_entry.setText(settings["custom_pattern"] or "{counter}")

        if "counter_start" in settings:
            self.counter_start_spin.setValue(self._as_counter_start(settings.get("counter_start", 1)))

        if "name_cleanup" in settings:
            self.cleanup_row.set_cleanup(NameCleanup.from_dict(settings.get("name_cleanup")))

        # Update pattern UI visibility
        self._on_pattern_type_changed()

    def _refresh_template_list(self, select: Optional[str] = None) -> None:
        """
        Refresh the template dropdown with the current templates

        Only the list changes. The form is left exactly as it is: loading a
        template is something the user asks for, never a side effect of
        editing, renaming, duplicating or deleting one. The signals stay
        blocked until the selection is restored, or putting it back would
        count as the user choosing that template.

        Args:
            select: Template to show as selected (default: keep the current one)
        """
        wanted = select if select is not None else self.template_combo.currentText()
        self.template_combo.blockSignals(True)
        try:
            self.template_combo.clear()
            self.template_combo.addItems(self.template_manager.get_template_names())
            idx = self.template_combo.findText(wanted)
            if idx >= 0:
                self.template_combo.setCurrentIndex(idx)
        finally:
            self.template_combo.blockSignals(False)

    @Slot()
    def _load_template(self) -> None:
        """Load selected template and apply settings"""
        template_name = self.template_combo.currentText()
        if not template_name:
            QMessageBox.warning(self, "No Template Selected", "Please select a template to load.")
            return

        template = self.template_manager.get_template(template_name)
        if template:
            self._apply_settings(template)
            self.config.set("last_template", template_name)
            self.config.save()
            self.add_status(f"Template '{template_name}' loaded successfully.")
        else:
            QMessageBox.critical(self, "Error", f"Template '{template_name}' not found.")

    @Slot()
    def _save_template(self) -> None:
        """Save current settings as a template"""
        from ui.save_template_dialog_qt import SaveTemplateDialogQt
        dialog = SaveTemplateDialogQt(self, self)
        dialog.exec()

    @Slot()
    def _manage_templates(self) -> None:
        """Open template management dialog"""
        from ui.manage_templates_dialog_qt import ManageTemplatesDialogQt
        dialog = ManageTemplatesDialogQt(self, self)
        dialog.exec()

    def _ask_stop_and_close(self) -> bool:
        """
        Ask whether to stop the run and close the window

        Returns:
            True only for a Yes given while the run is still going. If the run
            ends while the question is on screen, the question is taken away
            (see _on_worker_finished) and that counts as a No.
        """
        done, total = self.progress_bar.value(), self.progress_bar.maximum()
        where = f"File {done} of {total} is being moved." if total > 0 else "Files are still being moved."
        box = QMessageBox(
            QMessageBox.Question,
            "Files are still being moved",
            f"{where}\n\nStop after the current file and close?",
            QMessageBox.Yes | QMessageBox.No,
            self,
        )
        box.setDefaultButton(QMessageBox.No)
        self._close_question = box
        try:
            box.exec()
        finally:
            self._close_question = None

        clicked = box.clickedButton()
        said_yes = clicked is not None and box.standardButton(clicked) == QMessageBox.Yes
        return said_yes and self._busy

    def closeEvent(self, event: QCloseEvent) -> None:
        """Save all current UI state when the window is closed"""
        # Never close while files are moving: the worker thread would be torn
        # down mid-file. Ask, stop after the current file, then close by itself.
        # A run counts as going until _on_worker_finished has dealt with it.
        if self._busy:
            if not self._close_when_done and self._close_question is None and self._ask_stop_and_close():
                self._close_when_done = True
                self._cancel_operation()
                self.add_status("Closing as soon as the current file is finished...")
            event.ignore()
            return

        settings = self._get_current_settings()
        # The form's folders are remembered as the "last" ones; the defaults
        # chosen in Settings are left as they are.
        settings["last_source_folder"] = settings.pop("default_source_folder")
        settings["last_destination_folder"] = settings.pop("default_destination_folder")
        self.config.update(settings)
        self.config.set("last_template", self.template_combo.currentText())
        self.config.save()
        super().closeEvent(event)
