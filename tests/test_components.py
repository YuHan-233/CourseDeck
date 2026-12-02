from datetime import date, timedelta
import unittest

from PySide6.QtCore import QCoreApplication, QEvent, QPoint, Qt
from PySide6.QtGui import QColor
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLineEdit, QVBoxLayout, QWidget

from i18n import get_language, set_language
from models import Course, make_semester
from ui.theme import apply_application_theme, colors
from ui.toast import Toast
from ui.widget_controls import MIN_WIDGET_OPACITY, WidgetControlDock, WidgetControls
from ui.widgets import MiniCalendar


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
            self.assertEqual(pixels.toImage().pixelColor(round((left.right() + right.left()) / 2 * dpr),
                                                        round(left.center().y() * dpr)),
                             QColor(colors()["accent_soft"]))
        set_language("en_US")
        calendar.retranslate()
        self.assertIn("Classes or events scheduled", days[date(2026, 9, 3)].accessibleName())
        calendar.select_week(start + timedelta(weeks=1), start, start + timedelta(weeks=6, days=-1),
                             semester=term)
        refreshed = calendar.grid.grab()
        self.assertNotEqual(refreshed.toImage().pixelColor(round((left.right() + right.left()) / 2 * dpr),
                                                          round(left.center().y() * dpr)),
                            QColor(colors()["accent_soft"]))

    def test_widget_controls_reveal_over_a_fixed_hot_zone_and_keep_toggles_in_sync(self):
        controls = WidgetControls(20, self.window)
        dock = WidgetControlDock(controls, self.window)
        self.layout.addWidget(dock)
        field = QLineEdit()
        self.layout.addWidget(field, 1)
        dock.set_auto_hide(True)
        self.show()
        self.assertEqual(controls.slider.value(), MIN_WIDGET_OPACITY)
        self.assertTrue(controls.auto_hide_action.isChecked())
        self.assertTrue(controls.isHidden())
        initial = field.y()

        # Enter the top hit area from the course area through the actual window.
        window = self.window.windowHandle()
        QTest.mouseMove(window, field.mapTo(self.window, field.rect().center()))
        QTest.mouseMove(window, dock.mapTo(self.window, dock.rect().center()))
        self.assertTrue(controls.isVisible())
        QTest.qWait(dock._hide_timer.interval() + 30)
        self.assertTrue(controls.isVisible())
        self.assertEqual(field.y(), initial)
        QTest.mouseMove(window, QPoint(self.window.width() // 2, self.window.height() - 16))
        QTest.qWait(dock._hide_timer.interval() + 120)
        self.assertTrue(controls.isHidden())
        self.assertEqual(field.y(), initial)

        dock.hot_zone.setFocus()
        QTest.keyClick(dock.hot_zone, Qt.Key.Key_Space)
        self.assertTrue(controls.today.hasFocus())
        field.setFocus()
        QTest.qWait(dock._hide_timer.interval() + 120)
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
