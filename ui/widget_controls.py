"""挂件上缘的透明度、置顶及窗口操作控件。"""

from PySide6.QtCore import QEvent, QLineF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QCursor, QPainter, QPen
from PySide6.QtWidgets import (
    QApplication, QFrame, QGraphicsDropShadowEffect, QHBoxLayout, QLabel, QMenu, QPushButton, QSlider, QWidget,
)

from i18n import tr
from ui.theme import colors
from ui.widgets import IconLabel, button, icon, tint_button


MIN_BACKGROUND_OPACITY = 10
MIN_WIDGET_OPACITY = 60


class WidgetControls(QFrame):
    opacityChanged = Signal(int)
    pinRequested = Signal(bool)
    desktopRequested = Signal()
    returnRequested = Signal()
    closeRequested = Signal()
    weekRequested = Signal(int)
    todayRequested = Signal()
    autoHideRequested = Signal(bool)
    backgroundOnlyRequested = Signal(bool)
    outsideWeekRequested = Signal(bool)
    lockRequested = Signal(bool)
    lunchRequested = Signal(bool)
    weekendsRequested = Signal(bool)

    def __init__(self, opacity, parent=None, *, background_only=True):
        super().__init__(parent)
        self.setObjectName("widgetControls")
        self._overlay = False
        self._background_only = background_only
        self._shadow = QGraphicsDropShadowEffect(self, blurRadius=12, xOffset=0, yOffset=3)
        self._shadow.setColor(QColor(0, 0, 0, 85))
        self._shadow.setEnabled(False)
        self.setGraphicsEffect(self._shadow)
        self.setCursor(Qt.CursorShape.SizeAllCursor)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(9, 2, 7, 2)
        layout.setSpacing(7)
        self.grip = IconLabel(16)
        layout.addWidget(self.grip)
        self.previous = button(symbol="left", role="compact")
        self.previous.clicked.connect(lambda: self.weekRequested.emit(-1))
        layout.addWidget(self.previous)
        self.week_label = QLabel()
        self.week_label.setObjectName("widgetWeek")
        self.week_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.week_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        layout.addWidget(self.week_label)
        self.next = button(symbol="right", role="compact")
        self.next.clicked.connect(lambda: self.weekRequested.emit(1))
        layout.addWidget(self.next)
        self.today = button(role="compact")
        self.today.setObjectName("widgetToday")
        self.today.clicked.connect(self.todayRequested)
        layout.addWidget(self.today)
        self._week, self._week_count, self._is_current = 1, 1, False
        layout.addStretch()
        self.caption = QLabel()
        self.caption.setObjectName("opacityLabel")
        layout.addWidget(self.caption)
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(MIN_BACKGROUND_OPACITY if background_only else MIN_WIDGET_OPACITY, 100)
        self.slider.setPageStep(5)
        self.slider.setValue(opacity)
        self.slider.setFixedSize(76, 22)
        self.slider.setCursor(Qt.CursorShape.PointingHandCursor)
        self.caption.setBuddy(self.slider)
        layout.addWidget(self.slider)
        self.percent = QLabel(f"{self.slider.value()}%")
        self.percent.setObjectName("opacityLabel")
        self.percent.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.percent.setMinimumWidth(self.percent.fontMetrics().horizontalAdvance("100%"))
        layout.addWidget(self.percent)
        self.slider.valueChanged.connect(self._opacity_changed)

        self.lock = button(symbol="unlock", role="compact")
        self.lock.setCheckable(True)
        self.lock.clicked.connect(self.lockRequested)
        layout.addWidget(self.lock)
        self.pin = button(symbol="pin", role="compact")
        self.pin.setCheckable(True)
        self.pin.clicked.connect(self.pinRequested)
        layout.addWidget(self.pin)
        self.more = button(symbol="more", role="compact")
        self.menu = QMenu(self.more)
        self.desktop_action = self.menu.addAction("")
        self.desktop_action.setCheckable(True)
        self.desktop_action.triggered.connect(lambda: self.desktopRequested.emit())
        self.auto_hide_action = self.menu.addAction("")
        self.auto_hide_action.setCheckable(True)
        self.auto_hide_action.triggered.connect(self.autoHideRequested)
        self.background_only_action = self.menu.addAction("")
        self.background_only_action.setCheckable(True)
        self.background_only_action.setChecked(self._background_only)
        self.background_only_action.triggered.connect(self.backgroundOnlyRequested)
        self.menu.addSeparator()
        self.lunch_action = self.menu.addAction("")
        self.lunch_action.setCheckable(True)
        self.lunch_action.triggered.connect(self.lunchRequested)
        self.weekends_action = self.menu.addAction("")
        self.weekends_action.setCheckable(True)
        self.weekends_action.triggered.connect(self.weekendsRequested)
        self.outside_week_action = self.menu.addAction("")
        self.outside_week_action.setCheckable(True)
        self.outside_week_action.triggered.connect(self.outsideWeekRequested)
        self.menu.addSeparator()
        self.return_action = self.menu.addAction("", self.returnRequested.emit)
        self.close_action = self.menu.addAction("", self.closeRequested.emit)
        self.more.setMenu(self.menu)
        layout.addWidget(self.more)
        self.apply_theme()
        self.retranslate()

    def apply_theme(self):
        c = colors()
        frame = (f"background: {c['surface']}; border: 1px solid {c['divider']}; border-radius: 8px;"
                 if self._overlay else "background: transparent; border: none;")
        self.setStyleSheet(f"""
            QFrame#widgetControls {{ {frame} }}
            QLabel#opacityLabel {{ color: {c['muted']}; font-size: 11px; }}
            QLabel#widgetWeek {{ color: {c['text']}; font-weight: 600; }}
            QPushButton[role="compact"] {{ background: transparent; border: 1px solid transparent;
                padding: 2px 6px; font-size: 12px; border-radius: 5px; }}
            QPushButton[role="compact"]:hover, QPushButton#widgetToday:hover {{ background: {c['hover']}; }}
            QPushButton[role="compact"]:checked, QPushButton#widgetToday[currentWeek="false"] {{
                color: {c['accent']}; background: {c['accent_soft']}; }}
            QPushButton[role="compact"]:disabled {{ color: {c['hint']}; background: transparent; }}
            QPushButton#widgetToday[currentWeek="true"] {{ color: {c['muted']}; }}
            QPushButton[role="compact"]:focus {{ border-color: {c['accent']}; }}
            QPushButton[role="compact"]::menu-indicator {{ width: 0; height: 0; }}
            QSlider::groove:horizontal {{ height: 3px; background: {c['divider']}; border-radius: 1px; }}
            QSlider::sub-page:horizontal {{ background: {c['accent']}; border-radius: 1px; }}
            QSlider::handle:horizontal {{ width: 10px; margin: -4px 0; background: {c['surface']};
                border: 1px solid {c['accent']}; border-radius: 5px; }}
        """)
        self.grip.setIcon(icon("grip", c["hint"]))
        for control in (self.previous, self.next, self.lock, self.pin, self.more):
            tint_button(control)

    def retranslate_opacity(self):
        title = tr("widget.background_opacity" if self._background_only else "widget.opacity")
        tooltip = tr("widget.background_opacity_tooltip" if self._background_only else "widget.opacity_tooltip")
        self.caption.setText(title)
        self.slider.setAccessibleName(title if self._background_only else tr("widget.opacity_name"))
        self.slider.setToolTip(tooltip)

    def retranslate(self):
        self.grip.setToolTip(tr("widget.drag"))
        self.grip.setAccessibleName(tr("widget.drag"))
        self.today.setText(tr("widget.today"))
        for item, key in ((self.previous, "main.previous_week"), (self.next, "main.next_week"),
                          (self.today, "main.current_week")):
            item.setToolTip(tr(key))
            item.setAccessibleName(tr(key))
        self.set_week(self._week, self._week_count, self._is_current)
        self.retranslate_opacity()
        self.set_locked(self.lock.isChecked())
        self.pin.setText(tr("widget.pin"))
        self.pin.setAccessibleName(tr("widget.pin"))
        self.pin.setToolTip(tr("widget.unpin_tooltip" if self.pin.isChecked() else "widget.pin_tooltip"))
        self.more.setToolTip(tr("widget.more"))
        self.more.setAccessibleName(tr("widget.more"))
        self.desktop_action.setText(tr("widget.embed"))
        self.auto_hide_action.setText(tr("widget.auto_hide"))
        self.background_only_action.setText(tr("widget.background_only"))
        self.lunch_action.setText(tr("main.collapse_noon"))
        self.weekends_action.setText(tr("widget.hide_empty_weekends"))
        self.outside_week_action.setText(tr("main.show_outside_week"))
        self.return_action.setText(tr("widget.return"))
        self.close_action.setText(tr("widget.close"))

    def set_week(self, week, count, is_current):
        self._week, self._week_count, self._is_current = week, count, is_current
        self.week_label.setText(tr("main.week", week=week))
        self.week_label.setAccessibleName(self.week_label.text())
        self.week_label.setFixedWidth(max(self.week_label.fontMetrics().horizontalAdvance(tr("main.week", week=n))
                                          for n in range(1, count + 1)) + 4)
        self.previous.setEnabled(week > 1)
        self.next.setEnabled(week < count)
        if self.today.property("currentWeek") != is_current:
            self.today.setProperty("currentWeek", is_current)
            self.today.style().unpolish(self.today)
            self.today.style().polish(self.today)

    def _opacity_changed(self, value):
        self.percent.setText(f"{value}%")
        self.opacityChanged.emit(value)

    def set_background_only(self, enabled):
        self._background_only = enabled
        self.background_only_action.setChecked(enabled)
        self.slider.setMinimum(MIN_BACKGROUND_OPACITY if enabled else MIN_WIDGET_OPACITY)
        self.retranslate_opacity()

    def set_outside_week(self, enabled):
        self.outside_week_action.setChecked(enabled)

    def set_view_options(self, lunch_collapsed, hide_empty_weekends, *, has_lunch):
        self.lunch_action.setChecked(lunch_collapsed)
        self.lunch_action.setEnabled(has_lunch)
        self.weekends_action.setChecked(hide_empty_weekends)

    def set_locked(self, locked):
        self.lock.setChecked(locked)
        self.lock.setProperty("symbol", "lock" if locked else "unlock")
        text = tr("widget.unlock" if locked else "widget.lock")
        self.lock.setAccessibleName(text)
        self.lock.setToolTip(text)
        tint_button(self.lock)
        self.grip.setVisible(not locked)
        self.setCursor(Qt.CursorShape.ArrowCursor if locked else Qt.CursorShape.SizeAllCursor)

    def set_overlay(self, enabled):
        if enabled != self._overlay:
            self._overlay = enabled
            self._shadow.setEnabled(enabled)
            self.apply_theme()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.caption.setVisible(event.size().width() >= 560)

    def set_layer(self, pinned, embedded):
        self.pin.setChecked(pinned)
        self.pin.setToolTip(tr("widget.unpin_tooltip" if pinned else "widget.pin_tooltip"))
        tint_button(self.pin)
        self.desktop_action.setChecked(embedded)


class _ControlHotZone(QPushButton):
    def __init__(self, parent):
        super().__init__(parent)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        tone = "accent" if self.hasFocus() else "hint"
        painter.setBrush(QColor(colors()[tone]))
        mark = QRectF((self.width() - 33) / 2, (self.height() - 3) / 2, 33, 3)
        painter.drawRoundedRect(mark, 1.5, 1.5)


class WidgetControlDock(QWidget):
    """Reserve a narrow hit target while the full toolbar floats over the timetable."""

    def __init__(self, controls, parent):
        super().__init__(parent)
        self.controls = controls
        self.controls.setParent(parent)
        self._auto_hide = self._keyboard_active = False
        self.hot_zone = _ControlHotZone(self)
        self.hot_zone.clicked.connect(self._focus_controls)
        self.hot_zone.installEventFilter(self)
        self.controls.installEventFilter(self)
        self.controls.menu.aboutToHide.connect(self._schedule_hide)
        self._hide_timer = QTimer(self, interval=420, singleShot=True)
        self._hide_timer.timeout.connect(self._hide_controls)
        QApplication.instance().focusChanged.connect(self._focus_changed)
        self.retranslate()
        self.controls.hide()
        self.hot_zone.hide()
        self._sync_height()

    def retranslate(self):
        text = tr("widget.show_controls")
        self.hot_zone.setAccessibleName(text)
        self.hot_zone.setToolTip(text)

    def apply_theme(self):
        self.hot_zone.update()

    def set_auto_hide(self, enabled):
        self.controls.auto_hide_action.setChecked(enabled)
        if self._auto_hide == enabled:
            return
        self._auto_hide = enabled
        self.controls.set_overlay(enabled)
        self.hot_zone.setVisible(enabled)
        self._sync_height()
        if self.isVisible():
            self._reveal_controls()
            if enabled:
                self._schedule_hide()

    def _sync_height(self):
        height = 10 if self._auto_hide else self.controls.sizeHint().height()
        if self.height() != height or self.minimumHeight() != height:
            self.setFixedHeight(height)
        self._position_controls()

    def _position_controls(self):
        if self.width() > 0:
            height = self.controls.sizeHint().height()
            inset = 5 if self._auto_hide else 0
            self.controls.setGeometry(self.x() + inset, self.y(), self.width() - 2 * inset, height)
            self.hot_zone.setGeometry(self.rect())

    def _reveal_controls(self):
        self._hide_timer.stop()
        if self.isVisible():
            self._position_controls()
            self.controls.raise_()
            self.controls.show()

    def _schedule_hide(self):
        if self._auto_hide and self.isVisible():
            self._hide_timer.start()

    def _pointer_in_dock(self):
        position = QCursor.pos()
        return any(widget.isVisible() and widget.rect().contains(widget.mapFromGlobal(position))
                   for widget in (self.controls, self.hot_zone))

    def _hide_controls(self):
        if self._keyboard_active or self.controls.menu.isVisible():
            return
        if self._pointer_in_dock() or QApplication.mouseButtons() != Qt.MouseButton.NoButton:
            self._schedule_hide()
        else:
            self.controls.hide()

    def _focus_controls(self):
        self._reveal_controls()
        if not self._pointer_in_dock():
            self._keyboard_active = True
            self.controls.today.setFocus(Qt.FocusReason.TabFocusReason)

    def _focus_changed(self, previous, current):
        if self._keyboard_active and (current is None or not self.controls.isAncestorOf(current)):
            self._keyboard_active = False
            self._schedule_hide()

    def eventFilter(self, watched, event):
        if (watched in (self.hot_zone, self.controls) and self._auto_hide and self.isVisible()):
            if event.type() == QEvent.Type.Enter:
                self._reveal_controls()
            elif event.type() == QEvent.Type.Leave:
                self._schedule_hide()
        if watched == self.controls and event.type() in (QEvent.Type.LayoutRequest, QEvent.Type.StyleChange):
            self._sync_height()
        return super().eventFilter(watched, event)

    def moveEvent(self, event):
        super().moveEvent(event)
        self._position_controls()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._position_controls()

    def showEvent(self, event):
        super().showEvent(event)
        if not self._auto_hide:
            self._reveal_controls()
        else:
            self.hot_zone.show()

    def hideEvent(self, event):
        super().hideEvent(event)
        self._hide_timer.stop()
        self._keyboard_active = False
        self.controls.hide()


class WidgetResizeHandle(QWidget):
    pressed = Signal(object, object)
    dragged = Signal(object)
    released = Signal()

    def __init__(self, edges, cursor, parent):
        super().__init__(parent)
        self.edges = edges
        self.corner = edges == (Qt.Edge.RightEdge | Qt.Edge.BottomEdge)
        self.setCursor(cursor)
        self.hide()

    def retranslate(self):
        if self.corner:
            description = tr("widget.resize")
            self.setToolTip(description)
            self.setAccessibleName(description)

    def apply_theme(self):
        self.update()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.pressed.emit(self.edges, event.globalPosition().toPoint())
            event.accept()
        else:
            super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if event.buttons() & Qt.MouseButton.LeftButton:
            self.dragged.emit(event.globalPosition().toPoint())
            event.accept()
        else:
            super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.released.emit()
            event.accept()
        else:
            super().mouseReleaseEvent(event)

    def paintEvent(self, event):
        if self.corner:
            painter = QPainter(self)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            pen = QPen(QColor(colors()["hint"]), 1)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            painter.setPen(pen)
            far = self.width() - 5
            for length in (3, 6, 9):
                painter.drawLine(QLineF(far - length, far, far, far - length))
