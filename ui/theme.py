"""Qt 控件、绘制组件和 Windows 非客户区共用的主题颜色。"""

from pathlib import Path

from PySide6.QtCore import QDir, QEvent, QObject, Qt
from PySide6.QtGui import QColor, QFont, QPalette
from PySide6.QtWidgets import QApplication, QDialog, QFileDialog

from models import normalize_color


THEME_MODES = ("light", "dark", "system")
THEME_KEY = "appearance/theme"
DEFAULT_THEME = "system"

LIGHT = {
    "bg": "#FFFFFF", "surface": "#FFFFFF", "sidebar": "#F7F8FA",
    "sidebar_line": "#EAECEF", "header": "#FAFAFA", "today": "#F8FAFC", "today_hover": "#F1F5F9",
    "text": "#1F2329", "muted": "#646A73", "hint": "#68717D",
    "line": "#F0F2F5", "divider": "#E4E7EC", "accent": "#2563EB",
    "accent_soft": "#EFF6FF", "accent_hover": "#1D55D0", "hover": "#F2F5F9",
    "accent_solid": "#2563EB", "accent_solid_hover": "#1D55D0", "on_accent_solid": "#FFFFFF",
    "danger": "#B42318", "warning_bg": "#FFFBEB",
    "warning_ink": "#854D0E", "warning_border": "#FDE68A",
    "toast_surface": "#212A38", "toast_border": "#354359", "toast_text": "#F8FAFC",
    "toast_action": "#DBEAFE", "toast_action_hover": "#EFF6FF",
    "toast_action_pressed": "#BBD5FC", "toast_action_text": "#17396B",
}

DARK = {
    "bg": "#151A23", "surface": "#1B2330", "sidebar": "#181F29",
    "sidebar_line": "#2C3747", "header": "#222C3A", "today": "#212D3E", "today_hover": "#2A3C52",
    "text": "#EDF1F7", "muted": "#B4C1D1", "hint": "#9AA9BD",
    "line": "#2B3747", "divider": "#3C4C60", "accent": "#93BEFF",
    "accent_soft": "#263B59", "accent_hover": "#B2D2FF", "hover": "#283649",
    "accent_solid": "#3069D4", "accent_solid_hover": "#3570D9", "on_accent_solid": "#FFFFFF",
    "danger": "#FFAA9A", "warning_bg": "#3B3020",
    "warning_ink": "#FFD087", "warning_border": "#755727",
    "toast_surface": "#3D4D64", "toast_border": "#849FBD", "toast_text": "#F8FAFC",
    "toast_action": "#BCD7FF", "toast_action_hover": "#DCEAFF",
    "toast_action_pressed": "#A4C6F6", "toast_action_text": "#142D4C",
}

# Each course palette holds its fill, accent bar, and text, in that order.
COURSE_COLORS = {
    "sky_blue": ("#EFF6FF", "#2563EB", "#1E3A8A"),
    "mint_green": ("#ECFDF5", "#059669", "#064E3B"),
    "lavender": ("#F5F3FF", "#7C3AED", "#4C1D95"),
    "coral_orange": ("#FFF7ED", "#EA580C", "#7C2D12"),
    "cherry_pink": ("#FDF2F8", "#DB2777", "#831843"),
    "amber_yellow": ("#FEFCE8", "#C08304", "#713F12"),
    "jade_teal": ("#F0FDFA", "#0D9488", "#115E59"),
    "mist_blue": ("#F1F5F9", "#475569", "#1E293B"),
}

DARK_COURSE_COLORS = {
    "sky_blue": ("#263A56", "#85B7FF", "#DBE9FF"),
    "mint_green": ("#233E36", "#72D8AF", "#D8F7E9"),
    "lavender": ("#372E50", "#BF9DFF", "#EEE5FF"),
    "coral_orange": ("#493327", "#FFAF79", "#FFE7D8"),
    "cherry_pink": ("#473044", "#F49DC8", "#FAE1F1"),
    "amber_yellow": ("#433A26", "#F3CD70", "#FFF0CD"),
    "jade_teal": ("#213C40", "#79D6DC", "#DAF6F7"),
    "mist_blue": ("#303C4C", "#A8BEDC", "#E1ECFA"),
}

_dark = False
_applying = False


def is_dark() -> bool:
    return _dark


def colors() -> dict[str, str]:
    return DARK if is_dark() else LIGHT


def course_colors(key: str) -> tuple[str, str]:
    background, accent, _ = (DARK_COURSE_COLORS if is_dark() else COURSE_COLORS)[normalize_color(key)]
    return background, accent


def course_ink(key: str) -> str:
    return (DARK_COURSE_COLORS if is_dark() else COURSE_COLORS)[normalize_color(key)][2]


class _DialogTitlebars(QObject):
    @staticmethod
    def refresh(widget):
        if isinstance(widget, QDialog) and not isinstance(widget, QFileDialog):
            from ui.desktop import set_titlebar_theme

            set_titlebar_theme(int(widget.winId()), is_dark())

    def eventFilter(self, widget, event):
        if event.type() == QEvent.Type.Show:
            self.refresh(widget)
        return False


def apply_light_theme(app: QApplication) -> None:
    apply_application_theme(app, "light")


def apply_application_theme(app: QApplication, mode: str = DEFAULT_THEME) -> None:
    global _dark, _applying
    if _applying:
        return
    _applying = True
    try:
        requested = {"light": Qt.ColorScheme.Light, "dark": Qt.ColorScheme.Dark}.get(mode, Qt.ColorScheme.Unknown)
        hints = app.styleHints()
        hints.setColorScheme(requested)
        _dark = (hints.colorScheme() if requested == Qt.ColorScheme.Unknown else requested) == Qt.ColorScheme.Dark
        if not app.property("courseDeckStyled"):
            app.setStyle("Fusion")
            font = QFont()
            font.setFamilies(["Microsoft YaHei UI", "Segoe UI", "PingFang SC", "Microsoft YaHei"])
            font.setPointSize(10)
            app.setFont(font)
            QDir.setSearchPaths("courseicons", [str(Path(__file__).with_name("icons"))])
            app.setProperty("courseDeckStyled", True)
            if app.platformName() == "windows":
                app._dialog_titlebars = _DialogTitlebars(app)
                app.installEventFilter(app._dialog_titlebars)
        _apply_palette(app)
        stylesheet = app_stylesheet()
        if app.styleSheet() != stylesheet:
            app.setStyleSheet(stylesheet)
            if app.platformName() == "windows":
                for widget in app.topLevelWidgets():
                    if widget.isVisible():
                        _DialogTitlebars.refresh(widget)
    finally:
        _applying = False


def _apply_palette(app: QApplication) -> None:
    # 下拉列表、日期选择器及文件对话框也会读取 QPalette，而非只读取 QSS。
    palette = QPalette()
    c = colors()
    role = QPalette.ColorRole
    for name, token in {
        role.Window: "surface", role.Base: "surface", role.Button: "surface",
        role.AlternateBase: "header", role.ToolTipBase: "surface",
        role.WindowText: "text", role.Text: "text", role.ButtonText: "text",
        role.ToolTipText: "text", role.PlaceholderText: "hint",
        role.Highlight: "accent_solid", role.HighlightedText: "on_accent_solid",
        role.Accent: "accent", role.Link: "accent", role.LinkVisited: "accent",
        role.Light: "surface", role.Midlight: "line", role.Mid: "divider",
        role.Dark: "hint", role.BrightText: "text", role.Shadow: "bg",
    }.items():
        palette.setColor(name, QColor(c[token]))
    for text_role in (role.WindowText, role.Text, role.ButtonText):
        palette.setColor(QPalette.ColorGroup.Disabled, text_role, QColor(c["hint"]))
    if palette != app.palette():
        app.setPalette(palette)


def app_stylesheet() -> str:
    c = colors()
    chevron = "chevron-dark" if is_dark() else "chevron"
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
    QPushButton:default:enabled, QPushButton#primary:enabled, QPushButton[primary="true"]:enabled {{
        background: {c['accent_solid']}; color: {c['on_accent_solid']};
        border-color: {c['accent_solid']}; font-weight: 600; }}
    QPushButton:default:enabled:hover, QPushButton#primary:enabled:hover, QPushButton[primary="true"]:enabled:hover,
    QPushButton:default:enabled:pressed, QPushButton#primary:enabled:pressed, QPushButton[primary="true"]:enabled:pressed {{
        background: {c['accent_solid_hover']}; }}
    QPushButton:default:enabled:focus, QPushButton#primary:enabled:focus, QPushButton[primary="true"]:enabled:focus {{
        border-color: {c['on_accent_solid']}; }}
    QCheckBox::indicator:unchecked {{ background: {c['surface']}; border: 1px solid {c['hint']}; border-radius: 3px; }}
    QCheckBox::indicator:unchecked:hover {{ border-color: {c['accent']}; }}
    QCheckBox::indicator:unchecked:disabled {{ border-color: {c['divider']}; }}
    QLineEdit, QPlainTextEdit, QTextEdit, QComboBox, QSpinBox, QDateEdit, QTimeEdit {{
        padding: 5px 8px; border: 1px solid {c['divider']}; border-radius: 7px;
        background: {c['surface']}; color: {c['text']}; selection-background-color: {c['accent_solid']};
        selection-color: {c['on_accent_solid']}; }}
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
    QAbstractSpinBox::up-arrow {{ image: url(courseicons:{chevron}-up.svg); width: 8px; height: 6px; }}
    QAbstractSpinBox::down-arrow {{ image: url(courseicons:{chevron}-down.svg); width: 8px; height: 6px; }}
    QComboBox::down-arrow, QDateEdit::down-arrow {{
        image: url(courseicons:{chevron}-down.svg); width: 10px; height: 7px; }}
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
        selection-background-color: {c['accent_solid']}; selection-color: {c['on_accent_solid']}; }}
    QAbstractScrollArea::corner {{ background: transparent; }}
    QScrollBar:vertical {{ width: 8px; background: {c['surface']}; margin: 0; }}
    QScrollBar:horizontal {{ height: 8px; background: {c['surface']}; margin: 0; }}
    QScrollBar::handle:vertical, QScrollBar::handle:horizontal {{ background: {c['divider']};
        border-radius: 3px; min-height: 24px; min-width: 24px; }}
    QScrollBar::handle:hover {{ background: {c['hint']}; }}
    QScrollBar::handle:pressed {{ background: {c['accent']}; }}
    QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
    QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
    """
