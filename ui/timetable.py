"""A scrollable week calendar with a frozen date header and period axis."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from html import escape
from math import ceil, floor

from PySide6.QtCore import QEvent, QPointF, QRect, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import (
    QColor, QFont, QFontMetricsF, QPainter, QPainterPath, QPen, QTextLayout, QTextOption,
)
from PySide6.QtWidgets import QAbstractScrollArea, QFrame, QPushButton, QToolTip, QWidget

from i18n import tr
from models import Course, Semester
from ui.theme import colors, course_colors, course_ink


AXIS_WIDTH = 76
HEADER_HEIGHT = 60
BASE_HEIGHT = 42
LUNCH_ROW_HEIGHT = 17
CARD_MARGIN = 3
GRID_RULE = 1
CARD_RADIUS = 8
STRIPE_WIDTH = 4
CARD_PAD_X = 10
CARD_PAD_Y = 8
TEXT_GAP = 4
PIN_SPACE = 14
BADGE_HEIGHT = 16
LANE_WIDTH = 88


def _font(widget: QWidget, pixels: int, weight=QFont.Weight.Normal) -> QFont:
    font = QFont(widget.font())
    font.setPixelSize(pixels)
    font.setWeight(weight)
    return font


def _mix(first: str, second: str, amount: float) -> QColor:
    a, b = QColor(first), QColor(second)
    return QColor.fromRgbF(
        a.redF() * (1 - amount) + b.redF() * amount,
        a.greenF() * (1 - amount) + b.greenF() * amount,
        a.blueF() * (1 - amount) + b.blueF() * amount,
    )


def _wrapped(text: str, font: QFont, width: int, widget: QWidget) -> tuple[QTextLayout, int]:
    layout = QTextLayout(text.replace("\n", "\u2028"), font, widget)
    option = QTextOption()
    option.setWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
    layout.setTextOption(option)
    layout.setCacheEnabled(True)
    layout.beginLayout()
    y = 0.0
    while True:
        line = layout.createLine()
        if not line.isValid():
            break
        line.setLineWidth(max(1, width))
        line.setPosition(QPointF(0, y))
        y += line.height()
    layout.endLayout()
    return layout, ceil(y)


def _pin(painter: QPainter, x: float, y: float) -> None:
    path = QPainterPath(QPointF(x + 4.5, y + 10))
    path.cubicTo(x + 4, y + 9, x + 0.6, y + 5.8, x + 0.6, y + 3.8)
    path.cubicTo(x + 0.6, y - 1.1, x + 8.4, y - 1.1, x + 8.4, y + 3.8)
    path.cubicTo(x + 8.4, y + 5.8, x + 5, y + 9, x + 4.5, y + 10)
    painter.drawPath(path)
    painter.drawEllipse(QPointF(x + 4.5, y + 3.8), 1.15, 1.15)


def _date_span(part: str, first: int, last: int) -> str:
    if first == last:
        return tr(f"date.{part}", number=first)
    return tr(f"date.{part}_span", first=first, last=last)


def _tooltip(course: Course, active: bool) -> str:
    c = colors()
    ink = course_ink(course.color)
    kind = tr(f"item.kind.{course.kind}")
    if active:
        kind += " · " + tr("item.in_class" if course.kind == "course" else "item.in_progress")
    period = _date_span("period", course.start_period, course.end_period)
    week = _date_span("week", course.start_week, course.end_week)
    weekday = tr(f"weekday.{course.weekday}")
    parity = tr(f"item.parity.{course.parity}")
    unspecified = tr("item.unspecified")
    details = [
        (tr("item.time"), f"{weekday} · {period}"),
        (tr("item.weeks"), f"{week} · {parity}"),
        (tr("item.location"), course.location or unspecified),
    ]
    if course.kind == "course" or course.teacher:
        details.append((tr("item.teacher"), course.teacher or unspecified))
    if course.notes:
        details.append((tr("item.notes"), course.notes))
    lines = []
    for label, value in details:
        safe = escape(value).replace("\n", "<br>")
        lines.append(f"<tr><td valign='top' style='color:{c['muted']}'>{escape(label)}&nbsp;</td><td>{safe}</td></tr>")
    name = escape(course.name).replace("\n", "<br>")
    return (
        f"<div style='color:{c['text']}'><span style='color:{ink}'>{escape(kind)}</span>"
        f"<br><b style='font-size:11pt'>{name}</b>"
        f"<table cellspacing='2' cellpadding='0'>{''.join(lines)}</table></div>"
    )


class _CourseCard(QPushButton):
    def __init__(self, course: Course, parent: QWidget):
        super().__init__(parent)
        self.course = course
        self.active = False
        self._text_key = None
        self._title = None
        self._place = None
        self._title_height = self._place_height = 0
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setToolTipDuration(20000)
        self.retranslate()

    def retranslate(self):
        course = self.course
        tag = course.parity if course.kind == "course" else course.kind
        self._tag = tr(f"item.badge.{tag}") if tag != "all" else ""
        period = _date_span("period", course.start_period, course.end_period)
        separator = tr("timetable.accessible_separator")
        self.setAccessibleName(separator.join((course.name, tr(f"weekday.full.{course.weekday}"), period)))
        details = (self._tag, course.location, course.teacher, course.notes)
        self.setAccessibleDescription(separator.join(value for value in details if value))
        self.setToolTip(_tooltip(course, self.active))
        self.update()

    def set_active(self, active: bool):
        if self.active != active:
            self.active = active
            self.setToolTip(_tooltip(self.course, active))
            self.update()

    def _prepare_text(self, width: int):
        font_key = self.font().key()
        key = (width, font_key, self.logicalDpiY())
        if self._text_key == key:
            return
        self._text_key = key
        has_note = bool(self.course.notes) or self.course.kind == "note"
        inner_width = width - 2 * CARD_PAD_X
        title_width = inner_width - (8 if has_note else 0)
        self._title, self._title_height = _wrapped(
            self.course.name, _font(self, 13, QFont.Weight.Bold), title_width, self,
        )
        self._place = None
        self._place_height = 0
        if self.course.location:
            place = self.course.location
            place_font = QFont(self.font())
            # QFont.setPixelSize only accepts integers. Resolve the fractional size
            # in logical pixels on the same paint device that measures the lines.
            place_font.setPointSizeF(11.5 * 72 / self.logicalDpiY())
            place_font.setWeight(QFont.Weight.Normal)
            place_width = inner_width - PIN_SPACE
            # A campus and building read naturally on separate lines when the full
            # place will not fit. Other locations keep their user-entered spacing.
            if "校区 " in place and QFontMetricsF(place_font, self).horizontalAdvance(place) > place_width:
                place = place.replace("校区 ", "校区\n", 1)
            self._place, self._place_height = _wrapped(place, place_font, place_width, self)

    def required_height(self, width: int) -> int:
        self._prepare_text(width)
        content = self._title_height + (TEXT_GAP + self._place_height if self._place else 0)
        footer = TEXT_GAP + BADGE_HEIGHT if self.active or self._tag else 0
        return 2 * CARD_PAD_Y + content + footer

    def event(self, event):
        if event.type() == QEvent.Type.ToolTip:
            QToolTip.showText(event.globalPos(), _tooltip(self.course, self.active), self, self.rect(), 20000)
            return True
        return super().event(event)

    def paintEvent(self, event):
        self._prepare_text(self.width())
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        c = colors()
        bg, accent = course_colors(self.course.color)
        ink = QColor(course_ink(self.course.color))
        box = QRectF(self.rect())
        outline = QPainterPath()
        outline.addRoundedRect(box, CARD_RADIUS, CARD_RADIUS)
        rim = QColor(accent) if self.active or self.hasFocus() else _mix(bg, accent, 0.36 if self.underMouse() else 0.16)
        border = 2 if self.active else 1
        interior = QPainterPath()
        interior.addRoundedRect(box.adjusted(border, border, -border, -border),
                                CARD_RADIUS - border, CARD_RADIUS - border)
        # Split the same outer silhouette at x=4. Its left edge receives one
        # antialiasing pass; only the body side contains the inset border.
        p.save()
        p.setClipRect(QRectF(0, 0, STRIPE_WIDTH, box.height()))
        p.fillPath(outline, QColor(accent))
        p.setClipRect(box.adjusted(STRIPE_WIDTH, 0, 0, 0))
        p.fillPath(outline, rim)
        p.fillPath(interior, QColor(bg))
        p.restore()
        p.setPen(QColor(c["text"]))
        self._title.draw(p, QPointF(CARD_PAD_X, CARD_PAD_Y))
        if self._place:
            place_color = _mix(ink.name(), c["muted"], 0.35)
            place_color.setAlphaF(0.85)
            y = CARD_PAD_Y + self._title_height + TEXT_GAP
            p.setPen(QPen(place_color, 1.1))
            p.setBrush(Qt.BrushStyle.NoBrush)
            _pin(p, CARD_PAD_X, y + 2.5)
            self._place.draw(p, QPointF(CARD_PAD_X + PIN_SPACE, y))
        if self.course.notes or self.course.kind == "note":
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(accent))
            p.drawEllipse(QPointF(self.width() - CARD_PAD_X, CARD_PAD_Y + 4), 2, 2)
        footer_y = self.height() - CARD_PAD_Y - BADGE_HEIGHT
        if self.active:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(accent))
            p.drawEllipse(QPointF(CARD_PAD_X + 2.5, footer_y + BADGE_HEIGHT / 2), 2.5, 2.5)
            p.setPen(ink)
            p.setFont(_font(self, 10, QFont.Weight.DemiBold))
            status = tr("item.in_class" if self.course.kind == "course" else "item.in_progress")
            status_width = self.width() - 2 * CARD_PAD_X - 10
            status = p.fontMetrics().elidedText(status, Qt.TextElideMode.ElideRight, status_width)
            p.drawText(QRect(CARD_PAD_X + 10, footer_y, status_width, BADGE_HEIGHT),
                       Qt.AlignmentFlag.AlignVCenter, status)
        elif self._tag:
            p.setFont(_font(self, 10))
            caption = p.fontMetrics().elidedText(self._tag, Qt.TextElideMode.ElideRight, self.width() - 2 * CARD_PAD_X - 14)
            w = p.fontMetrics().horizontalAdvance(caption) + 14
            tag = QRectF(CARD_PAD_X + 0.5, footer_y + 0.5, w - 1, BADGE_HEIGHT - 1)
            badge_border = QColor(accent)
            badge_border.setAlphaF(0.23)
            p.setPen(QPen(badge_border, 1))
            p.setBrush(QColor(255, 255, 255, 191))
            p.drawRoundedRect(tag, tag.height() / 2, tag.height() / 2)
            p.setPen(ink)
            p.drawText(tag, Qt.AlignmentFlag.AlignCenter, caption)
        p.end()


def _lanes(courses: list[Course]) -> dict[str, tuple[int, int]]:
    """Pack each connected group separately so unrelated hours keep full width."""
    placements = {}
    group = []
    lane_ends = []
    for course in sorted(courses, key=lambda item: (item.start_period, -item.end_period, item.name, item.id)):
        if lane_ends and course.start_period > max(lane_ends):
            placements.update({key: (lane, len(lane_ends)) for key, lane in group})
            group.clear()
            lane_ends.clear()
        lane = next((i for i, end in enumerate(lane_ends) if end < course.start_period), len(lane_ends))
        if lane == len(lane_ends):
            lane_ends.append(course.end_period)
        else:
            lane_ends[lane] = course.end_period
        group.append((course.id, lane))
    placements.update({key: (lane, len(lane_ends)) for key, lane in group})
    return placements


class _FrozenBand(QWidget):
    def __init__(self, table: Timetable, area: str):
        super().__init__(table)
        self.table = table
        self.area = area
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)

    def paintEvent(self, event):
        self.table.paint_band(self, self.area)

    def wheelEvent(self, event):
        # The same scroll gesture works over the time axis or a date header.
        self.table.wheelEvent(event)


class _TimeIndicator(QWidget):
    """A narrow overlay above course cards. Pointer events pass through to the grid."""

    def __init__(self, parent):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._y = 3.0
        self.hide()

    def place(self, left, width, y):
        top = floor(y) - 3
        self._y = y - top
        self.setGeometry(left, top, width, 7)
        self.show()
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        blue = QColor(colors()["accent"])
        p.setPen(QPen(blue, 1.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap))
        p.drawLine(QPointF(3, self._y), QPointF(self.width(), self._y))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(blue)
        p.drawEllipse(QPointF(3, self._y), 3, 3)
        p.end()


def _minute_of_day(clock: str) -> int:
    hours, minutes = clock.split(":")
    return int(hours) * 60 + int(minutes)


class Timetable(QAbstractScrollArea):
    courseClicked = Signal(str)
    cellClicked = Signal(int, int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.semester: Semester | None = None
        self.week = 1
        self.lunch_collapsed = False
        self._cards: dict[str, _CourseCard] = {}
        self._lanes: dict[str, tuple[int, int]] = {}
        self._card_rects: dict[str, QRect] = {}
        self._day_edges = [0] * 8
        self._row_tops: list[int] = []
        self._row_heights: list[int] = []
        self._period_minutes: list[tuple[int, int]] = []
        self._occupied_cells: set[tuple[int, int]] = set()
        self._clock_minute = 0.0
        self._lunch_top = self._lunch_height = self._total_height = 0
        self._today_col = -1
        self._hover_cell = None
        self._pressed_cell = None
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setViewportMargins(AXIS_WIDTH, HEADER_HEIGHT, 0, 0)
        self.viewport().setMouseTracking(True)
        self.viewport().setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)
        self._indicator = _TimeIndicator(self.viewport())
        self._dates = _FrozenBand(self, "dates")
        self._axis = _FrozenBand(self, "axis")
        self._corner = _FrozenBand(self, "corner")
        self.verticalScrollBar().setSingleStep(BASE_HEIGHT)
        self.horizontalScrollBar().setSingleStep(40)
        self._timer = QTimer(self)
        self._timer.timeout.connect(self.refresh_clock)
        self._timer.start(15000)
        self._refresh_geometry()
        self.retranslate()

    def retranslate(self):
        self.setAccessibleName(tr("timetable.accessible"))
        for card in self._cards.values():
            card.retranslate()
        QToolTip.hideText()
        self.viewport().update()
        self._dates.update()
        self._axis.update()
        self._corner.update()

    def set_schedule(self, semester: Semester, week: int, lunch_collapsed: bool):
        for button in self._cards.values():
            button.hide()
            button.deleteLater()
        self.semester, self.week, self.lunch_collapsed = semester, week, lunch_collapsed
        self._period_minutes = [
            (_minute_of_day(p.start), _minute_of_day(p.end)) for p in semester.periods
        ]
        self._cards.clear()
        self._lanes.clear()
        visible = [course for course in semester.courses if course.occurs(week)]
        self._occupied_cells = {
            (course.weekday, period) for course in visible
            for period in range(course.start_period, course.end_period + 1)
        }
        for day in range(1, 8):
            self._lanes.update(_lanes([c for c in visible if c.weekday == day]))
        for course in visible:
            button = _CourseCard(course, self.viewport())
            button.clicked.connect(lambda checked=False, key=course.id: self.courseClicked.emit(key))
            button.installEventFilter(self)
            self._cards[course.id] = button
            button.show()
        self._indicator.raise_()
        self._hover_cell = self._pressed_cell = None
        self.refresh_clock()
        self._refresh_geometry()

    def refresh_clock(self):
        if self.semester is None:
            return
        now = datetime.now()
        day_index = (now.date() - self.semester.week_start(self.week)).days
        self._today_col = day_index if 0 <= day_index <= 6 else -1
        self._clock_minute = now.hour * 60 + now.minute + now.second / 60
        now_time = now.strftime("%H:%M")
        changed = False
        for button in self._cards.values():
            c = button.course
            active = c.weekday == self._today_col + 1 and any(
                period.start <= now_time < period.end
                for period in self.semester.periods[c.start_period - 1:c.end_period]
            )
            changed = changed or active != button.active
            button.set_active(active)
        if changed:
            self._refresh_geometry()
        else:
            self._position_indicator()
        self.viewport().update()
        self._dates.update()

    def _refresh_geometry(self):
        vp = self.viewport().geometry()
        self._dates.setGeometry(vp.x(), 0, vp.width(), vp.y())
        self._axis.setGeometry(0, vp.y(), vp.x(), vp.height())
        self._corner.setGeometry(0, 0, vp.x(), vp.y())
        if self.semester is None:
            return
        min_cols = [LANE_WIDTH] * 7
        for key, card in self._cards.items():
            day = card.course.weekday - 1
            min_cols[day] = max(min_cols[day], self._lanes[key][1] * LANE_WIDTH)
        extra = max(0, vp.width() - sum(min_cols))
        self._day_edges = [0]
        for i, width in enumerate(min_cols):
            width += (i + 1) * extra // 7 - i * extra // 7
            self._day_edges.append(self._day_edges[-1] + width)

        sem = self.semester
        self._lunch_height = 0 if self.lunch_collapsed else sem.lunch_rows * LUNCH_ROW_HEIGHT
        heights = [BASE_HEIGHT] * len(sem.periods)
        positions = {}
        for key, card in sorted(self._cards.items(), key=lambda pair: pair[1].course.end_period - pair[1].course.start_period):
            c = card.course
            lane, lane_count = self._lanes[key]
            left = self._day_edges[c.weekday - 1]
            # Each day owns its right-hand separator. Split only the area between
            # the rules into lanes so side-by-side cards share an even gutter.
            day_interior = self._day_edges[c.weekday] - left - GRID_RULE
            lane_left = left + lane * day_interior // lane_count
            lane_right = left + (lane + 1) * day_interior // lane_count
            x = lane_left + CARD_MARGIN
            width = lane_right - lane_left - 2 * CARD_MARGIN
            positions[key] = (x, width)
            start, end = c.start_period - 1, c.end_period
            # A merged block covers the lines between its periods. The final
            # period's bottom rule stays outside the block, just like a day rule.
            available = sum(heights[start:end]) - GRID_RULE
            if c.start_period <= sem.lunch_after < c.end_period:
                available += self._lunch_height
            missing = max(0, card.required_height(width) + 2 * CARD_MARGIN - available)
            span = end - start
            for j in range(span):
                heights[start + j] += (j + 1) * missing // span - j * missing // span

        remaining = max(0, vp.height() - sum(heights) - self._lunch_height)
        for i in range(len(heights)):
            heights[i] += (i + 1) * remaining // len(heights) - i * remaining // len(heights)
        self._row_heights = heights
        self._row_tops = []
        y = 0
        for i, height in enumerate(heights):
            if i == sem.lunch_after:
                self._lunch_top = y
                y += self._lunch_height
            self._row_tops.append(y)
            y += height
        if sem.lunch_after == len(heights):
            self._lunch_top = y
            y += self._lunch_height
        self._total_height = y
        rects = {}
        for key, (x, width) in positions.items():
            c = self._cards[key].course
            top = self._row_tops[c.start_period - 1] + CARD_MARGIN
            bottom = self._row_tops[c.end_period - 1] + heights[c.end_period - 1] - GRID_RULE - CARD_MARGIN
            rects[key] = QRect(x, top, width, bottom - top)
        self._card_rects = rects
        self.horizontalScrollBar().setPageStep(vp.width())
        self.horizontalScrollBar().setRange(0, max(0, self._day_edges[-1] - vp.width()))
        self.verticalScrollBar().setPageStep(vp.height())
        self.verticalScrollBar().setRange(0, max(0, y - vp.height()))
        self._position_cards()

    def _time_y(self, minute: float) -> float | None:
        """Interpolate against measured rows; a break without a row sits on its boundary."""
        previous_end = None
        previous_bottom = 0
        for (start, end), top, height in zip(self._period_minutes, self._row_tops, self._row_heights):
            if minute < start:
                if previous_end is None:
                    return None
                fraction = (minute - previous_end) / (start - previous_end)
                return previous_bottom + (top - previous_bottom) * fraction
            if minute < end:
                return top + height * (minute - start) / (end - start)
            previous_end, previous_bottom = end, top + height
        return None

    def _position_indicator(self):
        y = self._time_y(self._clock_minute) if self._today_col >= 0 else None
        if y is None:
            self._indicator.hide()
            return
        left = self._day_edges[self._today_col]
        width = self._day_edges[self._today_col + 1] - left
        self._indicator.place(left - self.horizontalScrollBar().value(), width,
                              y - self.verticalScrollBar().value())

    def _position_cards(self):
        x, y = self.horizontalScrollBar().value(), self.verticalScrollBar().value()
        for key, rect in self._card_rects.items():
            self._cards[key].setGeometry(rect.translated(-x, -y))
        self._position_indicator()
        self._dates.update()
        self._axis.update()
        self._corner.update()
        self.viewport().update()

    def eventFilter(self, watched, event):
        if isinstance(watched, _CourseCard) and event.type() == QEvent.Type.Enter and self._hover_cell:
            self._hover_cell = None
            self.viewport().update()
        if isinstance(watched, _CourseCard) and event.type() == QEvent.Type.FocusIn and event.reason() in (
            Qt.FocusReason.TabFocusReason, Qt.FocusReason.BacktabFocusReason,
        ):
            rect = self._card_rects.get(watched.course.id)
            if rect is not None:
                axes = (
                    (self.horizontalScrollBar(), rect.left(), rect.width(), self.viewport().width()),
                    (self.verticalScrollBar(), rect.top(), rect.height(), self.viewport().height()),
                )
                for bar, start, extent, visible in axes:
                    if start < bar.value() or extent > visible:
                        bar.setValue(start)
                    elif start + extent > bar.value() + visible:
                        bar.setValue(start + extent - visible)
        return super().eventFilter(watched, event)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "_corner"):
            self._refresh_geometry()

    def scrollContentsBy(self, dx, dy):
        if hasattr(self, "_corner"):
            self._hover_cell = None
            self._position_cards()

    def changeEvent(self, event):
        super().changeEvent(event)
        if hasattr(self, "_corner") and event.type() in (
            QEvent.Type.FontChange, QEvent.Type.StyleChange, QEvent.Type.PaletteChange,
            QEvent.Type.ApplicationPaletteChange, QEvent.Type.ThemeChange,
        ):
            self._refresh_geometry()
            for card in self._cards.values():
                card.update()

    def _cell_at(self, point):
        x = point.x() + self.horizontalScrollBar().value()
        y = point.y() + self.verticalScrollBar().value()
        column = next((i for i in range(7) if self._day_edges[i] <= x < self._day_edges[i + 1]), None)
        row = next((i for i, top in enumerate(self._row_tops) if top <= y < top + self._row_heights[i]), None)
        if column is None or row is None:
            return None
        return column + 1, row + 1

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._pressed_cell = self._cell_at(event.position())
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        cell = self._cell_at(event.position())
        if event.button() == Qt.MouseButton.LeftButton and cell and cell == self._pressed_cell:
            self._pressed_cell = None
            self.cellClicked.emit(*cell)
            event.accept()
            return
        self._pressed_cell = None
        super().mouseReleaseEvent(event)

    def mouseMoveEvent(self, event):
        cell = self._cell_at(event.position())
        if cell in self._occupied_cells:
            cell = None
        if cell != self._hover_cell:
            self._hover_cell = cell
            self.viewport().update()
        super().mouseMoveEvent(event)

    def viewportEvent(self, event):
        if event.type() == QEvent.Type.Leave and hasattr(self, "_hover_cell"):
            self._hover_cell = None
            self.viewport().update()
        return super().viewportEvent(event)

    def paintEvent(self, event):
        p = QPainter(self.viewport())
        c = colors()
        p.fillRect(self.viewport().rect(), QColor(c["surface"]))
        if self.semester is None:
            p.end()
            return
        p.translate(-self.horizontalScrollBar().value(), -self.verticalScrollBar().value())
        if self._today_col >= 0:
            x = self._day_edges[self._today_col]
            w = self._day_edges[self._today_col + 1] - x
            p.fillRect(QRect(x, 0, w, self._total_height), QColor(c["today"]))
        if self._hover_cell:
            day, row = self._hover_cell
            r = QRect(self._day_edges[day - 1], self._row_tops[row - 1],
                      self._day_edges[day] - self._day_edges[day - 1], self._row_heights[row - 1])
            background = c["today_hover"] if day == self._today_col + 1 else c["today"]
            p.fillRect(r, QColor(background))
            p.setPen(QPen(QColor(c["hint"]), 1))
            center = r.center()
            p.drawLine(center.x() - 4, center.y(), center.x() + 4, center.y())
            p.drawLine(center.x(), center.y() - 4, center.x(), center.y() + 4)
        # Fill rectangles on the same logical boundaries used for card layout.
        # A stroked line would straddle that boundary at fractional display scale.
        rule = QColor(c["line"])
        for right in self._day_edges[1:]:
            p.fillRect(right - GRID_RULE, 0, GRID_RULE, self._total_height, rule)
        for top, height in zip(self._row_tops, self._row_heights):
            p.fillRect(0, top + height - GRID_RULE, self._day_edges[-1], GRID_RULE, rule)
        if self._lunch_height:
            self._paint_lunch(p, c)
        p.end()

    def _paint_lunch(self, p: QPainter, c: dict):
        width, y, h = self._day_edges[-1], self._lunch_top, self._lunch_height
        band = QRect(0, y, width, h)
        p.fillRect(band, QColor(c["header"]))
        p.setPen(QPen(QColor(c["line"]), 1, Qt.PenStyle.DotLine))
        for offset in range(LUNCH_ROW_HEIGHT, h, LUNCH_ROW_HEIGHT):
            p.drawLine(0, y + offset, width, y + offset)
        divider = QColor(c["divider"])
        p.fillRect(0, y - GRID_RULE, width, GRID_RULE, divider)
        p.fillRect(0, y + h - GRID_RULE, width, GRID_RULE, divider)
        after = self.semester.lunch_after
        label = tr("timetable.lunch_break")
        if 0 < after < len(self.semester.periods):
            label += f"   {self.semester.periods[after - 1].end} – {self.semester.periods[after].start}"
        p.setFont(_font(self, 11))
        w = p.fontMetrics().horizontalAdvance(label) + 18
        # Keep the interval readable even when horizontal scrolling is needed.
        cx = self.horizontalScrollBar().value() + self.viewport().width() // 2
        label_box = QRect(cx - w // 2, y + 1, w, max(1, h - 2))
        p.fillRect(label_box, QColor(c["header"]))
        p.setPen(QColor(c["muted"]))
        p.drawText(label_box, Qt.AlignmentFlag.AlignCenter, label)

    def paint_band(self, widget: QWidget, area: str):
        p = QPainter(widget)
        c = colors()
        p.fillRect(widget.rect(), QColor(c["surface"] if area == "axis" else c["header"]))
        if area == "corner":
            p.setFont(_font(self, 12, QFont.Weight.Medium))
            p.setPen(QColor(c["muted"]))
            p.drawText(widget.rect(), Qt.AlignmentFlag.AlignCenter, tr("timetable.period"))
        elif self.semester is not None:
            if area == "dates":
                self._paint_dates(p, c)
            else:
                self._paint_axis(p, c)
        if area in ("corner", "axis"):
            p.fillRect(widget.width() - GRID_RULE, 0, GRID_RULE, widget.height(), QColor(c["line"]))
        if area in ("corner", "dates"):
            p.fillRect(0, widget.height() - GRID_RULE, widget.width(), GRID_RULE, QColor(c["divider"]))
        p.end()

    def _paint_dates(self, p: QPainter, c: dict):
        p.save()
        p.translate(-self.horizontalScrollBar().value(), 0)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        first: date = self.semester.week_start(self.week)
        for i in range(7):
            left = self._day_edges[i]
            w = self._day_edges[i + 1] - left
            center = left + w // 2
            today = i == self._today_col
            label_color = c["accent"] if today else c["muted"] if i > 4 else c["text"]
            p.setPen(QColor(label_color))
            p.setFont(_font(self, 12 if today else 13, QFont.Weight.DemiBold))
            name = tr(f"weekday.{i + 1}")
            day_name = tr("timetable.today", weekday=name) if today else name
            p.drawText(QRect(left, 5, w, 22), Qt.AlignmentFlag.AlignCenter, day_name)
            day = first + timedelta(days=i)
            date_text = tr("date.short", month=day.month, day=day.day)
            p.setFont(_font(self, 12, QFont.Weight.DemiBold if today else QFont.Weight.Normal))
            date_box = QRectF(left, 29, w, 22)
            if today:
                pill_width = p.fontMetrics().horizontalAdvance(date_text) + 18
                date_box = QRectF(center - pill_width / 2, 29, pill_width, 22)
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(c["accent"]))
                p.drawRoundedRect(date_box, 11, 11)
            p.setPen(QColor(c["surface"] if today else c["muted"]))
            p.drawText(date_box, Qt.AlignmentFlag.AlignCenter, date_text)
        p.restore()

    def _paint_axis(self, p: QPainter, c: dict):
        p.save()
        p.translate(0, -self.verticalScrollBar().value())
        for i, (top, h) in enumerate(zip(self._row_tops, self._row_heights)):
            mid = top + h // 2
            p.setPen(QColor(c["muted"]))
            p.setFont(_font(self, 14, QFont.Weight.DemiBold))
            p.drawText(QRect(0, mid - 19, AXIS_WIDTH - 1, 21), Qt.AlignmentFlag.AlignCenter, f"{i + 1:02}")
            period = self.semester.periods[i]
            p.setFont(_font(self, 10))
            p.setPen(QColor(c["muted"]))
            p.drawText(QRect(0, mid + 1, AXIS_WIDTH - 1, 16),
                       Qt.AlignmentFlag.AlignCenter, f"{period.start}–{period.end}")
            p.fillRect(0, top + h - GRID_RULE, AXIS_WIDTH, GRID_RULE, QColor(c["line"]))
        if self._lunch_height:
            box = QRect(0, self._lunch_top, AXIS_WIDTH, self._lunch_height)
            p.fillRect(box, QColor(c["header"]))
            p.setFont(_font(self, 11, QFont.Weight.Medium))
            p.setPen(QColor(c["muted"]))
            p.drawText(box, Qt.AlignmentFlag.AlignCenter, tr("timetable.lunch"))
            p.fillRect(0, box.y() - GRID_RULE, AXIS_WIDTH, GRID_RULE, QColor(c["divider"]))
            p.fillRect(0, box.y() + box.height() - GRID_RULE, AXIS_WIDTH, GRID_RULE, QColor(c["divider"]))
        p.restore()
