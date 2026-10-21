"""Dark charcoal theme with an ember-orange accent (matches the app icon).
Status readouts are solid light text with a coloured dot in front - never tinted text."""
from PyQt6.QtGui import QColor, QPalette

COLORS = {
    "bg":        "#17181c",
    "bg_mid":    "#1e2026",
    "card":      "#272a32",
    "card_hi":   "#31343e",
    "fg":        "#e7e8ec",
    "fg_dim":    "#9a9eaa",
    "accent":    "#ff6a2b",
    "accent_hi": "#ff8650",
    "accent_lo": "#4a2e20",      # selection fill
    "ok":        "#3ddc84",
    "warn":      "#ffc247",
    "danger":    "#ff6b6b",
    "border":    "#3b3f4a",
    "line":      "#2d3039",
}
C = COLORS


def dot(kind: str, text: str) -> str:
    """Rich-text status line: coloured ● then solid light text. kind = a COLORS key."""
    safe = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    return f'<span style="color:{C[kind]};">●</span>&nbsp; {safe}'


STYLESHEET = f"""
* {{ font-family: "Segoe UI"; font-size: 10pt; }}
QMainWindow, QDialog, QWidget {{ background-color: {C['bg']}; color: {C['fg']}; }}
QLabel {{ background: transparent; }}
QLabel#dim {{ color: {C['fg_dim']}; }}
QLabel#value {{ color: {C['fg']}; font-weight: 600; }}
QToolTip {{ background: {C['card_hi']}; color: {C['fg']}; border: 1px solid {C['border']}; padding: 4px; }}

QTabWidget::pane {{ border: 1px solid {C['line']}; background: {C['bg']}; top: -1px; }}
QTabBar::tab {{ background: {C['bg_mid']}; color: {C['fg_dim']}; padding: 9px 22px;
    border: 1px solid {C['line']}; border-bottom: none; margin-right: 2px;
    border-top-left-radius: 6px; border-top-right-radius: 6px; }}
QTabBar::tab:selected {{ background: {C['card']}; color: {C['fg']}; border-bottom: 2px solid {C['accent']}; }}
QTabBar::tab:hover:!selected {{ color: {C['fg']}; }}

QGroupBox {{ background: {C['bg_mid']}; border: 1px solid {C['line']}; border-radius: 8px;
    margin-top: 14px; padding: 14px 12px 10px 12px; }}
QGroupBox::title {{ subcontrol-origin: margin; left: 12px; padding: 0 6px; color: {C['accent_hi']};
    background: {C['bg']}; font-weight: 600; }}

QPushButton {{ background: {C['card']}; color: {C['fg']}; border: 1px solid {C['border']};
    border-radius: 6px; padding: 7px 16px; min-height: 18px; }}
QPushButton:hover {{ background: {C['card_hi']}; border-color: {C['accent']}; }}
QPushButton:pressed {{ background: {C['accent_lo']}; }}
QPushButton:disabled {{ color: {C['fg_dim']}; background: {C['bg_mid']}; border-color: {C['line']}; }}
QPushButton#primary {{ background: {C['accent']}; color: {C['bg']}; border: 1px solid {C['accent_hi']}; font-weight: 700; }}
QPushButton#primary:hover {{ background: {C['accent_hi']}; }}
QPushButton#primary:disabled {{ background: {C['accent_lo']}; color: {C['fg_dim']}; border-color: {C['line']}; }}
QToolButton {{ background: {C['card']}; color: {C['fg']}; border: 1px solid {C['border']};
    border-radius: 6px; padding: 7px 16px; }}
QToolButton:hover {{ background: {C['card_hi']}; border-color: {C['accent']}; }}
QToolButton::menu-indicator {{ image: none; width: 0; }}

QLineEdit, QSpinBox, QComboBox {{ background: {C['bg_mid']}; color: {C['fg']}; border: 1px solid {C['border']};
    border-radius: 6px; padding: 6px 8px; selection-background-color: {C['accent']}; selection-color: {C['bg']}; }}
QLineEdit:focus, QSpinBox:focus, QComboBox:focus {{ border-color: {C['accent']}; }}
QComboBox::drop-down {{ border: none; width: 22px; }}
QComboBox QAbstractItemView {{ background: {C['bg_mid']}; color: {C['fg']}; border: 1px solid {C['border']};
    selection-background-color: {C['accent_lo']}; selection-color: {C['fg']}; outline: 0; }}
QSpinBox::up-button, QSpinBox::down-button {{ width: 16px; border: none; background: {C['card']}; }}

QTableView {{ background: {C['bg_mid']}; alternate-background-color: #22242b; color: {C['fg']};
    gridline-color: {C['line']}; border: 1px solid {C['line']}; border-radius: 6px;
    selection-background-color: {C['accent_lo']}; selection-color: {C['fg']}; outline: 0; }}
QTableView::item {{ padding: 4px 8px; }}
QTableView::indicator {{ width: 15px; height: 15px; border: 1px solid {C['border']}; border-radius: 3px; background: {C['bg']}; }}
QTableView::indicator:checked {{ background: {C['accent']}; border-color: {C['accent_hi']}; }}
QHeaderView::section {{ background: {C['card']}; color: {C['fg']}; padding: 7px 8px; border: none;
    border-right: 1px solid {C['line']}; border-bottom: 2px solid {C['border']}; font-weight: 600; }}
QTableCornerButton::section {{ background: {C['card']}; border: none; }}

QFrame#tile {{ background: {C['bg_mid']}; border: 1px solid {C['line']}; border-top: 2px solid {C['accent']};
    border-radius: 8px; }}
QLabel#tilevalue {{ color: {C['fg']}; font-size: 20pt; font-weight: 700; }}
QTreeWidget {{ background: {C['bg_mid']}; alternate-background-color: #22242b; color: {C['fg']};
    border: 1px solid {C['line']}; border-radius: 6px; outline: 0;
    selection-background-color: {C['accent_lo']}; selection-color: {C['fg']}; }}
QTreeWidget::item {{ padding: 3px 4px; }}
QProgressBar {{ background: {C['bg']}; border: 1px solid {C['border']}; border-radius: 6px; height: 20px;
    text-align: center; color: {C['fg']}; }}
QProgressBar::chunk {{ background: {C['accent']}; border-radius: 5px; }}

QCheckBox {{ spacing: 8px; background: transparent; }}
QCheckBox::indicator {{ width: 15px; height: 15px; border: 1px solid {C['border']}; border-radius: 3px; background: {C['bg']}; }}
QCheckBox::indicator:checked {{ background: {C['accent']}; border-color: {C['accent_hi']}; }}

QScrollBar:vertical {{ background: {C['bg']}; width: 12px; margin: 0; }}
QScrollBar::handle:vertical {{ background: {C['card_hi']}; border-radius: 5px; min-height: 28px; }}
QScrollBar::handle:vertical:hover {{ background: {C['border']}; }}
QScrollBar:horizontal {{ background: {C['bg']}; height: 12px; margin: 0; }}
QScrollBar::handle:horizontal {{ background: {C['card_hi']}; border-radius: 5px; min-width: 28px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}

QMenu {{ background: {C['bg_mid']}; color: {C['fg']}; border: 1px solid {C['border']}; padding: 4px; }}
QMenu::item {{ padding: 6px 22px; border-radius: 4px; }}
QMenu::item:selected {{ background: {C['accent_lo']}; }}
QStatusBar {{ background: {C['bg_mid']}; color: {C['fg_dim']}; border-top: 1px solid {C['line']}; }}
QStatusBar::item {{ border: none; }}
QMessageBox {{ background: {C['bg']}; }}
"""


def apply(app) -> None:
    """Fusion style (native Windows paints per-cell selection frames) + dark palette + QSS."""
    app.setStyle("Fusion")
    pal = QPalette()
    for role, key in [(QPalette.ColorRole.Window, "bg"), (QPalette.ColorRole.WindowText, "fg"),
                      (QPalette.ColorRole.Base, "bg_mid"), (QPalette.ColorRole.AlternateBase, "card"),
                      (QPalette.ColorRole.Text, "fg"), (QPalette.ColorRole.Button, "card"),
                      (QPalette.ColorRole.ButtonText, "fg"), (QPalette.ColorRole.ToolTipBase, "card_hi"),
                      (QPalette.ColorRole.ToolTipText, "fg"), (QPalette.ColorRole.Highlight, "accent"),
                      (QPalette.ColorRole.HighlightedText, "bg"), (QPalette.ColorRole.PlaceholderText, "fg_dim")]:
        pal.setColor(role, QColor(C[key]))
    app.setPalette(pal)
    app.setStyleSheet(STYLESHEET)
