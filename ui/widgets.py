"""导航图标、应用标识及可跳转至任一教学周的小月历。"""

import calendar
from datetime import date, timedelta
from functools import cache

from PySide6.QtCore import QDate, QLocale, QPoint, QPointF, QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QIcon, QIconEngine, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (
    QFrame, QGridLayout, QHBoxLayout, QLabel, QPushButton,
    QVBoxLayout, QWidget,
)

from i18n import get_language, tr
from ui.theme import colors


class _PaintedIconEngine(QIconEngine):
    def __init__(self, draw, args, units, limit):
        super().__init__()
        self._draw = draw
        self._args = args
        self._units = units
        self._limit = limit

    def clone(self):
        return _PaintedIconEngine(self._draw, self._args, self._units, self._limit)

    def actualSize(self, size, mode, state):
        side = min(size.width(), size.height(), self._limit)
        return QSize(side, side)

    def paint(self, painter, rect, mode, state):
        side = min(rect.width(), rect.height(), self._limit)
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if mode == QIcon.Mode.Disabled:
            painter.setOpacity(painter.opacity() * 0.5)
        painter.translate(rect.x() + (rect.width() - side) / 2,
                          rect.y() + (rect.height() - side) / 2)
        painter.scale(side / self._units, side / self._units)
        self._draw(painter, *self._args)
        painter.restore()

    def pixmap(self, size, mode, state):
        return self.scaledPixmap(size, mode, state, 1.0)

    def scaledPixmap(self, size, mode, state, scale):
        logical_size = self.actualSize(size, mode, state)
        canvas = QPixmap(logical_size * scale)
        canvas.setDevicePixelRatio(scale)
        canvas.fill(Qt.GlobalColor.transparent)
        if not canvas.isNull():
            painter = QPainter(canvas)
            self.paint(painter, QRect(QPoint(), logical_size), mode, state)
            painter.end()
        return canvas


class IconLabel(QLabel):
    """Paint an icon at the current display scale while keeping a fixed logical size."""

    def __init__(self, size, parent=None):
        super().__init__(parent)
        self._icon = QIcon()
        self.setFixedSize(size, size)

    def setIcon(self, icon):
        self._icon = icon
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        self._icon.paint(painter, self.contentsRect())
        painter.end()


def icon(name, color, size=20):
    return QIcon(_painted_icon(_draw_symbol, (name, color), 24, size)[0])


@cache
def _painted_icon(draw, args, units, limit):
    # Keep the Python engine alive when Qt keeps a copy of the icon after a theme or style change.
    engine = _PaintedIconEngine(draw, args, units, limit)
    return QIcon(engine), engine


def _draw_symbol(p, name, color):
    p.setPen(QPen(QColor(color), 1.65, Qt.PenStyle.SolidLine,
                  Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    p.setBrush(Qt.BrushStyle.NoBrush)

    def line(*coords):
        path = QPainterPath(QPointF(*coords[:2]))
        for index in range(2, len(coords), 2):
            path.lineTo(*coords[index:index + 2])
        p.drawPath(path)

    def box(x, y, w, h, r=2):
        p.drawRoundedRect(QRectF(x, y, w, h), r, r)

    if name in ("calendar", "today", "term"):
        box(3.5, 5, 17, 16)
        line(7.5, 3, 7.5, 7)
        line(16.5, 3, 16.5, 7)
        line(4, 10, 20, 10)
        if name == "calendar":
            line(9, 11, 9, 20)
            line(15, 11, 15, 20)
        elif name == "today":
            box(10, 13, 4, 4, 1)
    elif name == "list":
        for y in (6, 12, 18):
            box(3.5, y - 1.5, 3, 3, .7)
            line(10, y, 20, y)
    elif name == "planner":
        box(3, 4, 18, 16, 3)
        line(4, 9, 20, 9)
        line(8, 12, 8, 17)
        line(12, 12, 12, 15)
        line(16, 14, 16, 17)
    elif name == "upload":
        line(12, 15, 12, 4)
        line(8, 8, 12, 4, 16, 8)
        line(4, 15, 4, 19, 5, 20, 19, 20, 20, 19, 20, 15)
    elif name == "trash":
        line(4, 7, 20, 7)
        line(9, 7, 9, 4, 15, 4, 15, 7)
        line(6, 7, 7, 19, 8, 20, 16, 20, 17, 19, 18, 7)
        line(10, 11, 10.5, 16)
        line(14, 11, 13.5, 16)
    elif name == "sliders":
        for y, x in ((6, 10), (12, 16), (18, 8)):
            line(3, y, x - 2, y)
            box(x - 2, y - 2, 4, 4, 1)
            line(x + 2, y, 21, y)
    elif name == "folder":
        line(3, 8, 3, 6, 4.5, 4.5, 10, 4.5, 12.5, 7, 19.5, 7, 21, 8.5,
             21, 18.5, 19.5, 20, 4.5, 20, 3, 18.5, 3, 8, 20, 8)
    elif name == "widget":
        box(3, 4, 18, 16, 3)
        line(10, 5, 10, 19)
        line(13, 9, 17.5, 9)
    elif name == "plus":
        line(12, 5, 12, 19)
        line(5, 12, 19, 12)
    elif name == "left":
        line(14.5, 6, 8.5, 12, 14.5, 18)
    elif name == "right":
        line(9.5, 6, 15.5, 12, 9.5, 18)
    elif name == "rest":
        box(4, 8, 12, 10, 3)
        line(16, 9, 19, 9, 20.5, 10.5, 20.5, 12.5, 19, 14, 16, 14)
        line(3, 20.5, 19, 20.5)
        line(7, 3.5, 7, 5.5)
        line(12, 3.5, 12, 5.5)
    elif name == "clock":
        p.drawEllipse(QRectF(3, 3, 18, 18))
        line(12, 6.5, 12, 12, 15.5, 14)
    elif name == "search":
        p.drawEllipse(QRectF(3.5, 3.5, 12, 12))
        line(14, 14, 20, 20)
    elif name == "back":
        box(3, 4, 18, 16, 2)
        line(3, 9, 21, 9)
    elif name == "pin":
        line(8, 4, 16, 4, 15, 9, 18.5, 13.5, 5.5, 13.5, 9, 9, 8, 4)
        line(12, 14, 12, 21)
    elif name in ("lock", "unlock"):
        box(5, 10, 14, 10)
        shackle = QPainterPath(QPointF(8, 10))
        if name == "lock":
            shackle.cubicTo(8, 2.5, 16, 2.5, 16, 7)
            shackle.lineTo(16, 10)
        else:
            shackle.lineTo(8, 8)
            shackle.cubicTo(8, 1, 18, 1, 20.5, 6)
        p.drawPath(shackle)
        line(12, 14, 12, 16)
    elif name == "close":
        line(6, 6, 18, 18)
        line(18, 6, 6, 18)
    elif name == "grip":
        for x in (9, 15):
            for y in (6, 12, 18):
                p.drawPoint(QPointF(x, y))
    elif name == "more":
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(color))
        for x in (5.5, 12, 18.5):
            p.drawEllipse(QPointF(x, 12), 1.6, 1.6)
    elif name == "book":
        box(4, 4, 16, 16, 2)
        line(8, 5, 8, 19)
        line(11, 9, 16, 9)
    elif name == "dot":
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(color))
        p.drawEllipse(QRectF(5, 5, 14, 14))


def brand_icon():
    palette = colors()
    return QIcon(_painted_icon(_draw_brand, (palette["accent_solid"], palette["on_accent_solid"]), 32, 128)[0])


def _draw_brand(p, background, foreground):
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(background))
    p.drawRoundedRect(QRectF(0, 0, 32, 32), 8.5, 8.5)
    # 三条错落的书脊，呼应周表中的跨节卡片。
    for x, y, h, opacity in ((7, 8, 13, 255), (13.5, 11, 13, 210), (20, 7, 12, 165)):
        ink = QColor(foreground)
        ink.setAlpha(opacity)
        p.setBrush(ink)
        p.drawRoundedRect(QRectF(x, y, 4.8, h), 2, 2)


def button(text="", symbol=None, role="plain", tip=None):
    item = QPushButton(text)
    item.setProperty("role", role)
    item.setCursor(Qt.CursorShape.PointingHandCursor)
    if symbol:
        item.setProperty("symbol", symbol)
        item.setIconSize(QSize(17, 17))
        tint_button(item)
    if tip:
        item.setToolTip(tip)
    item.setAccessibleName(tip or text.strip())
    return item


def tint_button(item):
    if not item.property("symbol"):
        return
    palette = colors()
    color = (palette["on_accent_solid"] if item.property("role") == "primary" else
             palette["accent"] if item.isChecked() else palette["muted"])
    item.setIcon(icon(item.property("symbol"), color))


class _MiniDay(QPushButton):
    def __init__(self, parent):
        super().__init__(parent)
        self.day = None
        self.in_week = self.scheduled = self.other_month = self.selected = self.today = False
        self.setObjectName("miniDay")
        self.setFixedSize(24, 29)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)

    def enterEvent(self, event):
        super().enterEvent(event)
        self.update()

    def leaveEvent(self, event):
        super().leaveEvent(event)
        self.update()

    def paintEvent(self, event):
        if self.day is None:
            return
        palette = colors()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        bounds = QRectF((self.width() - 19) / 2, 1, 19, 19)
        if self.selected:
            painter.setBrush(QColor(palette["accent_solid_hover" if self.isDown() else "accent_solid"]))
            painter.drawEllipse(bounds)
        elif self.isEnabled() and (self.underMouse() or self.isDown()):
            painter.setBrush(QColor(palette["today_hover" if self.in_week else "hover"]))
            painter.drawEllipse(bounds)
        if self.hasFocus() or (self.today and not self.selected):
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(QColor(palette["text" if self.selected else "accent"]), 1))
            painter.drawEllipse(bounds)

        font = self.font()
        font.setPixelSize(12)
        if self.today or self.selected:
            font.setWeight(QFont.Weight.DemiBold)
        painter.setFont(font)
        tint = ("on_accent_solid" if self.selected else "hint" if not self.isEnabled()
                else "accent" if self.today or self.in_week else "muted" if self.other_month else "text")
        painter.setPen(QColor(palette[tint]))
        painter.drawText(bounds, Qt.AlignmentFlag.AlignCenter, self.text())
        if self.scheduled:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(palette["accent"]))
            painter.drawEllipse(QPointF(bounds.center().x(), self.height() - 5), 1.45, 1.45)


class _MiniDateGrid(QWidget):
    def __init__(self, parent):
        super().__init__(parent)
        self.days = []

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(colors()["accent_soft"]))
        for offset in range(0, len(self.days), 7):
            week = [button for button in self.days[offset:offset + 7] if button.in_week]
            if week:
                band = QRectF(week[0].geometry().united(week[-1].geometry())).adjusted(0, 1, 0, -1)
                painter.drawRoundedRect(band, band.height() / 2, band.height() / 2)


class MiniCalendar(QFrame):
    datePicked = Signal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("miniCalendar")
        self.month = date.today().replace(day=1)
        self.start = date.today()
        self.selected = self.start
        self.low = self.high = self.start
        self.semester = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(2, 12, 2, 10)
        layout.setSpacing(6)
        bar = QHBoxLayout()
        self.title = QLabel()
        self.title.setObjectName("miniTitle")
        bar.addWidget(self.title)
        bar.addStretch()
        self.previous = button(symbol="left", role="tiny")
        self.next = button(symbol="right", role="tiny")
        self.previous.clicked.connect(lambda: self.move_month(-1))
        self.next.clicked.connect(lambda: self.move_month(1))
        bar.addWidget(self.previous)
        bar.addWidget(self.next)
        layout.addLayout(bar)
        self.grid = _MiniDateGrid(self)
        grid = QGridLayout(self.grid)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(1)
        self.weekday_labels = []
        for column in range(7):
            label = QLabel()
            label.setObjectName("miniDayName")
            label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            grid.addWidget(label, 0, column)
            grid.setColumnStretch(column, 1)
            self.weekday_labels.append(label)
        self.days = []
        for index in range(42):
            day = _MiniDay(self.grid)
            day.clicked.connect(lambda checked=False, b=day: self.datePicked.emit(b.day))
            grid.addWidget(day, index // 7 + 1, index % 7, Qt.AlignmentFlag.AlignCenter)
            self.days.append(day)
        self.grid.days = self.days
        layout.addWidget(self.grid)
        self.retranslate()

    def apply_theme(self):
        for control in (self.previous, self.next):
            tint_button(control)
        self.grid.update()
        for day in self.days:
            day.update()

    def retranslate(self):
        for control, key in ((self.previous, "calendar.previous"), (self.next, "calendar.next")):
            text = tr(key)
            control.setToolTip(text)
            control.setAccessibleName(text)
        for day, label in enumerate(self.weekday_labels, 1):
            label.setText(tr(f"weekday.mini.{day}"))
            label.setAccessibleName(tr(f"weekday.full.{day}"))
        self.redraw()

    def select_week(self, start, low, high, selected_day=None, *, semester=None):
        self.start, self.low, self.high = start, low, high
        self.semester = semester
        if selected_day is not None:
            self.selected = selected_day
        elif not 0 <= (self.selected - start).days < 7:
            today = date.today()
            self.selected = today if 0 <= (today - start).days < 7 else start
        self.month = self.selected.replace(day=1)
        self.redraw()

    def move_month(self, step):
        if step < 0:
            self.month = (self.month - timedelta(days=1)).replace(day=1)
        else:
            self.month += timedelta(days=calendar.monthrange(self.month.year, self.month.month)[1])
        self.redraw()

    def redraw(self):
        locale = QLocale(get_language())
        month = QDate(self.month.year, self.month.month, 1)
        self.title.setText(locale.toString(month, tr("calendar.month_format")))
        self.previous.setEnabled(self.month > self.low.replace(day=1))
        self.next.setEnabled(self.month < self.high.replace(day=1))
        first = self.month - timedelta(days=self.month.weekday())
        today = date.today()
        courses_by_day = {weekday: [] for weekday in range(1, 8)}
        if self.semester is not None:
            for course in self.semester.courses:
                if course.kind in ("course", "event"):
                    courses_by_day[course.weekday].append(course)
        for index, b in enumerate(self.days):
            ordinal = first.toordinal() + index
            if ordinal > date.max.toordinal():
                b.day = None
                b.setEnabled(False)
                b.setText("")
                b.setToolTip("")
                b.setAccessibleName("")
                b.in_week = False
            else:
                b.day = date.fromordinal(ordinal)
                b.other_month = b.day.month != self.month.month
                b.in_week = 0 <= (b.day - self.start).days < 7
                b.selected = b.day == self.selected
                b.today = b.day == today
                b.setEnabled(self.low <= b.day <= self.high)
                b.scheduled = (self.semester is not None and b.isEnabled() and not b.other_month
                               and any(course.occurs(self.semester.week_of(b.day))
                                       for course in courses_by_day[b.day.isoweekday()]))
                b.setText(str(b.day.day))
                full_date = QDate(b.day.year, b.day.month, b.day.day)
                caption = locale.toString(full_date, QLocale.FormatType.LongFormat)
                if b.scheduled:
                    caption = tr("calendar.scheduled", date=caption)
                b.setToolTip(caption)
                b.setAccessibleName(caption)
            b.update()
        self.grid.update()
