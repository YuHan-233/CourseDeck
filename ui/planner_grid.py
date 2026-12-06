"""Aggregate weekly grid for the planner, including out-of-week lane placement."""

from PySide6.QtCore import QEvent, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QFrame, QPushButton, QScrollArea, QWidget

from i18n import tr
from planner import section_label, session_text, week_summary
from ui.smooth_scroll import SmoothScroll
from ui.theme import colors, course_colors, course_ink
from ui.timetable import CARD_RADIUS, STRIPE_WIDTH, _font, _lanes, _mix, _wrapped


_HEADER = 30
_AXIS = 65
_ROW = 54
_SECTION = 17


def _slot_details(item):
    return tuple((tr(key), value) for key, value in (
        ("planner.field.teacher", item.teacher), ("planner.field.audience", item.audience),
    ) if value)


class _Slot(QPushButton):
    def __init__(self, item, session, parent):
        super().__init__(parent)
        self.item = item
        self.session = session
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.retranslate()

    def retranslate(self):
        self.details = _slot_details(self.item)
        detail_lines = (tr("planner.field_value", field=label, value=value) for label, value in self.details)
        description = "\n".join(filter(None, (self.item.name, section_label(self.item),
                                                session_text(self.session), self.session.location, *detail_lines)))
        self.setAccessibleName(description.replace("\n", " · "))
        self.setToolTip(description)
        weeks = self.session.weeks
        if len(weeks) > 1 and len({week % 2 for week in weeks}) == 1:
            summary = tr("main.list.parity.odd" if weeks[0] % 2 else "main.list.parity.even")
        else:
            summary = week_summary(weeks)
        self.footer = " · ".join(filter(None, (self.item.section, summary)))

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        box = QRectF(self.rect()).adjusted(.5, .5, -.5, -.5)
        background, accent = course_colors(self.item.color)
        outline = QPainterPath()
        outline.addRoundedRect(box, CARD_RADIUS, CARD_RADIUS)
        painter.fillPath(outline, _mix(background, accent, .08 if self.underMouse() or self.isDown() else 0))
        painter.save()
        painter.setClipRect(QRectF(0, 0, STRIPE_WIDTH, box.height() + 1))
        painter.fillPath(outline, QColor(accent))
        painter.restore()
        painter.setPen(QPen(QColor(accent) if self.hasFocus() else _mix(background, accent, .23), 1))
        painter.drawPath(outline)
        painter.setPen(QColor(course_ink(self.item.color)))
        details = (*self.details, ("", self.session.location)) if self.session.location else self.details
        _slot_text(painter, self, box, self.item.name, "", details=details, footer=self.footer)


def _slot_text(painter, widget, box, title, subtitle, *, details=(), footer=""):
    painter.save()
    content = box.adjusted(7, 3, -4, -1)
    width = max(1, int(content.width()))
    font = _font(widget, 12)
    layout, title_height = _wrapped(title, font, width, widget)
    title_line = int(layout.lineAt(0).height()) if layout.lineCount() else 0
    painter.setFont(_font(widget, 10))
    metrics = painter.fontMetrics()
    height = metrics.height()
    used = min(title_height, title_line * 2)
    if details and used + min(len(details) + bool(subtitle), 2) * height > content.height():
        used = min(used, title_line)
    painter.setClipRect(QRectF(content.x(), content.y(), width, min(content.height(), used)))
    layout.draw(painter, content.topLeft())
    painter.setClipRect(content)
    lines = [subtitle] if subtitle else []
    for label, value in details:
        value = " ".join(value.splitlines())
        if label and metrics.horizontalAdvance(label) < width / 2:
            value = tr("planner.field_value", field=label, value=value)
        lines.append(value)
    for text in lines[:max(0, int((content.height() - used) // height))]:
        elided = metrics.elidedText(text, Qt.TextElideMode.ElideRight, width)
        painter.drawText(QRectF(content.x(), content.y() + used, width, height), Qt.AlignmentFlag.AlignVCenter, elided)
        used += height
    if footer and used + height + 2 <= content.height():
        elided = metrics.elidedText(footer, Qt.TextElideMode.ElideRight, width)
        painter.drawText(QRectF(content.x(), content.bottom() - height, width, height),
                         Qt.AlignmentFlag.AlignVCenter, elided)
    painter.restore()


class _GridHeader(QWidget):
    def __init__(self, area):
        super().__init__(area)
        self.area = area

    def wheelEvent(self, event):
        self.area.wheelEvent(event)

    def paintEvent(self, event):
        palette = colors()
        painter = QPainter(self)
        painter.fillRect(event.rect(), QColor(palette["header"]))
        painter.translate(-self.area.horizontalScrollBar().value(), 0)
        painter.setFont(_font(self, 12))
        centered = Qt.AlignmentFlag.AlignCenter
        painter.setPen(QColor(palette["muted"]))
        painter.drawText(QRectF(0, 0, _AXIS, _HEADER), centered, tr("planner.period_axis"))
        for day, (left, width) in enumerate(self.area.canvas.columns, 1):
            painter.setPen(QColor(palette["divider"]))
            painter.drawLine(round(left), 0, round(left), _HEADER)
            painter.setPen(QColor(palette["text"]))
            painter.drawText(QRectF(left, 0, width, _HEADER), centered, tr(f"weekday.{day}"))


class _GridCanvas(QWidget):
    activated = Signal(object)
    columns_changed = Signal()

    def __init__(self, parent):
        super().__init__(parent)
        self.days = 5
        self.semester = None
        self.rows = 13
        self.show_weekends = False
        self.slots = []
        self.preview = None
        self.preview_matches = None
        self._preview_rects = []
        self._bands = {}
        self._positions = []
        self._lanes = []
        self.columns = []

    def set_schedule(self, semester, classes, periods, weekends):
        entries = [(item, session) for item in classes for session in item.sessions]
        if entries != [(slot.item, slot.session) for slot in self.slots]:
            for slot in self.slots:
                slot.hide()
                slot.deleteLater()
            self.slots = []
            for item, session in entries:
                slot = _Slot(item, session, self)
                slot.clicked.connect(lambda checked=False, current=item: self.activated.emit(current))
                self.slots.append(slot)
                slot.show()
        self.semester = semester
        self.rows = max(13, len(semester.periods), periods)
        self.show_weekends = weekends
        self.refresh_geometry()

    def set_preview(self, item, matches):
        self.preview = item
        self.preview_matches = matches
        self.refresh_geometry()

    def refresh_geometry(self):
        if self.semester is None:
            return
        sessions = [slot.session for slot in self.slots]
        hovering = self.preview.sessions if self.preview else ()
        self.days = 7 if self.show_weekends or any(s.day >= 6 for s in (*sessions, *hovering)) else 5
        self._bands = {}
        if 0 < self.semester.lunch_after < self.rows:
            self._bands[self.semester.lunch_after + 1] = "planner.afternoon"
        evening = next((i for i, period in enumerate(self.semester.periods, 1) if period.start >= "18:30"), None)
        if evening is None and len(self.semester.periods) < 11:
            evening = 11
        if evening is not None and 1 < evening <= self.rows:
            self._bands[evening] = "planner.evening"
        self._positions = [0]
        for period in range(1, self.rows + 1):
            self._positions.append(self._positions[-1] + (_SECTION if period in self._bands else 0) + _ROW)
        self._lanes = []
        entries = (*sessions, *hovering)
        for day in range(1, self.days + 1):
            members = [(i, session) for i, session in enumerate(entries) if session.day == day]
            lanes = _lanes([_LaneSession(str(i), session) for i, session in members])
            count = max((total for _, total in lanes.values()), default=1)
            self._lanes.append((members, lanes, max(48, min(count, 6) * 40)))
        self.setMinimumSize(_AXIS + sum(width for _, _, width in self._lanes), self._positions[-1])
        self._place_slots()

    def _place_slots(self):
        self._preview_rects = []
        self.columns = []
        extra = max(0, self.width() - self.minimumWidth()) / self.days
        day_left = _AXIS
        for members, lanes, minimum in self._lanes:
            day_width = minimum + extra
            self.columns.append((day_left, day_width))
            for index, session in members:
                lane, lane_count = lanes[str(index)]
                width = day_width / lane_count
                left = day_left + lane * width
                top = self._positions[session.start_period - 1] + (_SECTION if session.start_period in self._bands else 0)
                box = QRectF(left + 1, top + 2, max(1, width - 2),
                             self._positions[session.end_period] - top - 4)
                if index < len(self.slots):
                    self.slots[index].setGeometry(box.toRect())
                else:
                    self._preview_rects.append((session, box))
            day_left += day_width
        self.columns_changed.emit()
        self.update()

    def resizeEvent(self, event):
        if self._positions:
            self._place_slots()
        super().resizeEvent(event)

    def paintEvent(self, event):
        if not self._positions:
            return
        palette = colors()
        painter = QPainter(self)
        painter.fillRect(event.rect(), QColor(palette["surface"]))
        painter.fillRect(0, 0, _AXIS, self.height(), QColor(palette["header"]))
        centered = Qt.AlignmentFlag.AlignCenter
        painter.setPen(QColor(palette["line"]))
        for left, _ in self.columns:
            painter.drawLine(round(left), 0, round(left), self._positions[-1])
        for period, y in enumerate(self._positions[:-1], 1):
            if y > event.rect().bottom() or y + _ROW + _SECTION < event.rect().top():
                continue
            if period in self._bands:
                painter.fillRect(0, y, self.width(), _SECTION, QColor(palette["header"]))
                painter.setPen(QColor(palette["line"]))
                painter.drawLine(0, y, self.width(), y)
                painter.setFont(_font(self, 10))
                painter.setPen(QColor(palette["muted"]))
                painter.drawText(QRectF(4, y, self.width() - 8, _SECTION),
                                 Qt.AlignmentFlag.AlignVCenter, tr(self._bands[period]))
                y += _SECTION
            painter.setPen(QColor(palette["line"]))
            painter.drawLine(0, y, self.width(), y)
            painter.setPen(QColor(palette["text"]))
            painter.setFont(_font(self, 12))
            times = self.semester.periods[period - 1] if period <= len(self.semester.periods) else None
            painter.drawText(QRectF(0, y, _AXIS, 21 if times else _ROW), centered, str(period))
            if times:
                painter.setPen(QColor(palette["muted"]))
                painter.setFont(_font(self, 9))
                painter.drawText(QRectF(0, y + 20, _AXIS, 14), centered, f"{times.start}–{times.end}")
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        preview_details = _slot_details(self.preview) if self._preview_rects else ()
        for session, box in self._preview_rects:
            names = list(dict.fromkeys(hit.other.name for hit in self.preview_matches.conflicts
                                       if hit.day == session.day and hit.first <= session.end_period
                                       and hit.last >= session.start_period and set(hit.weeks).intersection(session.weeks)))
            fill = QColor(palette["warning_bg" if names else "accent_soft"])
            fill.setAlphaF(.80)
            ink = QColor(palette["danger" if names else "accent"])
            painter.setBrush(fill)
            painter.setPen(QPen(ink, 1, Qt.PenStyle.DashLine))
            painter.drawRoundedRect(box, CARD_RADIUS, CARD_RADIUS)
            painter.setPen(ink)
            subtitle = tr("planner.preview_conflict", names=" / ".join(names)) if names else ""
            footer = tr("planner.preview_section", section=section_label(self.preview)) if not names else ""
            _slot_text(painter, self, box, self.preview.name, subtitle, details=preview_details, footer=footer)


class _LaneSession:
    """The period geometry read by the shared timetable lane allocator."""

    def __init__(self, key, session):
        self.id = key
        self.name = ""
        self.start_period = session.start_period
        self.end_period = session.end_period


class PlannerGrid(QScrollArea):
    def __init__(self):
        super().__init__()
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setWidgetResizable(True)
        self.setMinimumSize(0, 100)
        self.setViewportMargins(0, _HEADER, 0, 0)
        self.smooth_scroll = SmoothScroll(self, step_per_line=24, step_bounds=(64, 84))
        self.setCornerWidget(QWidget())
        self.canvas = _GridCanvas(self)
        self.setWidget(self.canvas)
        self.header = _GridHeader(self)
        self.canvas.columns_changed.connect(self._place_header)
        self.horizontalScrollBar().valueChanged.connect(self.header.update)
        self.viewport().installEventFilter(self)
        self._place_header()

    def _place_header(self):
        rect = self.viewport().geometry()
        self.header.setGeometry(rect.x(), rect.y() - _HEADER, rect.width(), _HEADER)
        self.header.update()

    def eventFilter(self, watched, event):
        if watched == self.viewport() and event.type() == QEvent.Type.Resize and hasattr(self, "header"):
            self._place_header()
        return super().eventFilter(watched, event)

    def wheelEvent(self, event):
        self.smooth_scroll.wheel(event)

    def scroll_to_preview(self):
        self.smooth_scroll.cancel()
        if self.canvas._preview_rects:
            _, box = self.canvas._preview_rects[0]
            self.ensureVisible(round(box.center().x()), round(box.top()), 32, 34)
