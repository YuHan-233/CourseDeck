import unittest
from datetime import date

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication, QMessageBox

from models import make_semester
from ui.course_dialog import CourseDialog
from ui.next_class import NextClassCard
from ui.settings_dialog import PeriodsDialog, SemesterDialog
from ui.theme import DARK, DARK_COURSE_COLORS, LIGHT, apply_application_theme, colors, is_dark


def luminance(color):
    rgb = QColor(color).getRgbF()[:3]
    linear = [channel / 12.92 if channel <= .04045 else ((channel + .055) / 1.055) ** 2.4
              for channel in rgb]
    return sum(channel * weight for channel, weight in zip(linear, (.2126, .7152, .0722)))


def contrast(first, second):
    low, high = sorted((luminance(first), luminance(second)))
    return (high + .05) / (low + .05)


class ThemeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.addCleanup(apply_application_theme, self.app, "light")

    def test_dark_course_palette_keeps_text_and_accent_distinct(self):
        self.assertEqual(set(DARK), set(LIGHT))
        for background, accent, ink in DARK_COURSE_COLORS.values():
            self.assertGreaterEqual(contrast(background, ink), 4.5)
            self.assertGreaterEqual(contrast(background, accent), 3)
        for theme in (LIGHT, DARK):
            for foreground, background in (("text", "surface"), ("muted", "surface"), ("hint", "surface"),
                                           ("warning_ink", "warning_bg"), ("on_accent", "accent")):
                self.assertGreaterEqual(contrast(theme[foreground], theme[background]), 4.5)

    def test_existing_dialogs_and_status_card_refresh_in_place(self):
        apply_application_theme(self.app, "light")
        term = make_semester("Test Term", date(2026, 12, 7), 18)
        widgets = (NextClassCard(), CourseDialog(term, 1), SemesterDialog(term), PeriodsDialog(term))
        message = QMessageBox()
        message.setText("A regular confirmation")
        for widget in (*widgets, message):
            widget.show()
            self.addCleanup(widget.close)
        self.app.processEvents()

        for mode, palette in (("dark", DARK), ("light", LIGHT), ("dark", DARK)):
            apply_application_theme(self.app, mode)
            self.app.processEvents()
            self.assertEqual(colors(), palette)
            for widget in widgets:
                self.assertTrue(widget.isVisible())
                self.assertIn(palette["surface"], widget.styleSheet())
            self.assertEqual(message.palette().color(QPalette.ColorRole.Window), QColor(palette["bg"]))

    def test_system_mode_releases_the_explicit_override(self):
        apply_application_theme(self.app, "system")
        system = self.app.styleHints().colorScheme()
        apply_application_theme(self.app, "light" if system == Qt.ColorScheme.Dark else "dark")
        self.assertNotEqual(is_dark(), system == Qt.ColorScheme.Dark)
        apply_application_theme(self.app, "system")
        self.assertEqual(self.app.styleHints().colorScheme(), system)
        self.assertEqual(is_dark(), system == Qt.ColorScheme.Dark)


if __name__ == "__main__":
    unittest.main()
