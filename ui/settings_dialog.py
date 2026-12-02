"""Semester and daily period settings."""

from dataclasses import replace
from datetime import date, timedelta

from PySide6.QtCore import QDate, QLocale, Qt, QTime
from PySide6.QtWidgets import (
    QAbstractItemView, QDateEdit, QGridLayout, QHeaderView, QHBoxLayout,
    QLineEdit, QPushButton, QSizePolicy, QTableWidget, QTableWidgetItem,
    QTimeEdit, QWidget,
)

from i18n import get_language, tr
from models import Period, make_semester, validate_semester
from ui.course_dialog import _EditorDialog, field, spin


class SemesterDialog(_EditorDialog):
    def __init__(self, semester=None, parent=None):
        super().__init__(tr("settings.term.edit" if semester else "settings.term.new"), parent)
        self.semester = semester
        today = date.today()
        if today.month >= 8 or today.month < 2:
            year = today.year if today.month >= 8 else today.year - 1
            start = date(year, 9, 1)
            label = tr("settings.term.fall", start=year, end=year + 1)
        else:
            start = date(today.year, 3, 1)
            label = tr("settings.term.spring", start=today.year - 1, end=today.year)
        start -= timedelta(days=start.weekday())
        self.name_value = semester.name if semester else label
        self.monday_value = semester.monday if semester else start
        self.weeks_value = semester.weeks if semester else 20
        self.hint.setText(tr("settings.term.hint"))
        self.name_edit = QLineEdit(self.name_value)
        self.body.addWidget(field(tr("settings.term.name"), self.name_edit))
        locale = QLocale(get_language())
        self.monday_edit = QDateEdit()
        self.monday_edit.setLocale(locale)
        self.monday_edit.setDateRange(QDate(1, 1, 1), QDate(9999, 12, 31))
        self.monday_edit.setCalendarPopup(True)
        self.monday_edit.setDisplayFormat(tr("settings.term.date_format"))
        calendar = self.monday_edit.calendarWidget()
        calendar.setLocale(locale)
        calendar.setFirstDayOfWeek(Qt.DayOfWeek.Monday)
        self.monday_edit.setDate(QDate(self.monday_value.year, self.monday_value.month, self.monday_value.day))
        self.weeks_edit = spin(1, 53, self.weeks_value, tr("course.week_suffix"))
        dates = QGridLayout()
        dates.setHorizontalSpacing(12)
        dates.addWidget(field(tr("settings.term.monday"), self.monday_edit), 0, 0)
        dates.addWidget(field(tr("settings.term.weeks"), self.weeks_edit), 0, 1)
        dates.setColumnStretch(0, 3)
        dates.setColumnStretch(1, 2)
        self.body.addLayout(dates)
        self.body.addStretch()
        self.save.clicked.connect(self._commit)
        self.fit(460, 310)
        self.name_edit.setFocus()

    def _commit(self):
        name = self.name_edit.text().strip()
        start = self.monday_edit.date().toPython()
        weeks = self.weeks_edit.value()
        if not name:
            self.invalid(tr("settings.term.name_required"), self.name_edit)
            return
        if start.weekday() != 0:
            monday = start - timedelta(days=start.weekday())
            self.invalid(tr("settings.term.monday_required", date=monday), self.monday_edit)
            return
        if self.semester is not None:
            affected = [entry for entry in self.semester.courses if entry.end_week > weeks]
            if affected:
                self.invalid(tr("settings.term.weeks_in_use", name=affected[0].name, week=affected[0].end_week), self.weeks_edit)
                return
        try:
            if self.semester is None:
                make_semester(name, start, weeks)
            else:
                validate_semester(replace(self.semester, name=name, monday=start, weeks=weeks))
        except ValueError as exc:
            self.invalid(str(exc), self.monday_edit)
            return
        self.name_value, self.monday_value, self.weeks_value = name, start, weeks
        self.accept()


class PeriodsDialog(_EditorDialog):
    def __init__(self, semester, parent=None):
        super().__init__(tr("settings.periods.title"), parent)
        self.semester = semester
        self.periods_value = list(semester.periods)
        self.lunch_after_value = semester.lunch_after
        self.period_map = {n: n for n in range(1, len(semester.periods) + 1)}
        self.hint.setText(tr("settings.periods.hint"))
        self.table = QTableWidget(0, 3)
        self.table.setObjectName("periodTable")
        self.table.setAccessibleName(tr("settings.periods.accessible"))
        self.table.setHorizontalHeaderLabels([
            tr("timetable.period"), tr("settings.periods.start"), tr("settings.periods.end"),
        ])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setHighlightSections(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(38)
        self.table.setShowGrid(False)
        self.table.setMinimumHeight(170)
        self.table.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.body.addWidget(self.table, 1)
        for index, period in enumerate(semester.periods):
            self._insert_row(index, QTime.fromString(period.start, "HH:mm"), QTime.fromString(period.end, "HH:mm"), index + 1)
        self.table.selectRow(self.table.rowCount() - 1)
        buttons = QHBoxLayout()
        self.before_button = QPushButton(tr("settings.periods.insert_above"))
        self.after_button = QPushButton(tr("settings.periods.insert_below"))
        self.delete_button = QPushButton(tr("settings.periods.delete"))
        for button in (self.before_button, self.after_button, self.delete_button):
            button.setAutoDefault(False)
            buttons.addWidget(button)
        buttons.addStretch()
        self.body.addLayout(buttons)
        self.before_button.clicked.connect(lambda: self._insert(False))
        self.after_button.clicked.connect(lambda: self._insert(True))
        self.delete_button.clicked.connect(self._remove)
        self.lunch_edit = spin(0, len(semester.periods), semester.lunch_after, tr("settings.periods.lunch_suffix"))
        self.lunch_edit.setPrefix(tr("settings.periods.lunch_prefix"))
        self.lunch_edit.setSpecialValueText(tr("settings.periods.lunch_before"))
        self.body.addWidget(field(tr("settings.periods.lunch_position"), self.lunch_edit))
        self.save.clicked.connect(self._commit)
        self.fit(470, 640)

    def _insert_row(self, row, start, end, old_index):
        self.table.insertRow(row)
        ordinal = QTableWidgetItem(tr("date.period", number=row + 1))
        ordinal.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
        ordinal.setData(Qt.ItemDataRole.UserRole, old_index)
        self.table.setItem(row, 0, ordinal)
        for col, value in ((1, start), (2, end)):
            cell = QWidget()
            layout = QHBoxLayout(cell)
            layout.setContentsMargins(5, 2, 5, 2)
            time = QTimeEdit(value)
            time.setDisplayFormat("HH:mm")
            time.setAccessibleName(tr("settings.periods.start" if col == 1 else "settings.periods.end"))
            layout.addWidget(time)
            self.table.setCellWidget(row, col, cell)

    def _time(self, row, col):
        return self.table.cellWidget(row, col).findChild(QTimeEdit)

    def _renumber(self):
        for i in range(self.table.rowCount()):
            self.table.item(i, 0).setText(tr("date.period", number=i + 1))

    def _insert(self, below):
        count = self.table.rowCount()
        selected = self.table.currentRow()
        pos = count if selected < 0 else selected + int(below)
        # Prefer a 45-minute class and a ten-minute break if the gap allows it.
        lower = self._time(pos - 1, 2).time().msecsSinceStartOfDay() // 60000 if pos else 0
        upper = self._time(pos, 1).time().msecsSinceStartOfDay() // 60000 if pos < count else 1439
        if pos == 0:
            start = max(0, upper - 55)
        else:
            start = min(1438, lower + (10 if upper - lower >= 55 else 0))
        end = max(start + 1, min(start + 45, upper))
        self._insert_row(pos, QTime(start // 60, start % 60), QTime(end // 60, end % 60), None)
        lunch = self.lunch_edit.value()
        self.lunch_edit.setMaximum(count + 1)
        if pos < lunch:
            self.lunch_edit.setValue(lunch + 1)
        self._renumber()
        self.table.selectRow(pos)
        self.error.hide()

    def _remove(self):
        row = self.table.currentRow()
        if row < 0:
            self.invalid(tr("settings.periods.select_to_delete"))
            return
        if self.table.rowCount() <= 1:
            self.invalid(tr("settings.periods.keep_one"))
            return
        old_index = self.table.item(row, 0).data(Qt.ItemDataRole.UserRole)
        if old_index is not None:
            affected = [item for item in self.semester.courses if item.start_period <= old_index <= item.end_period]
            if affected:
                self.invalid(tr("settings.periods.in_use", name=affected[0].name, count=len(affected)))
                return
        lunch = self.lunch_edit.value()
        self.table.removeRow(row)
        self.lunch_edit.setMaximum(self.table.rowCount())
        self.lunch_edit.setValue(lunch - int(row < lunch))
        self._renumber()
        self.table.selectRow(min(row, self.table.rowCount() - 1))
        self.error.hide()

    def _commit(self):
        periods = []
        mapping = {}
        previous_end = None
        for row in range(self.table.rowCount()):
            start = self._time(row, 1).time()
            end = self._time(row, 2).time()
            if end <= start or (previous_end is not None and start < previous_end):
                self.table.selectRow(row)
                self.table.scrollToItem(self.table.item(row, 0))
                self.invalid(tr("settings.periods.time_order", number=row + 1))
                return
            periods.append(Period(start=start.toString("HH:mm"), end=end.toString("HH:mm")))
            original = self.table.item(row, 0).data(Qt.ItemDataRole.UserRole)
            if original is not None:
                mapping[original] = row + 1
            previous_end = end
        self.periods_value = periods
        self.period_map = mapping
        self.lunch_after_value = self.lunch_edit.value()
        self.accept()
