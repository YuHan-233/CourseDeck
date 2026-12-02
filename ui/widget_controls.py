"""挂件上缘的透明度、置顶及窗口操作控件。"""

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QMenu, QSlider

from i18n import tr
from ui.theme import colors
from ui.widgets import button, icon, tint_button


class WidgetControls(QFrame):
    opacityChanged = Signal(int)
    pinRequested = Signal(bool)
    desktopRequested = Signal()
    returnRequested = Signal()
    closeRequested = Signal()

    def __init__(self, opacity, parent=None):
        super().__init__(parent)
        self.setObjectName("widgetControls")
        self.setCursor(Qt.CursorShape.SizeAllCursor)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(9, 2, 7, 2)
        layout.setSpacing(7)
        self.grip = QLabel()
        self.grip.setPixmap(icon("grip", colors()["hint"]).pixmap(16, 16))
        layout.addWidget(self.grip)
        layout.addStretch()
        self.caption = QLabel()
        self.caption.setObjectName("opacityLabel")
        layout.addWidget(self.caption)
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(20, 100)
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

        self.pin = button(symbol="pin", role="compact")
        self.pin.setCheckable(True)
        self.pin.clicked.connect(self.pinRequested)
        layout.addWidget(self.pin)
        self.more = button(symbol="more", role="compact")
        self.menu = QMenu(self.more)
        self.desktop_action = self.menu.addAction("")
        self.desktop_action.setCheckable(True)
        self.desktop_action.triggered.connect(lambda: self.desktopRequested.emit())
        self.menu.addSeparator()
        self.return_action = self.menu.addAction("", self.returnRequested.emit)
        self.close_action = self.menu.addAction("", self.closeRequested.emit)
        self.more.setMenu(self.menu)
        layout.addWidget(self.more)
        self.retranslate()

    def retranslate(self):
        self.grip.setToolTip(tr("widget.drag"))
        self.caption.setText(tr("widget.opacity"))
        self.slider.setAccessibleName(tr("widget.opacity_name"))
        self.slider.setToolTip(tr("widget.opacity_tooltip"))
        self.pin.setText(tr("widget.pin"))
        self.pin.setToolTip(tr("widget.unpin_tooltip" if self.pin.isChecked() else "widget.pin_tooltip"))
        self.more.setToolTip(tr("widget.more"))
        self.more.setAccessibleName(tr("widget.more"))
        self.desktop_action.setText(tr("widget.embed"))
        self.return_action.setText(tr("widget.return"))
        self.close_action.setText(tr("widget.close"))

    def _opacity_changed(self, value):
        self.percent.setText(f"{value}%")
        self.opacityChanged.emit(value)

    def set_layer(self, pinned, embedded):
        self.pin.setChecked(pinned)
        self.pin.setToolTip(tr("widget.unpin_tooltip" if pinned else "widget.pin_tooltip"))
        tint_button(self.pin)
        self.desktop_action.setChecked(embedded)
