"""Dialogs used by the course planner."""

from copy import deepcopy
from pathlib import Path

from PySide6.QtCore import QDate, QLocale, Qt
from PySide6.QtWidgets import (
    QApplication, QComboBox, QDateEdit, QFileDialog, QFrame, QGridLayout, QLabel,
    QLineEdit, QPlainTextEdit, QVBoxLayout, QWidget,
)

from i18n import get_language, tr
from models import make_semester, validate_semester
from planner import (
    MAX_WEEK, class_from_row, class_metadata, class_times, conflict_text, extend_periods, grade_label,
    merge_classes, schedule_bounds, section_label, to_courses,
)
from storage import _write_atomic
from ui.course_dialog import _EditorDialog, _Field, spin
from ui.widgets import button


def _label(text, name=""):
    label = QLabel(text)
    label.setObjectName(name)
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setWordWrap(True)
    label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    return label


def _field(key, widget):
    field = _Field(key, widget)
    field.retranslate()
    return field


class PlannerDialog(_EditorDialog):
    def __init__(self, title, hint, action, parent, *, size=(500, 380)):
        super().__init__(title, parent)
        self.retranslate()
        self.hint.setText(hint)
        self.save.setText(action)
        self.fit(*size)

    def paragraph(self, text, *, warning=False):
        self.body.addWidget(_label(text, "formWarning" if warning else ""))

    def secondary(self, text, action, *, role="outline"):
        item = button(text, role=role)
        item.setAutoDefault(False)
        item.clicked.connect(action)
        self.buttons.insertWidget(self.buttons.count() - 1, item)
        return item


class ImportDialog(PlannerDialog):
    def __init__(self, result, parent):
        super().__init__(tr("planner.import_title"), tr("planner.import_hint"), tr("planner.replace_library"),
                         parent, size=(565, 340))
        self.append = False
        classes = result.classes
        grades = sorted({grade for item in classes for grade in item.grades})
        campuses = sorted({item.campus for item in classes if item.campus}, key=str.casefold)
        self.paragraph(tr("planner.import_results", rows=result.rows, classes=len(classes),
                          courses=len({item.course_key for item in classes}),
                          practice=sum(item.unscheduled for item in classes)))
        self.paragraph(tr("planner.import_grades", grades=", ".join(grade_label(g) for g in grades) or "—"))
        self.paragraph(tr("planner.import_campuses", campuses=", ".join(campuses) or "—"))
        self.body.addStretch()
        self.secondary(tr("planner.append_library"), self._append)
        self.save.clicked.connect(self.accept)
        self.save.setDefault(False)
        self.cancel.setDefault(True)
        self.cancel.setFocus()

    def _append(self):
        self.append = True
        self.accept()


class SelectionDialog(PlannerDialog):
    def __init__(self, item, matches, parent):
        super().__init__(tr("planner.resolve_title"), tr("planner.resolve_hint", name=item.name, section=section_label(item)),
                         tr("planner.replace_selection"), parent)
        for old in matches.same_course:
            self.paragraph(tr("planner.same_line", name=old.name, section=section_label(old), teacher=old.teacher or "—"))
        for hit in matches.conflicts:
            self.paragraph(conflict_text(hit), warning=True)
        self.body.addStretch()
        self.save.clicked.connect(self.accept)


class DetailDialog(PlannerDialog):
    def __init__(self, item, parent, *, selected=False):
        super().__init__(item.name, section_label(item), tr("planner.withdraw_class"), parent, size=(540, 495))
        # Imported text can contain angle brackets.
        self.heading.setTextFormat(Qt.TextFormat.PlainText)
        for label, value in class_metadata(item):
            self.paragraph(tr("planner.field_value", field=label, value=value or "—"))
        self.paragraph(tr("planner.field.sessions"))
        for time in class_times(item):
            self.paragraph(time)
        self.body.addStretch()
        self.cancel.setText(tr("planner.close"))
        self.save.setVisible(selected)
        self.save.setObjectName("deleteEditor")
        self.save.setDefault(False)
        self.cancel.setDefault(True)
        self.save.clicked.connect(self.accept)


class _SessionFields(QFrame):
    def __init__(self, owner):
        super().__init__()
        self.setObjectName("contentCard")
        layout = QGridLayout(self)
        self.day = QComboBox()
        self.day.addItem(tr("planner.practice"), "")
        for day in range(1, 8):
            self.day.addItem(tr(f"weekday.full.{day}"), str(day))
        self.parity = QComboBox()
        for parity in ("all", "odd", "even"):
            self.parity.addItem(tr(f"main.list.parity.{parity}"), parity)
        self.period = QLineEdit()
        self.period.setPlaceholderText("3–5")
        self.weeks = QLineEdit()
        self.weeks.setPlaceholderText("1–8,10–16")
        self.location = QLineEdit()
        for index, (key, control) in enumerate((
            ("day", self.day), ("period", self.period), ("weeks", self.weeks), ("parity", self.parity),
        )):
            layout.addWidget(_field(f"planner.field.{key}", control), index // 2, index % 2)
        layout.addWidget(_field("planner.field.location", self.location), 2, 0, 1, 2)
        self.remove = button(tr("planner.remove_session"), "trash", role="quiet")
        self.remove.setAutoDefault(False)
        self.remove.clicked.connect(lambda: owner.remove_session(self))
        layout.addWidget(self.remove, 3, 0, 1, 2, Qt.AlignmentFlag.AlignRight)
        self.day.currentIndexChanged.connect(self._update)
        self._update()

    def _update(self):
        for item in (self.period, self.weeks, self.parity):
            item.setEnabled(bool(self.day.currentData()))

    def values(self):
        return dict(day=self.day.currentData(), period=self.period.text().strip(), weeks=self.weeks.text().strip(),
                    parity=self.parity.currentData(), location=self.location.text().strip())


class ManualClassDialog(PlannerDialog):
    def __init__(self, default_weeks, parent):
        super().__init__(tr("planner.manual"), tr("planner.manual_hint", weeks=default_weeks),
                         tr("editor.save"), parent, size=(555, 615))
        self.default_weeks = default_weeks
        self.fields = {}
        self.sessions = []
        self.result = None
        info = QGridLayout()
        for index, key in enumerate(("name", "code", "section", "credits", "campus", "department",
                                     "teacher", "audience", "capacity")):
            edit = self.fields[key] = QLineEdit()
            info.addWidget(_field(f"planner.field.{key}", edit), index // 2, index % 2)
        self.body.addLayout(info)
        self.paragraph(tr("planner.field.sessions"))
        self.session_layout = QVBoxLayout()
        self.body.addLayout(self.session_layout)
        add = button(tr("planner.add_session"), "plus", role="outline")
        add.setAutoDefault(False)
        add.clicked.connect(lambda: self.add_session(reveal=True))
        self.body.addWidget(add, 0, Qt.AlignmentFlag.AlignLeft)
        self.body.addStretch()
        self.add_session()
        self.save.clicked.connect(self._commit)
        self.fields["name"].setFocus()

    def add_session(self, *, reveal=False):
        row = _SessionFields(self)
        if reveal:
            row.day.setCurrentIndex(1)
        self.sessions.append(row)
        self.session_layout.addWidget(row)
        self.sessions[0].remove.setEnabled(len(self.sessions) > 1)
        if reveal:
            row.day.setFocus()
            self.scroll.ensureWidgetVisible(row)

    def remove_session(self, row):
        self.sessions.remove(row)
        row.hide()
        self.session_layout.removeWidget(row)
        row.deleteLater()
        self.sessions[0].remove.setEnabled(len(self.sessions) > 1)

    def _commit(self):
        fields = {key: edit.text().strip() for key, edit in self.fields.items()}
        entries = []
        for row in self.sessions:
            values = row.values()
            if values["day"] and not values["period"]:
                self.invalid(tr("planner.require_period"), row.period)
                return
            try:
                entries.append(class_from_row({**fields, **values}, default_weeks=self.default_weeks))
            except ValueError as error:
                self.invalid(str(error))
                return
        self.result = merge_classes(entries)[0]
        self.accept()


class ExportDialog(PlannerDialog):
    def __init__(self, text, plan, parent):
        super().__init__(tr("planner.export"), tr("planner.export_hint"), tr("planner.copy"), parent,
                         size=(600, 495))
        self.text = text
        self.plan = plan
        self.saved_path = None
        preview = QPlainTextEdit(text)
        preview.setReadOnly(True)
        preview.setAccessibleName(tr("planner.export"))
        self.body.addWidget(preview, 1)
        self.cancel.setText(tr("planner.close"))
        self.secondary(tr("planner.save_text"), self._save_file)
        self.save.clicked.connect(self._copy)

    def _copy(self):
        clipboard = QApplication.clipboard()
        clipboard.setText(self.text)
        if clipboard.ownsClipboard() or clipboard.text() == self.text:
            self.accept()
        else:
            self.invalid(tr("planner.copy_failed"))

    def _save_file(self):
        filename, _ = QFileDialog.getSaveFileName(self, tr("planner.save_text"),
                                                   f"CourseDeck-plan-{self.plan + 1}.txt", tr("planner.text_files"))
        if not filename:
            return
        path = Path(filename)
        if not path.suffix:
            path = path.with_suffix(".txt")
        try:
            _write_atomic(path, self.text, encoding="utf-8")
        except OSError as error:
            self.invalid(tr("planner.file_error", error=str(error)))
            return
        self.saved_path = path
        self.accept()


class ApplyDialog(PlannerDialog):
    def __init__(self, semester, classes, parent):
        super().__init__(tr("planner.apply"), tr("planner.apply_hint"), tr("planner.apply"), parent,
                         size=(570, 510))
        self.semester = semester
        self.classes = classes
        self.bounds = schedule_bounds(classes)
        self.target = None
        self.mode = QComboBox()
        for key in ("append", "replace", "new"):
            self.mode.addItem(tr(f"planner.apply.{key}"), key)
        self.body.addWidget(_field("planner.apply.destination", self.mode))
        self.new_fields = QWidget()
        fields = QGridLayout(self.new_fields)
        fields.setContentsMargins(0, 0, 0, 0)
        self.name = QLineEdit(tr("planner.new_name", name=semester.name))
        self.monday = QDateEdit()
        self.monday.setDateRange(QDate(1, 1, 1), QDate(9999, 12, 31))
        self.monday.setCalendarPopup(True)
        self.monday.setLocale(QLocale(get_language()))
        self.monday.setDisplayFormat(tr("settings.term.date_format"))
        self.monday.calendarWidget().setFirstDayOfWeek(Qt.DayOfWeek.Monday)
        self.monday.setDate(QDate(semester.monday.year, semester.monday.month, semester.monday.day))
        self.weeks = spin(1, MAX_WEEK, semester.weeks)
        fields.addWidget(_field("settings.term.name", self.name), 0, 0, 1, 2)
        fields.addWidget(_field("settings.term.monday", self.monday), 1, 0)
        fields.addWidget(_field("settings.term.weeks", self.weeks), 1, 1)
        self.body.addWidget(self.new_fields)
        self.replace_warning = _label(tr("planner.apply_replace_hint"), "formWarning")
        self.body.addWidget(self.replace_warning)
        self.bounds_warning = _label("", "formWarning")
        self.body.addWidget(self.bounds_warning)
        self.range_choice = QComboBox()
        self.range_choice.addItem(tr("planner.expand"), True)
        self.range_choice.addItem(tr("planner.crop"), False)
        self.range_field = _field("planner.apply.range", self.range_choice)
        self.body.addWidget(self.range_field)
        if any(item.unscheduled for item in classes):
            self.paragraph(tr("planner.apply_practice"))
        self.body.addStretch()
        self.mode.currentIndexChanged.connect(self._update)
        self.weeks.valueChanged.connect(self._update)
        self.save.clicked.connect(self._commit)
        self._update()

    def _update(self):
        mode = self.mode.currentData()
        self.new_fields.setVisible(mode == "new")
        self.replace_warning.setVisible(mode == "replace")
        periods = len(self.semester.periods)
        weeks = self.weeks.value() if mode == "new" else self.semester.weeks
        needed_periods, needed_weeks = self.bounds
        outside = needed_periods > periods or needed_weeks > weeks
        self.bounds_warning.setText(tr("planner.apply_bounds", periods=periods, weeks=weeks,
                                       needed_periods=needed_periods, needed_weeks=needed_weeks))
        self.bounds_warning.setVisible(outside)
        self.range_field.setVisible(outside)
        self.error.hide()

    def _commit(self):
        mode = self.mode.currentData()
        target = deepcopy(self.semester)
        try:
            if mode == "new":
                day = self.monday.date()
                day = day.addDays(1 - day.dayOfWeek()).toPython()
                target = make_semester(self.name.text(), day, self.weeks.value())
                target.periods = deepcopy(self.semester.periods)
                target.lunch_after = self.semester.lunch_after
                target.lunch_rows = self.semester.lunch_rows
            if not self.range_field.isHidden() and self.range_choice.currentData():
                periods, weeks = self.bounds
                target.periods = extend_periods(target.periods, periods)
                target.weeks = max(target.weeks, weeks)
            courses = to_courses(self.classes, target)
            if not courses:
                self.invalid(tr("planner.no_transfer"))
                return
            if mode == "replace":
                target.courses = [item for item in target.courses if item.kind != "course"]
            target.courses.extend(courses)
            validate_semester(target)
        except ValueError as error:
            self.invalid(str(error))
            return
        self.target = target
        self.count = len(courses)
        self.accept()
