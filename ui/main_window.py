"""课序主窗口，负责串联周课表、编辑器、数据文件和桌面模式。"""

from copy import deepcopy
from dataclasses import replace
from datetime import date, timedelta
from pathlib import Path

from PySide6.QtCore import QEvent, QSettings, QSize, QTimer, Qt, Signal
from PySide6.QtGui import QColor, QShortcut, QKeySequence
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QComboBox, QDialog, QFileDialog, QFrame,
    QGraphicsDropShadowEffect, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMainWindow, QMessageBox,
    QPushButton, QScrollArea, QStackedWidget, QTableWidget, QTableWidgetItem,
    QVBoxLayout, QWidget,
)

from i18n import get_language, set_language, tr
from models import make_semester
from storage import (
    DEFAULT_PATH, export_backup, export_csv, import_backup, import_csv,
    save_schedule, write_csv_template,
)
from ui.course_dialog import CourseDialog
from ui.desktop import DesktopLayer, set_frost, set_light_titlebar
from ui.next_class import NextClassCard
from ui.settings_dialog import PeriodsDialog, SemesterDialog
from ui.theme import colors, course_colors
from ui.timetable import Timetable
from ui.widget_controls import WidgetControls
from ui.widgets import MiniCalendar, brand_icon, button, icon, tint_button


PAGES = ("main.weekly_schedule", "main.course_list", "main.term_periods", "main.data_management")
LIST_HEADERS = ("name", "time", "location", "teacher", "weeks", "type")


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
        self._prefer_pinned = self.window_settings.value("widget/pinned", True, type=bool)
        self.week = self.current_week()
        self.lunch_collapsed = False
        self.widget_mode = False
        self._widget_geometry = None
        self.layer = DesktopLayer()
        self.tray_available = False
        self.exiting = False
        self._drag = None
        self._today = date.today()
        self.action_rows = []
        self.setWindowIcon(brand_icon())
        self.setMinimumSize(840, 565)
        available = self.screen().availableGeometry()
        self.resize(min(1460, int(available.width() * .94)),
                    min(980, int(available.height() * .92)))
        self.base = QWidget()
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
        self.body_layout.setContentsMargins(24, 18, 24, 18)
        self.body_layout.setSpacing(16)
        self.right_layout.addWidget(main, 1)
        self.build_heading()
        self.pages = QStackedWidget()
        self.body_layout.addWidget(self.pages, 1)
        self.pages.addWidget(self.build_week())
        self.pages.addWidget(self.build_list())
        self.pages.addWidget(self.build_settings())
        self.pages.addWidget(self.build_data())
        self.next_class.set_semester(self.semester)
        self.show_week()
        self.retranslate()
        self.apply_theme()
        self.shortcut = QShortcut(QKeySequence("Ctrl+N"), self)
        self.shortcut.activated.connect(self.add_course)
        self.day_timer = QTimer(self, interval=30_000)
        self.day_timer.timeout.connect(self.roll_date)
        self.day_timer.start()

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
        logo = QLabel()
        logo.setPixmap(brand_icon().pixmap(39, 39))
        brand.addWidget(logo)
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
        for index, symbol in enumerate(("calendar", "list", "sliders", "folder")):
            if index in (0, 2):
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
        top = row(self.appbar, (24, 9, 24, 9), 9)
        self.term_icon = QLabel()
        top.addWidget(self.term_icon)
        self.term_combo = QComboBox()
        self.term_combo.setObjectName("termCombo")
        self.term_combo.setMinimumWidth(208)
        self.term_combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.term_combo.activated.connect(self.switch_semester)
        top.addWidget(self.term_combo)
        top.addStretch()
        self.language_button = button("中 / EN", role="outline")
        self.language_button.clicked.connect(self.toggle_language)
        top.addWidget(self.language_button)
        self.widget_button = button(symbol="widget", role="outline")
        self.widget_button.clicked.connect(self.toggle_widget)
        top.addWidget(self.widget_button)
        self.right_layout.addWidget(self.appbar)

    def build_heading(self):
        self.heading = QWidget()
        title_row = row(self.heading)
        titles = QVBoxLayout()
        titles.setSpacing(4)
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
        shadow_tint = QColor(colors()["accent"])
        shadow_tint.setAlpha(35)
        shadow.setColor(shadow_tint)
        self.add_button.setGraphicsEffect(shadow)
        self.add_button.clicked.connect(self.add_course)
        title_row.addWidget(self.add_button)
        self.body_layout.addWidget(self.heading)

    def build_week(self):
        frame = QFrame()
        frame.setObjectName("weekCard")
        layout = QVBoxLayout(frame)
        layout.setContentsMargins(1, 1, 1, 1)
        layout.setSpacing(0)
        self.week_tools = QWidget()
        self.week_tools.setObjectName("weekTools")
        bar = row(self.week_tools, (12, 8, 12, 8), 6)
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
        self.back_today.clicked.connect(self.go_today)
        bar.addSpacing(5)
        bar.addWidget(self.back_today)
        bar.addStretch()
        self.lunch_button = button(symbol="rest", role="quiet")
        self.lunch_button.clicked.connect(self.toggle_lunch)
        bar.addWidget(self.lunch_button)
        layout.addWidget(self.week_tools)
        opacity = self.window_settings.value("widget/opacity", 94, type=int)
        self.compact = WidgetControls(opacity if 20 <= opacity <= 100 else 94)
        self.compact.opacityChanged.connect(self.set_widget_opacity)
        self.compact.pinRequested.connect(self.set_widget_pinned)
        self.compact.desktopRequested.connect(self.switch_layer)
        self.compact.returnRequested.connect(self.toggle_widget)
        self.compact.closeRequested.connect(self.close)
        self.compact.installEventFilter(self)
        self.compact.grip.installEventFilter(self)
        layout.addWidget(self.compact)
        self.compact.hide()
        self.table = Timetable()
        self.table.courseClicked.connect(self.edit_course)
        self.table.cellClicked.connect(self.add_at)
        layout.addWidget(self.table, 1)
        return frame

    def build_list(self):
        frame = QFrame()
        frame.setObjectName("contentCard")
        layout = QVBoxLayout(frame)
        layout.setContentsMargins(14, 14, 14, 12)
        layout.setSpacing(12)
        self.search = QLineEdit()
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self.refresh_list)
        layout.addWidget(self.search)
        self.records = QTableWidget(0, len(LIST_HEADERS))
        self.records.setIconSize(QSize(12, 12))
        self.records.verticalHeader().hide()
        header = self.records.horizontalHeader()
        header.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        header.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.records.setShowGrid(False)
        self.records.setFrameShape(QFrame.Shape.NoFrame)
        self.records.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.records.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.records.itemActivated.connect(self.open_record)
        layout.addWidget(self.records)
        self.list_info = label("", "muted")
        layout.addWidget(self.list_info)
        return frame

    def open_record(self, item):
        self.edit_course(item.data(Qt.ItemDataRole.UserRole))

    def card_page(self):
        scroll = QScrollArea()
        scroll.setObjectName("cardScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        content = QWidget()
        content.setObjectName("cardPage")
        layout = QVBoxLayout(content)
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
        self.add_button.setVisible(index in (0, 1))
        for i, item in enumerate(self.nav_buttons):
            item.setChecked(i == index)
            tint_button(item)
        self.update_subtitle()

    def retranslate(self):
        self.setWindowTitle(tr("app.title"))
        self.brand_name.setText(tr("app.name"))
        self.brand_secondary.setText(tr("main.brand_secondary"))
        self.nav_groups[0].setText(tr("main.workspace"))
        self.nav_groups[1].setText(tr("main.management"))
        self.saved_label.setText(tr("main.saved_locally"))
        self.sidebar.setFixedWidth(220 if get_language() == "en_US" else 192)
        self.resize_sidebar()
        self.term_combo.setAccessibleName(tr("main.select_term"))
        self.week_combo.setAccessibleName(tr("main.teaching_week"))
        self.search.setPlaceholderText(tr("main.search"))
        self.records.setHorizontalHeaderLabels([tr(f"main.list.header.{key}") for key in LIST_HEADERS])
        for item, key in zip(self.nav_buttons, PAGES):
            text = tr(key)
            item.setText("  " + text.replace("&", "&&"))
            item.setAccessibleName(text)
        for item, key in (
            (self.widget_button, "main.widget_mode"),
            (self.add_button, "main.new_course"),
            (self.back_today, "main.current_week"),
        ):
            item.setText(tr(key))
            item.setAccessibleName(tr(key))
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
        self.refresh_controls()
        self.refresh_list()
        self.select_page(self.pages.currentIndex())

    def update_subtitle(self):
        page = self.pages.currentIndex()
        if page == 0:
            start = self.semester.week_start(self.week)
            end = start + timedelta(days=6)
            count = sum(c.occurs(self.week) and c.kind == "course" for c in self.semester.courses)
            start_text = tr("main.date.long", year=start.year, month=start.month, day=start.day)
            end_key = "main.date.short" if end.year == start.year else "main.date.long"
            end_text = tr(end_key, year=end.year, month=end.month, day=end.day)
            subtitle = tr("main.week_summary.one" if count == 1 else "main.week_summary",
                          start=start_text, end=end_text, count=count)
        elif page == 1:
            count = len(self.semester.courses)
            subtitle = tr("main.list_summary.one" if count == 1 else "main.list_summary",
                          term=self.semester.name, count=count)
        elif page == 2:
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

    def refresh_controls(self):
        self.term_combo.clear()
        for sem in self.schedule.semesters:
            self.term_combo.addItem(sem.name, sem.id)
        self.term_combo.setCurrentIndex(self.term_combo.findData(self.schedule.active_id))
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
        self.refresh_lunch_button()

    def refresh_lunch_button(self):
        self.lunch_button.setText(tr("main.expand_noon" if self.lunch_collapsed else "main.collapse_noon"))
        self.lunch_button.setAccessibleName(self.lunch_button.text())

    def show_week(self, selected_day=None):
        sem = self.semester
        self.week_combo.setCurrentIndex(self.week - 1)
        self.prev_week.setEnabled(self.week > 1)
        self.next_week.setEnabled(self.week < sem.weeks)
        self.table.set_schedule(sem, self.week, self.lunch_collapsed)
        self.mini.select_week(sem.week_start(self.week), sem.monday,
                              sem.week_start(sem.weeks) + timedelta(days=6), selected_day)
        self.refresh_lunch_button()
        self.lunch_button.setVisible(sem.lunch_rows > 0)
        self.update_subtitle()

    def set_week(self, week, selected_day=None):
        self.week = max(1, min(week, self.semester.weeks))
        self.select_page(0)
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
        QMessageBox.information(self, tr("main.current_week"), tr("main.today_outside_terms"))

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
        self.lunch_collapsed = not self.lunch_collapsed
        self.show_week()

    def refresh_list(self):
        query = self.search.text().strip().casefold()
        items = sorted((c for c in self.semester.courses if query in
                        " ".join((c.name, c.location, c.teacher, c.notes)).casefold()),
                       key=lambda c: (c.weekday, c.start_period, c.name))
        self.records.setRowCount(len(items))
        palette = colors()
        text_color, secondary_color = QColor(palette["text"]), QColor(palette["muted"])
        swatches = {key: icon("dot", course_colors(key)[1], 12) for key in {item.color for item in items}}
        for i, c in enumerate(items):
            time = tr("main.list.period_range", day=tr(f"weekday.{c.weekday}"),
                      start=c.start_period, end=c.end_period)
            weeks = tr("main.list.week_range", start=c.start_week, end=c.end_week,
                       parity=tr(f"main.list.parity.{c.parity}"))
            for j, value in enumerate((c.name, time, c.location, c.teacher,
                                       weeks, tr(f"item.kind.{c.kind}"))):
                item = QTableWidgetItem(value or "—")
                item.setData(Qt.ItemDataRole.UserRole, c.id)
                item.setToolTip(value or "—")
                item.setForeground(text_color if j == 0 else secondary_color)
                if j == 0:
                    item.setIcon(swatches[c.color])
                self.records.setItem(i, j, item)
        if items:
            status = tr("main.list.info.one" if len(items) == 1 else "main.list.info", count=len(items))
        else:
            status = tr("main.list.no_matches" if query else "main.list.empty")
        self.list_info.setText(status)

    def save(self, candidate):
        try:
            save_schedule(candidate, self.path)
        except (OSError, ValueError) as error:
            QMessageBox.warning(self, tr("main.save_failed"), str(error))
            return False
        self.schedule = candidate
        return True

    def commit(self, candidate, *, reset_week=False):
        if not self.save(candidate):
            self.refresh()
            return False
        if reset_week:
            self.week = self.current_week()
        self.refresh()
        return True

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

    def add_at(self, weekday, period):
        self.run_editor(CourseDialog(self.semester, self.week, weekday=weekday, period=period, parent=self))

    def edit_course(self, course_id):
        course = next((c for c in self.semester.courses if c.id == course_id), None)
        if course:
            self.run_editor(CourseDialog(self.semester, self.week, course=course, parent=self), course_id)

    def run_editor(self, dialog, original=None):
        if dialog.exec() == QDialog.DialogCode.Accepted:
            candidate = deepcopy(self.schedule)
            items = candidate.active.courses
            result = dialog.result_course
            if original is None:
                if result:
                    items.append(result)
            else:
                idx = next(i for i, c in enumerate(items) if c.id == original)
                if result is None:
                    del items[idx]
                else:
                    items[idx] = result
            self.commit(candidate)
        dialog.deleteLater()

    def term_dialog(self, create):
        dialog = SemesterDialog(None if create else self.semester, parent=self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            candidate = deepcopy(self.schedule)
            values = (dialog.name_value, dialog.monday_value, dialog.weeks_value)
            if create:
                sem = make_semester(*values)
                candidate.semesters.append(sem)
                candidate.active_id = sem.id
            else:
                candidate.active.name, candidate.active.monday, candidate.active.weeks = values
            self.commit(candidate, reset_week=True)
        dialog.deleteLater()

    def edit_periods(self):
        dialog = PeriodsDialog(self.semester, parent=self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            candidate = deepcopy(self.schedule)
            sem = candidate.active
            sem.periods, sem.lunch_after = dialog.periods_value, dialog.lunch_after_value
            for c in sem.courses:
                c.start_period = dialog.period_map[c.start_period]
                c.end_period = dialog.period_map[c.end_period]
            self.commit(candidate)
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
                message = tr("main.restore_complete")
            elif op == "import":
                added = import_csv(target, self.semester)
                candidate = deepcopy(self.schedule)
                candidate.active.courses.extend(added)
                if added and not self.commit(candidate):
                    return
                count = len(added)
                if count:
                    message = tr("main.import_added.one" if count == 1 else "main.import_added", count=count)
                else:
                    message = tr("main.import_empty")
            else:
                if op == "backup":
                    export_backup(self.schedule, target)
                elif op == "template":
                    write_csv_template(target)
                else:
                    export_csv(self.semester, target)
                message = tr("main.file.saved", path=target)
            QMessageBox.information(self, tr("main.data_management"), message)
        except (ValueError, OSError) as error:
            QMessageBox.warning(self, tr("main.file.failed"), str(error))

    def apply_theme(self):
        c = colors()
        self.setStyleSheet(f"""
            QWidget#base, QWidget#cardPage {{ background: {c['bg']}; }}
            QFrame#sidebar {{ background: {c['sidebar']}; border-right: 1px solid {c['sidebar_line']}; }}
            QFrame#appbar {{ background: {c['surface']}; }}
            QFrame#appbar, QWidget#weekTools {{ border-bottom: 1px solid {c['line']}; }}
            QFrame#widgetControls {{ background: transparent; border: none; }}
            QLabel#opacityLabel {{ color: {c['muted']}; font-size: 11px; }}
            QPushButton[role="compact"] {{ background: transparent; border: 1px solid transparent;
                padding: 2px 6px; font-size: 12px; border-radius: 5px; }}
            QPushButton[role="compact"]:hover {{ background: {c['hover']}; }}
            QPushButton[role="compact"]:checked {{ color: {c['accent']}; background: {c['accent_soft']}; }}
            QPushButton[role="compact"]:focus {{ border-color: {c['accent']}; }}
            QPushButton[role="compact"]::menu-indicator {{ width: 0; height: 0; }}
            QFrame#widgetControls QSlider::groove:horizontal {{ height: 3px; background: {c['divider']};
                border-radius: 1px; }}
            QFrame#widgetControls QSlider::sub-page:horizontal {{ background: {c['accent']}; border-radius: 1px; }}
            QFrame#widgetControls QSlider::handle:horizontal {{ width: 10px; margin: -4px 0;
                background: {c['surface']}; border: 1px solid {c['accent']}; border-radius: 5px; }}
            QFrame#saveStatus, QFrame#miniCalendar {{ border-top: 1px solid {c['sidebar_line']}; }}
            QFrame#saveDot {{ background: {c['accent']}; border-radius: 3px; }}
            QLabel#brandName {{ font-size: 21px; font-weight: 700; }}
            QLabel#brandEnglish {{ font-size: 11px; font-weight: 600; color: {c['muted']}; }}
            QLabel#navGroup {{ color: {c['hint']}; font-size: 11px; font-weight: 600; margin: 0 0 5px 10px; }}
            QLabel#pageTitle {{ font-size: 29px; font-weight: 700; }}
            QLabel#subtitle {{ font-size: 13px; color: {c['muted']}; }}
            QLabel#muted {{ color: {c['muted']}; font-size: 12px; }}
            QFrame#saveStatus QLabel#muted, QLabel#miniDayName {{ color: {c['hint']}; font-size: 12px; }}
            QLabel#miniTitle, QLabel#cardTitle {{ font-weight: 600; }}
            QLabel#miniTitle {{ font-size: 13px; }}
            QFrame#weekCard, QFrame#contentCard {{ background: {c['surface']};
                border: 1px solid {c['divider']}; border-radius: 12px; }}
            QScrollArea#cardScroll {{ background: transparent; border: none; }}
            QComboBox#termCombo {{ font-size: 14px; font-weight: 600; padding: 4px 7px;
                border: 1px solid transparent; background: transparent; }}
            QComboBox#weekCombo {{ font-size: 15px; font-weight: 600;
                padding: 3px 4px; background: transparent; border: 1px solid transparent; }}
            QComboBox#termCombo:hover, QComboBox#weekCombo:hover {{ background: {c['hover']}; }}
            QPushButton[role="nav"] {{ text-align: left; padding: 8px 10px;
                font-size: 14px; border: none; background: transparent; border-radius: 7px; }}
            QPushButton[role="nav"]:hover {{ background: {c['hover']}; }}
            QPushButton[role="nav"]:checked {{ background: {c['accent_soft']}; color: {c['accent']};
                font-weight: 600; }}
            QPushButton[role="primary"] {{ background: {c['accent']}; color: white; border: none;
                font-size: 13px; font-weight: 600; border-radius: 8px; padding: 9px 15px; }}
            QPushButton[role="primary"]:hover, QPushButton[role="primary"]:pressed {{
                background: {c['accent_hover']}; }}
            QPushButton[role="outline"] {{ border: 1px solid {c['divider']}; background: {c['surface']};
                padding: 6px 11px; font-size: 13px; }}
            QPushButton[role="quiet"], QPushButton[role="tiny"] {{ border: none;
                color: {c['muted']}; background: transparent; }}
            QPushButton[role="quiet"] {{ padding: 4px 8px; font-size: 12px; }}
            QPushButton[role="soft"] {{ background: {c['accent_soft']}; color: {c['accent']};
                padding: 4px 9px; font-size: 12px; border: none; }}
            QPushButton[role="square"] {{ padding: 3px; min-width: 21px; min-height: 21px; }}
            QPushButton[role="tiny"] {{ padding: 2px; min-width: 15px; min-height: 15px; }}
            QPushButton[role="outline"]:hover, QPushButton[role="quiet"]:hover,
            QPushButton[role="tiny"]:hover, QPushButton#miniDay:hover {{ background: {c['hover']}; }}
            QPushButton#miniDay {{ border: 1px solid transparent; background: transparent; border-radius: 11px;
                color: {c['text']}; font-size: 12px; padding: 0; }}
            QPushButton#miniDay[state="week"] {{ background: {c['accent_soft']}; color: {c['accent']}; }}
            QPushButton#miniDay[state="other"], QPushButton#miniDay:disabled {{ color: {c['hint']}; }}
            QPushButton#miniDay[state="today"] {{ border-color: {c['accent']}; color: {c['accent']};
                font-weight: 600; }}
            QPushButton#miniDay[state="selected"] {{ background: {c['accent']}; color: white;
                border-color: {c['accent']}; font-weight: 600; }}
            QPushButton#miniDay:focus {{ border-color: {c['accent']}; }}
            QTableWidget::item {{ border-bottom: 1px solid {c['line']}; padding: 5px; }}
            QWidget#base[glass="true"] {{ background: rgba(255,255,255,231); border: 1px solid {c['divider']};
                border-radius: 12px; }}
            QWidget#base[glass="true"] QFrame#appbar {{ background: transparent; }}
        """)
        self.term_icon.setPixmap(icon("term", c["muted"]).pixmap(19, 19))
        for item in self.findChildren(QPushButton):
            tint_button(item)
        self.table.refresh_clock()
        self.refresh_list()
        if self.widget_mode:
            set_frost(int(self.winId()), True, dark=False)

    def eventFilter(self, watched, event):
        if self.widget_mode and watched in (self.compact, self.compact.grip):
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
                    self.layer.move_by(round(delta.x() * ratio), round(delta.y() * ratio))
                else:
                    self.move(self.pos() + delta)
                return True
            if event.type() == QEvent.Type.MouseButtonRelease:
                self._drag = None
        return super().eventFilter(watched, event)

    def toggle_widget(self):
        entering = not self.widget_mode
        if entering:
            self._normal_geometry = self.saveGeometry()
            self._normal_flags = self.windowFlags()
            self._normal_page = self.pages.currentIndex()
            self.select_page(0)
        else:
            try:
                self.layer.detach()
            except OSError as error:
                QMessageBox.warning(self, tr("main.desktop_widget"), str(error))
                return
            self._widget_geometry = self.saveGeometry()
            set_frost(int(self.winId()), False, dark=False)
        self.widget_mode = entering
        self.hide()
        flags = Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint
        if self._prefer_pinned:
            flags |= Qt.WindowType.WindowStaysOnTopHint
        self.setWindowFlags(flags if entering else self._normal_flags)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, entering)
        self.base.setProperty("glass", entering)
        self.sidebar_scroll.setVisible(not entering)
        self.appbar.setVisible(not entering)
        self.heading.setVisible(not entering)
        self.week_tools.setVisible(not entering)
        self.compact.setVisible(entering)
        self.compact.set_layer(self._prefer_pinned, False)
        margins = (3, 3, 3, 3) if entering else (24, 18, 24, 18)
        self.body_layout.setContentsMargins(*margins)
        if entering:
            self.setMinimumSize(650, 345)
            self.showNormal()
            if self._widget_geometry is not None:
                self.restoreGeometry(self._widget_geometry)
            else:
                self.resize(min(1020, self.width()), min(705, self.height()))
        else:
            self.setMinimumSize(840, 565)
            self.select_page(self._normal_page)
            self.restoreGeometry(self._normal_geometry)
        self.show()
        self.apply_theme()
        self.setWindowOpacity(self.compact.slider.value() / 100 if entering else 1.0)

    def set_widget_opacity(self, percent):
        if self.widget_mode:
            self.setWindowOpacity(percent / 100)
            self.window_settings.setValue("widget/opacity", percent)

    def set_widget_pinned(self, pinned):
        if self._apply_widget_layer(pinned=pinned, embedded=False):
            self._prefer_pinned = pinned
            self.window_settings.setValue("widget/pinned", pinned)

    def switch_layer(self):
        self._apply_widget_layer(pinned=self._prefer_pinned, embedded=not self.layer.attached)

    def _apply_widget_layer(self, *, pinned, embedded):
        if not self.widget_mode:
            return False
        try:
            if self.layer.attached:
                self.layer.detach()
            geometry = self.geometry()
            self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, pinned and not embedded)
            self.show()
            self.setGeometry(geometry)
            if embedded:
                self.layer.attach(int(self.winId()))
        except OSError as error:
            if not self.layer.attached:
                self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, self._prefer_pinned)
                self.show()
            QMessageBox.warning(self, tr("main.desktop_layer"), str(error))
            return False
        finally:
            embedded_now = self.layer.attached
            pinned_now = bool(self.windowFlags() & Qt.WindowType.WindowStaysOnTopHint) and not embedded_now
            self.compact.set_layer(pinned_now, embedded_now)
            set_frost(int(self.winId()), True, dark=False)
            self.setWindowOpacity(self.compact.slider.value() / 100)
        return True

    def showEvent(self, event):
        super().showEvent(event)
        if not self.widget_mode and QApplication.platformName() == "windows":
            set_light_titlebar(int(self.winId()))

    def show_from_tray(self):
        if self.layer.attached:
            self.toggle_widget()
        if self.isMinimized():
            self.showNormal()
        else:
            self.show()
        self.raise_()
        self.activateWindow()

    def closeEvent(self, event):
        if self.tray_available and not self.exiting:
            event.ignore()
            self.hide()
            self.trayHidden.emit()
        else:
            event.accept()
            QApplication.instance().quit()
