"""Planner scrollbars and pixel-based wheel scrolling for Qt scroll areas."""

from dataclasses import dataclass
from math import exp

from PySide6.QtCore import QEasingCurve, QElapsedTimer, QEvent, QObject, QRectF, QTimer, Qt, QVariantAnimation, Signal
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QApplication, QScrollBar, QStyle, QStyleOptionSlider

from ui.theme import colors


_HORIZONTAL = Qt.Orientation.Horizontal
_VERTICAL = Qt.Orientation.Vertical
_HORIZONTAL_KEYS = (Qt.Key.Key_Left, Qt.Key.Key_Right)
_VERTICAL_KEYS = (Qt.Key.Key_Up, Qt.Key.Key_Down, Qt.Key.Key_PageUp, Qt.Key.Key_PageDown,
                  Qt.Key.Key_Home, Qt.Key.Key_End)
_WHEEL_RESPONSE_NS = 31_000_000


class AnimatedScrollBar(QScrollBar):
    value_requested = Signal()

    # Thickness, thumb opacity, accent blend, and track opacity.
    _IDLE = (3.5, .30, 0., 0.)
    _ACTIVE = (5.5, .55, 0., 0.)
    _HOVER = (7.5, .75, 0., .09)
    _DRAG = (8., .93, .65, .13)

    def __init__(self, orientation, parent):
        super().__init__(orientation, parent)
        self.setStyleSheet("""
            QScrollBar:vertical { width: 12px; margin: 2px 0; }
            QScrollBar:horizontal { height: 10px; margin: 0 2px; }
            QScrollBar { background: transparent; }
            QScrollBar::add-line, QScrollBar::sub-line { width: 0; height: 0; }
            QScrollBar::handle:vertical { min-height: 28px; }
            QScrollBar::handle:horizontal { min-width: 28px; }
        """)
        self._hover = False
        self._visual = self._start = self._target = self._IDLE
        self._fade = QVariantAnimation(self)
        self._fade.setDuration(160)
        self._fade.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._fade.setStartValue(0.)
        self._fade.setEndValue(1.)
        self._fade.valueChanged.connect(self._interpolate)
        self._idle = QTimer(self, singleShot=True, interval=800)
        self._idle.timeout.connect(self._retarget)
        self.valueChanged.connect(self._wake)
        self.sliderPressed.connect(self._retarget)
        self.sliderReleased.connect(self._wake)

    def setValue(self, value):
        # An explicit assignment can interrupt a wheel animation even at the current value.
        self.value_requested.emit()
        super().setValue(value)

    def _wake(self):
        if self.isVisible():
            self._idle.start()
            self._retarget()

    def _retarget(self):
        if self.isSliderDown():
            target = self._DRAG
        elif self._hover:
            target = self._HOVER
        else:
            target = self._ACTIVE if self._idle.isActive() else self._IDLE
        if target != self._target:
            self._fade.stop()
            self._start, self._target = self._visual, target
            self._fade.setCurrentTime(0)
            self._fade.start()

    def _interpolate(self, progress):
        self._visual = tuple(start + (end - start) * progress for start, end in zip(self._start, self._target))
        self.update()

    def enterEvent(self, event):
        self._hover = True
        self._retarget()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._hover = False
        self._retarget()
        super().leaveEvent(event)

    def hideEvent(self, event):
        self._idle.stop()
        self._fade.stop()
        self._hover = False
        self._visual = self._start = self._target = self._IDLE
        super().hideEvent(event)

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() in (QEvent.Type.PaletteChange, QEvent.Type.StyleChange):
            self.update()

    def paintEvent(self, event):
        if self.minimum() == self.maximum():
            return
        # Reuse Qt's drag, track-click, and keyboard geometry for the painted thumb.
        option = QStyleOptionSlider()
        self.initStyleOption(option)
        control = QStyle.ComplexControl.CC_ScrollBar
        style = self.style()
        thumb = style.subControlRect(control, option, QStyle.SubControl.SC_ScrollBarSlider, self)
        groove = style.subControlRect(control, option, QStyle.SubControl.SC_ScrollBarGroove, self)
        thickness, opacity, accent_mix, track_opacity = self._visual
        palette = colors()
        ink = QColor(palette["hint"])
        accent = QColor(palette["accent"])
        fill = QColor.fromRgbF(*(base + (tint - base) * accent_mix
                                 for base, tint in zip(ink.getRgbF()[:3], accent.getRgbF()[:3])), opacity)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        if track_opacity:
            ink.setAlphaF(track_opacity)
            self._paint_pill(painter, groove, thickness, ink)
        self._paint_pill(painter, thumb, thickness, fill)

    def _paint_pill(self, painter, rect, thickness, fill):
        box = QRectF(rect)
        if self.orientation() == _VERTICAL:
            box.adjust((box.width() - thickness) / 2, 0, (thickness - box.width()) / 2, 0)
        else:
            box.adjust(0, (box.height() - thickness) / 2, 0, (thickness - box.height()) / 2)
        radius = min(box.width(), box.height()) / 2
        painter.setBrush(fill)
        painter.drawRoundedRect(box, radius, radius)


@dataclass
class _WheelMotion:
    position: float
    target: float
    updated_at: int


class SmoothScroll(QObject):
    """Animate discrete wheel input and yield immediately to direct scroll input."""

    settled = Signal()

    def __init__(self, area, *, step_per_line, step_bounds, orientation=None):
        super().__init__(area)
        self._orientation = orientation
        self._step_per_line = step_per_line
        self._step_bounds = step_bounds
        self._bars = {}
        self._motions = {}
        self._wheel_write = None
        self._clock = QElapsedTimer()
        self._clock.start()
        self._frame = QTimer(self, interval=16, timerType=Qt.TimerType.PreciseTimer)
        self._frame.timeout.connect(self._advance)
        area.installEventFilter(self)
        area.viewport().installEventFilter(self)
        orientations = (orientation,) if orientation is not None else (_HORIZONTAL, _VERTICAL)
        for orientation in orientations:
            bar = AnimatedScrollBar(orientation, area)
            if orientation == _HORIZONTAL:
                area.setHorizontalScrollBar(bar)
            else:
                area.setVerticalScrollBar(bar)
            self._bars[orientation] = bar
            bar.installEventFilter(self)
            bar.rangeChanged.connect(lambda minimum, maximum, current=bar: self.cancel(current))
            bar.sliderPressed.connect(lambda current=bar: self.cancel(current))
            bar.actionTriggered.connect(lambda action, current=bar: self.cancel(current))
            bar.value_requested.connect(lambda current=bar: self.cancel(current))
            bar.valueChanged.connect(lambda value, current=bar: self._value_changed(current, value))

    @property
    def is_animating(self):
        return bool(self._motions)

    @property
    def is_wheel_write(self):
        return self._wheel_write is not None

    def cancel(self, bar=None):
        if bar is None:
            self._motions.clear()
        else:
            self._motions.pop(bar, None)
        if not self._motions:
            self._frame.stop()

    def _advance(self):
        now = self._clock.nsecsElapsed()
        for bar, motion in tuple(self._motions.items()):
            if self._motions.get(bar) is not motion:
                continue
            target = motion.target
            decay = exp((motion.updated_at - now) / _WHEEL_RESPONSE_NS)
            motion.position = target + (motion.position - target) * decay
            motion.updated_at = now
            arrived = abs(target - motion.position) < .5
            self._set_wheel_value(bar, round(target if arrived else motion.position))
            if arrived and self._motions.get(bar) is motion and motion.target == target:
                self.cancel(bar)
                if not self._motions:
                    self.settled.emit()

    def _value_changed(self, bar, value):
        if self._wheel_write != (bar, value):
            self.cancel(bar)

    def _set_wheel_value(self, bar, value):
        self._wheel_write = (bar, value)
        try:
            QScrollBar.setValue(bar, value)
        finally:
            self._wheel_write = None

    def eventFilter(self, watched, event):
        kind = event.type()
        bar = watched if isinstance(watched, AnimatedScrollBar) else None
        if kind == QEvent.Type.Wheel and watched is not self.parent():
            self.wheel(event, bar)
            # Skip the viewport's default wheel handling while allowing ignored events to bubble.
            return True
        if kind in (QEvent.Type.Hide, QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonDblClick):
            self.cancel(bar)
        elif kind == QEvent.Type.KeyPress:
            if event.key() in _HORIZONTAL_KEYS and _HORIZONTAL in self._bars:
                self.cancel(bar or self._bars[_HORIZONTAL])
            elif event.key() in _VERTICAL_KEYS and _VERTICAL in self._bars:
                self.cancel(bar or self._bars[_VERTICAL])
        return False

    def wheel(self, event, source_bar=None):
        pixel = event.pixelDelta()
        precise = not pixel.isNull()
        delta = pixel if precise else event.angleDelta()
        x, y = delta.x(), delta.y()
        if self._orientation == _VERTICAL:
            deltas = ((_VERTICAL, y),)
        elif (self._orientation == _HORIZONTAL or event.modifiers() & Qt.KeyboardModifier.ShiftModifier
              or source_bar is not None and source_bar.orientation() == _HORIZONTAL):
            deltas = ((_HORIZONTAL, x or y),)
        else:
            deltas = ((_HORIZONTAL, x), (_VERTICAL, y))
        moved = False
        for orientation, amount in deltas:
            if amount:
                moved = self._scroll(self._bars[orientation], amount, precise) or moved
        event.setAccepted(moved)

    def _scroll(self, bar, delta, precise):
        if bar.isSliderDown():
            return False
        current = bar.value()
        if precise:
            self.cancel(bar)
            target = min(bar.maximum(), max(bar.minimum(), current - delta))
            if target == current:
                return False
            self._set_wheel_value(bar, target)
            return True

        lines = QApplication.wheelScrollLines()
        if lines <= 0:
            return False
        minimum, maximum = self._step_bounds
        step = min(maximum, max(minimum, lines * self._step_per_line))
        motion = self._motions.get(bar)
        base = motion.target if motion is not None else current
        target = min(bar.maximum(), max(bar.minimum(), base - delta * step / 120))
        if target == base:
            return motion is not None and current != round(target)
        if motion is not None:
            # Keep the current position and frame clock while the user adds input.
            motion.target = target
        elif round(target) == current:
            return False
        else:
            self._motions[bar] = _WheelMotion(float(current), target, self._clock.nsecsElapsed())
            if not self._frame.isActive():
                self._frame.start()
        return True
