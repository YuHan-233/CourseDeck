import unittest
from datetime import date

from PySide6.QtCore import QDate, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog

from i18n import get_language, set_language, tr
from models import COLORS, Course, make_semester
from ui.course_dialog import CourseDialog
from ui.settings_dialog import PeriodsDialog, SemesterDialog
from ui.theme import apply_application_theme


class DialogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.addCleanup(set_language, get_language())
        set_language("zh_CN")
        self.semester = make_semester("Test term", date(2026, 11, 16), 5)
        self.course = Course(
            name="Algorithms", teacher="Ada Lovelace", location="Room 12",
            weekday=2, start_period=2, end_period=3, start_week=1, end_week=5,
            parity="odd", color="sky_blue",
        )
        self.event = Course(
            name="Review Event", weekday=2, start_period=4, end_period=4,
            start_week=2, end_week=2, color="mint_green", kind="event",
        )
        self.semester.courses.extend((self.course, self.event))

    def open_dialog(self, dialog):
        self.addCleanup(dialog.close)
        dialog.show()
        self.app.processEvents()
        return dialog

    def test_conflicts_follow_periods_weeks_parity_and_day(self):
        dialog = self.open_dialog(CourseDialog(self.semester, 3, weekday=2, period=2, end_period=4))
        self.assertEqual((dialog.start_edit.value(), dialog.end_edit.value()), (2, 4))
        self.assertEqual(dialog.period_summary.text(), "08:55 – 11:40 · 共 3 节")
        self.assertTrue(dialog.week_buttons["full"].isChecked())
        self.assertIn(self.course.name, dialog.conflicts.text())
        self.assertIn(self.event.name, dialog.conflicts.text())

        dialog.parity_edit.setCurrentIndex(dialog.parity_edit.findData("even"))
        self.assertFalse(any(button.isChecked() for button in dialog.week_buttons.values()))
        self.assertNotIn(self.course.name, dialog.conflicts.text())
        self.assertIn(self.event.name, dialog.conflicts.text())
        dialog.week_buttons["current"].click()
        self.assertEqual((dialog.first_week.value(), dialog.last_week.value()), (3, 3))
        self.assertEqual(dialog.parity_edit.currentData(), "all")
        self.assertTrue(dialog.week_buttons["current"].isChecked())
        self.assertIn(self.course.name, dialog.conflicts.text())
        self.assertNotIn(self.event.name, dialog.conflicts.text())

        dialog.day_edit.setCurrentIndex(2)
        self.assertTrue(dialog.conflicts.isHidden())
        dialog.day_edit.setCurrentIndex(1)
        period_text = dialog.start_edit.lineEdit()
        period_text.selectAll()
        QTest.keyClicks(period_text, "5")
        self.assertEqual(dialog.start_edit.value(), 5)
        self.assertEqual(dialog.period_summary.text(), "11:50 – 12:35 · 共 1 节")
        self.assertTrue(dialog.conflicts.isHidden())

        dialog.start_edit.setValue(2)
        self.assertIn(self.course.name, dialog.conflicts.text())
        dialog.name_edit.setText("New lecture")
        dialog.save.click()
        self.assertEqual(dialog.result(), QDialog.DialogCode.Accepted)
        self.assertEqual(dialog.result_course.name, "New lecture")

    def test_new_course_with_conflict_warning_uses_available_height(self):
        self.addCleanup(apply_application_theme, self.app, "light")
        area = self.app.primaryScreen().availableGeometry()
        available_height = max(240, area.height() - 68)
        self.semester.courses = [
            Course(name=f"Conflicting lesson number {number}", weekday=2,
                   start_period=number, end_period=number, end_week=5)
            for number in (2, 3)
        ]
        for theme in ("light", "dark", "system"):
            apply_application_theme(self.app, theme)
            for language in ("zh_CN", "en_US"):
                with self.subTest(theme=theme, language=language):
                    set_language(language)
                    dialog = self.open_dialog(CourseDialog(self.semester, 3, weekday=2, period=2, end_period=3))
                    self.assertTrue(dialog.conflicts.isVisible())
                    self.assertEqual(dialog.height(), min(710, available_height))
                    if available_height >= 710 and area.width() >= 542:
                        self.assertEqual(dialog.scroll.verticalScrollBar().maximum(), 0)
                    dialog.close()

    def test_smart_color_completion_type_and_language_refresh(self):
        dialog = self.open_dialog(CourseDialog(self.semester, 3))
        self.assertEqual(COLORS[dialog.color_group.checkedId()], "lavender")
        dialog.name_edit.setText(" algorithms ")
        self.assertEqual(COLORS[dialog.color_group.checkedId()], self.course.color)
        dialog.color_group.button(COLORS.index("mist_blue")).click()
        dialog.name_edit.setText("Algorithms")
        self.assertEqual(COLORS[dialog.color_group.checkedId()], "mist_blue")
        for control, expected in (
            (dialog.name_edit, self.course.name), (dialog.location_edit, self.course.location),
            (dialog.teacher_edit, self.course.teacher),
        ):
            model = control.completer().model()
            self.assertIn(expected, [model.index(row, 0).data() for row in range(model.rowCount())])

        note = self.open_dialog(CourseDialog(self.semester, 3, kind="note"))
        self.assertTrue(note.teacher_field.isHidden())
        self.assertEqual((note.first_week.value(), note.last_week.value()), (3, 3))
        note.kind_group.button(0).click()
        self.assertTrue(note.teacher_field.isVisible())
        for shortcut, bounds in (("first", (1, 3)), ("last", (4, 5)), ("full", (1, 5))):
            note.week_buttons[shortcut].click()
            self.assertEqual((note.first_week.value(), note.last_week.value()), bounds)
            self.assertEqual([name for name, button in note.week_buttons.items() if button.isChecked()], [shortcut])

        for language, shortcut, day in (("zh_CN", "仅本周", "星期一"), ("en_US", "This Week", "Monday")):
            set_language(language)
            note.retranslate()
            self.assertEqual(note.week_buttons["current"].text(), shortcut)
            self.assertEqual(note.day_edit.currentText(), day)
            self.assertEqual(note.teacher_edit.accessibleName(), tr("course.teacher"))
            self.assertEqual(note.period_summary.text(), tr("course.period_summary.one", start="08:00", end="08:45",
                                                           count=1))

    def test_copy_seeds_a_new_record_without_editing_the_source(self):
        dialog = self.open_dialog(CourseDialog(self.semester, 3, course=self.course))
        self.assertTrue(dialog.conflicts.isHidden())
        dialog.name_edit.setText("Algorithms draft")
        dialog.copy.click()
        self.assertEqual(dialog.result(), QDialog.DialogCode.Accepted)
        self.assertEqual(self.semester.courses[0].name, "Algorithms")
        self.assertIsNone(dialog.result_course)

        copy = self.open_dialog(CourseDialog(self.semester, 3, template=dialog.copy_course))
        self.assertEqual(copy.windowTitle(), tr("course.title.new.course"))
        self.assertEqual((copy.start_edit.value(), copy.end_edit.value()), (2, 3))
        self.assertIn(self.course.name, copy.conflicts.text())
        copy.day_edit.setCurrentIndex(3)
        copy.save.click()
        self.assertEqual(copy.result(), QDialog.DialogCode.Accepted)
        self.assertNotEqual(copy.result_course.id, self.course.id)
        self.assertEqual(copy.result_course.name, "Algorithms draft")
        self.assertEqual(copy.result_course.teacher, "Ada Lovelace")
        self.assertEqual(copy.result_course.parity, "odd")

    def test_clicking_period_editor_tracks_rows_after_insert_and_remove(self):
        dialog = self.open_dialog(PeriodsDialog(self.semester))
        self.assertEqual(dialog.table.currentRow(), 0)
        self.assertEqual(dialog.table.verticalScrollBar().value(), 0)
        self.assertGreaterEqual(dialog._time(0, 1).height(), dialog._time(0, 1).sizeHint().height())
        dialog.table.scrollToItem(dialog.table.item(5, 0))
        self.app.processEvents()
        row_editor = dialog._time(5, 1).lineEdit()
        QTest.mouseClick(row_editor, Qt.MouseButton.LeftButton)
        self.assertEqual(dialog.table.currentRow(), 5)

        dialog.before_button.click()
        self.assertEqual(dialog.table.currentRow(), 5)
        dialog.table.scrollToItem(dialog.table.item(6, 0))
        self.app.processEvents()
        QTest.mouseClick(row_editor, Qt.MouseButton.LeftButton)
        self.assertEqual(dialog.table.currentRow(), 6)
        dialog.after_button.click()
        self.assertEqual(dialog.table.currentRow(), 7)
        dialog.delete_button.click()
        self.assertEqual(dialog.table.rowCount(), len(self.semester.periods) + 1)
        QTest.mouseClick(row_editor, Qt.MouseButton.LeftButton)
        self.assertEqual(dialog.table.currentRow(), 6)
        dialog.delete_button.click()
        self.assertEqual(dialog.table.rowCount(), len(self.semester.periods))
        self.assertEqual(dialog.table.item(6, 0).data(Qt.ItemDataRole.UserRole), 7)

    def test_period_dialog_can_hide_lunch_and_reenable_its_display_rows(self):
        dialog = self.open_dialog(PeriodsDialog(self.semester))
        self.assertTrue(dialog.show_lunch.isChecked())
        self.assertEqual(dialog.lunch_rows_edit.value(), self.semester.lunch_rows)
        dialog.show_lunch.click()
        self.assertFalse(dialog.lunch_rows_edit.isEnabled())
        self.assertFalse(dialog.lunch_edit.isEnabled())
        dialog.save.click()
        self.assertEqual(dialog.result(), QDialog.DialogCode.Accepted)
        self.assertEqual(dialog.lunch_rows_value, 0)
        self.semester.lunch_rows = dialog.lunch_rows_value
        restored = self.open_dialog(PeriodsDialog(self.semester))
        self.assertFalse(restored.show_lunch.isChecked())
        restored.show_lunch.click()
        restored.lunch_rows_edit.setValue(4)
        restored.save.click()
        self.assertEqual(restored.lunch_rows_value, 4)

    def test_monday_alignment_on_calendar_selection_and_save(self):
        dialog = self.open_dialog(SemesterDialog(self.semester))
        calendar = dialog.monday_edit.calendarWidget()
        calendar.clicked.emit(QDate(2026, 12, 5))
        self.assertEqual(dialog.monday_edit.date(), QDate(2026, 11, 30))

        dialog.monday_edit.setDate(QDate(2026, 12, 9))
        self.assertEqual(dialog.hint.text(), tr("settings.term.monday_align", date=date(2026, 12, 7)))
        dialog.save.click()
        self.assertEqual(dialog.result(), QDialog.DialogCode.Accepted)
        self.assertEqual(dialog.monday_value, date(2026, 12, 7))
