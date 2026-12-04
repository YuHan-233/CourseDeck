from datetime import date, timedelta
import unittest
from unittest.mock import patch

from PySide6.QtCore import QCoreApplication, QEvent, QPoint, QSize, Qt
from PySide6.QtGui import QColor
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLineEdit, QVBoxLayout, QWidget

from i18n import get_language, set_language
from models import Course, make_semester
from ui.theme import apply_application_theme, colors
from ui.toast import Toast
from ui.widget_controls import MIN_BACKGROUND_OPACITY, MIN_WIDGET_OPACITY, WidgetControlDock, WidgetControls
from ui.widgets import MiniCalendar, brand_icon, icon


class ComponentTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.language = get_language()
        set_language("zh_CN")
        apply_application_theme(self.app, "light")
        self.window = QWidget()
        self.window.resize(640, 450)
        self.layout = QVBoxLayout(self.window)

    def tearDown(self):
        self.window.hide()
        self.window.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        set_language(self.language)
        apply_application_theme(self.app, "light")

    def show(self):
        self.window.show()
        self.app.processEvents()

    def test_mini_calendar_keeps_week_band_continuous_and_marks_dates_by_occurrence(self):
        calendar = MiniCalendar()
        calendar.setFixedWidth(180)
        self.layout.addWidget(calendar)
        self.show()
        start = date(2026, 8, 31)
        term = make_semester("Fall", start, 6)
        term.courses.extend([
            Course(name="Outside month", weekday=1, start_week=1, end_week=1),
            Course(name="Class", weekday=2, end_week=6, parity="odd"),
            Course(name="Event", weekday=4, kind="event", start_week=1, end_week=1),
            Course(name="Note", weekday=5, kind="note", end_week=6),
        ])
        calendar.select_week(start, start, start + timedelta(weeks=6, days=-1),
                             start + timedelta(days=1), semester=term)
        days = {day.day: day for day in calendar.days}
        self.assertEqual([day.day for day in calendar.days if day.in_week],
                         [start + timedelta(days=i) for i in range(7)])
        self.assertEqual([day.day for day in calendar.days if day.scheduled],
                         [date(2026, 9, 1), date(2026, 9, 3), date(2026, 9, 15), date(2026, 9, 29)])
        for mode in ("light", "dark"):
            apply_application_theme(self.app, mode)
            calendar.apply_theme()
            self.app.processEvents()
            left = days[date(2026, 9, 2)].geometry()
            right = days[date(2026, 9, 3)].geometry()
            pixels = calendar.grid.grab()
            dpr = pixels.devicePixelRatio()
            image = pixels.toImage()
            self.assertEqual(image.pixelColor(round((left.right() + right.left()) / 2 * dpr),
                                             round(left.center().y() * dpr)), QColor(colors()["accent_soft"]))
            self.assertTrue(all(calendar.grid.rect().contains(day.geometry()) for day in calendar.days))
            selected = days[date(2026, 9, 1)].geometry()
            center_x = round((selected.x() + selected.width() / 2) * dpr)
            for offset, token in ((18, "accent_solid"), (21, "accent_soft"),
                                  (24, "accent"), (27, "accent_soft")):
                self.assertEqual(image.pixelColor(center_x, round((selected.y() + offset) * dpr)),
                                 QColor(colors()[token]))
        set_language("en_US")
        calendar.retranslate()
        self.assertIn("Classes or events scheduled", days[date(2026, 9, 3)].accessibleName())
        calendar.select_week(start + timedelta(weeks=1), start, start + timedelta(weeks=6, days=-1),
                             semester=term)
        refreshed = calendar.grid.grab()
        self.assertNotEqual(refreshed.toImage().pixelColor(round((left.right() + right.left()) / 2 * dpr),
                                                          round(left.center().y() * dpr)),
                            QColor(colors()["accent_soft"]))

    def test_painted_icons_render_at_fractional_and_double_display_scales(self):
        for symbol, size, ink, probe_height in (
            (icon("dot", "#BF360C", 12), 12, "#BF360C", 0.5),
            (brand_icon(), 39, colors()["accent_solid"], 0.14),
        ):
            logical = QSize(size, size)
            for scale in (1.25, 1.5, 2.0):
                with self.subTest(size=size, scale=scale):
                    pixels = symbol.pixmap(logical, scale)
                    self.assertEqual(pixels.size(), logical * scale)
                    self.assertAlmostEqual(pixels.devicePixelRatio(), scale, delta=1 / size)
                    image = pixels.toImage()
                    self.assertEqual(image.pixelColor(0, 0).alpha(), 0)
                    self.assertEqual(image.pixelColor(image.width() // 2, int(image.height() * probe_height)),
                                     QColor(ink))

    def test_widget_controls_reveal_over_a_fixed_hot_zone_and_keep_toggles_in_sync(self):
        controls = WidgetControls(20, self.window)
        dock = WidgetControlDock(controls, self.window)
        self.layout.addWidget(dock)
        field = QLineEdit()
        self.layout.addWidget(field, 1)
        dock.set_auto_hide(True)
        self.show()
        self.assertEqual(controls.slider.value(), 20)
        self.assertTrue(controls.auto_hide_action.isChecked())
        self.assertTrue(controls.isHidden())
        initial = field.y()

        window = self.window.windowHandle()
        def expire_hide_timer():
            self.assertTrue(dock._hide_timer.isActive())
            dock._hide_timer.stop()
            dock._hide_timer.timeout.emit()

        with patch("ui.widget_controls.QCursor.pos") as cursor_pos:
            def move_pointer(point):
                cursor_pos.return_value = self.window.mapToGlobal(point)
                QTest.mouseMove(window, point)

            move_pointer(field.mapTo(self.window, field.rect().center()))
            move_pointer(dock.mapTo(self.window, dock.rect().center()))
            self.assertTrue(controls.isVisible())
            move_pointer(controls.mapTo(self.window, QPoint(controls.width() // 2, controls.height() - 3)))

            # The hot zone can deliver Leave after the overlay is already under the cursor.
            QCoreApplication.sendEvent(dock.hot_zone, QEvent(QEvent.Type.Leave))
            expire_hide_timer()
            self.assertTrue(controls.isVisible())
            self.assertEqual(field.y(), initial)
            move_pointer(QPoint(self.window.width() // 2, self.window.height() - 16))
            expire_hide_timer()
            self.assertTrue(controls.isHidden())
            self.assertEqual(field.y(), initial)

            dock.hot_zone.setFocus()
            QTest.keyClick(dock.hot_zone, Qt.Key.Key_Space)
            self.assertTrue(controls.today.hasFocus())
            field.setFocus()
            expire_hide_timer()
            self.assertTrue(controls.isHidden())

        dock.set_auto_hide(False)
        self.assertTrue(controls.isVisible())
        self.assertFalse(controls.auto_hide_action.isChecked())
        changes = []
        controls.backgroundOnlyRequested.connect(changes.append)
        controls.background_only_action.trigger()
        self.assertEqual(changes, [False])
        controls.set_background_only(False)
        self.assertFalse(controls.background_only_action.isChecked())
        self.assertEqual(controls.slider.accessibleName(), "挂件不透明度")

    def test_widget_opacity_slider_updates_range_value_and_label_when_switching_modes(self):
        controls = WidgetControls(20, self.window)
        changes = []
        controls.opacityChanged.connect(changes.append)

        self.assertEqual(controls.slider.minimum(), MIN_BACKGROUND_OPACITY)
        self.assertEqual(controls.slider.maximum(), 100)
        controls.slider.setValue(0)
        self.assertEqual(controls.slider.value(), MIN_BACKGROUND_OPACITY)
        self.assertEqual(controls.percent.text(), "10%")

        controls.set_background_only(False)
        self.assertEqual(controls.slider.minimum(), MIN_WIDGET_OPACITY)
        self.assertEqual(controls.slider.value(), MIN_WIDGET_OPACITY)
        self.assertEqual(controls.percent.text(), "60%")
        self.assertEqual(changes, [MIN_BACKGROUND_OPACITY, MIN_WIDGET_OPACITY])

        controls.set_background_only(True)
        self.assertEqual(controls.slider.minimum(), MIN_BACKGROUND_OPACITY)
        self.assertEqual(controls.slider.value(), MIN_WIDGET_OPACITY)
        self.assertEqual(changes, [MIN_BACKGROUND_OPACITY, MIN_WIDGET_OPACITY])

        restored = WidgetControls(20, self.window, background_only=False)
        self.assertFalse(restored.background_only_action.isChecked())
        self.assertEqual(restored.slider.value(), MIN_WIDGET_OPACITY)
        self.assertEqual(restored.percent.text(), "60%")

    def test_toast_keeps_focus_calls_optional_action_and_dismisses_automatically(self):
        field = QLineEdit()
        self.layout.addWidget(field)
        toast = Toast(self.window)
        self.show()
        field.setFocus()
        calls = []
        toast.show_message("Exported", "Open folder", lambda: calls.append(True))
        self.assertTrue(toast.isVisible())
        self.assertTrue(field.hasFocus())
        self.assertEqual(toast.geometry().center().x(), (self.window.width() - 1) // 2)
        self.assertTrue(toast.action_button.isVisible())
        toast.update_message("已导出", "打开目录")
        self.assertEqual(toast.message.text(), "已导出")
        toast.action_button.click()
        self.assertEqual(calls, [True])
        QTest.qWait(toast.FADE_MS + 40)
        self.assertTrue(toast.isHidden())

        toast.show_message("Saved")
        self.assertTrue(toast.action_button.isHidden())
        QTest.qWait(toast.HOLD_MS + toast.FADE_MS + 160)
        self.assertTrue(toast.isHidden())

    def test_toast_pauses_during_hover_and_restarts_on_leave(self):
        self.layout.addWidget(QLineEdit())
        with patch.object(Toast, "HOLD_MS", 160):
            toast = Toast(self.window)
        self.show()
        handle = self.window.windowHandle()
        QTest.mouseMove(handle, QPoint(10, 10))
        toast.show_message("Moved", "Undo", lambda: None)
        self.app.processEvents()
        QTest.mouseMove(handle, toast.action_button.mapTo(self.window, toast.action_button.rect().center()))
        self.assertFalse(toast._timer.isActive())
        QTest.qWait(toast._timer.interval() + toast.FADE_MS + 50)
        self.assertTrue(toast.isVisible())
        QTest.mouseMove(handle, QPoint(10, 10))
        self.assertTrue(toast._timer.isActive())
        self.assertTrue(toast.isVisible())
        QTest.qWait(toast._timer.interval() + toast.FADE_MS + 50)
        self.assertTrue(toast.isHidden())
