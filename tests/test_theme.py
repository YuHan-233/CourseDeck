import unittest
from datetime import date

from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication, QMessageBox, QWidget

from models import make_semester
from ui.course_dialog import CourseDialog
from ui.next_class import NextClassCard
from ui.settings_dialog import PeriodsDialog, SemesterDialog
from ui.theme import COURSE_COLORS, DARK, DARK_COURSE_COLORS, LIGHT, apply_application_theme, colors, is_dark
from ui.toast import Toast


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

    def test_theme_text_contrast_in_light_dark_and_system_modes(self):
        self.assertEqual(set(DARK), set(LIGHT))
        self.assertNotEqual(DARK["accent"], DARK["accent_solid"])
        normal_backgrounds = ("bg", "surface", "sidebar", "header", "today", "today_hover", "accent_soft", "hover")
        pairs = [(foreground, background) for foreground in ("text", "muted", "hint", "accent", "danger")
                 for background in normal_backgrounds]
        pairs.extend((("warning_ink", "warning_bg"), ("on_accent_solid", "accent_solid"),
                      ("on_accent_solid", "accent_solid_hover")))
        for mode in ("light", "dark", "system"):
            apply_application_theme(self.app, mode)
            theme = colors()
            for foreground, background in pairs:
                with self.subTest(mode=mode, foreground=foreground, background=background):
                    self.assertGreaterEqual(contrast(theme[foreground], theme[background]), 4.5)
            palette = self.app.palette()
            self.assertEqual(palette.color(QPalette.ColorRole.Highlight), QColor(theme["accent_solid"]))
            self.assertEqual(palette.color(QPalette.ColorRole.HighlightedText), QColor(theme["on_accent_solid"]))
            self.assertEqual(palette.color(QPalette.ColorRole.Link), QColor(theme["accent"]))

    def test_course_palettes_keep_text_and_accent_distinct(self):
        for palette in (COURSE_COLORS, DARK_COURSE_COLORS):
            for key, (background, accent, ink) in palette.items():
                with self.subTest(color=key, fill=background):
                    self.assertGreaterEqual(contrast(background, ink), 4.5)
                    self.assertGreaterEqual(contrast(background, accent), 3)

    def test_editor_uses_solid_swatch_colors_with_readable_selection_checks(self):
        term = make_semester("Test Term", date(2026, 12, 7), 18)
        dialog = CourseDialog(term, 1)
        dialog.show()
        self.addCleanup(dialog.close)
        for mode, course_palette in (("light", COURSE_COLORS), ("dark", DARK_COURSE_COLORS)):
            apply_application_theme(self.app, mode)
            self.app.processEvents()
            theme = colors()
            save = dialog.save.grab()
            save_fill = save.toImage().pixelColor(QPoint(8, dialog.save.height() // 2) * save.devicePixelRatio())
            self.assertIn(save_fill, (QColor(theme["accent_solid"]), QColor(theme["accent_solid_hover"])))
            self.assertEqual(dialog.save.palette().color(QPalette.ColorRole.ButtonText),
                             QColor(theme["on_accent_solid"]))
            for swatch in dialog.color_group.buttons():
                with self.subTest(mode=mode, key=swatch.key):
                    swatch.setChecked(True)
                    pixmap = swatch.grab()
                    image = pixmap.toImage()
                    dpr = pixmap.devicePixelRatio()
                    fill = image.pixelColor(QPoint(15, 7) * dpr)
                    self.assertEqual(fill, QColor(course_palette[swatch.key][1]))
                    check = image.pixelColor(QPoint(13, 18) * dpr)
                    self.assertIn(check, (QColor("#000000"), QColor("#FFFFFF")))
                    self.assertGreaterEqual(contrast(fill, check), 4.5)
                    self.assertEqual(image.pixelColor(QPoint(15, 1) * dpr), QColor(theme["text"]))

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

    def test_toast_draws_a_distinct_panel_and_readable_action_in_both_themes(self):
        parent = QWidget()
        parent.resize(480, 280)
        self.addCleanup(parent.close)
        parent.show()
        toast = Toast(parent)
        toast.show_message("Course saved", "Undo", lambda: None)
        toast._fade.setCurrentTime(toast.FADE_MS)
        for mode, palette in (("light", LIGHT), ("dark", DARK)):
            with self.subTest(mode=mode):
                apply_application_theme(self.app, mode)
                toast.apply_theme()
                self.app.processEvents()
                grab = parent.grab()
                image = grab.toImage()
                for point, token in ((QPoint(4, toast.height() // 2), "toast_surface"),
                                     (QPoint(toast.width() // 2, 0), "toast_border")):
                    sample = toast.mapTo(parent, point) * grab.devicePixelRatio()
                    self.assertEqual(image.pixelColor(sample), QColor(palette[token]))
                message_text = toast.message.palette().color(QPalette.ColorRole.WindowText)
                action_text = toast.action_button.palette().color(QPalette.ColorRole.ButtonText)
                self.assertGreaterEqual(contrast(message_text, palette["toast_surface"]), 4.5)
                self.assertGreaterEqual(contrast(palette["toast_border"], palette["surface"]), 3)
                for token in ("toast_action", "toast_action_hover", "toast_action_pressed"):
                    self.assertGreaterEqual(contrast(action_text, palette[token]), 4.5)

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
