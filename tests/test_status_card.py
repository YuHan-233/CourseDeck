import unittest
from datetime import date, datetime
from unittest.mock import patch

from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QColor
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from i18n import get_language, set_language, tr
from models import Course, Semester, default_periods
from ui.next_class import NextClassCard
from ui.theme import apply_application_theme, apply_light_theme, course_colors, course_ink, is_dark


class StatusCardTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        apply_light_theme(cls.app)

    def setUp(self):
        self.addCleanup(set_language, get_language())
        set_language("zh_CN")
        self.card = NextClassCard()
        self.addCleanup(self.card.close)
        self.card.resize(176, 140)
        self.card.show()
        self.card._timer.stop()
        semester = Semester("term", "Term", date(2026, 8, 31), 18, default_periods(), courses=[
            Course(id="class", name="Class", start_period=1, end_period=2, color="mint_green"),
            Course(id="event", name="Event", kind="event", start_period=3, end_period=3, color="coral_orange"),
            Course(id="note", name="Note", kind="note", start_period=4, end_period=4),
        ])
        self.card.set_semester(semester)

    def refresh(self, hour, minute, second=0):
        self.card.refresh(datetime(2026, 8, 31, hour, minute, second))
        self.app.processEvents()

    def test_countdown_ticks_without_moving_caption(self):
        self.refresh(7, 59, 50)
        width = self.card.clock_label.width()
        caption_x = self.card.unit_label.x()
        metrics = self.card.clock_label.fontMetrics()
        self.assertEqual(len({metrics.horizontalAdvance(digit) for digit in "0123456789"}), 1)
        for second in range(50, 60):
            self.refresh(7, 59, second)
            text = f"00:00:{60 - second:02d}"
            self.assertEqual(self.card.clock_label.text(), text)
            self.assertEqual(self.card.clock_label.width(), width)
            self.assertEqual(self.card.unit_label.x(), caption_x)
            self.assertLessEqual(self.card.clock_label.fontMetrics().horizontalAdvance(text), width)

    def test_course_name_wraps_a_complete_word_onto_the_second_line(self):
        name = self.card.name_label
        name.setFixedWidth(name.fontMetrics().horizontalAdvance("程序设计 / Programmi"))
        name.set_detail("程序设计 / Programming")
        self.assertEqual(name.text(), "程序设计 /\nProgramming")

    def test_class_stays_active_across_period_break_and_opens_timetable(self):
        self.refresh(8, 50)
        self.assertEqual(self.card.title.text(), tr("item.in_class"))
        self.assertEqual(self.card.clock_label.text(), "00:50:00")
        self.assertTrue(self.card.progress.isVisible())
        self.assertEqual(self.card.progress.value(), 500)
        self.assertEqual(self.card.preview_label.toolTip(), tr("next.up_next", time="10:00", name="Event"))
        self.assertEqual(self.card.cursor().shape(), Qt.CursorShape.PointingHandCursor)
        activations = []
        self.card.course_activated.connect(activations.append)
        QTest.mouseClick(self.card.name_label, Qt.MouseButton.LeftButton)
        QTest.keyClick(self.card, Qt.Key.Key_Space)
        self.assertEqual(activations, ["class", "class"])

    def test_event_reminder_retranslates_and_ignores_cell_notes(self):
        self.refresh(9, 40)
        self.assertTrue(self.card.kind_label.isVisible())
        self.assertFalse(self.card.progress.isVisible())
        self.assertEqual(self.card.clock_label.text(), "00:20:00")
        self.refresh(10, 0)
        self.assertEqual(self.card.title.text(), tr("item.in_progress"))
        self.assertEqual(self.card.clock_label.text(), "00:45:00")
        self.assertEqual(self.card.progress.value(), 0)
        self.assertFalse(self.card.empty_label.isVisible())
        self.assertFalse(self.card.preview_label.isVisible())

        set_language("en_US")
        with patch("ui.next_class.datetime", wraps=datetime) as clock:
            clock.now.return_value = datetime(2026, 8, 31, 10, 10)
            self.card.retranslate()
        self.assertEqual(self.card.title.text(), "In progress")
        self.assertEqual(self.card.kind_label.text(), "Event")
        self.assertEqual(self.card.unit_label.text(), tr("next.until_end"))
        self.assertEqual(self.card.clock_label.toolTip(), tr("next.end_time", time="10:45"))
        self.assertEqual(self.card.accessibleDescription(), tr("next.show_in_timetable", name="Event"))

        self.refresh(10, 45)
        self.assertTrue(self.card.empty_label.isVisible())
        self.assertEqual(self.card.empty_label.text(), tr("next.finished"))
        self.assertFalse(self.card.kind_label.isVisible())
        self.assertFalse(self.card.progress.isVisible())
        self.assertEqual(self.card.cursor().shape(), Qt.CursorShape.ArrowCursor)

    def test_actionable_card_draws_its_course_accent_and_location_arrow(self):
        def palette_at(point):
            grab = self.card.grab()
            return grab.toImage().pixelColor(point * grab.devicePixelRatio())

        self.addCleanup(apply_light_theme, self.app)
        for mode in ("light", "dark", "system"):
            with self.subTest(mode=mode):
                apply_application_theme(self.app, mode)
                self.card.apply_theme()
                self.refresh(8, 50)
                arrow = self.card.action_icon
                rail = QPoint(5, self.card.height() // 2)
                progress = self.card.progress.mapTo(self.card, QPoint(8, 2))
                self.assertTrue(arrow.isVisible())
                self.assertGreater(arrow.x(), self.card.title.x() + self.card.title.width())
                active_color = QColor(course_colors("mint_green")[1])
                self.assertEqual(palette_at(rail), active_color)
                progress_color = active_color if is_dark() else QColor(course_ink("mint_green"))
                self.assertEqual(palette_at(progress), progress_color)

                self.refresh(9, 40)
                self.assertTrue(arrow.isVisible())
                self.assertEqual(self.card.accessibleDescription(), tr("next.show_in_timetable", name="Event"))
                self.assertEqual(palette_at(QPoint(5, self.card.height() // 2)), QColor(course_colors("coral_orange")[1]))

                self.refresh(10, 45)
                self.assertTrue(arrow.isHidden())
                self.assertNotEqual(palette_at(QPoint(5, self.card.height() // 2)), active_color)


if __name__ == "__main__":
    unittest.main()
