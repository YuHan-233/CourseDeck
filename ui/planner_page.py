"""The virtualized teaching-class library and the active selection plan."""

from collections import Counter
from dataclasses import dataclass, replace
from html import escape
from pathlib import Path

from PySide6.QtCore import (
    QAbstractListModel, QEvent, QModelIndex, QPersistentModelIndex, QRect, QRectF, QSignalBlocker, QSize, QTimer, Qt, Signal,
)
from PySide6.QtGui import QColor, QCursor, QFontMetrics, QPainter, QPen
from PySide6.QtWidgets import (
    QAbstractItemView, QButtonGroup, QCheckBox, QComboBox, QDialog, QFileDialog, QFrame, QHBoxLayout, QLabel,
    QLineEdit, QListView, QMenu, QPushButton, QScrollArea, QSizePolicy, QSplitter, QStyle, QStyledItemDelegate, QVBoxLayout, QWidget,
)

from i18n import tr
from planner import (
    OTHER_GRADE, PLAN_KEYS, Matches, SelectionIndex, TeachingClass, class_times, conflict_text, credit_total, enrollment_text,
    example_library, grade_label, import_library, load_planner, save_planner, schedule_bounds, section_label, write_template,
)
from ui.planner_dialogs import ApplyDialog, DetailDialog, ExportDialog, ImportDialog, ManualClassDialog, PlannerDialog, SelectionDialog
from ui.planner_grid import PlannerGrid
from ui.smooth_scroll import SmoothScroll
from ui.theme import colors
from ui.timetable import _font
from ui.widgets import button, tint_button


_CLASS_ROW = Qt.ItemDataRole.UserRole
_RATIO_SETTING = "planner/libraryRatio"


def _text(name="", *, wrap=False):
    item = QLabel()
    item.setObjectName(name)
    item.setTextFormat(Qt.TextFormat.PlainText)
    item.setWordWrap(wrap)
    item.setMinimumWidth(0)
    item.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
    return item


def _row(*widgets):
    line = QHBoxLayout()
    line.setSpacing(5)
    for widget in widgets:
        line.addWidget(widget)
    return line


def _set_text(control, text):
    control.setText(text)
    control.setAccessibleName(text)


def _panel():
    frame = QFrame()
    frame.setObjectName("contentCard")
    layout = QVBoxLayout(frame)
    layout.setContentsMargins(9, 9, 9, 9)
    layout.setSpacing(5)
    return frame, layout


def _scroller(widget):
    area = QScrollArea()
    area.setFrameShape(QFrame.Shape.NoFrame)
    area.setWidgetResizable(True)
    area.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    SmoothScroll(area, step_per_line=26, step_bounds=(70, 90), orientation=Qt.Orientation.Horizontal)
    area.setWidget(widget)
    area.setFixedHeight(41)
    return area


def _fit_pills(layout):
    widths = []
    for index in range(layout.count()):
        item = layout.itemAt(index).widget()
        widths.append(max(item.minimumWidth(), item.sizeHint().width()))
    layout.parentWidget().setMinimumWidth(sum(widths) + max(0, len(widths) - 1) * layout.spacing())


class _DropButton(QPushButton):
    file_dropped = Signal(str)

    def __init__(self):
        super().__init__()
        self.setObjectName("plannerDrop")
        self.setProperty("role", "outline")
        self.setProperty("symbol", "upload")
        self.setIconSize(QSize(17, 17))
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAcceptDrops(True)

    def dragEnterEvent(self, event):
        if any(url.isLocalFile() for url in event.mimeData().urls()):
            event.acceptProposedAction()

    def dropEvent(self, event):
        filename = next((url.toLocalFile() for url in event.mimeData().urls() if url.isLocalFile()), "")
        if filename:
            event.acceptProposedAction()
            self.file_dropped.emit(filename)


@dataclass(frozen=True)
class _LibraryEntry:
    item: TeachingClass
    matches: Matches
    selected: bool
    grades: tuple[str, ...]
    search: str
    badges: tuple[str, ...]
    lines: tuple[str, ...]
    status: tuple[str, ...]
    action: str


def _entry(item, match, selected):
    grades = item.grades
    grade_names = " / ".join(grade_label(grade) for grade in grades)
    search = " ".join((item.name, item.code, item.teacher_raw, item.audience, " ".join(grades), grade_names,
                       item.section, item.section.lstrip("0"), item.campus)).casefold()
    grade_badges = " / ".join(tr("planner.grade_badge", year=grade.removesuffix("级"))
                              if grade != OTHER_GRADE else grade_label(grade) for grade in grades)
    badges = [grade_badges, item.campus]
    if item.credits:
        badges.append(tr("planner.credits_badge", credits=item.credits))
    lines = (
        tr("planner.teacher_capacity", teacher=item.teacher or "—", capacity=item.capacity or "—"),
        tr("planner.field_value", field=tr("planner.field.audience"), value=item.audience or "—"),
        *class_times(item),
    )
    status = ()
    if selected:
        action = tr("planner.withdraw")
    else:
        if match.same_course:
            status = tuple(tr("planner.same_badge", section=section_label(old), teacher=old.teacher or "—")
                           for old in match.same_course)
        if match.conflicts:
            status += (conflict_text(match.conflicts[0]),)
            if len(match.conflicts) > 1:
                status += (tr("planner.more_conflicts", count=len(match.conflicts) - 1),)
        action = (tr("planner.select_conflict") if match.conflicts else tr("planner.switch_section")
                  if match.same_course else tr("planner.select"))
    return _LibraryEntry(item, match, selected, grades, search, tuple(filter(None, badges)), lines, status, action)


class _LibraryModel(QAbstractListModel):
    def __init__(self, parent):
        super().__init__(parent)
        self.entries = ()

    def set_entries(self, entries):
        self.beginResetModel()
        self.entries = tuple(entries)
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.entries)

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or not 0 <= index.row() < len(self.entries):
            return None
        entry = self.entries[index.row()]
        if role == _CLASS_ROW:
            return entry
        if role in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.AccessibleTextRole, Qt.ItemDataRole.ToolTipRole):
            status = entry.status
            if entry.matches.conflicts:
                status = (*status[:len(entry.matches.same_course)], *(conflict_text(hit) for hit in entry.matches.conflicts))
            lines = (entry.item.name, section_label(entry.item), *entry.badges, *entry.lines, *status, entry.action)
            if role == Qt.ItemDataRole.ToolTipRole:
                return "<br>".join(escape(line) for line in lines)
            return " · ".join(lines)
        return None


class _ClassDelegate(QStyledItemDelegate):
    def sizeHint(self, option, index):
        entry = index.data(_CLASS_ROW)
        return QSize(170, 81 + 17 * (len(entry.lines) + len(entry.status))) if entry else QSize(170, 90)

    def action_rect(self, rect, entry):
        font = _font(self.parent(), 12)
        width = QFontMetrics(font).horizontalAdvance(entry.action) + 17
        return QRect(rect.right() - width - 12, rect.bottom() - 31, width, 23)

    def paint(self, painter, option, index):
        entry = index.data(_CLASS_ROW)
        if entry is None:
            return
        palette = colors()
        painter.save()
        painter.setClipRect(option.rect, Qt.ClipOperation.IntersectClip)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = option.rect
        box = QRectF(rect).adjusted(1.5, 2.5, -5.5, -2.5)
        highlighted = option.state & (QStyle.StateFlag.State_MouseOver | QStyle.StateFlag.State_Selected)
        painter.setBrush(QColor(palette["hover" if highlighted else "surface"]))
        painter.setPen(QColor(palette["accent" if entry.selected else "divider"]))
        painter.drawRoundedRect(box, 8, 8)
        painter.setFont(_font(self.parent(), 12))
        badge = section_label(entry.item)
        badge_width = min(round(box.width() * .45), painter.fontMetrics().horizontalAdvance(badge) + 12)
        badge_rect = QRectF(box.right() - badge_width - 7, box.y() + 6, badge_width, 20)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(palette["accent_soft" if entry.selected else "header"]))
        painter.drawRoundedRect(badge_rect, 9, 9)
        self._line(painter, badge_rect.adjusted(6, 0, -4, 0), badge, palette["accent" if entry.selected else "muted"])
        title = QRectF(box.x() + 8, box.y() + 6, box.width() - badge_width - 23, 20)
        font = _font(self.parent(), 13)
        font.setBold(True)
        painter.setFont(font)
        self._line(painter, title, entry.item.name, palette["text"])
        painter.setFont(_font(self.parent(), 11))
        self._badges(painter, box.x() + 8, box.y() + 29, box.width() - 16, entry.badges, palette)
        painter.setFont(_font(self.parent(), 12))
        for n, line in enumerate((*entry.lines, *entry.status)):
            status = n >= len(entry.lines)
            token = "danger" if status and entry.matches.conflicts else "accent" if status else "muted"
            self._line(painter, QRectF(box.x() + 8, box.y() + 45 + n * 17, box.width() - 16, 17), line, palette[token])
        action = QRectF(self.action_rect(rect, entry))
        if entry.selected:
            painter.setFont(_font(self.parent(), 11))
            self._badges(painter, box.x() + 8, action.y() + 3, action.x() - box.x() - 15,
                         (tr("planner.selected"),), palette, selected=True)
            painter.setFont(_font(self.parent(), 12))
        ink = "danger" if entry.matches.conflicts else "accent"
        painter.setBrush(QColor(palette["warning_bg" if entry.matches.conflicts else "accent_soft"]))
        painter.setPen(QPen(QColor(palette[ink]), 1))
        painter.drawRoundedRect(action, 6, 6)
        painter.drawText(action, Qt.AlignmentFlag.AlignCenter, entry.action)
        painter.restore()

    def _badges(self, painter, x, y, width, texts, palette, *, selected=False):
        natural_widths = [painter.fontMetrics().horizontalAdvance(text) + 10 for text in texts]
        total = sum(natural_widths)
        scale = min(1, max(0, width - 4 * (len(texts) - 1)) / total) if total else 0
        for text, natural in zip(texts, natural_widths):
            badge = QRectF(x, y, natural * scale, 16)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(palette["accent_soft" if selected else "header"]))
            painter.drawRoundedRect(badge, 7, 7)
            self._line(painter, badge.adjusted(5, 0, -4, 0), text, palette["accent" if selected else "muted"])
            x += badge.width() + 4

    @staticmethod
    def _line(painter, rect, text, color):
        painter.setPen(QColor(color))
        painter.drawText(rect, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                         painter.fontMetrics().elidedText(text, Qt.TextElideMode.ElideRight, max(0, int(rect.width()))))


class _LibraryView(QListView):
    hovered = Signal(object)
    action_requested = Signal(object)
    details_requested = Signal(object)

    def __init__(self):
        super().__init__()
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setMouseTracking(True)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setResizeMode(QListView.ResizeMode.Adjust)
        self.smooth_scroll = SmoothScroll(self, step_per_line=28, step_bounds=(72, 96), orientation=Qt.Orientation.Vertical)
        self._hover_settle = QTimer(self, singleShot=True, interval=70)
        self._hover_settle.timeout.connect(self._refresh_hover)
        self.smooth_scroll.settled.connect(self._refresh_hover)
        self._hover_point = None
        self._hover_index = QPersistentModelIndex()
        self.setItemDelegate(_ClassDelegate(self))
        self.doubleClicked.connect(lambda index: self.details_requested.emit(index.data(_CLASS_ROW)))

    def mouseMoveEvent(self, event):
        super().mouseMoveEvent(event)
        point = event.position().toPoint()
        moved = point != self._hover_point
        self._hover_point = point
        if self.smooth_scroll.is_animating or (self._hover_settle.isActive() and not moved):
            self._check_wheel_hover(point)
        else:
            self._hover_settle.stop()
            self._update_hover(point)

    def _update_hover(self, point):
        index = self.indexAt(point)
        self._hover_index = QPersistentModelIndex(index)
        self._update_hover_cursor(index, point)
        self.hovered.emit(index.data(_CLASS_ROW))

    def _update_hover_cursor(self, index, point):
        entry = index.data(_CLASS_ROW)
        if entry is not None and self.itemDelegate().action_rect(self.visualRect(index), entry).contains(point):
            self.viewport().setCursor(Qt.CursorShape.PointingHandCursor)
        else:
            self.viewport().unsetCursor()

    def _clear_hover(self):
        self.viewport().unsetCursor()
        if self._hover_index.isValid():
            self._hover_index = QPersistentModelIndex()
            self.hovered.emit(None)

    def _check_wheel_hover(self, point):
        if self._hover_index.isValid():
            index = self.indexAt(point)
            if self._hover_index == index:
                self._update_hover_cursor(index, point)
            else:
                self._clear_hover()

    def viewportEvent(self, event):
        if event.type() in (QEvent.Type.Hide, QEvent.Type.Leave):
            self._hover_settle.stop()
            self._hover_point = None
            self._clear_hover()
        return super().viewportEvent(event)

    def scrollContentsBy(self, dx, dy):
        super().scrollContentsBy(dx, dy)
        if self.smooth_scroll.is_wheel_write:
            if self.smooth_scroll.is_animating:
                self._hover_settle.stop()
            else:
                self._hover_settle.start()
            if self.viewport().underMouse():
                self._check_wheel_hover(self.viewport().mapFromGlobal(QCursor.pos()))
            else:
                self._clear_hover()
        elif not self._hover_settle.isActive():
            self._refresh_hover()

    def _refresh_hover(self):
        if not self.smooth_scroll.is_animating and self.viewport().underMouse():
            self._update_hover(self.viewport().mapFromGlobal(QCursor.pos()))

    def scrollTo(self, index, hint=QAbstractItemView.ScrollHint.EnsureVisible):
        if hasattr(self, "smooth_scroll"):
            self.smooth_scroll.cancel()
        super().scrollTo(index, hint)

    def reset(self):
        self.smooth_scroll.cancel()
        self._hover_settle.stop()
        self._clear_hover()
        super().reset()

    def mouseReleaseEvent(self, event):
        point = event.position().toPoint()
        index = self.indexAt(point)
        entry = index.data(_CLASS_ROW)
        if event.button() == Qt.MouseButton.LeftButton and entry:
            if self.itemDelegate().action_rect(self.visualRect(index), entry).contains(point):
                event.accept()
                self.action_requested.emit(entry)
                return
        super().mouseReleaseEvent(event)

    def keyPressEvent(self, event):
        entry = self.currentIndex().data(_CLASS_ROW)
        if entry is not None and event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
            self.action_requested.emit(entry)
            event.accept()
            return
        super().keyPressEvent(event)


class PlannerPage(QWidget):
    def __init__(self, window):
        super().__init__()
        self.window = window
        self.path = window.path.with_name("course_planner.json")
        self.state, self.load_failed = load_planner(self.path)
        self._entries = ()
        self._selected = ()
        self._periods = 0
        self._hovered = None
        self._preview_scroll = None
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.splitter = QSplitter()
        self.splitter.setObjectName("plannerSplitter")
        self.splitter.setChildrenCollapsible(False)
        self.splitter.setHandleWidth(8)
        layout.addWidget(self.splitter)
        self.splitter.addWidget(self._build_library())
        self.splitter.addWidget(self._build_plan())
        ratio = min(.95, max(.05, window.window_settings.value(_RATIO_SETTING, .39, type=float)))
        self.splitter.setSizes([round(ratio * 1000), round((1 - ratio) * 1000)])
        self.splitter.splitterMoved.connect(self._save_ratio)
        self.apply_theme()
        self.retranslate()

    def _build_library(self):
        panel, layout = _panel()
        self.import_button = _DropButton()
        self.import_button.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.import_button.setMinimumHeight(33)
        self.import_button.clicked.connect(self._choose_file)
        self.import_button.file_dropped.connect(self.import_file)
        self.library_options = button(symbol="more", role="square")
        self.library_options.setObjectName("plannerOptions")
        self.library_menu = QMenu(self.library_options)
        self.manual_action = self.library_menu.addAction("", self.open_manual_class)
        self.template_action = self.library_menu.addAction("", self._save_template)
        self.sample_action = self.library_menu.addAction("", self._example)
        self.library_options.setMenu(self.library_menu)
        toolbar = _row(self.import_button, self.library_options)
        toolbar.setStretch(0, 1)
        layout.addLayout(toolbar)
        self.search = QLineEdit()
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._filter)
        layout.addWidget(self.search)
        self.stats = _text("muted", wrap=True)
        layout.addWidget(self.stats)
        self.grade_widget = QWidget()
        self.grade_row = QHBoxLayout(self.grade_widget)
        self.grade_row.setContentsMargins(0, 0, 0, 2)
        self.grade_row.setSpacing(4)
        self.grade_row.setAlignment(Qt.AlignmentFlag.AlignLeft)
        self.grade_group = QButtonGroup(self)
        self.grade_scroller = _scroller(self.grade_widget)
        layout.addWidget(self.grade_scroller)
        self.campus = self._combo()
        self.course = self._combo()
        filters = _row(self.campus, self.course)
        filters.setStretch(0, 1)
        filters.setStretch(1, 1)
        layout.addLayout(filters)
        self.no_conflicts = QCheckBox()
        self.hide_same = QCheckBox()
        self.no_conflicts.toggled.connect(self._filter)
        self.hide_same.toggled.connect(self._filter)
        layout.addWidget(self.no_conflicts)
        layout.addWidget(self.hide_same)
        self.library = _LibraryView()
        self.library_model = _LibraryModel(self.library)
        self.library.setModel(self.library_model)
        self.library.hovered.connect(self._preview)
        self.library.action_requested.connect(self._select_class)
        self.library.details_requested.connect(lambda entry: self._details(entry.item) if entry else None)
        layout.addWidget(self.library, 1)
        self.empty = _text("muted", wrap=True)
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.empty, 1)
        return panel

    def _build_plan(self):
        panel, layout = _panel()
        self.plan_group = QButtonGroup(self)
        self.plan_buttons = []
        for index, key in enumerate(PLAN_KEYS):
            item = button(tr(key), role="quiet")
            item.setObjectName("plannerPill")
            item.setCheckable(True)
            self.plan_group.addButton(item, index)
            self.plan_buttons.append(item)
        self.plan_group.idClicked.connect(self._change_plan)
        layout.addLayout(_row(*self.plan_buttons))
        self.plan_stats = _text("cardTitle", wrap=True)
        layout.addWidget(self.plan_stats)
        self.weekends = QCheckBox()
        self.weekends.toggled.connect(lambda value: self._save_state(replace(self.state, weekends=value)))
        layout.addWidget(self.weekends)
        self.grid = PlannerGrid()
        self.grid.canvas.activated.connect(self._details)
        layout.addWidget(self.grid, 1)
        self.practice_panel = QWidget()
        practice_layout = QVBoxLayout(self.practice_panel)
        practice_layout.setContentsMargins(0, 0, 0, 0)
        practice_layout.setSpacing(2)
        self.practice_hint = _text("muted", wrap=True)
        practice_layout.addWidget(self.practice_hint)
        holder = QWidget()
        self.practice_row = QHBoxLayout(holder)
        self.practice_row.setContentsMargins(0, 0, 0, 2)
        self.practice_row.setSpacing(4)
        self.practice_row.setAlignment(Qt.AlignmentFlag.AlignLeft)
        practice_layout.addWidget(_scroller(holder))
        layout.addWidget(self.practice_panel)
        self.apply_button = button(role="primary")
        self.apply_button.clicked.connect(self._apply)
        self.export_button = button(role="outline")
        self.export_button.clicked.connect(self._export)
        self.plan_options = button(symbol="more", role="square")
        self.plan_options.setObjectName("plannerOptions")
        self.plan_menu = QMenu(self.plan_options)
        self.clear_action = self.plan_menu.addAction("", self._clear)
        self.plan_options.setMenu(self.plan_menu)
        toolbar = _row(self.apply_button, self.export_button, self.plan_options)
        toolbar.addStretch()
        layout.addLayout(toolbar)
        return panel

    def _combo(self):
        control = QComboBox()
        control.setObjectName("plannerFilter")
        control.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        control.setMinimumContentsLength(1)
        control.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        control.currentIndexChanged.connect(self._filter)
        return control

    def _save_ratio(self):
        left, right = self.splitter.sizes()
        if left + right:
            self.window.window_settings.setValue(_RATIO_SETTING, left / (left + right))

    def _save_state(self, candidate):
        if candidate == self.state:
            return True
        try:
            save_planner(self.path, candidate)
        except (OSError, ValueError) as error:
            self.window.show_notice("planner.file_error", error=str(error))
            self._sync_preferences()
            return False
        previous = self.state
        self.state = candidate
        self.load_failed = False
        if previous.classes != candidate.classes or previous.active_plan != candidate.active_plan or previous.plans != candidate.plans:
            self._refresh_entries()
        elif previous.grade != candidate.grade:
            self._filter()
        self._sync_preferences()
        self.update_semester()
        return True

    def on_enter(self):
        if self.load_failed:
            self.load_failed = False
            self.window.show_notice("planner.load_failed")

    def hideEvent(self, event):
        self._preview(None)
        super().hideEvent(event)

    def retranslate(self):
        for control, key in (
            (self.import_button, "planner.import"), (self.no_conflicts, "planner.filter.no_conflicts"),
            (self.hide_same, "planner.filter.hide_same"), (self.weekends, "planner.weekends"),
            (self.apply_button, "planner.apply"), (self.export_button, "planner.export_short"),
        ):
            _set_text(control, tr(key))
        for control, key in ((self.library_options, "planner.library_options"), (self.plan_options, "planner.plan_options"),
                             (self.campus, "planner.field.campus"), (self.course, "planner.field.name"),
                             (self.library, "planner.library")):
            control.setAccessibleName(tr(key))
        self.library_options.setToolTip(tr("planner.library_options"))
        self.plan_options.setToolTip(tr("planner.plan_options"))
        self.export_button.setToolTip(tr("planner.export"))
        self.import_button.setToolTip(tr("planner.drop_hint"))
        self.search.setPlaceholderText(tr("planner.search"))
        self.search.setAccessibleName(tr("planner.search"))
        self.template_action.setText(tr("planner.template"))
        self.manual_action.setText(tr("planner.manual"))
        self.clear_action.setText(tr("planner.clear"))
        for item, key in zip(self.plan_buttons, PLAN_KEYS):
            _set_text(item, tr(key))
        for slot in self.grid.canvas.slots:
            slot.retranslate()
        self.practice_hint.setText(tr("planner.practice_section"))
        self._refresh_entries()
        self._sync_preferences()
        self.update_semester()

    def apply_theme(self):
        c = colors()
        self.setStyleSheet(f"""
            QPushButton#plannerPill {{ background: {c['surface']}; color: {c['muted']};
                border: 1px solid {c['divider']}; border-radius: 12px; padding: 4px 8px; font-size: 12px; }}
            QPushButton#plannerPill:hover, QPushButton#plannerPill:checked {{
                background: {c['accent_soft']}; color: {c['accent']}; }}
            QPushButton#plannerPill:focus, QPushButton#plannerPill:checked {{ border-color: {c['accent']}; }}
            QPushButton#plannerDrop {{ background: {c['header']}; color: {c['muted']};
                border: 1px dashed {c['divider']}; border-radius: 8px; padding: 4px 5px; font-size: 12px; }}
            QPushButton#plannerDrop:hover, QPushButton#plannerDrop:focus {{
                background: {c['accent_soft']}; border-color: {c['accent']}; color: {c['accent']}; }}
            QPushButton#plannerOptions::menu-indicator {{ image: none; width: 0; }}
            QComboBox#plannerFilter {{ padding: 5px 17px 5px 6px; font-size: 12px; }}
            QComboBox#plannerFilter::drop-down {{ width: 15px; margin-right: 1px; }}
            QSplitter#plannerSplitter::handle:hover {{ background: {c['line']}; }}
        """)
        tint_button(self.import_button)
        self.library.viewport().update()
        self.grid.canvas.update()
        self.grid.header.update()
        for slot in self.grid.canvas.slots:
            slot.update()

    def _sync_preferences(self):
        self.plan_buttons[self.state.active_plan].setChecked(True)
        for item in self.grade_group.buttons():
            if item.property("grade") == self.state.grade:
                item.setChecked(True)
                self.grade_scroller.ensureWidgetVisible(item, 3, 0)
                break
        with QSignalBlocker(self.weekends):
            self.weekends.setChecked(self.state.weekends)

    def _refresh_entries(self):
        self._preview(None)
        self._selected = self.state.selected
        index = SelectionIndex(self._selected)
        selected_ids = set(self.state.plans[self.state.active_plan])
        self._entries = tuple(_entry(item, index.matches(item) if item.id not in selected_ids else Matches(),
                                     item.id in selected_ids)
                              for item in sorted(self.state.classes, key=lambda item: (item.name.casefold(), item.section, item.campus)))
        self._periods = schedule_bounds(self.state.classes)[0]
        for item in self.grade_group.buttons():
            self.grade_group.removeButton(item)
            self.grade_row.removeWidget(item)
            item.hide()
            item.deleteLater()
        grades = sorted({grade for entry in self._entries for grade in entry.grades}, key=lambda g: (g == OTHER_GRADE, g))
        for grade in ("", *grades):
            item = button(grade_label(grade) if grade else tr("planner.all"), role="quiet")
            item.setObjectName("plannerPill")
            item.setProperty("grade", grade)
            item.setCheckable(True)
            item.clicked.connect(lambda checked, value=grade: self._save_state(replace(self.state, grade=value)))
            self.grade_group.addButton(item)
            self.grade_row.addWidget(item)
            item.setFixedHeight(27)
            item.setMinimumWidth(QFontMetrics(_font(item, 12)).horizontalAdvance(item.text()) + 20)
        _fit_pills(self.grade_row)
        self._refresh_plan()
        self._filter()

    def _filter(self):
        self._preview(None)
        grade = self.state.grade
        query = self.search.text().casefold().split()
        grade_entries = [entry for entry in self._entries if not grade or grade in entry.grades]
        campuses = sorted({entry.item.campus for entry in grade_entries}, key=str.casefold)
        campus = self._fill_combo(self.campus, tr("planner.field.campus"),
                                  [(name or tr("planner.unknown_campus"), name) for name in campuses])
        relevant = [entry for entry in grade_entries if (campus is None or entry.item.campus == campus) and
                    all(word in entry.search for word in query)]
        counts = Counter(entry.item.name.casefold() for entry in relevant)
        names = {entry.item.name.casefold(): entry.item.name for entry in relevant}
        course = self._fill_combo(self.course, tr("planner.course_filter"),
                                  [(tr("planner.course_option", name=names[key], count=counts[key]), key)
                                   for key in sorted(counts, key=lambda key: (names[key].casefold(), key))])
        visible = [entry for entry in relevant if (course is None or entry.item.name.casefold() == course)
                   and (not self.no_conflicts.isChecked() or not entry.matches.conflicts)
                   and (not self.hide_same.isChecked() or not entry.matches.same_course)]
        self.library_model.set_entries(visible)
        self.library.setVisible(bool(visible))
        self.empty.setVisible(not visible)
        self.empty.setText(tr("planner.no_matches") if self._entries else tr("planner.empty_library"))
        area = tr("planner.all_campuses") if campus is None else campus or tr("planner.unknown_campus")
        self.stats.setText(tr("planner.filter_summary", grade=grade_label(grade) if grade else tr("planner.all_grades"),
                              campus=area, courses=len({entry.item.name.casefold() for entry in visible}), classes=len(visible)))

    @staticmethod
    def _fill_combo(combo, default, choices):
        current = combo.currentData()
        if combo.itemText(0) != default or [(combo.itemText(i), combo.itemData(i)) for i in range(1, combo.count())] != choices:
            with QSignalBlocker(combo):
                combo.clear()
                combo.addItem(default, None)
                for text, value in choices:
                    combo.addItem(text, value)
                combo.setCurrentIndex(max(0, combo.findData(current)))
        combo.setToolTip(combo.currentText())
        return combo.currentData()

    def _refresh_plan(self):
        self.sample_action.setText(tr("planner.reset_example") if self.state.classes else tr("planner.load_example"))
        practice = [item for item in self._selected if item.unscheduled]
        total = tr("planner.totals", count=len(self._selected), credits=credit_total(self._selected))
        if practice:
            total += " · " + tr("planner.practice_count", count=len(practice))
        self.plan_stats.setText(total)
        self.plan_options.setEnabled(bool(self._selected))
        self.export_button.setEnabled(bool(self._selected))
        self.apply_button.setEnabled(bool(self._selected))
        while self.practice_row.count():
            item = self.practice_row.takeAt(0).widget()
            item.hide()
            item.deleteLater()
        for item in practice:
            pill = button(item.name.replace("&", "&&"), role="quiet")
            pill.setObjectName("plannerPill")
            pill.setAccessibleName(item.name)
            pill.setFixedHeight(27)
            pill.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Preferred)
            pill.setToolTip(section_label(item))
            pill.clicked.connect(lambda checked, current=item: self._details(current))
            self.practice_row.addWidget(pill)
        _fit_pills(self.practice_row)
        self.practice_panel.setVisible(bool(practice))

    def update_semester(self):
        self.grid.canvas.set_schedule(self.window.semester, self._selected, self._periods, self.state.weekends)

    def _preview(self, entry):
        if entry is not None and entry.selected:
            entry = None
        if entry == self._hovered:
            return
        self._hovered = entry
        vertical = self.grid.verticalScrollBar()
        horizontal = self.grid.horizontalScrollBar()
        if entry:
            if self._preview_scroll is None:
                self._preview_scroll = (horizontal.value(), vertical.value())
            self.grid.canvas.set_preview(entry.item, entry.matches)
            self.grid.scroll_to_preview()
        else:
            self.grid.canvas.set_preview(None, None)
            if self._preview_scroll:
                left, top = self._preview_scroll
                self._preview_scroll = None
                horizontal.setValue(left)
                vertical.setValue(top)

    def _change_plan(self, index):
        self._save_state(replace(self.state, active_plan=index))

    def _select_class(self, entry):
        item = entry.item
        keys = self.state.plans[self.state.active_plan]
        if entry.selected:
            self._preview(None)
            self._withdraw(item)
            return
        horizontal = self.grid.horizontalScrollBar()
        vertical = self.grid.verticalScrollBar()
        # Clearing the preview can briefly collapse the weekend columns and clamp the scrollbars.
        preview_position = (horizontal.value(), vertical.value()) if self._preview_scroll is not None else None
        if entry.matches.blocked:
            dialog = SelectionDialog(item, entry.matches, self.window)
            accepted = dialog.exec() == QDialog.DialogCode.Accepted
            dialog.deleteLater()
            if not accepted:
                self._preview(None)
                return
        self._preview_scroll = None
        self._preview(None)
        removed = entry.matches.remove_ids
        if self._save_state(self.state.with_selection((*[key for key in keys if key not in removed], item.id))):
            if preview_position is not None:
                horizontal.setValue(preview_position[0])
                vertical.setValue(preview_position[1])
            self.window.show_notice("planner.replaced_notice" if removed else "planner.selected_notice", name=item.name)

    def _withdraw(self, item):
        keys = self.state.plans[self.state.active_plan]
        if item.id in keys and self._save_state(self.state.with_selection(key for key in keys if key != item.id)):
            self.window.show_notice("planner.withdrawn_notice", name=item.name)

    def _details(self, item):
        dialog = DetailDialog(item, self.window, selected=item.id in self.state.plans[self.state.active_plan])
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self._withdraw(item)
        dialog.deleteLater()

    def _choose_file(self):
        filename, _ = QFileDialog.getOpenFileName(self, tr("planner.import"), "", tr("planner.import_files"))
        if filename:
            self.import_file(filename)

    def import_file(self, filename):
        try:
            result = import_library(filename, default_weeks=self.window.semester.weeks)
        except (ValueError, OSError) as error:
            self.window.show_notice("planner.file_error", error=str(error))
            return
        self._confirm_library(result)

    def _confirm_library(self, result):
        dialog = ImportDialog(result, self.window)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self._update_library(result.classes, append=dialog.append)
        dialog.deleteLater()

    def _update_library(self, classes, *, append):
        candidate = self.state.with_library(classes, append=append)
        dropped = sum(map(len, self.state.plans)) - sum(map(len, candidate.plans))
        if self._save_state(candidate):
            if dropped:
                self.window.show_notice("planner.library_updated_dropped", count=len(candidate.classes), dropped=dropped)
            else:
                self.window.show_notice("planner.library_updated", count=len(candidate.classes))

    def _example(self):
        self._confirm_library(example_library())

    def _save_template(self):
        filename, _ = QFileDialog.getSaveFileName(self, tr("planner.template"), "CourseDeck-teaching-classes.csv",
                                                  tr("planner.csv_files"))
        if not filename:
            return
        path = Path(filename)
        if not path.suffix:
            path = path.with_suffix(".csv")
        try:
            write_template(path)
        except OSError as error:
            self.window.show_notice("planner.file_error", error=str(error))
            return
        self.window.show_notice("planner.file_saved", path=path, folder=path.parent)

    def open_manual_class(self):
        dialog = ManualClassDialog(self.window.semester.weeks, self.window)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self._update_library((dialog.result,), append=True)
        dialog.deleteLater()

    def _export(self):
        index = self.state.active_plan
        dialog = ExportDialog(enrollment_text(self._selected, index), index, self.window)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            path = dialog.saved_path
            if path:
                self.window.show_notice("planner.file_saved", path=path, folder=path.parent)
            else:
                self.window.show_notice("planner.copied")
        dialog.deleteLater()

    def _clear(self):
        dialog = PlannerDialog(tr("planner.clear"), tr("planner.clear_hint", plan=tr(PLAN_KEYS[self.state.active_plan])),
                               tr("planner.clear"), self.window, size=(480, 215))
        dialog.save.clicked.connect(dialog.accept)
        dialog.save.setDefault(False)
        dialog.cancel.setDefault(True)
        dialog.cancel.setFocus()
        if dialog.exec() == QDialog.DialogCode.Accepted and self._save_state(self.state.with_selection(())):
            self.window.show_notice("planner.cleared")
        dialog.deleteLater()

    def _apply(self):
        dialog = ApplyDialog(self.window.semester, self._selected, self.window)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.window.apply_planner_semester(dialog.target, dialog.count)
        dialog.deleteLater()
