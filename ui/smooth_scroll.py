"""Planner scrollbars and pixel-based wheel scrolling for Qt scroll areas."""

from PySide6.QtCore import QEasingCurve, QEvent, QObject, QRectF, QSignalBlocker, QTimer, Qt, QVariantAnimation, Signal
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QApplication, QScrollBar, QStyle, QStyleOptionSlider

from ui.theme import colors


_HORIZONTAL = Qt.Orientation.Horizontal
_VERTICAL = Qt.Orientation.Vertical
_RUNNING = QVariantAnimation.State.Running
_SCROLL_KEYS = (Qt.Key.Key_Up, Qt.Key.Key_Down, Qt.Key.Key_Left, Qt.Key.Key_Right,
                Qt.Key.Key_PageUp, Qt.Key.Key_PageDown, Qt.Key.Key_Home, Qt.Key.Key_End)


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
            QScrollBar:vertical { width: 12px; }
            QScrollBar:horizontal { height: 10px; }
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


class SmoothScroll(QObject):
    """Animate discrete wheel input and yield immediately to direct scroll input."""

    def __init__(self, area, *, step_per_line, step_bounds, orientation=None):
        super().__init__(area)
        self._orientation = orientation
        self._step_per_line = step_per_line
        self._step_bounds = step_bounds
        self._bars = {}
        self._animations = {}
        self._wheel_write = None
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
            animation = QVariantAnimation(self)
            animation.setDuration(185)
            animation.setEasingCurve(QEasingCurve.Type.OutCubic)
            animation.valueChanged.connect(lambda value, current=bar: self._set_wheel_value(current, round(value)))
            self._animations[bar] = animation
            bar.installEventFilter(self)
            bar.rangeChanged.connect(self.cancel)
            bar.sliderPressed.connect(self.cancel)
            bar.actionTriggered.connect(self.cancel)
            bar.value_requested.connect(self.cancel)
            bar.valueChanged.connect(lambda value, current=bar: self._value_changed(current, value))

    @property
    def is_animating(self):
        return any(animation.state() == _RUNNING for animation in self._animations.values())

    @property
    def is_wheel_write(self):
        return self._wheel_write is not None

    def cancel(self):
        for animation in self._animations.values():
            animation.stop()

    def _value_changed(self, bar, value):
        if self._wheel_write != (bar, value):
            self.cancel()

    def _set_wheel_value(self, bar, value):
        self._wheel_write = (bar, value)
        try:
            QScrollBar.setValue(bar, value)
        finally:
            self._wheel_write = None

    def eventFilter(self, watched, event):
        kind = event.type()
        if kind == QEvent.Type.Wheel and watched is not self.parent():
            bar = watched if isinstance(watched, AnimatedScrollBar) else None
            self.wheel(event, bar)
            # Skip the viewport's default wheel handling while allowing ignored events to bubble.
            return True
        if kind in (QEvent.Type.Hide, QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonDblClick):
            self.cancel()
        elif kind == QEvent.Type.KeyPress and event.key() in _SCROLL_KEYS:
            self.cancel()
        return False

    def wheel(self, event, source_bar=None):
        pixel = event.pixelDelta()
        precise = not pixel.isNull()
        if precise:
            self.cancel()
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
        animation = self._animations[bar]
        running = animation.state() == _RUNNING
        base = animation.endValue() if running else current
        if precise:
            distance = delta
        else:
            lines = QApplication.wheelScrollLines()
            if lines <= 0:
                return False
            minimum, maximum = self._step_bounds
            step = min(maximum, max(minimum, lines * self._step_per_line))
            distance = delta * step / 120
        target = min(bar.maximum(), max(bar.minimum(), base - distance))
        if target == base:
            return running and current != round(target)
        if round(target) == current:
            animation.stop()
            return running
        if precise:
            self._set_wheel_value(bar, target)
        else:
            animation.stop()
            # Updating QVariantAnimation's endpoints can emit valueChanged before start().
            with QSignalBlocker(animation):
                animation.setStartValue(float(current))
                animation.setEndValue(float(target))
                animation.setCurrentTime(0)
            animation.start()
        return True
