"""课序的固定浅色主题。普通 Qt 控件与手绘周表使用同一套颜色。"""

from pathlib import Path

from PySide6.QtCore import QDir, Qt
from PySide6.QtGui import QColor, QFont, QPalette
from PySide6.QtWidgets import QApplication

from models import normalize_color


LIGHT = {
    "bg": "#FFFFFF", "surface": "#FFFFFF", "sidebar": "#F7F8FA",
    "sidebar_line": "#EAECEF", "header": "#FAFAFA", "today": "#F8FAFC", "today_hover": "#F1F5F9",
    "text": "#1F2329", "muted": "#646A73", "hint": "#8F959E",
    "line": "#F0F2F5", "divider": "#E4E7EC", "accent": "#2563EB",
    "accent_soft": "#EFF6FF", "accent_hover": "#1D55D0", "hover": "#F2F5F9",
}

# 底色、强调色和同色系文字色；存储层负责把旧备份中的色名转换为这里的键。
COURSE_COLORS = {
    "sky_blue": ("#EFF6FF", "#2563EB", "#1E3A8A"),
    "mint_green": ("#ECFDF5", "#059669", "#064E3B"),
    "lavender": ("#F5F3FF", "#7C3AED", "#4C1D95"),
    "coral_orange": ("#FFF7ED", "#EA580C", "#7C2D12"),
    "cherry_pink": ("#FDF2F8", "#DB2777", "#831843"),
    "amber_yellow": ("#FEFCE8", "#CA8A04", "#713F12"),
    "jade_teal": ("#F0FDFA", "#0D9488", "#115E59"),
    "mist_blue": ("#F1F5F9", "#475569", "#1E293B"),
}


def colors() -> dict[str, str]:
    return LIGHT


def course_colors(key: str) -> tuple[str, str]:
    background, accent, _ = COURSE_COLORS[normalize_color(key)]
    return background, accent


def course_ink(key: str) -> str:
    return COURSE_COLORS[normalize_color(key)][2]


def apply_light_theme(app: QApplication) -> None:
    app.styleHints().setColorScheme(Qt.ColorScheme.Light)
    app.setStyle("Fusion")
    font = QFont()
    font.setFamilies(["Microsoft YaHei UI", "Segoe UI", "PingFang SC", "Microsoft YaHei"])
    font.setPointSize(10)
    app.setFont(font)

    # 下拉列表、日期选择器及文件对话框也会读取 QPalette，而非只读取 QSS。
    p = app.style().standardPalette()
    role = QPalette.ColorRole
    for name, token in {
        role.Window: "surface", role.Base: "surface", role.Button: "surface",
        role.AlternateBase: "header", role.ToolTipBase: "surface",
        role.WindowText: "text", role.Text: "text", role.ButtonText: "text",
        role.ToolTipText: "text", role.PlaceholderText: "hint",
        role.Highlight: "accent", role.HighlightedText: "surface",
        role.Accent: "accent", role.Link: "accent", role.LinkVisited: "accent",
        role.Light: "surface", role.Midlight: "line", role.Mid: "divider",
        role.Dark: "hint", role.BrightText: "surface",
    }.items():
        p.setColor(name, QColor(LIGHT[token]))
    for text_role in (role.WindowText, role.Text, role.ButtonText):
        p.setColor(QPalette.ColorGroup.Disabled, text_role, QColor(LIGHT["hint"]))
    app.setPalette(p)
    app.setStyleSheet(app_stylesheet())


def app_stylesheet() -> str:
    c = colors()
    QDir.setSearchPaths("courseicons", [str(Path(__file__).with_name("icons"))])
    return f"""
    QWidget {{ color: {c['text']}; }}
    QMainWindow, QDialog {{ background-color: {c['bg']}; }}
    QDialog QLabel {{ background: transparent; }}
    QPushButton, QToolButton {{ background: {c['surface']}; border: 1px solid {c['divider']};
        border-radius: 7px; padding: 6px 10px; }}
    QPushButton:hover, QToolButton:hover {{ background: {c['hover']}; }}
    QPushButton:pressed, QToolButton:pressed, QPushButton:checked, QToolButton:checked {{
        background: {c['accent_soft']}; color: {c['accent']}; }}
    QPushButton:focus, QToolButton:focus {{ border-color: {c['accent']}; }}
    QPushButton:disabled, QToolButton:disabled {{ color: {c['hint']}; background: {c['header']}; }}
    QPushButton:default, QPushButton#primary, QPushButton[primary="true"] {{
        background: {c['accent']}; color: {c['surface']}; border-color: {c['accent']}; font-weight: 600; }}
    QLineEdit, QPlainTextEdit, QTextEdit, QComboBox, QSpinBox, QDateEdit, QTimeEdit {{
        padding: 5px 8px; border: 1px solid {c['divider']}; border-radius: 7px;
        background: {c['surface']}; color: {c['text']}; selection-background-color: {c['accent']};
        selection-color: {c['surface']}; }}
    QLineEdit:focus, QPlainTextEdit:focus, QTextEdit:focus, QComboBox:focus, QSpinBox:focus,
    QDateEdit:focus, QTimeEdit:focus {{ border-color: {c['accent']}; }}
    QComboBox, QAbstractSpinBox {{ padding-right: 23px; }}
    QComboBox::drop-down, QDateEdit::drop-down {{ subcontrol-position: center right;
        subcontrol-origin: border; width: 22px; margin-right: 2px;
        background: transparent; border: none; }}
    QAbstractSpinBox::up-button, QAbstractSpinBox::down-button {{ subcontrol-origin: border;
        width: 17px; margin: 2px 3px; border: none; border-radius: 3px; background: transparent; }}
    QAbstractSpinBox::up-button {{ subcontrol-position: top right; }}
    QAbstractSpinBox::down-button {{ subcontrol-position: bottom right; }}
    QAbstractSpinBox::up-button:hover, QAbstractSpinBox::down-button:hover {{ background: {c['accent_soft']}; }}
    QAbstractSpinBox::up-arrow {{ image: url(courseicons:chevron-up.svg); width: 8px; height: 6px; }}
    QAbstractSpinBox::down-arrow {{ image: url(courseicons:chevron-down.svg); width: 8px; height: 6px; }}
    QComboBox::down-arrow, QDateEdit::down-arrow {{
        image: url(courseicons:chevron-down.svg); width: 10px; height: 7px; }}
    QTableView, QListView, QTreeView {{ background: {c['surface']}; color: {c['text']};
        alternate-background-color: {c['header']}; gridline-color: {c['line']};
        selection-background-color: {c['accent_soft']}; selection-color: {c['text']}; }}
    QHeaderView::section {{ background: {c['header']}; color: {c['muted']}; border: none;
        border-bottom: 1px solid {c['line']}; padding: 5px; }}
    QMenu, QComboBox QAbstractItemView {{ background: {c['surface']}; color: {c['text']};
        border: 1px solid {c['divider']}; border-radius: 6px; padding: 4px; selection-background-color: {c['accent_soft']};
        selection-color: {c['text']}; }}
    QMenu::item {{ padding: 6px 23px 6px 12px; border-radius: 4px; }}
    QMenu::item:selected {{ background: {c['accent_soft']}; }}
    QMenu::separator {{ height: 1px; margin: 3px 5px; background: {c['line']}; }}
    QToolTip {{ background: {c['surface']}; color: {c['text']}; border: 1px solid {c['divider']};
        border-radius: 7px; padding: 8px 10px; }}
    QCalendarWidget QWidget#qt_calendar_navigationbar {{ background: {c['header']}; }}
    QCalendarWidget QToolButton {{ background: transparent; color: {c['text']}; border: none; }}
    QCalendarWidget QToolButton:hover {{ background: {c['accent_soft']}; color: {c['accent']}; }}
    QCalendarWidget QAbstractItemView {{ background: {c['surface']}; alternate-background-color: {c['header']};
        selection-background-color: {c['accent']}; selection-color: {c['surface']}; }}
    QScrollBar:vertical {{ width: 8px; background: {c['surface']}; margin: 0; }}
    QScrollBar:horizontal {{ height: 8px; background: {c['surface']}; margin: 0; }}
    QScrollBar::handle:vertical, QScrollBar::handle:horizontal {{ background: {c['divider']};
        border-radius: 3px; min-height: 24px; min-width: 24px; }}
    QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
    QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
    """
