"""Theme and styling management for File Rename Mover application (PySide6 version)"""

import os
import sys
import tempfile
from typing import Dict

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPolygonF


_arrow_paths: Dict[str, str] = {}


def _app_folder() -> str:
    """The folder the app lives in (next to the EXE when built, the project folder otherwise)"""
    if getattr(sys, 'frozen', False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def make_arrow_icon(color: str, name: str = "combo_arrow") -> str:
    """
    Return the path (forward slashes) of a small down-pointing triangle PNG.

    Qt style sheets cannot draw a triangle from CSS borders on a combo box
    arrow (it renders as a solid rectangle), so the arrow has to be a real
    image. It is drawn once, the first time it is needed, and kept in the app's
    own folder like the settings are, so each dialog that opens reuses it and
    nothing is written to the Windows temp folder. Only if the app folder
    cannot be written to does it fall back to the temp folder.
    Returns "" if the file cannot be written (the combo then just shows no arrow).
    """
    key = f"{name}_{color}"
    cached = _arrow_paths.get(key)
    if cached is not None and (cached == "" or os.path.exists(cached)):
        return cached

    file_name = f"{name}_{color.lstrip('#')}.png"
    path = os.path.join(_app_folder(), file_name)
    if not os.path.exists(path):
        path = _draw_arrow(color, path) or _draw_arrow(color, os.path.join(tempfile.gettempdir(), f"FileRenameMover_{file_name}"))
    path = path.replace("\\", "/") if path else ""
    _arrow_paths[key] = path
    return path


def _draw_arrow(color: str, path: str) -> str:
    """Draw the arrow to ``path``; returns the path, or "" if it could not be written"""
    width, height = 12, 8
    image = QImage(width, height, QImage.Format_ARGB32)
    image.fill(Qt.transparent)

    painter = QPainter(image)
    painter.setRenderHint(QPainter.Antialiasing)
    painter.setPen(Qt.NoPen)
    painter.setBrush(QColor(color))
    painter.drawPolygon(QPolygonF([
        QPointF(1, 1.5), QPointF(width - 1, 1.5), QPointF(width / 2, height - 1)
    ]))
    painter.end()

    return path if image.save(path) else ""


class Theme:
    """Base theme class"""

    def __init__(self):
        self.colors: Dict[str, str] = {}
        self.fonts: Dict[str, tuple] = {}

    def get_stylesheet(self) -> str:
        """Get QSS stylesheet for this theme"""
        raise NotImplementedError


class DarkRedTheme(Theme):
    """Dark theme with red accents"""

    def __init__(self):
        super().__init__()
        self.colors = {
            'background': '#1a1a1a',
            'foreground': '#ff4444',
            'input_bg': '#2d2d2d',
            'input_fg': '#ffffff',
            'button_bg': '#ff4444',
            'button_fg': '#ffffff',
            'button_active': '#cc3333',
            'button_hover': '#ff6666',
            'accent': '#333333',
            'insert_cursor': '#ff4444',
            'select_bg': '#ff4444',
            'select_fg': '#ffffff',
            'scrollbar_bg': '#333333',
            'scrollbar_trough': '#1a1a1a',
            'border': '#444444',
            'disabled_bg': '#1f1f1f',
            'disabled_fg': '#666666'
        }

        self.fonts = {
            'default': ('Arial', 10),
            'bold': ('Arial', 12, 'bold'),
            'title': ('Arial', 14, 'bold'),
            'italic': ('Arial', 9, 'italic'),
            'button': ('Arial', 12, 'bold')
        }

    def get_stylesheet(self) -> str:
        """Get QSS stylesheet for dark red theme"""
        arrow_path = make_arrow_icon(self.colors['foreground'])
        return f"""
            /* Main Window and Widgets */
            QMainWindow, QWidget {{
                background-color: {self.colors['background']};
                color: {self.colors['foreground']};
                font-family: Arial;
                font-size: 10pt;
            }}

            /* Labels */
            QLabel {{
                color: {self.colors['foreground']};
                background-color: transparent;
            }}

            /* Line Edit (Text Input) */
            QLineEdit {{
                background-color: {self.colors['input_bg']};
                color: {self.colors['input_fg']};
                border: 1px solid {self.colors['border']};
                border-radius: 3px;
                padding: 5px;
                selection-background-color: {self.colors['select_bg']};
                selection-color: {self.colors['select_fg']};
            }}

            QLineEdit:focus {{
                border: 1px solid {self.colors['foreground']};
            }}

            QLineEdit:disabled {{
                background-color: {self.colors['disabled_bg']};
                color: {self.colors['disabled_fg']};
            }}

            /* Push Button */
            QPushButton {{
                background-color: {self.colors['button_bg']};
                color: {self.colors['button_fg']};
                border: none;
                border-radius: 3px;
                padding: 8px 16px;
                font-weight: bold;
                font-size: 12pt;
            }}

            QPushButton:hover {{
                background-color: {self.colors['button_hover']};
            }}

            QPushButton:pressed {{
                background-color: {self.colors['button_active']};
            }}

            QPushButton:disabled {{
                background-color: {self.colors['disabled_bg']};
                color: {self.colors['disabled_fg']};
            }}

            /* Small buttons (browse buttons) */
            QPushButton[cssClass="browse"] {{
                padding: 5px 10px;
                min-width: 30px;
                font-weight: normal;
                font-size: 10pt;
            }}

            /* Combo Box */
            QComboBox {{
                background-color: {self.colors['input_bg']};
                color: {self.colors['input_fg']};
                border: 1px solid {self.colors['border']};
                border-radius: 3px;
                padding: 5px;
                min-height: 20px;
            }}

            QComboBox:hover {{
                border: 1px solid {self.colors['foreground']};
            }}

            QComboBox::drop-down {{
                border: none;
                width: 20px;
            }}

            QComboBox::down-arrow {{
                image: url({arrow_path});
                width: 12px;
                height: 8px;
                margin-right: 5px;
            }}

            QComboBox QAbstractItemView {{
                background-color: {self.colors['input_bg']};
                color: {self.colors['input_fg']};
                selection-background-color: {self.colors['select_bg']};
                selection-color: {self.colors['select_fg']};
                border: 1px solid {self.colors['border']};
            }}

            /* Check Box */
            QCheckBox {{
                color: {self.colors['foreground']};
                spacing: 8px;
            }}

            QCheckBox::indicator {{
                width: 16px;
                height: 16px;
                border: 1px solid {self.colors['border']};
                border-radius: 3px;
                background-color: {self.colors['input_bg']};
            }}

            QCheckBox::indicator:checked {{
                background-color: {self.colors['foreground']};
                border-color: {self.colors['foreground']};
            }}

            QCheckBox::indicator:hover {{
                border-color: {self.colors['foreground']};
            }}

            /* List Widget */
            QListWidget {{
                background-color: {self.colors['input_bg']};
                color: {self.colors['input_fg']};
                border: 1px solid {self.colors['border']};
                border-radius: 3px;
                selection-background-color: {self.colors['select_bg']};
                selection-color: {self.colors['select_fg']};
            }}

            QListWidget::item {{
                padding: 3px;
            }}

            QListWidget::item:selected {{
                background-color: {self.colors['select_bg']};
                color: {self.colors['select_fg']};
            }}

            QListWidget::item:hover {{
                background-color: {self.colors['accent']};
            }}

            /* Table (the Preview) */
            QTableWidget {{
                background-color: {self.colors['input_bg']};
                color: {self.colors['input_fg']};
                border: 1px solid {self.colors['border']};
                border-radius: 3px;
                gridline-color: {self.colors['border']};
                selection-background-color: {self.colors['select_bg']};
                selection-color: {self.colors['select_fg']};
            }}

            QTableWidget::item {{
                padding: 3px 6px;
            }}

            QTableWidget::item:selected {{
                background-color: {self.colors['select_bg']};
                color: {self.colors['select_fg']};
            }}

            QHeaderView::section {{
                background-color: {self.colors['accent']};
                color: {self.colors['foreground']};
                font-weight: bold;
                padding: 4px 6px;
                border: none;
                border-right: 1px solid {self.colors['border']};
                border-bottom: 1px solid {self.colors['border']};
            }}

            QTableCornerButton::section {{
                background-color: {self.colors['accent']};
                border: none;
            }}

            /* Text Edit */
            QTextEdit {{
                background-color: {self.colors['input_bg']};
                color: {self.colors['input_fg']};
                border: 1px solid {self.colors['border']};
                border-radius: 3px;
                selection-background-color: {self.colors['select_bg']};
                selection-color: {self.colors['select_fg']};
            }}

            /* Scroll Bar */
            QScrollBar:vertical {{
                background-color: {self.colors['scrollbar_trough']};
                width: 12px;
                margin: 0;
            }}

            QScrollBar::handle:vertical {{
                background-color: {self.colors['scrollbar_bg']};
                min-height: 20px;
                border-radius: 6px;
                margin: 2px;
            }}

            QScrollBar::handle:vertical:hover {{
                background-color: {self.colors['foreground']};
            }}

            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
                height: 0;
            }}

            QScrollBar:horizontal {{
                background-color: {self.colors['scrollbar_trough']};
                height: 12px;
                margin: 0;
            }}

            QScrollBar::handle:horizontal {{
                background-color: {self.colors['scrollbar_bg']};
                min-width: 20px;
                border-radius: 6px;
                margin: 2px;
            }}

            QScrollBar::handle:horizontal:hover {{
                background-color: {self.colors['foreground']};
            }}

            QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{
                width: 0;
            }}

            /* Scroll Area */
            QScrollArea {{
                background-color: {self.colors['background']};
                border: none;
            }}

            /* Group Box */
            QGroupBox {{
                color: {self.colors['foreground']};
                border: 1px solid {self.colors['border']};
                border-radius: 5px;
                margin-top: 10px;
                padding-top: 10px;
            }}

            QGroupBox::title {{
                subcontrol-origin: margin;
                left: 10px;
                padding: 0 5px;
            }}

            /* Dialog */
            QDialog {{
                background-color: {self.colors['background']};
            }}

            /* Message Box */
            QMessageBox {{
                background-color: {self.colors['background']};
            }}

            QMessageBox QLabel {{
                color: {self.colors['input_fg']};
            }}

            /* Input Dialog */
            QInputDialog {{
                background-color: {self.colors['background']};
            }}

            /* Spin Box (Counter starts at) */
            QSpinBox {{
                background-color: {self.colors['input_bg']};
                color: {self.colors['input_fg']};
                border: 1px solid {self.colors['border']};
                border-radius: 3px;
                padding: 5px;
                min-height: 20px;
            }}

            QSpinBox:focus {{
                border: 1px solid {self.colors['foreground']};
            }}

            /* Tool button with a menu (Insert item) */
            QToolButton {{
                background-color: {self.colors['button_bg']};
                color: {self.colors['button_fg']};
                border: none;
                border-radius: 3px;
                padding: 5px 10px;
                font-size: 10pt;
            }}

            QToolButton:hover {{
                background-color: {self.colors['button_hover']};
            }}

            QToolButton::menu-indicator {{
                image: none;
                width: 0px;
            }}

            QMenu {{
                background-color: {self.colors['input_bg']};
                color: {self.colors['input_fg']};
                border: 1px solid {self.colors['border']};
                padding: 4px;
            }}

            QMenu::item {{
                padding: 5px 24px 5px 12px;
            }}

            QMenu::item:selected {{
                background-color: {self.colors['select_bg']};
                color: {self.colors['select_fg']};
            }}

            QMenu::separator {{
                height: 1px;
                background: {self.colors['border']};
                margin: 4px 8px;
            }}

            /* Tool Tip */
            QToolTip {{
                background-color: {self.colors['input_bg']};
                color: {self.colors['input_fg']};
                border: 1px solid {self.colors['border']};
                padding: 5px;
            }}

            /* Frame */
            QFrame {{
                background-color: transparent;
            }}

            /* Section title style */
            QLabel[cssClass="title"] {{
                font-size: 14pt;
                font-weight: bold;
            }}

            QLabel[cssClass="section-title"] {{
                font-size: 12pt;
                font-weight: bold;
            }}

            QLabel[cssClass="italic"] {{
                font-style: italic;
                font-size: 9pt;
            }}
        """


class ThemeManager:
    """Manages application themes"""

    THEMES = {
        'dark_red': DarkRedTheme,
    }

    def __init__(self, theme_name: str = 'dark_red'):
        """
        Initialize theme manager

        Args:
            theme_name: Name of theme to use
        """
        self.current_theme = None
        self.set_theme(theme_name)

    def set_theme(self, theme_name: str) -> None:
        """
        Set the current theme

        Args:
            theme_name: Name of theme to apply

        Raises:
            ValueError: If theme doesn't exist
        """
        if theme_name not in self.THEMES:
            raise ValueError(f"Theme '{theme_name}' not found")

        theme_class = self.THEMES[theme_name]
        self.current_theme = theme_class()

    def get_stylesheet(self) -> str:
        """Get the current theme's stylesheet"""
        return self.current_theme.get_stylesheet()

    def get_color(self, color_name: str) -> str:
        """
        Get a color value from current theme

        Args:
            color_name: Name of color

        Returns:
            Color hex code
        """
        return self.current_theme.colors.get(color_name, '#000000')

    def get_font(self, font_name: str) -> tuple:
        """
        Get a font tuple from current theme

        Args:
            font_name: Name of font

        Returns:
            Font tuple (family, size, style)
        """
        return self.current_theme.fonts.get(font_name, ('Arial', 10))

    def get_all_colors(self) -> Dict[str, str]:
        """Get all colors from current theme"""
        return self.current_theme.colors.copy()

    def get_all_fonts(self) -> Dict[str, tuple]:
        """Get all fonts from current theme"""
        return self.current_theme.fonts.copy()
