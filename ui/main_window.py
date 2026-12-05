"""课序主窗口，负责串联周课表、编辑器、数据文件和桌面模式。"""

from copy import deepcopy
from dataclasses import dataclass, replace
from datetime import date, timedelta
from pathlib import Path

from PySide6.QtCore import (
    QByteArray, QCollator, QEvent, QItemSelectionModel, QLocale, QPoint, QRect, QRectF, QSettings, QSignalBlocker,
    QSize, QTimer, QUrl, Qt, Signal,
)
from PySide6.QtGui import QColor, QDesktopServices, QGuiApplication, QKeySequence, QPainter, QPen, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView, QAbstractSlider, QAbstractSpinBox, QApplication, QComboBox, QDialog, QFileDialog, QFrame,
    QGraphicsDropShadowEffect, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMainWindow, QMenu, QMessageBox,
    QPlainTextEdit, QPushButton, QScrollArea, QStackedWidget, QStyledItemDelegate, QStyle,
    QStyleOptionViewItem, QTableWidget, QTableWidgetItem, QTextEdit, QVBoxLayout, QWidget,
)

from i18n import get_language, set_language, tr
from models import COLORS, KINDS, PARITIES, Semester, make_semester
from storage import (
    DEFAULT_PATH, export_backup, export_csv, import_backup, import_csv,
    save_schedule, write_csv_template,
)
from ui.course_dialog import CourseDialog, _EditorDialog, confirm_removal
from ui.desktop import DesktopLayer, set_frost, set_titlebar_theme
from ui.next_class import NextClassCard
from ui.planner_page import PlannerPage
from ui.settings_dialog import PeriodsDialog, SemesterDialog
from ui.theme import (
    DEFAULT_THEME, THEME_KEY, THEME_MODES, apply_application_theme, colors, course_colors, course_ink, is_dark,
)
from ui.timetable import Timetable
from ui.toast import Toast
from ui.widget_controls import WidgetControlDock, WidgetControls, WidgetResizeHandle
from ui.widgets import IconLabel, MiniCalendar, brand_icon, button, icon, tint_button


PAGES = ("main.weekly_schedule", "main.course_list", "main.course_planner", "main.term_periods", "main.data_management")
WEEK_PAGE, LIST_PAGE, PLANNER_PAGE, TERM_PAGE, DATA_PAGE = range(len(PAGES))
LIST_HEADERS = ("name", "time", "location", "teacher", "weeks", "type")
RECORD_KIND_ROLE = Qt.ItemDataRole.UserRole + 1
RECORD_KIND_COLORS = {"course": "sky_blue", "event": "coral_orange", "note": "mist_blue"}
NORMAL_MINIMUM = QSize(840, 565)
WIDGET_MINIMUM = QSize(520, 315)
BODY_MARGINS = (24, 11, 24, 13)
CORNER_INSETS = (5, 5, 5, 5)
CARD_COLUMN_WIDTH = 864
LEFT, TOP, RIGHT, BOTTOM = Qt.Edge.LeftEdge, Qt.Edge.TopEdge, Qt.Edge.RightEdge, Qt.Edge.BottomEdge


@dataclass
class _CourseChange:
    before: Semester | None
    after: Semester
    previous_active_id: str

    @property
    def semester_id(self):
        return self.after.id


class _WidgetSurface(QWidget):
    def __init__(self):
        super().__init__()
        self.opacity = 100

    def paintEvent(self, event):
        super().paintEvent(event)
        if self.property("glass"):
            palette = colors()
            fill = QColor(palette["surface"])
            fill.setAlpha(round(self.opacity * 255 / 100))
            painter = QPainter(self)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setBrush(fill)
            painter.setPen(QPen(QColor(palette["divider"]), 1))
            painter.drawRoundedRect(QRectF(self.rect()).adjusted(.5, .5, -.5, -.5), 12, 12)


class _RecordItem(QTableWidgetItem):
    def __init__(self, text, course_id, sort_key):
        super().__init__(text or "—")
        self.setData(Qt.ItemDataRole.UserRole, course_id)
        self.setToolTip(self.text())
        self.sort_key = sort_key

    def __lt__(self, other):
        return self.sort_key < other.sort_key


class _RecordDelegate(QStyledItemDelegate):
    def initStyleOption(self, option, index):
        super().initStyleOption(option, index)
        if index.row() == self.parent().hover_row:
            option.state |= QStyle.StateFlag.State_MouseOver

    def sizeHint(self, option, index):
        size = super().sizeHint(option, index)
        if index.data(RECORD_KIND_ROLE):
            size.setWidth(size.width() + 16)
        return size

    def paint(self, painter, option, index):
        kind = index.data(RECORD_KIND_ROLE)
        if not kind:
            super().paint(painter, option, index)
            return
        styled = QStyleOptionViewItem(option)
        self.initStyleOption(styled, index)
        text = styled.text
        styled.text = ""
        self.parent().style().drawControl(QStyle.ControlElement.CE_ItemViewItem, styled, painter, self.parent())
        color = RECORD_KIND_COLORS[kind]
        fill, outline = course_colors(color)
        painter.save()
        painter.setClipRect(styled.rect, Qt.ClipOperation.IntersectClip)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setFont(styled.font)
        metrics = painter.fontMetrics()
        text = metrics.elidedText(text, Qt.TextElideMode.ElideRight, max(0, styled.rect.width() - 26))
        height = min(styled.rect.height() - 6, metrics.height() + 6)
        badge = QRectF(styled.rect.left() + 5, styled.rect.center().y() - height / 2,
                       metrics.horizontalAdvance(text) + 14, height)
        border = QColor(outline)
        border.setAlphaF(0.36)
        painter.setPen(border)
        painter.setBrush(QColor(fill))
        painter.drawRoundedRect(badge, height / 2, height / 2)
        painter.setPen(QColor(course_ink(color)))
        painter.drawText(badge, Qt.AlignmentFlag.AlignCenter, text)
        painter.restore()


class _RecordsTable(QTableWidget):
    def __init__(self):
        super().__init__(0, len(LIST_HEADERS))
        self.hover_row = -1
        self.setMouseTracking(True)
        self.setItemDelegate(_RecordDelegate(self))

    def set_hover_row(self, row):
        if self.hover_row != row:
            self.hover_row = row
            self.viewport().update()

    def mouseMoveEvent(self, event):
        self.set_hover_row(self.rowAt(event.position().toPoint().y()))
        super().mouseMoveEvent(event)

    def viewportEvent(self, event):
        if event.type() == QEvent.Type.Leave:
            self.set_hover_row(-1)
        return super().viewportEvent(event)


def label(text, name):
    item = QLabel(text)
    item.setTextFormat(Qt.TextFormat.PlainText)
    item.setObjectName(name)
    return item


def row(parent, margins=(0, 0, 0, 0), spacing=8):
    layout = QHBoxLayout(parent)
    layout.setContentsMargins(*margins)
    layout.setSpacing(spacing)
    return layout


class MainWindow(QMainWindow):
    trayHidden = Signal()
    languageChanged = Signal(str)

    def __init__(self, schedule, path=DEFAULT_PATH):
        super().__init__()
        self.schedule = schedule
        self.path = Path(path)
        self.window_settings = QSettings(str(self.path.with_name("window.ini")), QSettings.Format.IniFormat)
        self.theme_mode = self.window_settings.value(THEME_KEY, DEFAULT_THEME, type=str)
        if self.theme_mode not in THEME_MODES:
            self.theme_mode = DEFAULT_THEME
        apply_application_theme(QApplication.instance(), self.theme_mode)
        self._prefer_pinned = self.window_settings.value("widget/pinned", True, type=bool)
        self.widget_background_only = self.window_settings.value("widget/backgroundOnly", True, type=bool)
        self.widget_auto_hide = self.window_settings.value("widget/autoHide", False, type=bool)
        self.widget_locked = self.window_settings.value("widget/locked", False, type=bool)
        self.week = self.current_week()
        self.lunch_collapsed = self.window_settings.value("view/lunchCollapsed", False, type=bool)
        self.hide_empty_weekends = self.window_settings.value("view/hideEmptyWeekends", False, type=bool)
        self.show_outside_week = self.window_settings.value("view/showOutsideWeek", False, type=bool)
        self.widget_mode = False
        self._widget_geometry = self.window_settings.value("widget/geometry", QRect(), type=QRect)
        self.layer = DesktopLayer()
        self.tray_available = False
        self.exiting = False
        self._drag = None
        self._resize = None
        self._changing_mode = False
        self._today = date.today()
        self._undo: list[_CourseChange] = []
        self._redo: list[_CourseChange] = []
        self._toast_message = None
        self.action_rows = []
        self.setObjectName("courseDeckWindow")
        self.setWindowIcon(brand_icon())
        self.setMinimumSize(NORMAL_MINIMUM)
        available = self.screen().availableGeometry()
        self.resize(min(1460, int(available.width() * .94)),
                    min(980, int(available.height() * .92)))
        self.base = _WidgetSurface()
        self.base.setObjectName("base")
        self.setCentralWidget(self.base)
        shell = row(self.base, spacing=0)
        self.sidebar = self.build_sidebar()
        # 小屏幕允许侧栏独立滚动，让倒计时、月历和导航都能抵达。
        self.sidebar_scroll = QScrollArea()
        self.sidebar_scroll.setObjectName("sidebarScroll")
        self.sidebar_scroll.setWidgetResizable(True)
        self.sidebar_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.sidebar_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.sidebar_scroll.setWidget(self.sidebar)
        self.sidebar_scroll.verticalScrollBar().rangeChanged.connect(self.resize_sidebar)
        shell.addWidget(self.sidebar_scroll)
        right = QWidget()
        self.right_layout = QVBoxLayout(right)
        self.right_layout.setContentsMargins(0, 0, 0, 0)
        self.right_layout.setSpacing(0)
        shell.addWidget(right, 1)
        self.build_appbar()
        main = QWidget()
        self.body_layout = QVBoxLayout(main)
        self.body_layout.setContentsMargins(*BODY_MARGINS)
        self.body_layout.setSpacing(10)
        self.right_layout.addWidget(main, 1)
        self.build_heading()
        self.pages = QStackedWidget()
        self.body_layout.addWidget(self.pages, 1)
        self.pages.addWidget(self.build_week())
        self.pages.addWidget(self.build_list())
        self.planner = PlannerPage(self)
        self.pages.addWidget(self.planner)
        self.pages.addWidget(self.build_settings())
        self.pages.addWidget(self.build_data())
        self.toast = Toast(self.base)
        self.resize_handles = self.build_resize_handles()
        self.next_class.set_semester(self.semester)
        self.show_week()
        self.retranslate()
        self.apply_theme()
        self.build_shortcuts()
        QApplication.instance().styleHints().colorSchemeChanged.connect(
            self.system_theme_changed, Qt.ConnectionType.QueuedConnection)
        self.day_timer = QTimer(self, interval=30_000)
        self.day_timer.timeout.connect(self.roll_date)
        self.day_timer.start()
        normal_geometry = self.window_settings.value("main/geometry", QByteArray(), type=QByteArray)
        if normal_geometry:
            self.restoreGeometry(normal_geometry)
        normal_state = self.window_settings.value("main/state", QByteArray(), type=QByteArray)
        if normal_state:
            self.restoreState(normal_state)
        self.geometry_timer = QTimer(self, interval=250, singleShot=True)
        self.geometry_timer.timeout.connect(self.save_window_geometry)

    @property
    def semester(self):
        return self.schedule.active

    def current_week(self):
        return max(1, min(self.semester.weeks, self.semester.week_of(date.today())))

    def resize_sidebar(self):
        scrollbar = self.sidebar_scroll.verticalScrollBar()
        extra = scrollbar.sizeHint().width() if scrollbar.maximum() > scrollbar.minimum() else 0
        self.sidebar_scroll.setFixedWidth(self.sidebar.width() + extra)

    def build_sidebar(self):
        sidebar = QFrame()
        sidebar.setObjectName("sidebar")
        layout = QVBoxLayout(sidebar)
        layout.setContentsMargins(14, 18, 14, 13)
        layout.setSpacing(4)
        branding = QWidget()
        brand = row(branding, (4, 0, 0, 0), 10)
        self.logo = IconLabel(39)
        brand.addWidget(self.logo)
        names = QVBoxLayout()
        names.setSpacing(0)
        self.brand_name = label("", "brandName")
        self.brand_secondary = label("", "brandEnglish")
        names.addWidget(self.brand_name)
        names.addWidget(self.brand_secondary)
        brand.addLayout(names)
        brand.addStretch()
        layout.addWidget(branding)
        self.nav_buttons = []
        self.nav_groups = []
        for index, symbol in enumerate(("calendar", "list", "planner", "sliders", "folder")):
            if index in (WEEK_PAGE, TERM_PAGE):
                layout.addSpacing(19 if index == 0 else 15)
                group = label("", "navGroup")
                self.nav_groups.append(group)
                layout.addWidget(group)
            item = button(symbol=symbol, role="nav")
            item.setCheckable(True)
            item.clicked.connect(lambda checked, i=index: self.select_page(i))
            self.nav_buttons.append(item)
            layout.addWidget(item)
        layout.addSpacing(12)
        self.next_class = NextClassCard()
        self.next_class.course_activated.connect(self.reveal_course)
        layout.addWidget(self.next_class)
        layout.addStretch(1)
        self.mini = MiniCalendar()
        self.mini.datePicked.connect(lambda day: self.set_week(self.semester.week_of(day), day))
        layout.addWidget(self.mini)
        status = QFrame()
        status.setObjectName("saveStatus")
        status_bar = row(status, (5, 12, 0, 0), 7)
        dot = QFrame()
        dot.setObjectName("saveDot")
        dot.setFixedSize(7, 7)
        status_bar.addWidget(dot)
        self.saved_label = label("", "muted")
        self.saved_label.setToolTip(str(self.path))
        status_bar.addWidget(self.saved_label)
        status_bar.addStretch()
        layout.addWidget(status)
        return sidebar

    def build_appbar(self):
        self.appbar = QFrame()
        self.appbar.setObjectName("appbar")
        top = row(self.appbar, (24, 5, 24, 5), 8)
        self.term_icon = IconLabel(19)
        top.addWidget(self.term_icon)
        self.term_combo = QComboBox()
        self.term_combo.setObjectName("termCombo")
        self.term_combo.setMinimumWidth(230)
        self.term_combo.setMaximumWidth(360)
        self.term_combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
        self.term_combo.activated.connect(self.switch_semester)
        top.addWidget(self.term_combo)
        top.addStretch()
        self.theme_combo = QComboBox()
        self.theme_combo.setObjectName("themeCombo")
        for mode in THEME_MODES:
            self.theme_combo.addItem("", mode)
        self.theme_combo.activated.connect(lambda index: self.set_theme_mode(self.theme_combo.itemData(index)))
        top.addWidget(self.theme_combo)
        self.language_button = button(role="outline")
        self.language_button.setObjectName("languageSwitch")
        self.language_button.clicked.connect(self.toggle_language)
        top.addWidget(self.language_button)
        self.widget_button = button(symbol="widget", role="outline")
        self.widget_button.setObjectName("widgetModeButton")
        self.widget_button.clicked.connect(self.toggle_widget)
        top.addWidget(self.widget_button)
        self.right_layout.addWidget(self.appbar)

    def build_heading(self):
        self.heading = QWidget()
        title_row = row(self.heading)
        titles = QVBoxLayout()
        titles.setSpacing(2)
        self.title = label("", "pageTitle")
        self.subtitle = label("", "subtitle")
        titles.addWidget(self.title)
        titles.addWidget(self.subtitle)
        title_row.addLayout(titles)
        title_row.addStretch()
        self.add_button = button(symbol="plus", role="primary")
        shadow = QGraphicsDropShadowEffect(self.add_button)
        shadow.setBlurRadius(9)
        shadow.setOffset(0, 2)
        shadow_tint = QColor(colors()["accent_solid"])
        shadow_tint.setAlpha(35)
        shadow.setColor(shadow_tint)
        self.add_button.setGraphicsEffect(shadow)
        self.add_button.clicked.connect(self.add_course)
        title_row.addWidget(self.add_button)
        self.body_layout.addWidget(self.heading)

    def build_week(self):
        self.week_card = QFrame()
        self.week_card.setObjectName("weekCard")
        layout = QVBoxLayout(self.week_card)
        layout.setContentsMargins(*CORNER_INSETS)
        layout.setSpacing(0)
        self.week_tools = QWidget()
        self.week_tools.setObjectName("weekTools")
        bar = row(self.week_tools, (9, 5, 9, 5), 6)
        self.prev_week = button(symbol="left", role="square")
        self.next_week = button(symbol="right", role="square")
        self.prev_week.clicked.connect(lambda: self.set_week(self.week - 1))
        self.next_week.clicked.connect(lambda: self.set_week(self.week + 1))
        self.week_combo = QComboBox()
        self.week_combo.setObjectName("weekCombo")
        self.week_combo.activated.connect(lambda i: self.set_week(i + 1))
        bar.addWidget(self.prev_week)
        bar.addWidget(self.week_combo)
        bar.addWidget(self.next_week)
        self.back_today = button(role="soft")
        self.back_today.setObjectName("backToday")
        self.back_today.clicked.connect(self.go_today)
        bar.addSpacing(5)
        bar.addWidget(self.back_today)
        bar.addStretch()
        self.outside_week_button = button(role="quiet")
        self.outside_week_button.setCheckable(True)
        self.outside_week_button.clicked.connect(self.toggle_outside_week)
        bar.addWidget(self.outside_week_button)
        self.weekend_button = button(role="quiet")
        self.weekend_button.setCheckable(True)
        self.weekend_button.clicked.connect(self.toggle_weekends)
        bar.addWidget(self.weekend_button)
        self.lunch_button = button(symbol="rest", role="quiet")
        self.lunch_button.clicked.connect(self.toggle_lunch)
        bar.addWidget(self.lunch_button)
        layout.addWidget(self.week_tools)
        opacity = self.window_settings.value("widget/opacity", 94, type=int)
        self.compact = WidgetControls(opacity, self.week_card, background_only=self.widget_background_only)
        if self.compact.slider.value() != opacity:
            self.window_settings.setValue("widget/opacity", self.compact.slider.value())
        self.compact.opacityChanged.connect(self.set_widget_opacity)
        self.compact.pinRequested.connect(self.set_widget_pinned)
        self.compact.desktopRequested.connect(self.switch_layer)
        self.compact.returnRequested.connect(self.toggle_widget)
        self.compact.closeRequested.connect(self.close)
        self.compact.weekRequested.connect(lambda delta: self.set_week(self.week + delta))
        self.compact.todayRequested.connect(self.go_today)
        self.compact.autoHideRequested.connect(self.set_widget_auto_hide)
        self.compact.backgroundOnlyRequested.connect(self.set_widget_background_only)
        self.compact.outsideWeekRequested.connect(self.toggle_outside_week)
        self.compact.lockRequested.connect(self.set_widget_locked)
        self.compact.set_locked(self.widget_locked)
        self.compact.lunchRequested.connect(self.set_lunch_collapsed)
        self.compact.weekendsRequested.connect(self.toggle_weekends)
        self.compact.installEventFilter(self)
        self.compact.grip.installEventFilter(self)
        self.compact_dock = WidgetControlDock(self.compact, self.week_card)
        self.compact_dock.set_auto_hide(self.widget_auto_hide)
        layout.addWidget(self.compact_dock)
        self.compact_dock.hide()
        self.table = Timetable()
        self.table.courseClicked.connect(self.edit_course)
        self.table.cellClicked.connect(self.add_at)
        self.table.cellRangeSelected.connect(self.add_at)
        self.table.courseContextRequested.connect(self.course_context_menu)
        self.table.cellContextRequested.connect(self.cell_context_menu)
        self.table.lunchExpandRequested.connect(self.toggle_lunch)
        self.table.courseMoveRequested.connect(self.move_course)
        layout.addWidget(self.table, 1)
        return self.week_card

    def build_list(self):
        frame = QFrame()
        frame.setObjectName("contentCard")
        layout = QVBoxLayout(frame)
        layout.setContentsMargins(14, 14, 14, 12)
        layout.setSpacing(12)
        filters = QWidget()
        filter_row = row(filters)
        self.search = QLineEdit()
        self.search_icon = self.search.addAction(icon("search", colors()["hint"], 16),
                                                 QLineEdit.ActionPosition.LeadingPosition)
        self.search_icon.triggered.connect(lambda: self.search.setFocus())
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self.refresh_list)
        filter_row.addWidget(self.search, 1)
        self.type_filter = QComboBox()
        self.day_filter = QComboBox()
        for combo, values in ((self.type_filter, KINDS), (self.day_filter, range(1, 8))):
            combo.addItem("", None)
            for value in values:
                combo.addItem("", value)
            combo.currentIndexChanged.connect(self.refresh_list)
            filter_row.addWidget(combo)
        layout.addWidget(filters)
        self.records = _RecordsTable()
        self.records.setObjectName("records")
        self.records.setIconSize(QSize(12, 12))
        self.records.verticalHeader().hide()
        self.records.verticalHeader().setDefaultSectionSize(34)
        header = self.records.horizontalHeader()
        header.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        header.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.records.setShowGrid(False)
        self.records.setFrameShape(QFrame.Shape.NoFrame)
        self.records.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.records.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.records.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.records.itemActivated.connect(self.open_record)
        self.records.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.records.customContextMenuRequested.connect(self.record_context_menu)
        self.records.setSortingEnabled(True)
        self.records.sortItems(1, Qt.SortOrder.AscendingOrder)
        self.record_stack = QStackedWidget()
        self.record_stack.addWidget(self.records)
        self.record_empty = QWidget()
        empty_layout = QVBoxLayout(self.record_empty)
        empty_layout.setSpacing(10)
        empty_layout.addStretch()
        self.record_empty_text = label("", "muted")
        self.record_empty_text.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty_layout.addWidget(self.record_empty_text)
        self.record_empty_button = button(role="outline")
        self.record_empty_button.clicked.connect(self.handle_empty_records)
        empty_layout.addWidget(self.record_empty_button, alignment=Qt.AlignmentFlag.AlignHCenter)
        empty_layout.addStretch()
        self.record_stack.addWidget(self.record_empty)
        layout.addWidget(self.record_stack, 1)
        self.list_info = label("", "muted")
        layout.addWidget(self.list_info)
        return frame

    def open_record(self, item):
        self.edit_course(item.data(Qt.ItemDataRole.UserRole))

    def record_context_menu(self, position):
        item = self.records.itemAt(position)
        if item:
            selection = QItemSelectionModel.SelectionFlag
            self.records.setCurrentItem(item, selection.NoUpdate if item.isSelected()
                                        else selection.ClearAndSelect | selection.Rows)
            self.course_context_menu(item.data(Qt.ItemDataRole.UserRole),
                                     self.records.viewport().mapToGlobal(position), selected_ids=self.selected_record_ids())

    def selected_record_ids(self):
        return {index.data(Qt.ItemDataRole.UserRole) for index in self.records.selectionModel().selectedRows()}

    def handle_empty_records(self):
        if not self.semester.courses:
            self.add_course()
        else:
            with QSignalBlocker(self.search), QSignalBlocker(self.type_filter), QSignalBlocker(self.day_filter):
                self.search.clear()
                self.type_filter.setCurrentIndex(0)
                self.day_filter.setCurrentIndex(0)
            self.refresh_list()
            self.search.setFocus()

    def card_page(self):
        scroll = QScrollArea()
        scroll.setObjectName("cardScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        content = QWidget()
        content.setObjectName("cardPage")
        columns = row(content, spacing=0)
        cards = QWidget()
        cards.setMaximumWidth(CARD_COLUMN_WIDTH)
        columns.addWidget(cards, 1)
        columns.addStretch()
        layout = QVBoxLayout(cards)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)
        scroll.setWidget(content)
        return scroll, layout

    def action_row(self, layout, key, callback, *, dynamic_detail=False):
        frame = QFrame()
        frame.setObjectName("contentCard")
        group = row(frame, (16, 13, 16, 13), 16)
        texts = QVBoxLayout()
        texts.setSpacing(5)
        title = label("", "cardTitle")
        texts.addWidget(title)
        detail = label("", "muted")
        detail.setWordWrap(True)
        texts.addWidget(detail)
        group.addLayout(texts, 1)
        item = button(role="outline")
        item.clicked.connect(callback)
        group.addWidget(item)
        layout.addWidget(frame)
        self.action_rows.append((key, title, None if dynamic_detail else detail, item))
        return detail

    def build_settings(self):
        page, layout = self.card_page()
        self.term_details = self.action_row(layout, "current_term", lambda: self.term_dialog(False),
                                            dynamic_detail=True)
        self.period_details = self.action_row(layout, "daily_periods", self.edit_periods, dynamic_detail=True)
        self.action_row(layout, "new_term", lambda: self.term_dialog(True))
        self.action_row(layout, "remove_term", self.remove_term)
        self.remove_term_button = self.action_rows[-1][3]
        self.remove_term_button.setObjectName("removeTerm")
        layout.addStretch()
        return page

    def build_data(self):
        page, layout = self.card_page()
        for op in ("backup", "restore", "template", "import", "csv"):
            self.action_row(layout, op, lambda checked=False, key=op: self.file_action(key))
        layout.addStretch()
        return page

    def select_page(self, index):
        self.pages.setCurrentIndex(index)
        self.title.setText(tr(PAGES[index]))
        self.add_button.setVisible(index in (WEEK_PAGE, LIST_PAGE))
        for i, item in enumerate(self.nav_buttons):
            item.setChecked(i == index)
            tint_button(item)
        self.update_subtitle()
        if index == PLANNER_PAGE:
            self.planner.on_enter()

    def build_shortcuts(self):
        self.new_course_shortcut = QShortcut(QKeySequence("Ctrl+N"), self, activated=self.add_course)
        self.planner_new_shortcut = QShortcut(QKeySequence("Ctrl+N"), self, activated=self.planner.open_manual_class)
        for sequence, callback in (
            ("Ctrl+F", self.focus_search), ("Ctrl+T", self.go_today),
            ("Alt+Left", lambda: self.set_week(self.week - 1)), ("Alt+Right", lambda: self.set_week(self.week + 1)),
        ):
            QShortcut(QKeySequence(sequence), self, activated=callback)
        self.week_shortcuts = [
            QShortcut(QKeySequence(sequence), self, activated=callback)
            for sequence, callback in (
                ("Left", lambda: self.set_week(self.week - 1)), ("Right", lambda: self.set_week(self.week + 1)),
            )
        ]
        self.today_shortcut = QShortcut(QKeySequence("T"), self, activated=self.go_today)
        self.undo_shortcut = QShortcut(QKeySequence("Ctrl+Z"), self, activated=self.undo_course_change)
        self.redo_shortcut = QShortcut(QKeySequence("Ctrl+Y"), self, activated=self.redo_course_change)
        self.redo_shortcut.setKeys([QKeySequence("Ctrl+Y"), QKeySequence("Ctrl+Shift+Z")])
        self.undo_shortcut.setAutoRepeat(False)
        self.redo_shortcut.setAutoRepeat(False)
        QApplication.instance().focusChanged.connect(self.update_shortcuts)
        self.pages.currentChanged.connect(lambda: self.update_shortcuts())
        self.update_shortcuts()

    def update_shortcuts(self, old=None, current=None):
        focused = current or QApplication.focusWidget()
        editing = isinstance(focused, (QLineEdit, QTextEdit, QPlainTextEdit, QAbstractSpinBox))
        adjusting = isinstance(focused, (QComboBox, QAbstractSlider))
        navigation_allowed = not (editing or adjusting)
        page = self.pages.currentIndex()
        for shortcut in self.week_shortcuts:
            shortcut.setEnabled(navigation_allowed and page == WEEK_PAGE)
        self.today_shortcut.setEnabled(navigation_allowed and page != PLANNER_PAGE)
        can_edit = not self.table.read_only
        self.new_course_shortcut.setEnabled(can_edit and page != PLANNER_PAGE)
        self.planner_new_shortcut.setEnabled(page == PLANNER_PAGE)
        self.undo_shortcut.setEnabled(can_edit and bool(self._undo) and not editing)
        self.redo_shortcut.setEnabled(can_edit and bool(self._redo) and not editing)

    def focus_search(self):
        if self.widget_mode:
            self.toggle_widget()
        if not self.widget_mode:
            if self.pages.currentIndex() == PLANNER_PAGE:
                search = self.planner.search
            else:
                self.select_page(LIST_PAGE)
                search = self.search
            search.setFocus(Qt.FocusReason.ShortcutFocusReason)
            search.selectAll()

    def retranslate(self):
        self.setWindowTitle(tr("app.title"))
        self.brand_name.setText(tr("app.name"))
        self.brand_secondary.setText(tr("main.brand_secondary"))
        self.nav_groups[0].setText(tr("main.workspace"))
        self.nav_groups[1].setText(tr("main.management"))
        self.saved_label.setText(tr("main.saved_locally"))
        self.sidebar.setFixedWidth(220 if get_language() == "en_US" else 208)
        self.resize_sidebar()
        self.term_combo.setAccessibleName(tr("main.select_term"))
        self.week_combo.setAccessibleName(tr("main.teaching_week"))
        self.search.setPlaceholderText(tr("main.search"))
        self.search.setAccessibleName(tr("main.search"))
        self.search_icon.setText(tr("main.search"))
        self.theme_combo.setAccessibleName(tr("theme.mode"))
        self.theme_combo.setToolTip(tr("theme.mode"))
        self.language_button.setText(tr("main.language_label"))
        for index, mode in enumerate(THEME_MODES):
            self.theme_combo.setItemText(index, tr(f"theme.{mode}"))
        self.theme_combo.setCurrentIndex(self.theme_combo.findData(self.theme_mode))
        for combo, key in ((self.type_filter, "main.filter.type"), (self.day_filter, "main.filter.weekday")):
            combo.setItemText(0, tr(key))
            combo.setAccessibleName(tr(key))
        for index, kind in enumerate(KINDS, 1):
            self.type_filter.setItemText(index, tr(f"item.kind.{kind}"))
        for index in range(1, 8):
            self.day_filter.setItemText(index, tr(f"weekday.full.{index}"))
        self.records.setHorizontalHeaderLabels([tr(f"main.list.header.{key}") for key in LIST_HEADERS])
        for item, key in zip(self.nav_buttons, PAGES):
            text = tr(key)
            item.setText("  " + text.replace("&", "&&"))
            item.setAccessibleName(text)
        for item, key in (
            (self.widget_button, "main.widget_mode"),
            (self.add_button, "main.new_course"),
        ):
            item.setText(tr(key))
            item.setAccessibleName(tr(key))
        self.back_today.setText(tr("main.current_week_short"))
        self.back_today.setAccessibleName(tr("main.current_week"))
        self.back_today.setToolTip(tr("main.current_week"))
        for item, key in (
            (self.language_button, "main.language_switch"),
            (self.add_button, "main.new_course_tip"),
            (self.prev_week, "main.previous_week"),
            (self.next_week, "main.next_week"),
        ):
            item.setToolTip(tr(key))
            item.setAccessibleName(tr(key))
        for key, title, detail, action in self.action_rows:
            title.setText(tr(f"main.card.{key}.title"))
            if detail is not None:
                detail.setText(tr(f"main.card.{key}.description"))
            action.setText(tr(f"main.card.{key}.action"))
            action.setAccessibleName(action.text())
        self.next_class.retranslate()
        self.mini.retranslate()
        self.table.retranslate()
        self.compact.retranslate()
        self.compact_dock.retranslate()
        if self._toast_message:
            key, params, action_key = self._toast_message
            self.toast.update_message(tr(key, **params), tr(action_key) if action_key else "")
        for handle in self.resize_handles.values():
            handle.retranslate()
        self.refresh_controls()
        self.refresh_list()
        self.planner.retranslate()
        self.select_page(self.pages.currentIndex())

    def update_subtitle(self):
        page = self.pages.currentIndex()
        if page == WEEK_PAGE:
            start = self.semester.week_start(self.week)
            end = start + timedelta(days=6)
            count = sum(c.occurs(self.week) and c.kind == "course" for c in self.semester.courses)
            start_text = tr("main.date.long", year=start.year, month=start.month, day=start.day)
            end_key = "main.date.short" if end.year == start.year else "main.date.long"
            end_text = tr(end_key, year=end.year, month=end.month, day=end.day)
            subtitle = tr("main.week_summary.one" if count == 1 else "main.week_summary",
                          start=start_text, end=end_text, count=count)
        elif page == LIST_PAGE:
            count = len(self.semester.courses)
            subtitle = tr("main.list_summary.one" if count == 1 else "main.list_summary",
                          term=self.semester.name, count=count)
        elif page == PLANNER_PAGE:
            subtitle = tr("planner.subtitle")
        elif page == TERM_PAGE:
            subtitle = self.semester.name
        else:
            subtitle = tr("main.data_summary")
        self.subtitle.setText(subtitle)

    def refresh(self):
        self.week = max(1, min(self.week, self.semester.weeks))
        self.next_class.set_semester(self.semester)
        self.refresh_controls()
        self.show_week()
        self.refresh_list()
        self.planner.update_semester()

    def refresh_controls(self):
        self.term_combo.clear()
        for sem in self.schedule.semesters:
            self.term_combo.addItem(sem.name, sem.id)
        self.term_combo.setCurrentIndex(self.term_combo.findData(self.schedule.active_id))
        self.term_combo.setToolTip(self.semester.name)
        self.term_combo.insertSeparator(self.term_combo.count())
        self.term_combo.addItem(tr("main.new_term_option"), None)
        self.week_combo.clear()
        self.week_combo.addItems([tr("main.week", week=i) for i in range(1, self.semester.weeks + 1)])
        self.week_combo.setCurrentIndex(self.week - 1)
        sem = self.semester
        self.term_details.setText(tr("main.card.current_term.description.one" if sem.weeks == 1 else
                                     "main.card.current_term.description", name=sem.name,
                                     monday=sem.monday.isoformat(), weeks=sem.weeks))
        count = len(sem.periods)
        self.period_details.setText(tr("main.card.daily_periods.description.one" if count == 1 else
                                       "main.card.daily_periods.description", count=count,
                                       start=sem.periods[0].start, end=sem.periods[-1].end))
        self.remove_term_button.setEnabled(len(self.schedule.semesters) > 1)
        self.remove_term_button.setToolTip(tr("main.remove_last_term") if len(self.schedule.semesters) == 1
                                           else tr("main.card.remove_term.action"))
        self.refresh_week_buttons()

    def refresh_week_buttons(self):
        for item, key in (
            (self.lunch_button, "main.expand_noon" if self.lunch_collapsed else "main.collapse_noon"),
            (self.weekend_button, "main.show_weekends" if self.hide_empty_weekends else "main.hide_weekends"),
        ):
            item.setText(tr(key))
            item.setAccessibleName(item.text())
        self.weekend_button.setToolTip(tr("main.empty_weekends_tip"))
        self.weekend_button.setChecked(self.hide_empty_weekends)
        self.compact.set_view_options(self.lunch_collapsed, self.hide_empty_weekends,
                                      has_lunch=self.semester.lunch_rows > 0)
        self.outside_week_button.setText(tr("main.outside_week_short"))
        self.outside_week_button.setAccessibleName(tr("main.show_outside_week"))
        self.outside_week_button.setToolTip(tr("main.show_outside_week_tip"))
        self.outside_week_button.setChecked(self.show_outside_week)
        self.compact.set_outside_week(self.show_outside_week)
        at_current_week = self.week == self.semester.week_of(date.today())
        if self.back_today.property("currentWeek") != at_current_week:
            self.back_today.setProperty("currentWeek", at_current_week)
            self.back_today.style().unpolish(self.back_today)
            self.back_today.style().polish(self.back_today)
        self.compact.set_week(self.week, self.semester.weeks, at_current_week)

    def show_week(self, selected_day=None):
        sem = self.semester
        self.week_combo.setCurrentIndex(self.week - 1)
        self.prev_week.setEnabled(self.week > 1)
        self.next_week.setEnabled(self.week < sem.weeks)
        self.table.set_schedule(sem, self.week, self.lunch_collapsed, self.hide_empty_weekends,
                                show_outside_week=self.show_outside_week)
        self.mini.select_week(sem.week_start(self.week), sem.monday,
                              sem.week_start(sem.weeks) + timedelta(days=6), selected_day, semester=sem)
        self.refresh_week_buttons()
        self.lunch_button.setVisible(sem.lunch_rows > 0)
        self.update_subtitle()

    def set_week(self, week, selected_day=None):
        self.week = max(1, min(week, self.semester.weeks))
        self.select_page(WEEK_PAGE)
        self.show_week(selected_day)

    def go_today(self):
        today = date.today()
        actual = self.semester.week_of(today)
        if 1 <= actual <= self.semester.weeks:
            self.set_week(actual, today)
            return
        for sem in self.schedule.semesters:
            if 1 <= sem.week_of(today) <= sem.weeks:
                self.switch_semester(self.term_combo.findData(sem.id))
                if self.semester.id == sem.id:
                    self.set_week(sem.week_of(today), today)
                return
        self.show_notice("main.today_outside_terms")

    def reveal_course(self, course_id):
        today = date.today()
        self.locate_course(course_id, reference_week=self.semester.week_of(today), selected_day=today)

    def locate_course(self, course_id, *, reference_week=None, selected_day=None):
        course = next((c for c in self.semester.courses if c.id == course_id), None)
        if course is None:
            return
        weeks = [week for week in range(course.start_week, course.end_week + 1) if course.occurs(week)]
        if not weeks:
            return
        reference = self.week if reference_week is None else reference_week
        target = next((week for week in weeks if week >= reference), weeks[-1])
        self.set_week(target, selected_day if target == reference else None)
        self.table.flash_course(course_id)

    def roll_date(self):
        now = date.today()
        if now != self._today:
            was_current = self.week == self.semester.week_of(self._today)
            follow_today = was_current and self.mini.selected == self._today
            self._today = now
            if was_current:
                self.week = self.current_week()
            self.show_week(now if follow_today and self.week == self.semester.week_of(now) else None)

    def toggle_lunch(self):
        self.set_lunch_collapsed(not self.lunch_collapsed)

    def set_lunch_collapsed(self, checked):
        self.lunch_collapsed = checked
        self.window_settings.setValue("view/lunchCollapsed", checked)
        self.show_week()

    def toggle_weekends(self, checked):
        self.hide_empty_weekends = checked
        self.window_settings.setValue("view/hideEmptyWeekends", checked)
        self.show_week()

    def toggle_outside_week(self, checked):
        self.show_outside_week = checked
        self.window_settings.setValue("view/showOutsideWeek", checked)
        self.show_week()

    def refresh_list(self):
        query = self.search.text().strip().casefold()
        kind = self.type_filter.currentData()
        day = self.day_filter.currentData()
        items = [c for c in self.semester.courses
                 if (kind is None or c.kind == kind) and (day is None or c.weekday == day)
                 and query in " ".join((c.name, c.location, c.teacher, c.notes)).casefold()]
        current = self.records.currentItem()
        current_id = current.data(Qt.ItemDataRole.UserRole) if current else None
        current_column = current.column() if current else 0
        selected_ids = self.selected_record_ids()
        self.records.set_hover_row(-1)
        self.records.setSortingEnabled(False)
        self.records.clearContents()
        self.records.setRowCount(len(items))
        palette = colors()
        text_color, secondary_color = QColor(palette["text"]), QColor(palette["muted"])
        collator = QCollator(QLocale(get_language()))
        collator.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        collator.setNumericMode(True)
        selected = []
        current_item = None
        swatches = {key: icon("dot", course_colors(key)[1], 12) for key in {item.color for item in items}}
        for i, c in enumerate(items):
            time = tr("main.list.period_range", day=tr(f"weekday.{c.weekday}"),
                      start=c.start_period, end=c.end_period)
            weeks = tr("main.list.week_range", start=c.start_week, end=c.end_week,
                       parity=tr(f"main.list.parity.{c.parity}"))
            type_label = tr(f"item.kind.{c.kind}")
            values = (
                (c.name, collator.sortKey(c.name)),
                (time, (c.weekday, c.start_period, c.end_period)),
                (c.location, collator.sortKey(c.location)),
                (c.teacher, collator.sortKey(c.teacher)),
                (weeks, (c.start_week, c.end_week, PARITIES.index(c.parity))),
                (type_label, collator.sortKey(type_label)),
            )
            for j, (value, sort_key) in enumerate(values):
                item = _RecordItem(value, c.id, sort_key)
                item.setForeground(text_color if j == 0 else secondary_color)
                if j == 0:
                    item.setIcon(swatches[c.color])
                    if c.id in selected_ids:
                        selected.append(item)
                if j == len(LIST_HEADERS) - 1:
                    item.setData(RECORD_KIND_ROLE, c.kind)
                self.records.setItem(i, j, item)
                if c.id == current_id and j == current_column:
                    current_item = item
        self.records.setSortingEnabled(True)
        selection = QItemSelectionModel.SelectionFlag
        if current_item is not None:
            self.records.setCurrentItem(current_item, selection.NoUpdate)
        for item in selected:
            self.records.selectionModel().select(self.records.indexFromItem(item), selection.Select | selection.Rows)
        self.record_stack.setCurrentWidget(self.records if items else self.record_empty)
        self.list_info.setVisible(bool(items))
        if items:
            self.list_info.setText(tr("main.list.info.one" if len(items) == 1 else "main.list.info", count=len(items)))
        else:
            has_records = bool(self.semester.courses)
            self.record_empty_text.setText(tr("main.list.no_matches" if has_records else "main.list.empty"))
            text = tr("main.list.clear_filters" if has_records else "main.new_course")
            self.record_empty_button.setText(text)
            self.record_empty_button.setAccessibleName(text)

    def save(self, candidate):
        try:
            save_schedule(candidate, self.path)
        except (OSError, ValueError) as error:
            QMessageBox.warning(self, tr("main.save_failed"), str(error))
            return False
        self.schedule = candidate
        return True

    def commit(self, candidate, *, reset_week=False, track_courses=False):
        if track_courses and candidate == self.schedule:
            return True
        active_id = self.schedule.active_id
        before = next((term for term in self.schedule.semesters if term.id == candidate.active_id), None) if track_courses else None
        if not self.save(candidate):
            self.refresh()
            return False
        if track_courses:
            self.clear_undo_notice()
            self._undo.append(_CourseChange(deepcopy(before), deepcopy(self.semester), active_id))
            self._redo.clear()
            self.update_shortcuts()
        if reset_week:
            self.week = self.current_week()
        self.refresh()
        return True

    def apply_planner_semester(self, semester, count):
        candidate = deepcopy(self.schedule)
        new_term = semester.id != candidate.active_id
        if new_term:
            candidate.semesters.append(semester)
            candidate.active_id = semester.id
        else:
            candidate.semesters = [semester if term.id == semester.id else term for term in candidate.semesters]
        if self.commit(candidate, reset_week=new_term, track_courses=True):
            self.show_notice("planner.applied", count=count, term=semester.name, undo=True)

    def undo_course_change(self):
        if not self.table.read_only:
            self.apply_course_history(self._undo, self._redo, undo=True)

    def redo_course_change(self):
        if not self.table.read_only:
            self.apply_course_history(self._redo, self._undo, undo=False)

    def apply_course_history(self, source, destination, *, undo):
        if not source:
            return
        change = source[-1]
        candidate = deepcopy(self.schedule)
        if change.before is None and undo and len(candidate.semesters) > 1:
            candidate.semesters = [term for term in candidate.semesters if term.id != change.semester_id]
            remaining = {term.id for term in candidate.semesters}
            if change.previous_active_id in remaining:
                candidate.active_id = change.previous_active_id
            elif candidate.active_id not in remaining:
                candidate.active_id = candidate.semesters[0].id
        else:
            candidate.active_id = change.semester_id
            if change.before is None:
                existing = next((term for term in candidate.semesters if term.id == change.semester_id), None)
                if existing is None:
                    candidate.semesters.append(deepcopy(change.after))
                else:
                    existing.courses = [] if undo else deepcopy(change.after.courses)
            else:
                previous, desired = (change.after, change.before) if undo else (change.before, change.after)
                semester = candidate.active
                semester.courses = deepcopy(desired.courses)
                if previous.weeks != desired.weeks and semester.weeks == previous.weeks:
                    semester.weeks = desired.weeks
                if previous.periods != desired.periods and semester.periods == previous.periods:
                    semester.periods = deepcopy(desired.periods)
                    semester.lunch_after = min(semester.lunch_after, len(semester.periods))
        switched_semester = candidate.active_id != self.schedule.active_id
        if self.commit(candidate, reset_week=switched_semester):
            destination.append(source.pop())
            self.update_shortcuts()
            self.show_notice("toast.undone" if undo else "toast.redone")

    def clear_course_history(self, semester_id=None):
        last_change = self._undo[-1] if self._undo else None
        for stack in (self._undo, self._redo):
            stack[:] = [change for change in stack if semester_id is not None and change.semester_id != semester_id]
        if last_change is not None and (not self._undo or self._undo[-1] is not last_change):
            self.clear_undo_notice()
        self.update_shortcuts()

    def clear_undo_notice(self):
        if self._toast_message and self._toast_message[2] == "toast.undo":
            self._toast_message = None
            self.toast.clear()

    def toggle_language(self):
        language = "en_US" if get_language() == "zh_CN" else "zh_CN"
        candidate = replace(self.schedule, settings=replace(self.schedule.settings, language=language))
        if self.save(candidate):
            set_language(language)
            self.languageChanged.emit(language)
            self.retranslate()

    def switch_semester(self, index):
        chosen = self.term_combo.itemData(index)
        if chosen is None:
            self.term_combo.setCurrentIndex(self.term_combo.findData(self.schedule.active_id))
            self.term_dialog(True)
        elif chosen != self.schedule.active_id:
            candidate = deepcopy(self.schedule)
            candidate.active_id = chosen
            self.commit(candidate, reset_week=True)

    def add_course(self):
        self.add_at(date.today().isoweekday() if self.week == self.semester.week_of(date.today()) else 1, 1)

    def add_at(self, weekday, period, end_period=None, *, kind="course"):
        self.run_editor(CourseDialog(self.semester, self.week, weekday=weekday, period=period,
                                     end_period=end_period, kind=kind, parent=self))

    def edit_course(self, course_id):
        course = next((c for c in self.semester.courses if c.id == course_id), None)
        if course:
            self.run_editor(CourseDialog(self.semester, self.week, course=course, parent=self), course_id)

    def cell_context_menu(self, weekday, period, position):
        menu = QMenu(self)
        if not self.table.cell_has_course(weekday, period):
            for kind in KINDS:
                menu.addAction(tr(f"course.title.new.{kind}"),
                               lambda checked=False, value=kind: self.add_at(weekday, period, kind=value))
        for course in self.table.outside_week_courses_at(weekday, period):
            if menu.actions():
                menu.addSeparator()
            name = course.name.replace("&", "&&")
            menu.addAction(tr("main.context.edit_named", name=name),
                           lambda checked=False, key=course.id: self.edit_course(key))
            menu.addAction(tr("main.context.jump_to_week", name=name),
                           lambda checked=False, key=course.id: self.locate_course(key))
        menu.aboutToHide.connect(menu.deleteLater)
        menu.popup(position)

    def course_context_menu(self, course_id, position, *, selected_ids=None):
        course = next((c for c in self.semester.courses if c.id == course_id), None)
        if course is None:
            return
        menu = QMenu(self)
        if selected_ids and len(selected_ids) > 1:
            menu.addAction(tr("main.context.delete_selected", count=len(selected_ids)),
                           lambda: self.remove_courses(selected_ids))
        else:
            menu.addAction(tr("main.context.edit"), lambda: self.edit_course(course_id))
            menu.addAction(tr("main.context.copy"), lambda: self.copy_course(course))
            if selected_ids is None:
                palette = menu.addMenu(tr("main.context.color"))
                for key in COLORS:
                    action = palette.addAction(icon("dot", course_colors(key)[1], 12), tr(f"item.color.{key}"),
                                               lambda checked=False, value=key: self.recolor_course(course_id, value))
                    action.setCheckable(True)
                    action.setChecked(course.color == key)
            else:
                menu.addAction(tr("main.context.locate"), lambda: self.locate_course(course_id))
            menu.addSeparator()
            menu.addAction(tr("editor.delete"), lambda: self.remove_course(course))
        menu.aboutToHide.connect(menu.deleteLater)
        menu.popup(position)

    def copy_course(self, template):
        self.run_editor(CourseDialog(self.semester, self.week, template=template, parent=self))

    def move_course(self, course_id, weekday, first_period, last_period):
        candidate = deepcopy(self.schedule)
        course = next((c for c in candidate.active.courses if c.id == course_id), None)
        if course is None or (course.weekday, course.start_period, course.end_period) == (
            weekday, first_period, last_period
        ):
            return
        course.weekday, course.start_period, course.end_period = weekday, first_period, last_period
        if self.commit(candidate, track_courses=True):
            self.show_notice("toast.course_moved", name=course.name, undo=True)

    def recolor_course(self, course_id, color):
        candidate = deepcopy(self.schedule)
        course = next((c for c in candidate.active.courses if c.id == course_id), None)
        if course is not None and course.color != color:
            course.color = color
            self.commit(candidate, track_courses=True)

    def remove_course(self, course):
        self.remove_courses({course.id})

    def remove_courses(self, course_ids):
        removed = [course for course in self.semester.courses if course.id in course_ids]
        if not removed:
            return
        if len(removed) == 1:
            prompt = tr("course.delete_prompt", name=removed[0].name)
            detail = tr("course.delete_detail")
        else:
            prompt = tr("course.delete_batch_prompt", count=len(removed))
            detail = tr("course.delete_batch_detail")
        if confirm_removal(self, prompt, detail, tr("editor.delete")):
            candidate = deepcopy(self.schedule)
            candidate.active.courses = [c for c in candidate.active.courses if c.id not in course_ids]
            if self.commit(candidate, track_courses=True):
                self.show_deletion_notice(removed)

    def show_deletion_notice(self, removed):
        if len(removed) == 1:
            self.show_notice("toast.course_deleted", name=removed[0].name, undo=True)
        else:
            self.show_notice("toast.courses_deleted", count=len(removed), undo=True)

    def run_editor(self, dialog, original=None):
        accepted = dialog.exec() == QDialog.DialogCode.Accepted
        copy = dialog.copy_course if accepted else None
        result = dialog.result_course
        dialog.deleteLater()
        if copy is not None:
            self.copy_course(copy)
        elif accepted:
            candidate = deepcopy(self.schedule)
            items = candidate.active.courses
            removed = []
            if original is None:
                if result:
                    items.append(result)
            else:
                idx = next(i for i, c in enumerate(items) if c.id == original)
                if result is None:
                    removed.append(items.pop(idx))
                else:
                    items[idx] = result
            if self.commit(candidate, track_courses=True) and removed:
                self.show_deletion_notice(removed)

    def term_dialog(self, create):
        dialog = SemesterDialog(None if create else self.semester, parent=self, can_inherit_periods=create)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            candidate = deepcopy(self.schedule)
            values = (dialog.name_value, dialog.monday_value, dialog.weeks_value)
            if create:
                sem = make_semester(*values)
                if dialog.inherit_periods.isChecked():
                    sem.periods = deepcopy(self.semester.periods)
                    sem.lunch_after = self.semester.lunch_after
                    sem.lunch_rows = self.semester.lunch_rows
                candidate.semesters.append(sem)
                candidate.active_id = sem.id
            else:
                candidate.active.name, candidate.active.monday, candidate.active.weeks = values
            shortened = not create and candidate.active.weeks < self.semester.weeks
            if self.commit(candidate, reset_week=True) and shortened:
                self.clear_course_history(candidate.active_id)
        dialog.deleteLater()

    def remove_term(self):
        if len(self.schedule.semesters) <= 1:
            return
        if confirm_removal(self, tr("main.remove_term_prompt", name=self.semester.name),
                           tr("main.remove_term_detail"), tr("main.card.remove_term.action")):
            candidate = deepcopy(self.schedule)
            removed_id = candidate.active_id
            index = next(i for i, semester in enumerate(candidate.semesters) if semester.id == removed_id)
            del candidate.semesters[index]
            candidate.active_id = candidate.semesters[min(index, len(candidate.semesters) - 1)].id
            if self.commit(candidate, reset_week=True):
                self.clear_course_history(removed_id)

    def edit_periods(self):
        dialog = PeriodsDialog(self.semester, parent=self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            candidate = deepcopy(self.schedule)
            sem = candidate.active
            sem.periods, sem.lunch_after = dialog.periods_value, dialog.lunch_after_value
            sem.lunch_rows = dialog.lunch_rows_value
            rows_changed = (len(sem.periods) < len(self.semester.periods) or
                            any(old != new for old, new in dialog.period_map.items()) or
                            len(dialog.period_map) != len(self.semester.periods))
            for c in sem.courses:
                c.start_period = dialog.period_map[c.start_period]
                c.end_period = dialog.period_map[c.end_period]
            if self.commit(candidate) and rows_changed:
                self.clear_course_history(sem.id)
        dialog.deleteLater()

    def file_action(self, op):
        kind = tr("main.file.json" if op in ("backup", "restore") else "main.file.csv")
        if op in ("backup", "template", "csv"):
            target, _ = QFileDialog.getSaveFileName(self, tr("main.file.save"), tr(f"main.file.name.{op}"), kind)
        else:
            target, _ = QFileDialog.getOpenFileName(self, tr("main.file.open"), "", kind)
        if not target:
            return
        try:
            if op in ("csv", "template") and Path(target).resolve() == self.path.resolve():
                QMessageBox.warning(self, tr("main.file.choose_export_location"), tr("main.file.live_file_warning"))
                return
            if op == "restore":
                candidate = import_backup(target)
                count = len(candidate.semesters)
                answer = QMessageBox.question(self, tr("main.restore_all_terms"),
                    tr("main.restore_confirm.one" if count == 1 else "main.restore_confirm", count=count),
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No)
                candidate.settings.language = self.schedule.settings.language
                if answer != QMessageBox.StandardButton.Yes or not self.commit(candidate, reset_week=True):
                    return
                self.clear_course_history()
                self.show_notice("main.restore_complete")
            elif op == "import":
                added = import_csv(target, self.semester)
                candidate = deepcopy(self.schedule)
                candidate.active.courses.extend(added)
                if added and not self.commit(candidate, track_courses=True):
                    return
                count = len(added)
                if count:
                    self.show_notice("main.import_added.one" if count == 1 else "main.import_added", count=count, undo=True)
                else:
                    self.show_notice("main.import_empty")
            else:
                if op == "backup":
                    export_backup(self.schedule, target)
                elif op == "template":
                    write_csv_template(target)
                else:
                    export_csv(self.semester, target)
                self.show_notice("main.file.saved", path=target, folder=Path(target).resolve().parent)
        except (ValueError, OSError) as error:
            QMessageBox.warning(self, tr("main.file.failed"), str(error))

    def show_notice(self, key, *, folder=None, undo=False, **params):
        action_key, action = None, None
        if undo:
            action_key, action = "toast.undo", self.undo_course_change
        elif folder is not None:
            action_key = "toast.open_folder"
            action = lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))
        self._toast_message = (key, params, action_key)
        self.toast.show_message(tr(key, **params), tr(action_key) if action_key else "", action)

    def set_theme_mode(self, mode):
        if mode in THEME_MODES and mode != self.theme_mode:
            self.theme_mode = mode
            self.theme_combo.setCurrentIndex(self.theme_combo.findData(mode))
            self.window_settings.setValue(THEME_KEY, mode)
            self.apply_theme()

    def system_theme_changed(self, scheme):
        if self.theme_mode == "system":
            self.apply_theme()

    def apply_theme(self):
        apply_application_theme(QApplication.instance(), self.theme_mode)
        c = colors()
        self.setStyleSheet(f"""
            QWidget#base, QWidget#cardPage {{ background: {c['bg']}; }}
            QFrame#sidebar {{ background: {c['sidebar']}; border-right: 1px solid {c['sidebar_line']}; }}
            QFrame#appbar {{ background: {c['surface']}; }}
            QFrame#appbar, QWidget#weekTools {{ border-bottom: 1px solid {c['line']}; }}
            QFrame#saveStatus, QFrame#miniCalendar {{ border-top: 1px solid {c['sidebar_line']}; }}
            QFrame#saveDot {{ background: {c['accent']}; border-radius: 3px; }}
            QLabel#brandName {{ font-size: 21px; font-weight: 700; }}
            QLabel#brandEnglish {{ font-size: 11px; font-weight: 600; color: {c['muted']}; }}
            QLabel#navGroup {{ color: {c['hint']}; font-size: 11px; font-weight: 600; margin: 0 0 5px 10px; }}
            QLabel#pageTitle {{ font-size: 26px; font-weight: 700; }}
            QLabel#subtitle {{ font-size: 12px; color: {c['muted']}; }}
            QLabel#muted {{ color: {c['muted']}; font-size: 12px; }}
            QFrame#saveStatus QLabel#muted, QLabel#miniDayName {{ color: {c['hint']}; font-size: 12px; }}
            QLabel#miniTitle, QLabel#cardTitle {{ font-weight: 600; }}
            QLabel#miniTitle {{ font-size: 13px; }}
            QFrame#weekCard, QFrame#contentCard {{ background: {c['surface']};
                border: 1px solid {c['divider']}; border-radius: 12px; }}
            QScrollArea#cardScroll {{ background: transparent; border: none; }}
            QComboBox#termCombo {{ font-size: 14px; font-weight: 600; padding: 4px 27px 4px 7px;
                border: 1px solid transparent; background: transparent; }}
            QComboBox#weekCombo {{ font-size: 15px; font-weight: 600;
                padding: 3px 27px 3px 4px; background: transparent; border: 1px solid transparent; }}
            QComboBox#termCombo:hover, QComboBox#weekCombo:hover {{ background: {c['hover']}; }}
            QComboBox#themeCombo, QPushButton#languageSwitch, QPushButton#widgetModeButton {{
                color: {c['text']}; background: {c['surface']}; border: 1px solid {c['divider']};
                border-radius: 7px; font-size: 12px; min-height: 16px; padding: 4px 10px; }}
            QComboBox#themeCombo {{ padding-right: 27px; }}
            QComboBox#themeCombo:hover, QPushButton#languageSwitch:hover, QPushButton#widgetModeButton:hover {{
                background: {c['hover']}; }}
            QComboBox#themeCombo:focus, QPushButton#languageSwitch:focus, QPushButton#widgetModeButton:focus {{
                border-color: {c['accent']}; }}
            QPushButton[role="nav"] {{ text-align: left; padding: 8px 10px;
                font-size: 14px; border: none; background: transparent; border-radius: 7px; }}
            QPushButton[role="nav"]:hover {{ background: {c['hover']}; }}
            QPushButton[role="nav"]:checked {{ background: {c['accent_soft']}; color: {c['accent']};
                font-weight: 600; }}
            QPushButton[role="primary"] {{ background: {c['accent_solid']}; color: {c['on_accent_solid']};
                border: 1px solid transparent; font-size: 13px; font-weight: 600; border-radius: 8px;
                padding: 6px 13px; }}
            QPushButton[role="primary"]:hover, QPushButton[role="primary"]:pressed {{
                background: {c['accent_solid_hover']}; }}
            QPushButton[role="primary"]:focus {{ border-color: {c['on_accent_solid']}; }}
            QPushButton[role="outline"] {{ border: 1px solid {c['divider']}; background: {c['surface']};
                padding: 6px 11px; font-size: 13px; }}
            QPushButton[role="quiet"], QPushButton[role="tiny"] {{ border: none;
                color: {c['muted']}; background: transparent; }}
            QPushButton[role="quiet"] {{ padding: 4px 8px; font-size: 12px; }}
            QPushButton[role="soft"] {{ background: {c['accent_soft']}; color: {c['accent']};
                padding: 4px 9px; font-size: 12px; border: none; }}
            QPushButton[role="quiet"]:checked {{
                background: {c['accent_soft']}; color: {c['accent']}; }}
            QPushButton#backToday[currentWeek="true"] {{
                background: transparent; color: {c['muted']}; }}
            QPushButton#backToday:hover {{ background: {c['hover']}; }}
            QPushButton#removeTerm:enabled {{ color: {c['danger']}; }}
            QPushButton[role="square"] {{ padding: 3px; min-width: 21px; min-height: 21px; }}
            QPushButton[role="tiny"] {{ padding: 2px; min-width: 15px; min-height: 15px; }}
            QPushButton[role="outline"]:hover, QPushButton[role="quiet"]:hover,
            QPushButton[role="tiny"]:hover {{ background: {c['hover']}; }}
            QTableWidget::item {{ border-bottom: 1px solid {c['line']}; padding: 5px; }}
            QTableWidget#records::item:hover:!selected {{ background: {c['hover']}; }}
            QMainWindow#courseDeckWindow[widgetMode="true"],
            QWidget#base[glass="true"] {{ background: transparent; border: none; }}
            QWidget#base[glass="true"] QFrame#weekCard {{ border: none; background: transparent; }}
        """)
        brand = brand_icon()
        self.logo.setIcon(brand)
        self.setWindowIcon(brand)
        self.term_icon.setIcon(icon("term", c["muted"]))
        self.search_icon.setIcon(icon("search", c["hint"], 16))
        shadow = QColor(c["accent_solid"])
        shadow.setAlpha(35)
        self.add_button.graphicsEffect().setColor(shadow)
        for item in self.findChildren(QPushButton):
            tint_button(item)
        self.next_class.apply_theme()
        self.compact.apply_theme()
        self.compact_dock.apply_theme()
        self.mini.apply_theme()
        self.toast.apply_theme()
        for handle in self.resize_handles.values():
            handle.apply_theme()
        for editor in self.findChildren(_EditorDialog):
            editor.apply_theme()
        self.table.apply_theme()
        self.refresh_list()
        self.planner.apply_theme()
        self.base.update()
        if self.isVisible():
            self.apply_native_theme()

    def apply_native_theme(self):
        if QApplication.platformName() == "windows":
            hwnd = int(self.winId())
            if self.widget_mode:
                set_frost(hwnd, True, dark=is_dark())
            else:
                set_titlebar_theme(hwnd, dark=is_dark())

    def eventFilter(self, watched, event):
        if self.widget_mode and not self.widget_locked and watched in (self.compact, self.compact.grip):
            if event.type() == QEvent.Type.MouseButtonPress and event.button() == Qt.MouseButton.LeftButton:
                self._drag = event.globalPosition().toPoint()
                if not self.layer.attached and self.windowHandle().startSystemMove():
                    self._drag = None
                return True
            if event.type() == QEvent.Type.MouseMove and self._drag is not None:
                position = event.globalPosition().toPoint()
                delta = position - self._drag
                self._drag = position
                if self.layer.attached:
                    ratio = self.devicePixelRatioF()
                    try:
                        self.layer.move_by(round(delta.x() * ratio), round(delta.y() * ratio))
                    except OSError as error:
                        self._drag = None
                        QMessageBox.warning(self, tr("main.desktop_layer"), str(error))
                else:
                    self.move(self.pos() + delta)
                self.geometry_timer.start()
                return True
            if event.type() == QEvent.Type.MouseButtonRelease:
                self._drag = None
        return super().eventFilter(watched, event)

    def build_resize_handles(self):
        cursors = (
            (LEFT, Qt.CursorShape.SizeHorCursor), (RIGHT, Qt.CursorShape.SizeHorCursor),
            (TOP, Qt.CursorShape.SizeVerCursor), (BOTTOM, Qt.CursorShape.SizeVerCursor),
            (LEFT | TOP, Qt.CursorShape.SizeFDiagCursor), (RIGHT | BOTTOM, Qt.CursorShape.SizeFDiagCursor),
            (RIGHT | TOP, Qt.CursorShape.SizeBDiagCursor), (LEFT | BOTTOM, Qt.CursorShape.SizeBDiagCursor),
        )
        handles = {}
        for edges, cursor in cursors:
            handle = WidgetResizeHandle(edges, cursor, self.base)
            handle.pressed.connect(self.start_widget_resize)
            handle.dragged.connect(self.resize_widget)
            handle.released.connect(self.finish_widget_resize)
            handles[edges] = handle
        return handles

    def update_resize_handles(self):
        width, height = self.base.width(), self.base.height()
        edge, corner, grip = 6, 13, 20
        regions = {
            LEFT: (0, corner, edge, height - 2 * corner),
            RIGHT: (width - edge, corner, edge, height - corner - grip),
            TOP: (corner, 0, width - 2 * corner, edge),
            BOTTOM: (corner, height - edge, width - corner - grip, edge),
            LEFT | TOP: (0, 0, corner, corner),
            RIGHT | TOP: (width - corner, 0, corner, corner),
            LEFT | BOTTOM: (0, height - corner, corner, corner),
            RIGHT | BOTTOM: (width - grip, height - grip, grip, grip),
        }
        can_resize = self.widget_mode and not self.widget_locked
        embedded = can_resize and self.layer.attached
        for edges, handle in self.resize_handles.items():
            visible = can_resize and (not embedded or handle.corner)
            if visible:
                handle.setGeometry(*regions[edges])
                handle.raise_()
            handle.setVisible(visible)

    def start_widget_resize(self, edges, position):
        if self.widget_mode and not self.widget_locked:
            self._resize = (edges, position, self.widget_screen_geometry())

    def resize_widget(self, position):
        if self._resize is None:
            return
        edges, origin, original = self._resize
        delta = position - origin
        target = QRect(original)
        minimum = self.minimumSize()
        if edges & LEFT:
            target.setLeft(min(original.left() + delta.x(), original.right() - minimum.width() + 1))
        if edges & RIGHT:
            target.setWidth(max(minimum.width(), original.width() + delta.x()))
        if edges & TOP:
            target.setTop(min(original.top() + delta.y(), original.bottom() - minimum.height() + 1))
        if edges & BOTTOM:
            target.setHeight(max(minimum.height(), original.height() + delta.y()))
        if self.layer.attached:
            ratio = self.devicePixelRatioF()
            try:
                self.layer.resize_by(round((target.width() - self.width()) * ratio),
                                     round((target.height() - self.height()) * ratio))
            except OSError as error:
                self.finish_widget_resize()
                QMessageBox.warning(self, tr("main.desktop_layer"), str(error))
        else:
            self.setGeometry(target)
        self.geometry_timer.start()

    def finish_widget_resize(self):
        self._resize = None

    def widget_screen_geometry(self):
        return QRect(self.mapToGlobal(QPoint()), self.size())

    def restore_widget_geometry(self):
        geometry = QRect(self._widget_geometry)
        screen = QGuiApplication.screenAt(geometry.center()) if geometry.isValid() else None
        available = (screen or self.screen()).availableGeometry()
        if not geometry.isValid():
            size = self.size().boundedTo(QSize(1020, 705))
            geometry = QRect(self.pos(), size)
        size = geometry.size().boundedTo(available.size()).expandedTo(WIDGET_MINIMUM)
        x = max(available.left(), min(geometry.x(), available.right() - size.width() + 1))
        y = max(available.top(), min(geometry.y(), available.bottom() - size.height() + 1))
        self.setGeometry(QRect(QPoint(x, y), size))

    def schedule_geometry_save(self):
        if not self._changing_mode and self.isVisible() and hasattr(self, "geometry_timer"):
            self.geometry_timer.start()

    def save_window_geometry(self):
        if self._changing_mode:
            return
        self.geometry_timer.stop()
        self.window_settings.setValue("widget/active", self.widget_mode)
        self.window_settings.setValue("widget/embedded", self.widget_mode and self.layer.attached)
        if self.isMinimized():
            self.window_settings.sync()
            return
        if self.widget_mode:
            self._widget_geometry = self.widget_screen_geometry()
            self.window_settings.setValue("widget/geometry", self._widget_geometry)
        else:
            self.window_settings.setValue("main/geometry", self.saveGeometry())
            self.window_settings.setValue("main/state", self.saveState())
        self.window_settings.sync()

    def moveEvent(self, event):
        super().moveEvent(event)
        self.schedule_geometry_save()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "resize_handles") and self.widget_mode:
            self.update_resize_handles()
        self.schedule_geometry_save()

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.Type.WindowStateChange:
            self.schedule_geometry_save()

    def show_at_startup(self):
        if self.window_settings.value("widget/active", False, type=bool):
            embedded = self.window_settings.value("widget/embedded", False, type=bool)
            self.toggle_widget()
            if embedded:
                self._apply_widget_layer(pinned=self._prefer_pinned, embedded=True, warn_on_failure=False)
        else:
            self.show()

    def toggle_widget(self):
        entering = not self.widget_mode
        self.save_window_geometry()
        if entering:
            self._normal_geometry = self.saveGeometry()
            self._normal_flags = self.windowFlags()
            self._normal_page = self.pages.currentIndex()
            self.select_page(WEEK_PAGE)
        else:
            try:
                self.layer.detach()
            except OSError as error:
                QMessageBox.warning(self, tr("main.desktop_widget"), str(error))
                return
            if QApplication.platformName() == "windows":
                set_frost(int(self.winId()), False, dark=is_dark())
        self._changing_mode = True
        self.widget_mode = entering
        self.hide()
        self._drag = None
        self._resize = None
        flags = Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint
        if self._prefer_pinned:
            flags |= Qt.WindowType.WindowStaysOnTopHint
        self.setWindowFlags(flags if entering else self._normal_flags)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, entering)
        self.setProperty("widgetMode", entering)
        self.base.setProperty("glass", entering)
        self.sidebar_scroll.setVisible(not entering)
        self.appbar.setVisible(not entering)
        self.heading.setVisible(not entering)
        self.week_tools.setVisible(not entering)
        self.compact_dock.setVisible(entering)
        self.compact.set_layer(self._prefer_pinned, False)
        # Keep the rectangular timetable and its scrollbars inside the rounded surface.
        margins = CORNER_INSETS if entering else BODY_MARGINS
        self.body_layout.setContentsMargins(*margins)
        week_margins = (0, 0, 0, 0) if entering else CORNER_INSETS
        self.week_card.layout().setContentsMargins(*week_margins)
        self.setWindowState(Qt.WindowState.WindowNoState)
        if entering:
            self.setMinimumSize(WIDGET_MINIMUM)
            self.restore_widget_geometry()
        else:
            self.setMinimumSize(NORMAL_MINIMUM)
            self.select_page(self._normal_page)
            self.restoreGeometry(self._normal_geometry)
        self.apply_theme()
        self.table.set_background_opacity(0 if entering else 100)
        self.apply_widget_lock()
        self.apply_widget_opacity()
        self.base.setFocusPolicy(Qt.FocusPolicy.ClickFocus if entering else Qt.FocusPolicy.NoFocus)
        if entering:
            # Give Qt a default focus target outside the Tab chain before window activation.
            self.base.setFocus(Qt.FocusReason.OtherFocusReason)
        else:
            self.base.clearFocus()
        self.show()
        self.update_resize_handles()
        self._changing_mode = False
        self.save_window_geometry()

    def set_widget_locked(self, locked):
        self.widget_locked = locked
        self.window_settings.setValue("widget/locked", locked)
        self.compact.set_locked(locked)
        self.apply_widget_lock()
        self.update_resize_handles()

    def apply_widget_lock(self):
        locked = self.widget_mode and self.widget_locked
        if locked:
            self._drag = self._resize = None
            self.clear_undo_notice()
        self.table.set_read_only(locked)
        self.update_shortcuts()

    def set_widget_opacity(self, percent):
        self.window_settings.setValue("widget/opacity", percent)
        self.apply_widget_opacity()

    def apply_widget_opacity(self):
        percent = self.compact.slider.value() if self.widget_mode else 100
        self.base.opacity = percent if self.widget_background_only else 100
        self.setWindowOpacity(1.0 if self.widget_background_only else percent / 100)
        self.base.update()

    def set_widget_background_only(self, enabled):
        self.widget_background_only = enabled
        self.window_settings.setValue("widget/backgroundOnly", enabled)
        self.compact.set_background_only(enabled)
        self.apply_widget_opacity()

    def set_widget_auto_hide(self, enabled):
        self.widget_auto_hide = enabled
        self.window_settings.setValue("widget/autoHide", enabled)
        self.compact_dock.set_auto_hide(enabled)

    def set_widget_pinned(self, pinned):
        if self._apply_widget_layer(pinned=pinned, embedded=False):
            self._prefer_pinned = pinned
            self.window_settings.setValue("widget/pinned", pinned)

    def switch_layer(self):
        self._apply_widget_layer(pinned=self._prefer_pinned, embedded=not self.layer.attached)

    def _apply_widget_layer(self, *, pinned, embedded, warn_on_failure=True):
        if not self.widget_mode:
            return False
        geometry = self.widget_screen_geometry()
        self._changing_mode = True
        try:
            if self.layer.attached:
                self.layer.detach()
            self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, pinned and not embedded)
            self.show()
            self.setGeometry(geometry)
            if embedded:
                self.layer.attach(int(self.winId()))
        except OSError as error:
            if not self.layer.attached:
                self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, self._prefer_pinned)
                self.show()
                self.setGeometry(geometry)
            if warn_on_failure:
                QMessageBox.warning(self, tr("main.desktop_layer"), str(error))
            return False
        finally:
            embedded_now = self.layer.attached
            pinned_now = bool(self.windowFlags() & Qt.WindowType.WindowStaysOnTopHint) and not embedded_now
            self.compact.set_layer(pinned_now, embedded_now)
            self.apply_native_theme()
            self.apply_widget_opacity()
            self.update_resize_handles()
            self._changing_mode = False
            self.save_window_geometry()
        return True

    def showEvent(self, event):
        super().showEvent(event)
        self.apply_native_theme()

    def show_from_tray(self):
        if self.isMinimized():
            self.showNormal()
        else:
            self.show()
        if not self.layer.attached:
            self.raise_()
            self.activateWindow()

    def activate_from_launch(self):
        if self.layer.attached:
            self.toggle_widget()
        self.show_from_tray()

    def closeEvent(self, event):
        self.save_window_geometry()
        if self.tray_available and not self.exiting:
            event.ignore()
            self.hide()
            self.trayHidden.emit()
        else:
            event.accept()
            QApplication.instance().quit()
