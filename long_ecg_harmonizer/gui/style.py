"""Colours and Qt style sheet shared by the widgets.

0.7: palette aligned with the other CVDLink applications (CVDLINK ECG semi-automatic annotator):
teal header/accent, light blue-grey panels, white cards, dark-teal text.
The Good/Medium/Bad class colours are unchanged so that figures and exported plots stay comparable.
"""
from PySide6 import QtGui

# ---- quality classes (unchanged)
GOOD, MEDIUM, BAD = "#2f9e5b", "#e3a52b", "#d64545"
COLORS = {0: "#c8ced8", 1: GOOD, 2: MEDIUM, 3: BAD}
NAMES = {0: "–", 1: "Good", 2: "Medium", 3: "Bad"}

# ---- CVDLink application palette
TEAL = "#2d7a80"          # header, primary buttons, accent
TEAL_LIGHT = "#3ba0a8"    # hover, selected navigation item
TEAL_DARK = "#1d383b"     # dark text, status bar, pressed state
BG = "#f4f8f9"            # side panels
PANEL = "#f7fbfb"         # inner panels, table headers
CARD = "#ffffff"          # cards, inputs, plots
BORDER = "#c8dde0"        # borders
MUTED = "#55777b"         # captions, secondary text
DISABLED = "#b8c2c4"      # disabled buttons
DANGER = "#a63d40"        # delete / cancel
IN_PROGRESS = "#d9822b"   # running state

TRACE = TEAL_DARK
ACCENT = TEAL
CAPTION = f"color:{MUTED};font-weight:600"


def qcolor(code: int, alpha: int = 255) -> QtGui.QColor:
    c = QtGui.QColor(COLORS[code])
    c.setAlpha(alpha)
    return c


def rgba_table(alpha: int) -> "list[tuple[int,int,int,int]]":
    out = []
    for k in range(4):
        c = QtGui.QColor(COLORS[k])
        out.append((c.red(), c.green(), c.blue(), 0 if k == 0 else alpha))
    return out


def accent_rgba(alpha: int) -> "tuple[int,int,int,int]":
    c = QtGui.QColor(ACCENT)
    return c.red(), c.green(), c.blue(), alpha


STYLE = f"""
QMainWindow, QWidget {{ font-size: 9pt; color: {TEAL_DARK}; }}
QMainWindow {{ background: {TEAL}; }}
QMainWindow::separator {{ background: {TEAL}; width: 6px; height: 6px; }}
QMenuBar {{ background: {TEAL}; color: white; padding: 2px; }}
QMenuBar::item {{ background: transparent; color: white; padding: 3px 9px; border-radius: 4px; }}
QMenuBar::item:selected {{ background: {TEAL_LIGHT}; }}
QMenu {{ background: {CARD}; border: 1px solid {BORDER}; }}
QMenu::item {{ padding: 4px 22px 4px 18px; }}
QMenu::item:selected {{ background: {TEAL}; color: white; }}
QMenu::separator {{ height: 1px; background: {BORDER}; margin: 3px 6px; }}
QToolBar {{ spacing: 4px; padding: 4px 6px; border: 0; background: {TEAL}; }}
QToolBar QLabel {{ color: white; font-weight: 600; }}
QToolBar QLabel#logo {{ background: {CARD}; border-radius: 6px; padding: 3px 10px; margin: 0 4px 0 8px; }}
QToolBar::separator {{ background: {TEAL_LIGHT}; width: 1px; margin: 3px 4px; }}
QToolButton {{ padding: 3px 9px; border: 1px solid {CARD}; border-radius: 4px; background: {CARD}; color: {TEAL}; }}
QToolButton:hover {{ background: {PANEL}; border-color: {TEAL_LIGHT}; }}
QToolButton:checked {{ background: {TEAL_DARK}; color: white; border-color: {TEAL_DARK}; }}
QToolButton:pressed {{ background: {TEAL_DARK}; color: white; }}
QToolButton:disabled {{ background: {DISABLED}; color: {PANEL}; border-color: {DISABLED}; }}
QDockWidget {{ color: white; }}
QDockWidget::title {{ background: {TEAL}; color: white; padding: 5px 6px; font-weight: 600; }}
QDockWidget > QWidget, QScrollArea, QScrollArea > QWidget > QWidget {{ background: {BG}; }}
QGroupBox {{ font-weight: 600; color: {TEAL_DARK}; background: {CARD}; border: 1px solid {BORDER};
            border-radius: 6px; margin-top: 10px; padding: 8px 6px 6px 6px; }}
QGroupBox::title {{ subcontrol-origin: margin; left: 8px; padding: 0 4px; color: {TEAL_DARK}; }}
QLabel {{ background: transparent; }}
QPushButton {{ background: {TEAL}; color: white; border: 1px solid {TEAL}; border-radius: 4px; padding: 3px 10px; }}
QPushButton:hover {{ background: {TEAL_LIGHT}; border-color: {TEAL_LIGHT}; }}
QPushButton:pressed {{ background: {TEAL_DARK}; border-color: {TEAL_DARK}; }}
QPushButton:disabled {{ background: {DISABLED}; border-color: {DISABLED}; color: {PANEL}; }}
QPushButton#secondary {{ background: {CARD}; color: {TEAL}; border: 1px solid {TEAL}; }}
QPushButton#secondary:hover {{ background: {PANEL}; }}
QPushButton#primary {{ background: {TEAL}; color: white; }}
QPushButton#danger {{ background: {DANGER}; border-color: {DANGER}; color: white; }}
QPushButton#danger:hover {{ background: #bf4a4d; border-color: #bf4a4d; }}
QComboBox, QLineEdit, QSpinBox, QDoubleSpinBox {{ background: {CARD}; border: 1px solid {BORDER}; border-radius: 4px;
            padding: 2px 4px; selection-background-color: {TEAL}; }}
QComboBox:focus, QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus {{ border-color: {TEAL}; }}
QComboBox QAbstractItemView {{ background: {CARD}; selection-background-color: {TEAL}; selection-color: white; }}
QSlider::groove:horizontal {{ height: 4px; background: {BORDER}; border-radius: 2px; }}
QSlider::sub-page:horizontal {{ background: {TEAL}; border-radius: 2px; }}
QSlider::handle:horizontal {{ background: {TEAL}; border: 2px solid {CARD}; width: 12px; margin: -6px 0; border-radius: 7px; }}
QSlider::handle:horizontal:hover {{ background: {TEAL_LIGHT}; }}
QTableWidget, QTableView, QListWidget, QTreeWidget {{ background: {CARD}; gridline-color: {PANEL};
            border: 1px solid {BORDER}; font-size: 8.5pt; selection-background-color: {TEAL_LIGHT}; selection-color: white; }}
QHeaderView::section {{ background: {PANEL}; border: 0; border-bottom: 1px solid {BORDER}; padding: 3px;
            font-weight: 600; color: {TEAL_DARK}; }}
QTabWidget::pane {{ border: 1px solid {BORDER}; background: {CARD}; }}
QTabBar::tab {{ background: {PANEL}; color: {MUTED}; padding: 4px 10px; border: 1px solid {BORDER}; border-bottom: 0; }}
QTabBar::tab:selected {{ background: {TEAL}; color: white; }}
QProgressBar {{ background: {CARD}; border: 1px solid {BORDER}; border-radius: 4px; text-align: center; color: {TEAL_DARK}; }}
QProgressBar::chunk {{ background: {TEAL_LIGHT}; border-radius: 3px; }}
QScrollBar:vertical {{ background: {BG}; width: 10px; margin: 0; }}
QScrollBar::handle:vertical {{ background: {BORDER}; border-radius: 4px; min-height: 24px; }}
QScrollBar:horizontal {{ background: {BG}; height: 10px; margin: 0; }}
QScrollBar::handle:horizontal {{ background: {BORDER}; border-radius: 4px; min-width: 24px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QToolTip {{ background: {TEAL_DARK}; color: white; border: 0; padding: 4px; }}
QStatusBar {{ background: {TEAL_DARK}; color: {BG}; }}
QStatusBar QLabel {{ color: {BG}; }}
QDialog {{ background: {BG}; }}
"""
