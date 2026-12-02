"""Course, event and cell note editing dialogs."""

from datetime import timedelta

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (
    QAbstractButton, QApplication, QButtonGroup, QComboBox, QDialog, QFrame,
    QGridLayout, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPlainTextEdit,
    QPushButton, QScrollArea, QSpinBox, QVBoxLayout, QWidget,
)

from i18n import tr
from models import COLORS, DEFAULT_COURSE_COLOR, KINDS, PARITIES, Course, new_id, normalize_color, validate_course
from ui.theme import colors, course_colors


def field(label, control):
    box = QWidget()
    layout = QVBoxLayout(box)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(5)
    caption = QLabel(label)
    caption.setObjectName("fieldCaption")
    caption.setBuddy(control)
    control.setAccessibleName(label)
    layout.addWidget(caption)
    layout.addWidget(control)
    return box


def spin(lower, upper, value, suffix=""):
    control = QSpinBox()
    control.setRange(lower, upper)
    control.setValue(value)
    control.setSuffix(suffix)
    control.setKeyboardTracking(False)
    return control


class _EditorDialog(QDialog):
    """Shared, scrollable editor body with a fixed action row."""

    def __init__(self, title, parent=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)
        self.setObjectName("editorDialog")
        palette = colors()
        self.setStyleSheet(f"""
            QDialog#editorDialog, QWidget#formPage, QWidget#formViewport {{
                background: {palette['surface']}; color: {palette['text']};
            }}
            QLabel#editorTitle {{ color: {palette['text']}; font-size: 23px; font-weight: 700; }}
            QLabel#editorHint {{ color: {palette['hint']}; font-size: 12px; }}
            QLabel#fieldCaption {{ color: {palette['text']}; font-size: 12px; font-weight: 600; }}
            QLabel#formError {{ color: #B54723; font-size: 12px; }}
            QFrame#editorLine {{ background: {palette['line']}; border: 0; }}
            QPushButton#saveEditor {{
                background: {palette['accent']}; color: {palette['surface']};
                border: 0; border-radius: 7px; padding: 8px 19px; font-weight: 600;
            }}
            QPushButton#saveEditor:hover {{ background: {palette['accent_hover']}; }}
            QPushButton#deleteEditor {{ color: #B54723; }}
            QPushButton#kindTab {{
                background: {palette['bg']}; color: {palette['muted']};
                border: 1px solid {palette['divider']}; border-radius: 7px; padding: 6px 14px;
            }}
            QPushButton#kindTab:checked {{
                background: {palette['accent_soft']}; color: {palette['accent']};
                border: 1px solid {palette['accent']}; font-weight: 600;
            }}
        """)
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
        cancel = QPushButton(tr("editor.cancel"))
        cancel.setAutoDefault(False)
        cancel.clicked.connect(self.reject)
        self.buttons.addWidget(cancel)
        self.save = QPushButton(tr("editor.save"))
        self.save.setObjectName("saveEditor")
        self.save.setDefault(True)
        self.buttons.addWidget(self.save)
        footer.addLayout(self.buttons)
        self.outer.addWidget(actions)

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
    def __init__(self, key, label):
        super().__init__()
        self.key = key
        self.setCheckable(True)
        self.setToolTip(label)
        self.setAccessibleName(label)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setFixedSize(30, 30)

    def paintEvent(self, event):
        background, accent = course_colors(self.key)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setBrush(QColor(background))
        painter.setPen(QPen(QColor(accent), 2 if self.isChecked() or self.hasFocus() else 1))
        painter.drawEllipse(3, 3, 24, 24)
        if self.isChecked():
            painter.setPen(QPen(QColor(accent), 2.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            painter.drawLine(10, 15, 14, 19)
            painter.drawLine(14, 19, 21, 11)


class CourseDialog(_EditorDialog):
    def __init__(self, semester, week, weekday=1, period=1, course=None, parent=None):
        action = "edit" if course else "new"
        kind = course.kind if course else "course"
        super().__init__(tr(f"course.title.{action}.{kind}"), parent)
        self.action = action
        self.semester = semester
        self.week = max(1, min(week, semester.weeks))
        self.original = course
        self.result_course = None
        self.kind_group = QButtonGroup(self)
        tabs = QHBoxLayout()
        tabs.setSpacing(6)
        for index, key in enumerate(KINDS):
            button = QPushButton(tr(f"item.kind.{key}"))
            button.setObjectName("kindTab")
            button.setAutoDefault(False)
            button.setCheckable(True)
            self.kind_group.addButton(button, index)
            button.setChecked(key == kind)
            tabs.addWidget(button)
        tabs.addStretch()
        self.body.addLayout(tabs)
        self.name_edit = QLineEdit(course.name if course else "")
        self.name_label = QLabel()
        self.name_label.setObjectName("fieldCaption")
        self.name_label.setBuddy(self.name_edit)
        name_row = QVBoxLayout()
        name_row.setSpacing(5)
        name_row.addWidget(self.name_label)
        name_row.addWidget(self.name_edit)
        self.body.addLayout(name_row)
        self.location_edit = QLineEdit(course.location if course else "")
        self.location_edit.setPlaceholderText(tr("course.placeholder.location"))
        self.teacher_edit = QLineEdit(course.teacher if course else "")
        self.teacher_edit.setPlaceholderText(tr("editor.optional"))
        details = QGridLayout()
        details.setHorizontalSpacing(12)
        details.setVerticalSpacing(11)
        details.setColumnStretch(0, 5)
        details.setColumnStretch(1, 3)
        details.addWidget(field(tr("item.location"), self.location_edit), 0, 0)
        details.addWidget(field(tr("course.teacher"), self.teacher_edit), 0, 1)
        self.body.addLayout(details)

        timing = QGridLayout()
        timing.setHorizontalSpacing(10)
        timing.setVerticalSpacing(11)
        self.day_edit = QComboBox()
        self.day_edit.addItems([tr(f"weekday.full.{day}") for day in range(1, 8)])
        self.day_edit.setCurrentIndex((course.weekday if course else weekday) - 1)
        total = len(semester.periods)
        self.start_edit = spin(1, total, course.start_period if course else period, tr("course.period_suffix"))
        self.end_edit = spin(1, total, course.end_period if course else period, tr("course.period_suffix"))
        self.first_week = spin(1, semester.weeks, course.start_week if course else 1, tr("course.week_suffix"))
        self.last_week = spin(1, semester.weeks, course.end_week if course else semester.weeks, tr("course.week_suffix"))
        self.parity_edit = QComboBox()
        for key in PARITIES:
            self.parity_edit.addItem(tr(f"item.parity.{key}"), key)
        self.parity_edit.setCurrentIndex(self.parity_edit.findData(course.parity if course else "all"))
        for col, (caption, control) in enumerate((
            ("weekday", self.day_edit), ("start_period", self.start_edit), ("end_period", self.end_edit),
            ("start_week", self.first_week), ("end_week", self.last_week), ("repeat", self.parity_edit),
        )):
            timing.addWidget(field(tr(f"course.{caption}"), control), col // 3, col % 3)
            timing.setColumnStretch(col % 3, 1)
        self.body.addLayout(timing)
        self.start_edit.valueChanged.connect(lambda val: self.end_edit.setValue(max(val, self.end_edit.value())))
        self.end_edit.valueChanged.connect(lambda val: self.start_edit.setValue(min(val, self.start_edit.value())))
        self.first_week.valueChanged.connect(lambda val: self.last_week.setValue(max(val, self.last_week.value())))
        self.last_week.valueChanged.connect(lambda val: self.first_week.setValue(min(val, self.first_week.value())))

        swatches = QWidget()
        swatch_row = QHBoxLayout(swatches)
        swatch_row.setContentsMargins(0, 0, 0, 0)
        swatch_row.setSpacing(5)
        self.color_group = QButtonGroup(self)
        selected_color = normalize_color(course.color) if course else DEFAULT_COURSE_COLOR
        for idx, key in enumerate(COLORS):
            swatch = _Swatch(key, tr(f"item.color.{key}"))
            self.color_group.addButton(swatch, idx)
            swatch.setChecked(key == selected_color)
            swatch_row.addWidget(swatch)
        swatch_row.addStretch()
        self.body.addWidget(field(tr("course.color"), swatches))
        self.notes_edit = QPlainTextEdit()
        self.notes_edit.setPlainText(course.notes if course else "")
        self.notes_edit.setPlaceholderText(tr("course.placeholder.notes"))
        self.notes_edit.setFixedHeight(70)
        self.notes_edit.setTabChangesFocus(True)
        self.body.addWidget(field(tr("course.notes"), self.notes_edit))
        self.body.addStretch()
        if course:
            delete = QPushButton(tr("editor.delete"))
            delete.setObjectName("deleteEditor")
            delete.setAutoDefault(False)
            delete.clicked.connect(self._delete)
            self.buttons.insertWidget(0, delete)
        self.save.clicked.connect(self._commit)
        self.day_edit.currentIndexChanged.connect(self._show_date)
        self.kind_group.idClicked.connect(self._change_kind)
        self._update_kind()
        self._show_date()
        self.fit(495, 632)
        self.name_edit.setFocus()

    def _show_date(self):
        day = self.semester.week_start(self.week) + timedelta(days=self.day_edit.currentIndex())
        self.hint.setText(tr("course.hint", term=self.semester.name, week=self.week, month=day.month, day=day.day))

    def _change_kind(self, index):
        if self.original is None and self._last_kind != index:
            self.first_week.setValue(1 if index == 0 else self.week)
            self.last_week.setValue(self.semester.weeks if index == 0 else self.week)
            self.parity_edit.setCurrentIndex(0)
        self._update_kind()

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

    def _commit(self):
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
        self.result_course = candidate
        self.accept()

    def _delete(self):
        box = QMessageBox(self)
        box.setWindowTitle(tr("course.delete_title"))
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setIcon(QMessageBox.Icon.Question)
        box.setText(tr("course.delete_prompt", name=self.original.name))
        box.setInformativeText(tr("course.delete_detail"))
        cancel = box.addButton(tr("editor.cancel"), QMessageBox.ButtonRole.RejectRole)
        remove = box.addButton(tr("editor.delete"), QMessageBox.ButtonRole.DestructiveRole)
        box.setDefaultButton(cancel)
        box.exec()
        if box.clickedButton() == remove:
            self.result_course = None
            self.accept()
