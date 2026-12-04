"""A scrollable week calendar with a frozen date header and period axis."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from html import escape
from math import ceil

from PySide6.QtCore import QEasingCurve, QEvent, QPoint, QPointF, QRect, QRectF, Qt, QTimer, QVariantAnimation, Signal
from PySide6.QtGui import (
    QColor, QContextMenuEvent, QFont, QFontMetricsF, QPainter, QPainterPath, QPen, QTextLayout, QTextOption,
)
from PySide6.QtWidgets import QApplication, QAbstractScrollArea, QFrame, QPushButton, QToolTip, QWidget

from i18n import tr
from models import Course, Semester
from ui.theme import colors, course_colors, course_ink


AXIS_WIDTH = 76
HEADER_HEIGHT = 60
BASE_HEIGHT = 42
LUNCH_ROW_HEIGHT = 17
COLLAPSED_LUNCH_HEIGHT = 22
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
TIME_GUIDE_OPACITY = 0.20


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


def _note_mark(painter: QPainter, x: float, y: float, color: QColor) -> None:
    page = QPainterPath(QPointF(x, y))
    page.lineTo(x + 5.5, y)
    page.lineTo(x + 9, y + 3.5)
    page.lineTo(x + 9, y + 10)
    page.lineTo(x, y + 10)
    page.closeSubpath()
    wash = QColor(color)
    wash.setAlphaF(0.12)
    painter.setPen(QPen(color, 1.1, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    painter.setBrush(wash)
    painter.drawPath(page)
    painter.drawLine(QPointF(x + 5.5, y), QPointF(x + 5.5, y + 3.5))
    painter.drawLine(QPointF(x + 5.5, y + 3.5), QPointF(x + 9, y + 3.5))
    painter.drawLine(QPointF(x + 2.2, y + 6.6), QPointF(x + 6.8, y + 6.6))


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
    def __init__(self, course: Course, parent: QWidget, outside_week=False):
        super().__init__(parent)
        self.course = course
        self.outside_week = outside_week
        self.active = False
        self.flash_strength = 0.0
        self.picked_up = False
        self._summary = course.teacher.strip() or next(
            (line.strip() for line in course.notes.splitlines() if line.strip()), "",
        )
        self._text_key = None
        self._title = None
        self._place = None
        self._title_height = self._place_height = 0
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, outside_week)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus if outside_week else Qt.FocusPolicy.StrongFocus)
        self.setToolTipDuration(20000)
        self.pressed.connect(self.update)
        self.released.connect(self.update)
        self.retranslate()

    def retranslate(self):
        course = self.course
        tag = course.parity if course.kind == "course" else course.kind
        self._tag = tr(f"item.badge.{tag}") if tag != "all" else ""
        if self.outside_week:
            self._outside_week_detail = self._tag or _date_span("compact_week", course.start_week, course.end_week)
            self._tag = f"{tr('timetable.outside_week')} · {self._outside_week_detail}"
        period = _date_span("period", course.start_period, course.end_period)
        separator = tr("timetable.accessible_separator")
        self.setAccessibleName(separator.join((course.name, tr(f"weekday.full.{course.weekday}"), period)))
        details = (self._tag, course.location, course.teacher, course.notes)
        self.setAccessibleDescription(separator.join(value for value in details if value))
        self.apply_theme()

    def apply_theme(self):
        self.setToolTip(_tooltip(self.course, self.active))
        self.update()

    def set_read_only(self, enabled):
        if enabled:
            self.setDown(False)
            self.clearFocus()
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus if enabled else Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.ArrowCursor if enabled else Qt.CursorShape.PointingHandCursor)

    def set_active(self, active: bool):
        if self.active != active:
            self.active = active
            self.setToolTip(_tooltip(self.course, active))
            self.update()

    @property
    def flashing(self):
        return self.flash_strength > 0

    def set_flash_strength(self, strength):
        self.flash_strength = strength
        self.update()

    def set_picked_up(self, picked_up):
        self.picked_up = picked_up
        self.update()

    def _prepare_text(self, width: int):
        font_key = self.font().key()
        key = (width, font_key, self.logicalDpiY())
        if self._text_key == key:
            return
        self._text_key = key
        has_note = bool(self.course.notes) or self.course.kind == "note"
        inner_width = width - 2 * CARD_PAD_X
        title_width = inner_width - (14 if has_note else 0)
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
        if event.type() in (QEvent.Type.Enter, QEvent.Type.Leave):
            self.update()
        return super().event(event)

    def paintEvent(self, event):
        self._prepare_text(self.width())
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if self.picked_up:
            p.setOpacity(0.45)
        c = colors()
        bg, accent = course_colors(self.course.color)
        ink = QColor(course_ink(self.course.color))
        box = QRectF(self.rect())
        outline = QPainterPath()
        outline.addRoundedRect(box, CARD_RADIUS, CARD_RADIUS)
        if self.outside_week:
            fill = QColor(bg)
            fill.setAlphaF(0.52)
            edge = _mix(c["muted"], accent, 0.38)
            edge.setAlphaF(0.68)
            p.setPen(QPen(edge, 1, Qt.PenStyle.DashLine))
            p.setBrush(fill)
            p.drawRoundedRect(box.adjusted(0.5, 0.5, -0.5, -0.5), CARD_RADIUS, CARD_RADIUS)
            ink = QColor(c["muted"])
        else:
            self._paint_background(p, c, box, outline, bg, accent)
        p.setPen(QColor(c["muted"] if self.outside_week else c["text"]))
        self._title.draw(p, QPointF(CARD_PAD_X, CARD_PAD_Y))
        secondary_ink = _mix(ink.name(), c["muted"], 0.35)
        y = CARD_PAD_Y + self._title_height + TEXT_GAP
        if self._place:
            p.setPen(QPen(secondary_ink, 1.1))
            p.setBrush(Qt.BrushStyle.NoBrush)
            _pin(p, CARD_PAD_X, y + 2.5)
            self._place.draw(p, QPointF(CARD_PAD_X + PIN_SPACE, y))
            y += self._place_height + TEXT_GAP
        if self.course.notes or self.course.kind == "note":
            _note_mark(p, self.width() - CARD_PAD_X - 9, CARD_PAD_Y + 2, ink)
        footer_y = self.height() - CARD_PAD_Y - BADGE_HEIGHT
        content_bottom = footer_y - TEXT_GAP if self.active or self._tag else self.height() - CARD_PAD_Y
        if self._summary:
            p.setFont(_font(self, 11))
            metrics = p.fontMetrics()
            if y + metrics.height() <= content_bottom:
                width = self.width() - 2 * CARD_PAD_X
                summary = metrics.elidedText(self._summary, Qt.TextElideMode.ElideRight, width)
                p.setPen(secondary_ink)
                p.drawText(QRect(CARD_PAD_X, y, width, metrics.height()),
                           Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, summary)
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
            metrics = p.fontMetrics()
            available = self.width() - 2 * CARD_PAD_X - 14
            caption = self._tag
            if self.outside_week and metrics.horizontalAdvance(caption) > available:
                caption = self._outside_week_detail
            caption = metrics.elidedText(caption, Qt.TextElideMode.ElideRight, available)
            w = metrics.horizontalAdvance(caption) + 14
            tag = QRectF(CARD_PAD_X + 0.5, footer_y + 0.5, w - 1, BADGE_HEIGHT - 1)
            badge_border = QColor(accent)
            badge_border.setAlphaF(0.23)
            p.setPen(QPen(badge_border, 1))
            badge_fill = QColor(c["surface"])
            badge_fill.setAlphaF(0.75 if not self.outside_week else 0.48)
            p.setBrush(badge_fill)
            p.drawRoundedRect(tag, tag.height() / 2, tag.height() / 2)
            p.setPen(ink)
            p.drawText(tag, Qt.AlignmentFlag.AlignCenter, caption)
        p.end()

    def _paint_background(self, p, palette, box, outline, background, accent):
        hovered = self.underMouse()
        pressed = self.isDown()
        strong = self.active or self.hasFocus() or pressed
        rim = QColor(accent) if strong else _mix(background, accent, 0.48 if hovered else 0.16)
        border = 2 if self.active or pressed else 1
        fill = _mix(background, accent, 0.13 if pressed else 0.07 if hovered else 0)
        if self.flashing:
            fill = _mix(fill.name(), palette["accent"], 0.14 * self.flash_strength)
        interior = QPainterPath()
        interior.addRoundedRect(box.adjusted(border, border, -border, -border),
                                CARD_RADIUS - border, CARD_RADIUS - border)
        # Split the same outer silhouette so the left stripe shares the outer rounding.
        p.save()
        p.setClipRect(QRectF(0, 0, STRIPE_WIDTH, box.height()))
        p.fillPath(outline, QColor(accent))
        p.setClipRect(box.adjusted(STRIPE_WIDTH, 0, 0, 0))
        p.fillPath(outline, rim)
        p.fillPath(interior, fill)
        p.restore()
        if self.flashing:
            highlight = QColor(palette["accent"])
            highlight.setAlphaF(0.85 * self.flash_strength)
            p.setPen(QPen(highlight, 2.5))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(box.adjusted(1.5, 1.5, -1.5, -1.5), CARD_RADIUS - 1, CARD_RADIUS - 1)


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


class _MovePreview(QWidget):
    def __init__(self, table: Timetable):
        super().__init__(table.viewport())
        self.table = table
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.name = ""
        self.conflicting = False
        self.hide()

    def set_details(self, name, conflicting):
        self.name = " ".join(name.splitlines())
        self.conflicting = conflicting
        self.update()

    def paintEvent(self, event):
        c = colors()
        if self.conflicting:
            background, edge = course_colors("coral_orange")
            ink = course_ink("coral_orange")
        else:
            background, edge, ink = c["accent_soft"], c["accent"], c["text"]
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        fill = QColor(background)
        fill.setAlphaF(0.93)
        p.setBrush(fill)
        p.setPen(QPen(QColor(edge), 2 if self.conflicting else 1.5, Qt.PenStyle.DashLine))
        p.drawRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), 7, 7)
        visible = self.rect().intersected(self.table.viewport().rect().translated(-self.pos())).adjusted(7, 2, -7, -2)
        if visible.isEmpty():
            return
        p.setPen(QColor(ink))
        p.setFont(_font(self, 12, QFont.Weight.DemiBold))
        name = p.fontMetrics().elidedText(self.name, Qt.TextElideMode.ElideRight, visible.width())
        if self.conflicting and visible.height() >= 30:
            line = visible.height() // 2
            p.drawText(visible.adjusted(0, 0, 0, -line), Qt.AlignmentFlag.AlignCenter, name)
            p.setFont(_font(self, 10, QFont.Weight.DemiBold))
            warning = p.fontMetrics().elidedText(tr("timetable.move_conflict"), Qt.TextElideMode.ElideRight,
                                                visible.width())
            p.drawText(visible.adjusted(0, line, 0, 0), Qt.AlignmentFlag.AlignCenter, warning)
        else:
            p.drawText(visible, Qt.AlignmentFlag.AlignCenter, name)


def _minute_of_day(clock: str) -> int:
    hours, minutes = clock.split(":")
    return int(hours) * 60 + int(minutes)


class Timetable(QAbstractScrollArea):
    courseClicked = Signal(str)
    cellClicked = Signal(int, int)
    cellRangeSelected = Signal(int, int, int)
    courseContextRequested = Signal(str, QPoint)
    cellContextRequested = Signal(int, int, QPoint)
    lunchExpandRequested = Signal()
    courseMoveRequested = Signal(str, int, int, int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.semester: Semester | None = None
        self.week = 1
        self.lunch_collapsed = False
        self.read_only = False
        self._cards: dict[str, _CourseCard] = {}
        self._lanes: dict[str, tuple[int, int]] = {}
        self._card_rects: dict[str, QRect] = {}
        self._day_edges = [0] * 8
        self._day_count = 7
        self._row_tops: list[int] = []
        self._row_heights: list[int] = []
        self._period_minutes: list[tuple[int, int]] = []
        self._occupied_cells: set[tuple[int, int]] = set()
        self._clock_minute = 0.0
        self._clock_text = ""
        self._indicator_y = None
        self._lunch_top = self._lunch_height = self._total_height = 0
        self._today_col = -1
        self._hover_cell = None
        self._lunch_hover = False
        self._pressed_cell = None
        self._lunch_pressed = False
        self._drag_range = None
        self._flashed_card_id = None
        self._background_opacity = 100
        self._move_card = self._move_origin = None
        self._move_offset = 0
        self._move_position = self._move_target = None
        self._move_timer = QTimer(self, interval=45)
        self._move_timer.timeout.connect(self._scroll_card_move)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setViewportMargins(AXIS_WIDTH, HEADER_HEIGHT, 0, 0)
        self.viewport().setMouseTracking(True)
        self.viewport().setAutoFillBackground(False)
        self.viewport().setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)
        self._move_preview = _MovePreview(self)
        self._dates = _FrozenBand(self, "dates")
        self._axis = _FrozenBand(self, "axis")
        self._lunch_handle = QPushButton(self._axis)
        self._lunch_handle.setCursor(Qt.CursorShape.PointingHandCursor)
        self._lunch_handle.clicked.connect(self.lunchExpandRequested)
        self._lunch_handle.installEventFilter(self)
        self._lunch_handle.hide()
        self._corner = _FrozenBand(self, "corner")
        self.verticalScrollBar().setSingleStep(BASE_HEIGHT)
        self.horizontalScrollBar().setSingleStep(40)
        self._timer = QTimer(self)
        self._timer.timeout.connect(self.refresh_clock)
        self._timer.start(15000)
        self._flash_animation = QVariantAnimation(self, startValue=1.0, endValue=0.0, duration=1450)
        self._flash_animation.setEasingCurve(QEasingCurve.Type.InOutSine)
        self._flash_animation.valueChanged.connect(self._update_flash)
        self._flash_animation.finished.connect(self._clear_flash)
        self._refresh_geometry()
        self.apply_theme()
        self.retranslate()

    def retranslate(self):
        self.setAccessibleName(tr("timetable.accessible"))
        self._lunch_handle.setAccessibleName(tr("main.expand_noon"))
        self._lunch_handle.setToolTip(self._lunch_tooltip())
        for card in self._cards.values():
            card.retranslate()
        QToolTip.hideText()
        self._update_painted_surfaces()

    def apply_theme(self):
        self._lunch_handle.setStyleSheet(
            "QPushButton { background: transparent; border: none; padding: 0; } "
            f"QPushButton:focus {{ border: 1px solid {colors()['accent']}; border-radius: 3px; }}"
        )
        for card in self._cards.values():
            card.apply_theme()
        QToolTip.hideText()
        self._update_painted_surfaces()

    def set_background_opacity(self, percent: int):
        percent = max(0, min(100, percent))
        if self._background_opacity == percent:
            return
        self._background_opacity = percent
        opaque = percent >= 100
        for widget in (self.viewport(), self._dates, self._axis, self._corner):
            widget.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent, opaque)
        # Let the central widget paint the background underneath the frozen
        # bands and the scroll tracks when the desktop canvas is translucent.
        self.setStyleSheet("" if opaque else
                           "QAbstractScrollArea, QScrollBar { background: transparent; }")
        self.viewport().setAutoFillBackground(False)
        self._update_painted_surfaces()

    def _canvas_fill(self, color, glass_tint=0.0):
        on_glass = self._background_opacity == 0 and glass_tint > 0
        paint = QColor(colors()["accent"] if on_glass else color)
        paint.setAlphaF(glass_tint if on_glass else self._background_opacity / 100)
        return paint

    def _update_painted_surfaces(self):
        self.viewport().update()
        self._dates.update()
        self._axis.update()
        self._corner.update()
        self._move_preview.update()

    def set_read_only(self, enabled):
        if enabled == self.read_only:
            return
        self.read_only = enabled
        self._clear_card_move()
        self._pressed_cell = self._drag_range = None
        self._lunch_pressed = False
        self._set_hover()
        for card in self._cards.values():
            if not card.outside_week:
                card.set_read_only(enabled)
        self._lunch_handle.setEnabled(not enabled)
        self._lunch_handle.setToolTip(self._lunch_tooltip())
        self._axis.update()
        self.viewport().update()

    def _activate_card(self, course_id):
        if not self.read_only:
            self.courseClicked.emit(course_id)

    def set_schedule(self, semester: Semester, week: int, lunch_collapsed: bool,
                     hide_empty_weekends=False, show_outside_week=False):
        self._clear_card_move()
        QToolTip.hideText()
        self._clear_flash()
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
        outside = [
            course for course in semester.courses if course.kind == "course" and not course.occurs(week)
        ] if show_outside_week else []
        outside_ids = {course.id for course in outside}
        displayed = visible + outside
        self._day_count = 5 if hide_empty_weekends and not any(c.weekday > 5 for c in displayed) else 7
        self._occupied_cells = {
            (course.weekday, period) for course in visible
            for period in range(course.start_period, course.end_period + 1)
        }
        for day in range(1, self._day_count + 1):
            self._lanes.update(_lanes([c for c in displayed if c.weekday == day]))
        for course in displayed:
            button = _CourseCard(course, self.viewport(), outside_week=course.id in outside_ids)
            if not button.outside_week:
                button.set_read_only(self.read_only)
                button.clicked.connect(lambda checked=False, key=course.id: self._activate_card(key))
                button.installEventFilter(self)
            self._cards[course.id] = button
            button.show()
        self._move_preview.raise_()
        self._set_hover()
        self._pressed_cell = self._drag_range = None
        self._lunch_pressed = False
        self._lunch_handle.setToolTip(self._lunch_tooltip())
        self._refresh_geometry()
        self.refresh_clock()

    def refresh_clock(self, now: datetime | None = None):
        if self.semester is None:
            return
        now = now or datetime.now()
        day_index = (now.date() - self.semester.week_start(self.week)).days
        self._today_col = day_index if 0 <= day_index < self._day_count else -1
        self._clock_minute = now.hour * 60 + now.minute + now.second / 60
        self._clock_text = now.strftime("%H:%M")
        changed = False
        for button in self._cards.values():
            c = button.course
            start = self._period_minutes[c.start_period - 1][0]
            end = self._period_minutes[c.end_period - 1][1]
            active = not button.outside_week and c.weekday == self._today_col + 1 and start <= self._clock_minute < end
            changed = changed or active != button.active
            button.set_active(active)
        if changed:
            self._refresh_geometry()
        else:
            self._update_time_indicator()
        self.viewport().update()
        self._dates.update()
        self._axis.update()

    def flash_course(self, course_id: str) -> bool:
        card = self._cards.get(course_id)
        if card is None or card.outside_week:
            return False
        self._ensure_card_visible(course_id)
        self._clear_flash()
        self._flashed_card_id = course_id
        card.set_flash_strength(1.0)
        self._flash_animation.start()
        return True

    def _update_flash(self, strength):
        card = self._cards.get(self._flashed_card_id)
        if card is not None:
            card.set_flash_strength(strength)

    def _clear_flash(self):
        self._flash_animation.stop()
        self._update_flash(0.0)
        self._flashed_card_id = None

    def _refresh_geometry(self):
        vp = self.viewport().geometry()
        self._dates.setGeometry(vp.x(), 0, vp.width(), vp.y())
        self._axis.setGeometry(0, vp.y(), vp.x(), vp.height())
        self._corner.setGeometry(0, 0, vp.x(), vp.y())
        if self.semester is None:
            return
        min_cols = [LANE_WIDTH] * self._day_count
        for key, card in self._cards.items():
            day = card.course.weekday - 1
            min_cols[day] = max(min_cols[day], self._lanes[key][1] * LANE_WIDTH)
        extra = max(0, vp.width() - sum(min_cols))
        self._day_edges = [0]
        for i, width in enumerate(min_cols):
            width += (i + 1) * extra // self._day_count - i * extra // self._day_count
            self._day_edges.append(self._day_edges[-1] + width)

        sem = self.semester
        self._lunch_height = sem.lunch_rows * LUNCH_ROW_HEIGHT
        if self.lunch_collapsed and self._lunch_height:
            self._lunch_height = COLLAPSED_LUNCH_HEIGHT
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

    def _update_time_indicator(self):
        self._indicator_y = self._time_y(self._clock_minute) if 0 <= self._today_col < self._day_count else None

    def _position_cards(self):
        x, y = self.horizontalScrollBar().value(), self.verticalScrollBar().value()
        for key, rect in self._card_rects.items():
            self._cards[key].setGeometry(rect.translated(-x, -y))
        self._lunch_handle.setGeometry(0, self._lunch_top - y, AXIS_WIDTH - GRID_RULE, self._lunch_height)
        self._lunch_handle.setVisible(self.lunch_collapsed and self._lunch_height > 0)
        self._update_time_indicator()
        if self._move_position is not None:
            self._position_move_preview()
        self._dates.update()
        self._axis.update()
        self._corner.update()
        self.viewport().update()

    def eventFilter(self, watched, event):
        if isinstance(watched, _CourseCard):
            if self.read_only and event.type() in (
                QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonRelease, QEvent.Type.MouseButtonDblClick,
                QEvent.Type.ContextMenu,
            ):
                return True
            if event.type() == QEvent.Type.MouseButtonPress and event.button() == Qt.MouseButton.LeftButton:
                self._move_card = watched
                self._move_origin = event.globalPosition().toPoint()
                cell = self._cell_at(self.viewport().mapFromGlobal(self._move_origin))
                course = watched.course
                # A card spanning lunch can be grabbed between two period rows.
                row = cell[1] if cell is not None else self.semester.lunch_after
                self._move_offset = max(course.start_period, min(row, course.end_period)) - course.start_period
            elif watched is self._move_card and self._handle_card_move(watched, event):
                return True
            elif event.type() == QEvent.Type.Enter:
                self._set_hover()
            elif event.type() == QEvent.Type.ContextMenu:
                position = event.globalPos()
                if event.reason() == QContextMenuEvent.Reason.Keyboard:
                    position = watched.mapToGlobal(watched.rect().center())
                self.courseContextRequested.emit(watched.course.id, position)
                event.accept()
                return True
            elif event.type() == QEvent.Type.FocusIn and event.reason() in (
                Qt.FocusReason.TabFocusReason, Qt.FocusReason.BacktabFocusReason,
            ):
                self._ensure_card_visible(watched.course.id)
        elif watched == self._lunch_handle:
            if event.type() == QEvent.Type.FocusIn and event.reason() in (
                Qt.FocusReason.TabFocusReason, Qt.FocusReason.BacktabFocusReason,
            ):
                self._reveal(self.verticalScrollBar(), self._lunch_top, self._lunch_height, self.viewport().height())
            elif event.type() in (QEvent.Type.Enter, QEvent.Type.Leave):
                self._axis.update()
        return super().eventFilter(watched, event)

    def _handle_card_move(self, card, event):
        if event.type() == QEvent.Type.MouseMove and event.buttons() & Qt.MouseButton.LeftButton:
            point = event.globalPosition().toPoint()
            if self._move_position is None:
                if (point - self._move_origin).manhattanLength() < QApplication.startDragDistance():
                    return False
                card.setDown(False)
                card.setCursor(Qt.CursorShape.ClosedHandCursor)
                card.set_picked_up(True)
                self._set_hover()
                QToolTip.hideText()
                self._move_timer.start()
            self._move_position = point
            self._position_move_preview()
            return True
        if event.type() == QEvent.Type.MouseButtonRelease and event.button() == Qt.MouseButton.LeftButton:
            dragging = self._move_position is not None
            target = self._card_move_target(event.globalPosition().toPoint()) if dragging else None
            self._clear_card_move()
            course = card.course
            if target and target != (course.weekday, course.start_period, course.end_period):
                self.courseMoveRequested.emit(course.id, *target)
            return dragging
        if event.type() == QEvent.Type.KeyPress and event.key() == Qt.Key.Key_Escape:
            card.setDown(False)
            self._clear_card_move()
            return True
        if event.type() in (QEvent.Type.UngrabMouse, QEvent.Type.Hide):
            card.setDown(False)
            self._clear_card_move()
        return False

    def _card_move_target(self, point):
        cell = self._cell_at(self.viewport().mapFromGlobal(point))
        if cell is None:
            return None
        day, row = cell
        course = self._move_card.course
        span = course.end_period - course.start_period
        start = max(1, min(row - self._move_offset, len(self._row_heights) - span))
        return day, start, start + span

    def _position_move_preview(self):
        self._move_target = self._card_move_target(self._move_position)
        if self._move_target is None:
            self._move_preview.hide()
            return
        rect = self._span_preview_rect(*self._move_target)
        rect.translate(-self.horizontalScrollBar().value(), -self.verticalScrollBar().value())
        course = self._move_card.course
        weeks = [week for week in range(course.start_week, course.end_week + 1) if course.occurs(week)]
        conflicting = any(item.id != course.id and item.overlaps_periods(*self._move_target)
                          and any(item.occurs(week) for week in weeks) for item in self.semester.courses)
        self._move_preview.set_details(course.name, conflicting)
        self._move_preview.setGeometry(rect)
        self._move_preview.show()

    def _scroll_card_move(self):
        if self._move_position is None:
            return
        viewport = self.viewport()
        point = viewport.mapFromGlobal(self._move_position)
        if not viewport.rect().adjusted(-12, -12, 12, 12).contains(point):
            return
        margin = 22
        for bar, position, extent in (
            (self.horizontalScrollBar(), point.x(), viewport.width()),
            (self.verticalScrollBar(), point.y(), viewport.height()),
        ):
            step = -12 if position < margin else 12 if position >= extent - margin else 0
            if step:
                bar.setValue(bar.value() + step)

    def _clear_card_move(self):
        self._move_timer.stop()
        if self._move_card is not None and self._move_position is not None:
            self._move_card.setCursor(Qt.CursorShape.PointingHandCursor)
            self._move_card.set_picked_up(False)
        self._move_card = self._move_origin = None
        self._move_offset = 0
        self._move_position = self._move_target = None
        self._move_preview.hide()

    def _ensure_card_visible(self, course_id: str):
        rect = self._card_rects.get(course_id)
        if rect is not None:
            self._reveal(self.horizontalScrollBar(), rect.left(), rect.width(), self.viewport().width())
            self._reveal(self.verticalScrollBar(), rect.top(), rect.height(), self.viewport().height())

    @staticmethod
    def _reveal(bar, start, extent, visible):
        if start < bar.value() or extent > visible:
            bar.setValue(start)
        elif start + extent > bar.value() + visible:
            bar.setValue(start + extent - visible)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "_corner"):
            self._refresh_geometry()

    def scrollContentsBy(self, dx, dy):
        if hasattr(self, "_corner"):
            self._set_hover()
            self._position_cards()

    def changeEvent(self, event):
        super().changeEvent(event)
        if hasattr(self, "_corner") and event.type() in (
            QEvent.Type.FontChange, QEvent.Type.StyleChange, QEvent.Type.PaletteChange,
            QEvent.Type.ApplicationPaletteChange, QEvent.Type.ThemeChange,
        ):
            self._refresh_geometry()
            self._update_painted_surfaces()

    def _cell_at(self, point: QPoint):
        if not self.viewport().rect().contains(point):
            return None
        x = point.x() + self.horizontalScrollBar().value()
        y = point.y() + self.verticalScrollBar().value()
        column = next((i for i in range(self._day_count) if self._day_edges[i] <= x < self._day_edges[i + 1]), None)
        row = next((i for i, top in enumerate(self._row_tops) if top <= y < top + self._row_heights[i]), None)
        if column is None or row is None:
            return None
        return column + 1, row + 1

    def _empty_cell_at(self, point):
        cell = self._cell_at(point)
        return cell if cell not in self._occupied_cells else None

    def cell_has_course(self, weekday, period):
        return (weekday, period) in self._occupied_cells

    def outside_week_courses_at(self, weekday, period):
        return [card.course for card in self._cards.values()
                if card.outside_week and card.course.overlaps_periods(weekday, period, period)]

    def _lunch_at(self, point: QPoint):
        y = point.y() + self.verticalScrollBar().value()
        return (self.lunch_collapsed and self.viewport().rect().contains(point)
                and self._lunch_top <= y < self._lunch_top + self._lunch_height)

    def _set_hover(self, cell=None, lunch=False):
        if cell == self._hover_cell and lunch == self._lunch_hover:
            return
        self._hover_cell, self._lunch_hover = cell, lunch
        if cell is not None or lunch:
            self.viewport().setCursor(Qt.CursorShape.PointingHandCursor)
        else:
            self.viewport().unsetCursor()
        self.viewport().update()

    def _selection_at(self, cell):
        if self._pressed_cell is None or cell is None or cell[0] != self._pressed_cell[0]:
            return None
        day, start = self._pressed_cell
        target = cell[1]
        if target == start:
            return None
        step = 1 if target > start else -1
        end = start
        for row in range(start + step, target + step, step):
            if (day, row) in self._occupied_cells:
                break
            end = row
        return (day, min(start, end), max(start, end)) if start != end else None

    def mousePressEvent(self, event):
        if not self.read_only and event.button() == Qt.MouseButton.LeftButton:
            point = event.position().toPoint()
            self._pressed_cell = self._empty_cell_at(point)
            self._lunch_pressed = self._lunch_at(point)
            if self._pressed_cell is not None or self._lunch_pressed:
                event.accept()
                return
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        if not self.read_only and event.button() == Qt.MouseButton.LeftButton:
            point = event.position().toPoint()
            cell = self._cell_at(point)
            selection = self._selection_at(cell)
            clicked = cell is not None and cell == self._pressed_cell
            expand = self._lunch_pressed and self._lunch_at(point)
            self._pressed_cell = self._drag_range = None
            self._lunch_pressed = False
            self.viewport().update()
            if selection:
                self.cellRangeSelected.emit(*selection)
            elif clicked:
                self.cellClicked.emit(*cell)
            elif expand:
                self.lunchExpandRequested.emit()
            if selection or clicked or expand:
                event.accept()
                return
        super().mouseReleaseEvent(event)

    def mouseMoveEvent(self, event):
        if self.read_only:
            super().mouseMoveEvent(event)
            return
        point = event.position().toPoint()
        cell = self._cell_at(point)
        self._set_hover(cell if cell not in self._occupied_cells else None, self._lunch_at(point))
        if self._pressed_cell is not None:
            selection = self._selection_at(cell)
            if selection != self._drag_range:
                self._drag_range = selection
                self.viewport().update()
        super().mouseMoveEvent(event)

    def contextMenuEvent(self, event):
        cell = None if self.read_only else self._cell_at(event.pos())
        if cell is not None and (not self.cell_has_course(*cell) or self.outside_week_courses_at(*cell)):
            self.cellContextRequested.emit(*cell, event.globalPos())
            event.accept()
            return
        super().contextMenuEvent(event)

    def viewportEvent(self, event):
        if event.type() == QEvent.Type.Leave and hasattr(self, "_hover_cell"):
            self._set_hover()
        if event.type() == QEvent.Type.ToolTip:
            viewport = self.viewport()
            for card in self._cards.values():
                if card.outside_week and card.geometry().contains(event.pos()):
                    visible = card.geometry().intersected(viewport.rect())
                    QToolTip.showText(event.globalPos(), card.toolTip(), viewport, visible, card.toolTipDuration())
                    return True
            if self._lunch_at(event.pos()):
                QToolTip.showText(event.globalPos(), self._lunch_tooltip(), viewport)
                return True
        return super().viewportEvent(event)

    def paintEvent(self, event):
        p = QPainter(self.viewport())
        c = colors()
        p.fillRect(self.viewport().rect(), self._canvas_fill(c["surface"]))
        if self.semester is None:
            p.end()
            return
        p.translate(-self.horizontalScrollBar().value(), -self.verticalScrollBar().value())
        if 0 <= self._today_col < self._day_count:
            x = self._day_edges[self._today_col]
            w = self._day_edges[self._today_col + 1] - x
            p.fillRect(QRect(x, 0, w, self._total_height), self._canvas_fill(c["today"], glass_tint=0.055))
        if self._hover_cell and not self._drag_range:
            day, row = self._hover_cell
            r = QRect(self._day_edges[day - 1], self._row_tops[row - 1],
                      self._day_edges[day] - self._day_edges[day - 1], self._row_heights[row - 1])
            background = c["today_hover"] if day == self._today_col + 1 else c["today"]
            p.fillRect(r, self._canvas_fill(background, glass_tint=0.10))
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
        y = self._indicator_y
        time_in_lunch = y is not None and self._lunch_top <= y < self._lunch_top + self._lunch_height
        if self._lunch_height:
            self._paint_lunch(p, c, time_in_lunch)
        if y is not None and not time_in_lunch:
            self._paint_time_line(p, c)
        if self._drag_range:
            self._paint_selection(p)
        p.end()

    @staticmethod
    def _paint_time_guide(p, color, left, right, y):
        faint = QColor(color)
        faint.setAlphaF(TIME_GUIDE_OPACITY)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QPen(faint, 1, Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap))
        p.drawLine(QPointF(left, y), QPointF(right, y))

    def _paint_time_line(self, p, c):
        # Viewport paint stays underneath the course widgets, including their text.
        y = self._indicator_y
        self._paint_time_guide(p, c["accent"], 0, self._day_edges[-1], y)
        left, right = self._day_edges[self._today_col:self._today_col + 2]
        blue = QColor(c["accent"])
        p.setPen(QPen(blue, 1.35, Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap))
        p.drawLine(QPointF(left, y), QPointF(right, y))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(blue)
        p.drawEllipse(QPointF(left + CARD_MARGIN / 2, y), 2.5, 2.5)

    def _paint_selection(self, p: QPainter):
        box = self._span_preview_rect(*self._drag_range)
        scroll_x, scroll_y = self.horizontalScrollBar().value(), self.verticalScrollBar().value()
        visible = self.viewport().rect().translated(scroll_x, scroll_y)
        self._draw_span_preview(p, box, visible, self._drag_range)

    def _span_preview_rect(self, day, first, last):
        bottom = self._row_tops[last - 1] + self._row_heights[last - 1]
        top = self._row_tops[first - 1]
        width = self._day_edges[day] - self._day_edges[day - 1]
        return QRect(self._day_edges[day - 1], top, width, bottom - top).adjusted(3, 3, -3, -3)

    def _draw_span_preview(self, p, box, visible, target):
        c = colors()
        _, first, last = target
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        edge = QColor(c["accent"])
        edge.setAlphaF(0.5)
        fill = QColor(c["accent"])
        fill.setAlphaF(0.13)
        p.setPen(QPen(edge, 1.2))
        p.setBrush(fill)
        p.drawRoundedRect(QRectF(box).adjusted(0.6, 0.6, -0.6, -0.6), 7, 7)
        label_box = box.adjusted(4, 0, -4, 0).intersected(visible)
        periods = _date_span("period", first, last)
        start = self.semester.periods[first - 1].start
        end = self.semester.periods[last - 1].end
        label = tr("timetable.selection_preview", periods=periods, start=start, end=end)
        times = f"{start}–{end}"
        p.setFont(_font(self, 11, QFont.Weight.DemiBold))
        metrics = p.fontMetrics()
        label_width = metrics.horizontalAdvance(label) + 12
        split = label_width > label_box.width()
        if split:
            label_width = max(metrics.horizontalAdvance(periods), metrics.horizontalAdvance(times)) + 12
        caption_height = 32 if split else 20
        caption_width = min(label_width, label_box.width())
        caption = QRectF(label_box.center().x() - caption_width / 2, label_box.center().y() - caption_height / 2,
                         caption_width, caption_height)
        # The drag caption stays readable over both course cards and a translucent canvas.
        p.save()
        p.setClipRect(box.intersected(visible))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(c["accent_soft"]))
        p.drawRoundedRect(caption, 6, 6)
        p.setPen(QColor(c["accent"]))
        if split:
            p.drawText(label_box.translated(0, -7), Qt.AlignmentFlag.AlignCenter, periods)
            p.setFont(_font(self, 10))
            p.drawText(label_box.translated(0, 7), Qt.AlignmentFlag.AlignCenter, times)
        else:
            p.drawText(label_box, Qt.AlignmentFlag.AlignCenter, label)
        p.restore()

    def _lunch_label(self):
        if self.semester is not None:
            after = self.semester.lunch_after
            if 0 < after < len(self.semester.periods):
                return tr("timetable.lunch_range", start=self.semester.periods[after - 1].end,
                          end=self.semester.periods[after].start)
        return tr("timetable.lunch" if self.lunch_collapsed else "timetable.lunch_break")

    def _lunch_tooltip(self):
        label = self._lunch_label()
        return label if self.read_only else f"{tr('main.expand_noon')} · {label}"

    def _paint_lunch(self, p: QPainter, c: dict, time_in_lunch: bool):
        width, y, h = self._day_edges[-1], self._lunch_top, self._lunch_height
        band = QRect(0, y, width, h)
        background = self._canvas_fill(c["accent_soft"] if self._lunch_hover else c["header"],
                                       glass_tint=0.12 if self._lunch_hover else 0.03)
        p.fillRect(band, background)
        label = self._lunch_label()
        p.setFont(_font(self, 10 if self.lunch_collapsed else 11))
        w = p.fontMetrics().horizontalAdvance(label) + 18
        cx = self.horizontalScrollBar().value() + self.viewport().width() // 2
        label_box = QRect(cx - w // 2, y + 1, w, max(1, h - 2))
        if not self.lunch_collapsed:
            p.setPen(QPen(QColor(c["line"]), 1, Qt.PenStyle.DotLine))
            for offset in range(LUNCH_ROW_HEIGHT, h, LUNCH_ROW_HEIGHT):
                p.drawLine(0, y + offset, label_box.left(), y + offset)
                p.drawLine(label_box.right(), y + offset, width, y + offset)
        divider = QColor(c["divider"])
        p.fillRect(0, y - GRID_RULE, width, GRID_RULE, divider)
        p.fillRect(0, y + h - GRID_RULE, width, GRID_RULE, divider)
        if time_in_lunch:
            self._paint_time_line(p, c)
        p.setPen(QColor(c["accent"] if self._lunch_hover else c["muted"]))
        p.drawText(label_box, Qt.AlignmentFlag.AlignCenter, label)

    def paint_band(self, widget: QWidget, area: str):
        p = QPainter(widget)
        c = colors()
        p.fillRect(widget.rect(), self._canvas_fill(c["surface"] if area == "axis" else c["header"]))
        if area in ("corner", "axis"):
            p.fillRect(widget.width() - GRID_RULE, 0, GRID_RULE, widget.height(), QColor(c["line"]))
        if area == "corner":
            p.setFont(_font(self, 12, QFont.Weight.Medium))
            p.setPen(QColor(c["muted"]))
            p.drawText(widget.rect(), Qt.AlignmentFlag.AlignCenter, tr("timetable.period"))
        elif self.semester is not None:
            if area == "dates":
                self._paint_dates(p, c)
            else:
                self._paint_axis(p, c)
        if area in ("corner", "dates"):
            p.fillRect(0, widget.height() - GRID_RULE, widget.width(), GRID_RULE, QColor(c["divider"]))
        p.end()

    def _paint_dates(self, p: QPainter, c: dict):
        p.save()
        p.translate(-self.horizontalScrollBar().value(), 0)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        first: date = self.semester.week_start(self.week)
        for i in range(self._day_count):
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
                p.setBrush(QColor(c["accent_solid"]))
                p.drawRoundedRect(date_box, 11, 11)
            p.setPen(QColor(c["on_accent_solid"] if today else c["muted"]))
            p.drawText(date_box, Qt.AlignmentFlag.AlignCenter, date_text)
        p.restore()

    def _paint_axis(self, p: QPainter, c: dict):
        p.save()
        p.translate(0, -self.verticalScrollBar().value())
        pill_box = None
        clear_box = QRectF()
        if self._indicator_y is not None:
            pill_font = _font(self, 11, QFont.Weight.DemiBold)
            width = ceil(QFontMetricsF(pill_font, p.device()).horizontalAdvance(self._clock_text)) + 14
            pill_box = QRectF(AXIS_WIDTH - width - 5, self._indicator_y - 9, width, 18)
            # Omit entire overlapping labels so the canvas keeps its own opacity.
            clear_box = pill_box.adjusted(-2, -2, 2, 2)
        muted = QColor(c["muted"])
        p.setPen(muted)
        for i, (top, h) in enumerate(zip(self._row_tops, self._row_heights)):
            mid = top + h // 2
            number_box = QRect(0, mid - 19, AXIS_WIDTH - GRID_RULE, 21)
            if not clear_box.intersects(QRectF(number_box)):
                p.setFont(_font(self, 14, QFont.Weight.DemiBold))
                p.drawText(number_box, Qt.AlignmentFlag.AlignCenter, f"{i + 1:02}")
            time_box = QRect(0, mid + 1, AXIS_WIDTH - GRID_RULE, 16)
            if not clear_box.intersects(QRectF(time_box)):
                period = self.semester.periods[i]
                p.setFont(_font(self, 10))
                p.drawText(time_box, Qt.AlignmentFlag.AlignCenter, f"{period.start}–{period.end}")
            p.fillRect(0, top + h - GRID_RULE, AXIS_WIDTH, GRID_RULE, QColor(c["line"]))
        if self._lunch_height:
            box = QRect(0, self._lunch_top, AXIS_WIDTH, self._lunch_height)
            expandable = self.lunch_collapsed and not self.read_only
            hovered = expandable and self._lunch_handle.underMouse()
            p.fillRect(box, self._canvas_fill(c["accent_soft"] if hovered else c["header"],
                                              glass_tint=0.12 if hovered else 0.03))
            center_y = self._lunch_top + self._lunch_height / 2
            label_box = QRectF(0, center_y - 8, AXIS_WIDTH, 16)
            if not clear_box.intersects(label_box):
                p.setFont(_font(self, 10 if self.lunch_collapsed else 11, QFont.Weight.Medium))
                p.setPen(QColor(c["accent"]) if hovered else muted)
                p.drawText(label_box, Qt.AlignmentFlag.AlignCenter, tr("timetable.lunch"))
                if expandable:
                    center_x = AXIS_WIDTH - 13
                    p.drawLine(QPointF(center_x - 3, center_y - 1.5), QPointF(center_x, center_y + 1.5))
                    p.drawLine(QPointF(center_x, center_y + 1.5), QPointF(center_x + 3, center_y - 1.5))
            p.fillRect(0, box.y() - GRID_RULE, AXIS_WIDTH, GRID_RULE, QColor(c["divider"]))
            p.fillRect(0, box.y() + box.height() - GRID_RULE, AXIS_WIDTH, GRID_RULE, QColor(c["divider"]))
        if pill_box is not None:
            p.setFont(pill_font)
            self._paint_time_pill(p, c, pill_box)
        p.restore()

    def _paint_time_pill(self, p: QPainter, c: dict, box: QRectF):
        self._paint_time_guide(p, c["accent"], box.right(), AXIS_WIDTH, box.center().y())
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(c["accent_solid"]))
        p.drawRoundedRect(box, 9, 9)
        p.setPen(QColor(c["on_accent_solid"]))
        p.drawText(box, Qt.AlignmentFlag.AlignCenter, self._clock_text)
