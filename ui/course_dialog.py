"""Course, event and cell note editing dialogs."""

from collections import Counter
from datetime import timedelta

from PySide6.QtCore import QEvent, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (
    QAbstractButton, QApplication, QButtonGroup, QComboBox, QCompleter, QDialog, QFrame,
    QGridLayout, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPlainTextEdit,
    QPushButton, QScrollArea, QSpinBox, QVBoxLayout, QWidget,
)

from i18n import tr
from models import COLORS, KINDS, PARITIES, Course, new_id, validate_course
from ui.theme import colors, course_colors, course_ink, is_dark


class _Field(QWidget):
    def __init__(self, key, control):
        super().__init__()
        self.key = key
        self.control = control
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(5)
        self.caption = QLabel()
        self.caption.setObjectName("fieldCaption")
        self.caption.setBuddy(control)
        layout.addWidget(self.caption)
        layout.addWidget(control)

    def retranslate(self):
        label = tr(self.key)
        self.caption.setText(label)
        self.control.setAccessibleName(label)


def spin(lower, upper, value, suffix=""):
    control = QSpinBox()
    control.setRange(lower, upper)
    control.setValue(value)
    control.setSuffix(suffix)
    control.setKeyboardTracking(False)
    return control


def confirm_removal(parent, prompt, detail, action):
    box = QMessageBox(parent)
    box.setWindowTitle(tr("course.delete_title"))
    box.setTextFormat(Qt.TextFormat.PlainText)
    box.setIcon(QMessageBox.Icon.Question)
    box.setText(prompt)
    box.setInformativeText(detail)
    cancel = box.addButton(tr("editor.cancel"), QMessageBox.ButtonRole.RejectRole)
    remove = box.addButton(action, QMessageBox.ButtonRole.DestructiveRole)
    box.setDefaultButton(cancel)
    box.exec()
    return box.clickedButton() == remove


class _EditorDialog(QDialog):
    """Shared, scrollable editor body with a fixed action row."""

    def __init__(self, title, parent=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)
        self.setObjectName("editorDialog")
        self.apply_theme()
        self._build_layout(title)

    def apply_theme(self):
        if getattr(self, "_theme_dark", None) == is_dark():
            return
        self._theme_dark = is_dark()
        palette = colors()
        self.setStyleSheet(f"""
            QDialog#editorDialog, QWidget#formPage, QWidget#formViewport {{
                background: {palette['surface']}; color: {palette['text']};
            }}
            QLabel#editorTitle {{ color: {palette['text']}; font-size: 23px; font-weight: 700; }}
            QLabel#editorHint, QLabel#periodSummary {{ color: {palette['hint']}; font-size: 12px; }}
            QLabel#fieldCaption {{ color: {palette['text']}; font-size: 12px; font-weight: 600; }}
            QLabel#formError {{ color: {palette['danger']}; font-size: 12px; }}
            QLabel#formWarning {{
                background: {palette['warning_bg']}; color: {palette['warning_ink']};
                border: 1px solid {palette['warning_border']};
                border-radius: 7px; padding: 7px 9px;
            }}
            QFrame#editorLine {{ background: {palette['line']}; border: 0; }}
            QPushButton#saveEditor {{
                background: {palette['accent_solid']}; color: {palette['on_accent_solid']};
                border: 1px solid transparent; border-radius: 7px; padding: 7px 18px; font-weight: 600;
            }}
            QPushButton#saveEditor:hover, QPushButton#saveEditor:pressed {{
                background: {palette['accent_solid_hover']}; }}
            QPushButton#saveEditor:focus {{ border-color: {palette['on_accent_solid']}; }}
            QPushButton#deleteEditor {{ color: {palette['danger']}; }}
            QPushButton#weekPreset {{
                background: {palette['bg']}; color: {palette['muted']};
                border: 1px solid {palette['divider']}; border-radius: 12px; padding: 4px 9px;
            }}
            QPushButton#weekPreset:hover {{
                background: {palette['accent_soft']}; color: {palette['accent']};
            }}
            QPushButton#weekPreset:checked, QPushButton#weekPreset:focus {{
                border-color: {palette['accent']};
            }}
            QPushButton#weekPreset:checked {{
                background: {palette['accent_soft']}; color: {palette['accent']};
            }}
            QPushButton#kindTab {{
                background: {palette['bg']}; color: {palette['muted']};
                border: 1px solid {palette['divider']}; border-radius: 7px; padding: 6px 14px;
            }}
            QPushButton#kindTab:checked {{
                background: {palette['accent_soft']}; color: {palette['accent']};
                border: 1px solid {palette['accent']}; font-weight: 600;
            }}
        """)
        for swatch in self.findChildren(_Swatch):
            swatch.update()

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() in (QEvent.Type.PaletteChange, QEvent.Type.ApplicationPaletteChange) and hasattr(self, "outer"):
            self.apply_theme()

    def _build_layout(self, title):
        self.outer = QVBoxLayout(self)
        self.outer.setContentsMargins(0, 0, 0, 0)
        self.outer.setSpacing(0)
        header = QWidget()
        head = QVBoxLayout(header)
        head.setContentsMargins(24, 18, 24, 13)
        head.setSpacing(3)
        self.heading = QLabel(title)
        self.heading.setObjectName("editorTitle")
        self.hint = QLabel()
        self.hint.setObjectName("editorHint")
        self.hint.setTextFormat(Qt.TextFormat.PlainText)
        self.hint.setWordWrap(True)
        head.addWidget(self.heading)
        head.addWidget(self.hint)
        self.outer.addWidget(header)
        self.scroll = QScrollArea()
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.viewport().setObjectName("formViewport")
        page = QWidget()
        page.setObjectName("formPage")
        self.body = QVBoxLayout(page)
        self.body.setContentsMargins(24, 3, 24, 16)
        self.body.setSpacing(11)
        self.scroll.setWidget(page)
        self.outer.addWidget(self.scroll, 1)
        line = QFrame()
        line.setObjectName("editorLine")
        line.setFixedHeight(1)
        self.outer.addWidget(line)
        actions = QWidget()
        footer = QVBoxLayout(actions)
        footer.setContentsMargins(24, 11, 24, 13)
        footer.setSpacing(7)
        self.error = QLabel()
        self.error.setObjectName("formError")
        self.error.setTextFormat(Qt.TextFormat.PlainText)
        self.error.setWordWrap(True)
        self.error.hide()
        footer.addWidget(self.error)
        self.buttons = QHBoxLayout()
        self.buttons.setSpacing(8)
        self.buttons.addStretch()
        self.cancel = QPushButton()
        self.cancel.setAutoDefault(False)
        self.cancel.clicked.connect(self.reject)
        self.buttons.addWidget(self.cancel)
        self.save = QPushButton()
        self.save.setObjectName("saveEditor")
        self.save.setDefault(True)
        self.buttons.addWidget(self.save)
        footer.addLayout(self.buttons)
        self.outer.addWidget(actions)

    def retranslate(self):
        self.cancel.setText(tr("editor.cancel"))
        self.save.setText(tr("editor.save"))
        for field in self.findChildren(_Field):
            field.retranslate()

    def fit(self, width, height):
        screen = self.parentWidget().screen() if self.parentWidget() else QApplication.primaryScreen()
        if screen:
            area = screen.availableGeometry()
            width = min(width, max(280, area.width() - 32))
            height = min(height, max(240, area.height() - 68))
        self.resize(width, height)

    def invalid(self, message, control=None):
        self.error.setText(message)
        self.error.show()
        if control is not None:
            control.setFocus()
            self.scroll.ensureWidgetVisible(control)


class _Swatch(QAbstractButton):
    def __init__(self, key):
        super().__init__()
        self.key = key
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)
        self.setFixedSize(30, 30)

    def retranslate(self):
        label = tr(f"item.color.{self.key}")
        self.setToolTip(label)
        self.setAccessibleName(label)

    def paintEvent(self, event):
        palette = colors()
        fill = QColor(course_colors(self.key)[1])
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if self.isChecked() or self.hasFocus() or self.underMouse():
            highlighted = self.isChecked() or self.hasFocus()
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(QColor(palette["text" if highlighted else "accent"]), 1.6 if highlighted else 1))
            painter.drawEllipse(QRectF(1.5, 1.5, 27, 27))
        painter.setBrush(fill)
        painter.setPen(QPen(QColor(course_ink(self.key)), 1))
        painter.drawEllipse(4, 4, 22, 22)
        if self.isChecked():
            # Black and white give equal contrast at relative luminance 0.179.
            rgb = fill.getRgbF()[:3]
            linear = [ch / 12.92 if ch <= 0.04045 else ((ch + 0.055) / 1.055) ** 2.4 for ch in rgb]
            luminance = sum(ch * weight for ch, weight in zip(linear, (0.2126, 0.7152, 0.0722)))
            check = Qt.GlobalColor.black if luminance >= 0.179 else Qt.GlobalColor.white
            painter.setPen(QPen(QColor(check), 2.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            painter.drawLine(10, 15, 14, 19)
            painter.drawLine(14, 19, 21, 11)


class CourseDialog(_EditorDialog):
    def __init__(self, semester, week, weekday=1, period=1, course=None, parent=None, *,
                 end_period=None, kind="course", template=None):
        action = "edit" if course else "new"
        source = course or template
        kind = source.kind if source else kind
        super().__init__(tr(f"course.title.{action}.{kind}"), parent)
        self.action = action
        self.semester = semester
        self.week = max(1, min(week, semester.weeks))
        self.original = course
        self.result_course = None
        self.copy_course = None
        self.body.setSpacing(9)
        self.kind_group = QButtonGroup(self)
        tabs = QHBoxLayout()
        tabs.setSpacing(6)
        for index, key in enumerate(KINDS):
            button = QPushButton()
            button.setObjectName("kindTab")
            button.setAutoDefault(False)
            button.setCheckable(True)
            self.kind_group.addButton(button, index)
            button.setChecked(key == kind)
            tabs.addWidget(button)
        tabs.addStretch()
        self.body.addLayout(tabs)
        self.name_edit = QLineEdit(source.name if source else "")
        self.name_label = QLabel()
        self.name_label.setObjectName("fieldCaption")
        self.name_label.setBuddy(self.name_edit)
        name_row = QVBoxLayout()
        name_row.setSpacing(5)
        name_row.addWidget(self.name_label)
        name_row.addWidget(self.name_edit)
        self.body.addLayout(name_row)
        self.location_edit = QLineEdit(source.location if source else "")
        self.teacher_edit = QLineEdit(source.teacher if source else "")
        term_courses = [item for item in semester.courses if item.kind == "course"]
        self._complete(self.name_edit, (item.name for item in term_courses))
        self._complete(self.location_edit, (item.location for item in semester.courses))
        self._complete(self.teacher_edit, (item.teacher for item in semester.courses))
        details = QHBoxLayout()
        details.setSpacing(12)
        self.teacher_field = _Field("course.teacher", self.teacher_edit)
        details.addWidget(_Field("item.location", self.location_edit), 5)
        details.addWidget(self.teacher_field, 3)
        self.body.addLayout(details)

        timing = QGridLayout()
        timing.setHorizontalSpacing(10)
        timing.setVerticalSpacing(5)
        self.day_edit = QComboBox()
        self.day_edit.addItems([""] * 7)
        self.day_edit.setCurrentIndex((source.weekday if source else weekday) - 1)
        total = len(semester.periods)
        self.start_edit = spin(1, total, source.start_period if source else period)
        self.end_edit = spin(1, total, source.end_period if source else end_period or period)
        first, last = (1, semester.weeks) if kind == "course" else (self.week, self.week)
        self.first_week = spin(1, semester.weeks, source.start_week if source else first)
        self.last_week = spin(1, semester.weeks, source.end_week if source else last)
        self.parity_edit = QComboBox()
        for key in PARITIES:
            self.parity_edit.addItem("", key)
        self.parity_edit.setCurrentIndex(self.parity_edit.findData(source.parity if source else "all"))
        for col, (caption, control) in enumerate((
            ("weekday", self.day_edit), ("start_period", self.start_edit), ("end_period", self.end_edit),
            ("start_week", self.first_week), ("end_week", self.last_week), ("repeat", self.parity_edit),
        )):
            timing.addWidget(_Field(f"course.{caption}", control), 0 if col < 3 else 2, col % 3)
            timing.setColumnStretch(col % 3, 1)
        self.period_summary = QLabel()
        self.period_summary.setObjectName("periodSummary")
        self.period_summary.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        timing.addWidget(self.period_summary, 1, 0, 1, 3)
        self.body.addLayout(timing)
        self.start_edit.valueChanged.connect(lambda val: self.end_edit.setValue(max(val, self.end_edit.value())))
        self.end_edit.valueChanged.connect(lambda val: self.start_edit.setValue(min(val, self.start_edit.value())))
        self.first_week.valueChanged.connect(lambda val: self.last_week.setValue(max(val, self.last_week.value())))
        self.last_week.valueChanged.connect(lambda val: self.first_week.setValue(min(val, self.first_week.value())))

        week_presets = QHBoxLayout()
        week_presets.setSpacing(6)
        self.week_buttons = {}
        half = (semester.weeks + 1) // 2
        self.week_bounds = {
            "full": (1, semester.weeks), "first": (1, half),
            "last": (min(half + 1, semester.weeks), semester.weeks),
            "current": (self.week, self.week),
        }
        for name, bounds in self.week_bounds.items():
            button = QPushButton()
            button.setObjectName("weekPreset")
            button.setAutoDefault(False)
            button.setCheckable(True)
            button.clicked.connect(lambda checked, bounds=bounds: self._set_weeks(*bounds))
            self.week_buttons[name] = button
            week_presets.addWidget(button)
        week_presets.addStretch()
        self.body.addLayout(week_presets)
        self.conflicts = QLabel()
        self.conflicts.setObjectName("formWarning")
        self.conflicts.setTextFormat(Qt.TextFormat.PlainText)
        self.conflicts.setWordWrap(True)
        self.body.addWidget(self.conflicts)
        self.day_edit.currentIndexChanged.connect(self._show_date)
        self.day_edit.currentIndexChanged.connect(self._show_conflicts)
        self.parity_edit.currentIndexChanged.connect(self._refresh_week_presets)
        for control in (self.start_edit, self.end_edit, self.first_week, self.last_week):
            control.setKeyboardTracking(True)
            control.valueChanged.connect(self._show_conflicts)
        for control in (self.start_edit, self.end_edit):
            control.valueChanged.connect(self._show_period_summary)
        for control in (self.first_week, self.last_week):
            control.valueChanged.connect(self._refresh_week_presets)
        self.parity_edit.currentIndexChanged.connect(self._show_conflicts)

        swatches = QWidget()
        swatch_row = QHBoxLayout(swatches)
        swatch_row.setContentsMargins(0, 0, 0, 0)
        swatch_row.setSpacing(5)
        self.color_group = QButtonGroup(self)
        usage = Counter(item.color for item in semester.courses)
        self.fallback_color = min(COLORS, key=usage.__getitem__)
        self.colors_by_name = {}
        for item in term_courses:
            self.colors_by_name.setdefault(item.name.strip().casefold(), item.color)
        self.auto_color = source is None
        selected_color = source.color if source else self.fallback_color
        for idx, key in enumerate(COLORS):
            swatch = _Swatch(key)
            self.color_group.addButton(swatch, idx)
            swatch.setChecked(key == selected_color)
            swatch_row.addWidget(swatch)
        swatch_row.addStretch()
        self.color_group.idClicked.connect(self._set_manual_color)
        self.name_edit.textChanged.connect(self._select_smart_color)
        self.body.addWidget(_Field("course.color", swatches))
        self.notes_edit = QPlainTextEdit()
        self.notes_edit.setPlainText(source.notes if source else "")
        self.notes_edit.setFixedHeight(70)
        self.notes_edit.setTabChangesFocus(True)
        self.body.addWidget(_Field("course.notes", self.notes_edit))
        self.body.addStretch()
        self.delete = self.copy = None
        if course:
            self.delete = QPushButton()
            self.delete.setObjectName("deleteEditor")
            self.delete.setAutoDefault(False)
            self.delete.clicked.connect(self._delete)
            self.buttons.insertWidget(0, self.delete)
            self.copy = QPushButton()
            self.copy.setAutoDefault(False)
            self.copy.clicked.connect(lambda: self._commit(as_copy=True))
            self.buttons.insertWidget(1, self.copy)
        self.save.clicked.connect(self._commit)
        self.kind_group.idClicked.connect(self._change_kind)
        self.retranslate()
        self.fit(510, 710)
        self.name_edit.setFocus()

    def retranslate(self):
        super().retranslate()
        for index, kind in enumerate(KINDS):
            self.kind_group.button(index).setText(tr(f"item.kind.{kind}"))
        for index in range(self.day_edit.count()):
            self.day_edit.setItemText(index, tr(f"weekday.full.{index + 1}"))
        for index, parity in enumerate(PARITIES):
            self.parity_edit.setItemText(index, tr(f"item.parity.{parity}"))
        for control in (self.start_edit, self.end_edit):
            control.setSuffix(tr("course.period_suffix"))
        for control in (self.first_week, self.last_week):
            control.setSuffix(tr("course.week_suffix"))
        for name, button in self.week_buttons.items():
            button.setText(tr(f"course.weeks.{name}"))
            button.setAccessibleName(button.text())
        for swatch in self.color_group.buttons():
            swatch.retranslate()
        self.location_edit.setPlaceholderText(tr("course.placeholder.location"))
        self.teacher_edit.setPlaceholderText(tr("editor.optional"))
        self.notes_edit.setPlaceholderText(tr("course.placeholder.notes"))
        if self.delete is not None:
            self.delete.setText(tr("editor.delete"))
            self.copy.setText(tr("editor.copy"))
            self.copy.setAccessibleName(self.copy.text())
        self._update_kind()
        self._show_date()
        self._show_period_summary()
        self._refresh_week_presets()
        self._show_conflicts()

    @staticmethod
    def _complete(control, values):
        unique = {value.strip().casefold(): value.strip() for value in values if value.strip()}
        completer = QCompleter([unique[key] for key in sorted(unique)], control)
        completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        control.setCompleter(completer)

    def _set_manual_color(self):
        self.auto_color = False

    def _select_smart_color(self):
        if self.auto_color:
            key = self.name_edit.text().strip().casefold()
            match = self.colors_by_name.get(key) if KINDS[self.kind_group.checkedId()] == "course" else None
            self.color_group.button(COLORS.index(match or self.fallback_color)).setChecked(True)

    def _set_weeks(self, first, last):
        self.first_week.setValue(first)
        self.last_week.setValue(last)
        self.parity_edit.setCurrentIndex(self.parity_edit.findData("all"))
        self._refresh_week_presets()

    def _refresh_week_presets(self):
        current = (self.first_week.value(), self.last_week.value())
        every_week = self.parity_edit.currentData() == "all"
        for name, button in self.week_buttons.items():
            button.setChecked(every_week and self.week_bounds[name] == current)

    def _show_period_summary(self):
        first, last = self.start_edit.value(), self.end_edit.value()
        self.period_summary.setText(tr("course.period_summary.one" if first == last else "course.period_summary",
                                       start=self.semester.periods[first - 1].start,
                                       end=self.semester.periods[last - 1].end, count=last - first + 1))

    def _show_conflicts(self):
        start, end = self.start_edit.value(), self.end_edit.value()
        parity = self.parity_edit.currentData()
        weeks = [week for week in range(self.first_week.value(), self.last_week.value() + 1)
                 if parity == "all" or parity == ("odd" if week % 2 else "even")]
        matches = [
            item for item in self.semester.courses
            if (self.original is None or item.id != self.original.id)
            and item.overlaps_periods(self.day_edit.currentIndex() + 1, start, end)
            and any(item.occurs(week) for week in weeks)
        ]
        labels = [tr("course.conflict_item.one" if item.start_period == item.end_period else "course.conflict_item",
                     name=item.name, start=item.start_period, end=item.end_period)
                  for item in sorted(matches, key=lambda item: (item.start_period, item.end_period, item.name))]
        message = tr("course.conflicts", items=tr("timetable.accessible_separator").join(labels)) if labels else ""
        self.conflicts.setText(message)
        self.conflicts.setVisible(bool(message))

    def _show_date(self):
        day = self.semester.week_start(self.week) + timedelta(days=self.day_edit.currentIndex())
        self.hint.setText(tr("course.hint", term=self.semester.name, week=self.week, month=day.month, day=day.day))

    def _change_kind(self, index):
        kind = KINDS[index]
        if self.original is None and self._last_kind != index:
            bounds = (1, self.semester.weeks) if kind == "course" else (self.week, self.week)
            self._set_weeks(*bounds)
        self._update_kind()
        self._select_smart_color()

    def _update_kind(self):
        idx = self.kind_group.checkedId()
        self._last_kind = idx
        kind = KINDS[idx]
        title = tr(f"course.title.{self.action}.{kind}")
        self.setWindowTitle(title)
        self.heading.setText(title)
        caption = tr(f"course.name.{kind}")
        self.name_label.setText(caption)
        self.name_edit.setAccessibleName(caption)
        self.name_edit.setPlaceholderText(tr(f"course.placeholder.{kind}"))
        self.teacher_field.setVisible(kind != "note")

    def _commit(self, *, as_copy=False):
        kind = KINDS[self.kind_group.checkedId()]
        name = self.name_edit.text().strip()
        notes = self.notes_edit.toPlainText().strip()
        if kind == "note" and not name and not notes:
            self.invalid(tr("course.note_required"), self.notes_edit)
            return
        if kind != "note" and not name:
            self.invalid(tr(f"course.name_required.{kind}"), self.name_edit)
            return
        first, last = self.first_week.value(), self.last_week.value()
        parity = self.parity_edit.currentData()
        candidate = Course(
            id=self.original.id if self.original else new_id(), name=name or tr("item.kind.note"),
            location=self.location_edit.text().strip(), teacher=self.teacher_edit.text().strip(),
            weekday=self.day_edit.currentIndex() + 1, start_period=self.start_edit.value(),
            end_period=self.end_edit.value(), start_week=first, end_week=last,
            parity=parity, color=COLORS[self.color_group.checkedId()], notes=notes, kind=kind,
        )
        try:
            validate_course(candidate, self.semester)
        except ValueError as exc:
            self.invalid(str(exc), self.parity_edit)
            return
        if as_copy:
            self.copy_course = candidate
        else:
            self.result_course = candidate
        self.accept()

    def _delete(self):
        if confirm_removal(self, tr("course.delete_prompt", name=self.original.name),
                           tr("course.delete_detail"), tr("editor.delete")):
            self.result_course = None
            self.accept()
