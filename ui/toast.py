"""Nonmodal feedback anchored to the bottom of the current window."""

from PySide6.QtCore import QEasingCurve, QEvent, QPropertyAnimation, QTimer, Qt
from PySide6.QtWidgets import QFrame, QGraphicsOpacityEffect, QHBoxLayout, QLabel

from ui.theme import colors
from ui.widgets import button


class Toast(QFrame):
    FADE_MS = 180
    HOLD_MS = 2500 - FADE_MS

    def __init__(self, parent):
        super().__init__(parent)
        self.setObjectName("courseDeckToast")
        self._action = None
        self._fading_out = False
        layout = QHBoxLayout(self)
        layout.setContentsMargins(13, 8, 11, 8)
        layout.setSpacing(10)
        self.message = QLabel()
        self.message.setObjectName("toastMessage")
        self.message.setTextFormat(Qt.TextFormat.PlainText)
        self.message.setWordWrap(True)
        layout.addWidget(self.message, 1)
        self.action_button = button()
        self.action_button.setObjectName("toastAction")
        self.action_button.clicked.connect(self._invoke_action)
        layout.addWidget(self.action_button)
        self._opacity = QGraphicsOpacityEffect(self, opacity=0.0)
        self.setGraphicsEffect(self._opacity)
        self._fade = QPropertyAnimation(self._opacity, b"opacity", self)
        self._fade.setEasingCurve(QEasingCurve.Type.InOutCubic)
        self._fade.setDuration(self.FADE_MS)
        self._fade.finished.connect(self._finish)
        self._timer = QTimer(self, interval=self.HOLD_MS, singleShot=True)
        self._timer.timeout.connect(self._dismiss)
        parent.installEventFilter(self)
        self.hide()
        self.apply_theme()

    def apply_theme(self):
        c = colors()
        self.setStyleSheet(f"""
            QFrame#courseDeckToast {{ background: {c['toast_surface']}; border: 1px solid {c['toast_border']};
                border-radius: 10px; }}
            QLabel#toastMessage {{ color: {c['toast_text']}; background: transparent; }}
            QPushButton#toastAction {{ border: 1px solid transparent; border-radius: 6px;
                background: {c['toast_action']}; color: {c['toast_action_text']}; font-weight: 600;
                padding: 4px 9px; }}
            QPushButton#toastAction:hover {{ background: {c['toast_action_hover']}; }}
            QPushButton#toastAction:pressed {{ background: {c['toast_action_pressed']}; }}
            QPushButton#toastAction:focus {{ border-color: {c['toast_action_text']}; }}
        """)

    def show_message(self, text, action_text="", action=None):
        self._fade.stop()
        self._fading_out = False
        self._action = action
        if self.isHidden():
            self._opacity.setOpacity(0)
        self.update_message(text, action_text)
        self.show()
        self.raise_()
        self._position()
        self._animate_to(1.0)
        self._timer.stop()
        if not self.underMouse():
            self._timer.start()

    def update_message(self, text, action_text=""):
        self.message.setText(text)
        self.setAccessibleName(text)
        self.action_button.setText(action_text)
        self.action_button.setAccessibleName(action_text)
        self.action_button.setVisible(bool(action_text and self._action))
        if self.isVisible():
            self._position()

    def _position(self):
        parent = self.parentWidget()
        width_limit = max(80, min(560, parent.width() - 32))
        margins = self.layout().contentsMargins()
        button_width = (self.action_button.sizeHint().width() + self.layout().spacing()
                        if not self.action_button.isHidden() else 0)
        self.message.setMaximumWidth(max(40, width_limit - button_width - margins.left() - margins.right()))
        self.setMaximumWidth(width_limit)
        width = min(width_limit, self.sizeHint().width())
        height = max(self.minimumSizeHint().height(), self.layout().heightForWidth(width))
        self.resize(width, height)
        self.move((parent.width() - self.width()) // 2, max(0, parent.height() - self.height() - 16))

    def _animate_to(self, goal):
        self._fade.stop()
        self._fade.setStartValue(self._opacity.opacity())
        self._fade.setEndValue(goal)
        self._fade.start()

    def _dismiss(self):
        self._timer.stop()
        self._fading_out = True
        self._animate_to(0.0)

    def _finish(self):
        if self._fading_out:
            self.clear()

    def clear(self):
        self._timer.stop()
        self._fade.stop()
        self._fading_out = False
        self._action = None
        self.hide()

    def _invoke_action(self):
        action = self._action
        if action is not None:
            self.clear()
            action()

    def enterEvent(self, event):
        super().enterEvent(event)
        self._timer.stop()
        if self._fading_out:
            self._fading_out = False
            self._animate_to(1.0)

    def leaveEvent(self, event):
        super().leaveEvent(event)
        if self.isVisible() and not self._fading_out:
            self._timer.start()

    def eventFilter(self, watched, event):
        if watched is self.parentWidget() and self.isVisible() and event.type() == QEvent.Type.Resize:
            self._position()
        return super().eventFilter(watched, event)
