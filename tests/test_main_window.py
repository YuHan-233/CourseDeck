import ast
import ctypes
from datetime import date, datetime, time, timedelta
from pathlib import Path
from string import Formatter
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from PySide6.QtCore import QCoreApplication, QEvent, QPoint, QRect, QTime, QTimer, Qt
from PySide6.QtGui import QColor, QContextMenuEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QComboBox, QFileDialog, QFrame, QMenu, QStyle, QStyleOptionComboBox, QWidget

from i18n import _MESSAGES, set_language, tr
from main import Tray
from models import Course, Schedule, default_periods, make_semester
from storage import export_csv, load_schedule
from ui.course_dialog import CourseDialog
from ui.desktop import set_frost
from ui.main_window import DATA_PAGE, TERM_PAGE, LEFT, RIGHT, TOP, BOTTOM, MainWindow, RECORD_KIND_ROLE
from ui.settings_dialog import PeriodsDialog, SemesterDialog
from ui.theme import apply_light_theme, colors, is_dark


ROOT = Path(__file__).resolve().parents[1]


class DesktopThemeTests(unittest.TestCase):
    def test_frost_requests_rounded_corners_and_restores_default(self):
        preferences = []

        def set_attribute(hwnd, key, pointer, size):
            if key == 33:
                preferences.append(ctypes.cast(pointer, ctypes.POINTER(ctypes.c_int)).contents.value)
                return -1  # Older systems can lack corner support while the Qt surface still rounds.
            return 0

        with (patch("ui.desktop.os") as system, patch("ui.desktop._user32") as user32,
              patch("ui.desktop.ctypes.WinDLL", create=True), patch("ui.desktop._bind") as bind,
              patch("ui.desktop._dwm_set_attribute", return_value=set_attribute)):
            system.name = "nt"
            system.getpid.return_value = 42
            user32.return_value.process_id.return_value = 42
            bind.return_value.return_value = 0
            self.assertTrue(set_frost(123, True, dark=True))
            self.assertTrue(set_frost(123, False, dark=False))
        self.assertEqual(preferences, [2, 0])


class MainWindowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        apply_light_theme(cls.app)

    def setUp(self):
        set_language("zh_CN")
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "schedule.json"
        today = date.today()
        monday = today - timedelta(days=today.weekday(), weeks=1)
        term = make_semester("Test Term", monday, 18)
        self.original = Course(name="Compiler Design", weekday=2, location="A 302", start_period=2,
                               end_period=3, color="mint_green")
        term.courses.append(self.original)
        self.window = self.open_window(Schedule([term], term.id))

    def open_window(self, schedule, *, show=True):
        window = MainWindow(schedule, self.path)
        self.addCleanup(self.dispose_window, window)
        if show:
            window.show()
            self.app.processEvents()
        return window

    def dispose_window(self, window):
        window.geometry_timer.stop()
        window.hide()
        window.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.app.processEvents()

    def cell_point(self, day, period):
        table = self.window.table
        return QPoint((table._day_edges[day - 1] + table._day_edges[day]) // 2 - table.horizontalScrollBar().value(),
                      table._row_tops[period - 1] + table._row_heights[period - 1] // 2 -
                      table.verticalScrollBar().value())

    def context_menu(self, widget, point):
        event = QContextMenuEvent(QContextMenuEvent.Reason.Mouse, point, widget.mapToGlobal(point))
        QApplication.sendEvent(widget, event)
        menu = QApplication.activePopupWidget()
        self.assertIsInstance(menu, QMenu)
        return menu

    def drive_editor(self, action, check, dialog_type=CourseDialog):
        seen = []

        def inspect():
            dialog = QApplication.activeModalWidget()
            try:
                self.assertIsInstance(dialog, dialog_type)
                check(dialog)
                seen.append(True)
            except Exception as error:
                seen.append(error)
            finally:
                if dialog and dialog.isVisible():
                    dialog.reject()

        QTimer.singleShot(0, inspect)
        action()
        self.assertTrue(seen, "The course editor did not open.")
        if isinstance(seen[0], Exception):
            raise seen[0]

    def test_drag_range_opens_prefilled_editor(self):
        table = self.window.table
        viewport = table.viewport()
        start, end = self.cell_point(1, 1), self.cell_point(1, 3)
        QTest.mousePress(viewport, Qt.MouseButton.LeftButton, pos=start)
        QTest.mouseMove(viewport, end)

        def check(dialog):
            self.assertEqual(dialog.day_edit.currentIndex(), 0)
            self.assertEqual((dialog.start_edit.value(), dialog.end_edit.value()), (1, 3))

        self.drive_editor(lambda: QTest.mouseRelease(viewport, Qt.MouseButton.LeftButton, pos=end), check)

    def test_context_copy_preserves_fields_and_saves_a_new_id(self):
        card = self.window.table._cards[self.original.id]
        menu = self.context_menu(card, card.rect().center())
        edit, copy, palette, *_ = menu.actions()
        self.assertEqual(edit.text(), tr("main.context.edit"))
        self.assertEqual(len(palette.menu().actions()), 8)

        def check(dialog):
            self.assertIsNone(dialog.original)
            self.assertEqual(dialog.name_edit.text(), self.original.name)
            self.assertEqual(dialog.location_edit.text(), self.original.location)
            self.assertIn(self.original.name, dialog.conflicts.text())
            dialog.day_edit.setCurrentIndex(2)
            self.assertFalse(dialog.conflicts.isVisible())
            dialog.save.click()

        self.drive_editor(lambda: QTest.mouseClick(menu, Qt.MouseButton.LeftButton,
                                                  pos=menu.actionGeometry(copy).center()), check)
        original, duplicate = load_schedule(self.path).active.courses
        self.assertEqual(original, self.original)
        self.assertNotEqual(duplicate.id, original.id)
        self.assertEqual((duplicate.weekday, duplicate.name, duplicate.color), (3, original.name, original.color))

    def test_empty_cell_menu_preselects_note(self):
        table = self.window.table
        menu = self.context_menu(table.viewport(), self.cell_point(1, 1))
        note = menu.actions()[2]

        def check(dialog):
            self.assertEqual(dialog.windowTitle(), tr("course.title.new.note"))
            self.assertTrue(dialog.teacher_field.isHidden())

        self.drive_editor(lambda: QTest.mouseClick(menu, Qt.MouseButton.LeftButton,
                                                  pos=menu.actionGeometry(note).center()), check)

    def test_live_card_reveals_today_in_the_timetable(self):
        term = self.window.semester
        today = date.today()
        course = Course(name="Today", weekday=today.isoweekday())
        term.courses.append(course)
        self.window.refresh()
        self.window.set_week(1)
        self.window.next_class.refresh(datetime.combine(today, time(8, 20)))
        self.assertEqual(self.window.next_class.title.text(), tr("item.in_class"))
        QTest.mouseClick(self.window.next_class, Qt.MouseButton.LeftButton)
        self.assertEqual(self.window.week, 2)
        self.assertTrue(self.window.table._cards[course.id].flashing)

    def test_modes_resize_and_restore_preferences(self):
        window = self.window
        window.showMaximized()
        self.app.processEvents()
        window.toggle_widget()
        self.app.processEvents()
        self.assertFalse(window.isMaximized())
        window.setGeometry(QRect(20, 40, 630, 400))
        self.app.processEvents()
        drags = (
            (RIGHT, QPoint(34, 0), QRect(20, 40, 664, 400)),
            (BOTTOM, QPoint(0, 26), QRect(20, 40, 664, 426)),
            (LEFT | TOP, QPoint(-12, -18), QRect(8, 22, 676, 444)),
            (RIGHT | BOTTOM, QPoint(-2000, -2000), QRect(QPoint(8, 22), window.minimumSize())),
        )
        for edges, delta, expected in drags:
            handle = window.resize_handles[edges]
            point = handle.rect().center()
            QTest.mousePress(handle, Qt.MouseButton.LeftButton, pos=point)
            QTest.mouseMove(handle, point + delta)
            QTest.mouseRelease(handle, Qt.MouseButton.LeftButton, pos=point)
            self.app.processEvents()
            self.assertEqual(window.widget_screen_geometry(), expected)
        widget = window.widget_screen_geometry()
        window.compact.next.click()
        self.assertEqual(window.week, 3)
        window.compact.today.click()
        self.assertEqual(window.week, 2)
        window.toggle_widget()
        self.assertTrue(window.isMaximized())
        window.lunch_button.click()
        window.weekend_button.click()
        window.save_window_geometry()
        window.hide()
        restored = self.open_window(window.schedule)
        self.assertTrue(restored.isMaximized())
        self.assertTrue(restored.lunch_collapsed)
        self.assertTrue(restored.hide_empty_weekends)
        restored.toggle_widget()
        self.assertEqual(restored.widget_screen_geometry(), widget)

    def test_language_and_schema_v1_example(self):
        sample = load_schedule(ROOT / "data" / "schedule.example.json")
        self.assertTrue(sample.active.periods)
        for key, pair in _MESSAGES.items():
            self.assertEqual(len(pair), 2, key)
            if key not in {"course.period_suffix", "course.week_suffix",
                           "settings.periods.lunch_prefix", "settings.periods.lunch_suffix"}:
                self.assertTrue(all(pair), key)
            fields = [{field for _, field, _, _ in Formatter().parse(value) if field} for value in pair]
            self.assertEqual(*fields, key)
        for path in (*ROOT.joinpath("ui").glob("*.py"), ROOT / "planner.py"):
            with self.subTest(file=path.name):
                for call in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                    if (isinstance(call, ast.Call) and isinstance(call.func, ast.Name) and call.func.id == "tr"
                            and call.args and isinstance(call.args[0], ast.Constant)):
                        self.assertIn(call.args[0].value, _MESSAGES)
        for language in ("en_US", "zh_CN"):
            self.window.toggle_language()
            self.assertEqual(load_schedule(self.path).settings.language, language)
            self.assertEqual(self.window.weekend_button.text(), tr("main.hide_weekends"))
            self.assertEqual(self.window.compact.week_label.text(), tr("main.week", week=2))
            self.assertEqual(self.window.remove_term_button.text(), tr("main.card.remove_term.action"))

    def test_removing_a_term_selects_its_neighbor_and_keeps_the_last(self):
        window = self.window
        self.assertFalse(window.remove_term_button.isEnabled())
        old_term = window.semester
        after = make_semester("Following term", old_term.monday, 4)
        window.schedule.semesters.append(after)
        window.refresh()
        self.assertTrue(window.remove_term_button.isEnabled())
        with patch("ui.main_window.confirm_removal", return_value=False):
            window.remove_term_button.click()
        self.assertEqual(window.semester.id, old_term.id)
        with patch("ui.main_window.confirm_removal", return_value=True) as confirm:
            window.remove_term_button.click()
            self.assertIn(old_term.name, confirm.call_args.args[1])
        self.assertEqual(load_schedule(self.path).active_id, after.id)
        self.assertFalse(window.remove_term_button.isEnabled())

    def test_long_combo_label_leaves_room_for_its_arrow(self):
        self.window.semester.name = "Long semester name " * 10
        self.window.refresh()
        for combo in (self.window.term_combo, self.window.week_combo):
            options = QStyleOptionComboBox()
            combo.initStyleOption(options)
            label = combo.style().subControlRect(QStyle.ComplexControl.CC_ComboBox, options,
                                                QStyle.SubControl.SC_ComboBoxEditField, combo)
            arrow = combo.style().subControlRect(QStyle.ComplexControl.CC_ComboBox, options,
                                                QStyle.SubControl.SC_ComboBoxArrow, combo)
            self.assertLess(label.right(), arrow.left())

    def test_term_combo_fits_sample_name_and_grows_up_to_its_limit(self):
        window = self.window
        combo = window.term_combo
        self.assertEqual(combo.sizeAdjustPolicy(), QComboBox.SizeAdjustPolicy.AdjustToContents)
        # Windows' native font rendering fits the sample even at the narrowest window width.
        window.resize(window.minimumWidth() if self.app.platformName() == "windows" else 1100, window.height())
        sample_name = load_schedule(ROOT / "data" / "schedule.example.json").active.name
        window.semester.name = sample_name
        window.refresh()
        for language in ("zh_CN", "en_US"):
            with self.subTest(language=language):
                self.app.processEvents()
                options = QStyleOptionComboBox()
                combo.initStyleOption(options)
                label = combo.style().subControlRect(QStyle.ComplexControl.CC_ComboBox, options,
                                                    QStyle.SubControl.SC_ComboBoxEditField, combo)
                self.assertGreaterEqual(label.width(), options.fontMetrics.horizontalAdvance(combo.currentText()))
            window.toggle_language()

        window.resize(1100, window.height())
        self.app.processEvents()
        sample_width = combo.width()
        window.semester.name = f"{sample_name} 2027"
        window.refresh()
        self.app.processEvents()
        self.assertGreater(combo.width(), sample_width)

        window.semester.name = "Long semester name " * 10
        window.refresh()
        self.app.processEvents()
        self.assertEqual(combo.width(), combo.maximumWidth())
        self.assertEqual(combo.toolTip(), window.semester.name)

    def test_sample_timetable_fits_thirteen_periods_at_900_pixels(self):
        window = self.open_window(load_schedule(ROOT / "data" / "schedule.example.json"))
        window.resize(1280, 900)
        for language in ("zh_CN", "en_US"):
            with self.subTest(language=language):
                set_language(language)
                window.retranslate()
                window.set_week(14)
                self.app.processEvents()
                self.assertEqual(window.sidebar.width(), 208 if language == "zh_CN" else 220)
                self.assertEqual(window.language_button.text(), tr("main.language_label"))
                self.assertEqual(window.table.verticalScrollBar().maximum(), 0)
                self.assertEqual(len(window.table._row_tops), 13)
                self.assertLessEqual(window.table._row_tops[-1] + window.table._row_heights[-1],
                                     window.table.viewport().height())

    def test_settings_and_data_cards_fill_narrow_windows_and_cap_wide_columns(self):
        window = self.window
        for width in (990, 1450):
            window.resize(width, 720)
            for page in (TERM_PAGE, DATA_PAGE):
                with self.subTest(width=width, page=page):
                    window.select_page(page)
                    self.app.processEvents()
                    scroll = window.pages.currentWidget()
                    cards = scroll.widget().findChildren(QFrame, "contentCard")
                    self.assertTrue(cards)
                    self.assertEqual({card.width() for card in cards}, {min(864, scroll.viewport().width())})
                    self.assertEqual({card.mapTo(scroll.viewport(), QPoint()).x() for card in cards}, {0})

    def test_timetable_scrollbars_stay_inside_rounded_corners_in_both_modes(self):
        window = self.window

        def corners(widget):
            grab = window.base.grab()
            image = grab.toImage()
            area = widget.rect().translated(widget.mapTo(window.base, QPoint()))
            return [image.pixelColor(QPoint(x, y) * grab.devicePixelRatio())
                    for x in (area.left(), area.right()) for y in (area.top(), area.bottom())]

        window.resize(950, window.minimumHeight())
        self.app.processEvents()
        for theme in ("light", "dark"):
            with self.subTest(theme=theme):
                window.set_theme_mode(theme)
                self.app.processEvents()
                self.assertTrue(window.table.verticalScrollBar().isVisible())
                self.assertEqual(corners(window.week_card), [QColor(colors()["bg"])] * 4)

        window.toggle_widget()
        window.resize(760, 470)
        self.app.processEvents()
        self.assertTrue(window.table.verticalScrollBar().isVisible())
        self.assertEqual([color.alpha() for color in corners(window.base)], [0] * 4)

    def test_dragging_a_course_writes_disk_and_keyboard_undo_redo_restore_it(self):
        window = self.window
        window.activateWindow()
        self.app.processEvents()
        table = window.table
        card = table._cards[self.original.id]
        pointer = window.windowHandle()
        origin = card.mapTo(window, QPoint(card.width() // 2, 4))
        drop = table.viewport().mapTo(window, self.cell_point(3, 4))
        QTest.mousePress(pointer, Qt.MouseButton.LeftButton, pos=origin)
        QTest.mouseMove(pointer, drop)
        QTest.mouseRelease(pointer, Qt.MouseButton.LeftButton, pos=drop)
        course = load_schedule(self.path).active.courses[0]
        self.assertEqual((course.id, course.weekday, course.start_period, course.end_period),
                         (self.original.id, 3, 4, 5))
        self.assertEqual(window.toast.message.text(), tr("toast.course_moved", name=course.name))
        self.assertEqual(window.toast.action_button.text(), tr("toast.undo"))
        window.toast.action_button.click()
        self.assertEqual(load_schedule(self.path).active.courses, [self.original])
        table.setFocus()
        QTest.keyClick(table, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier)
        self.assertEqual(load_schedule(self.path).active.courses, [course])
        QTest.keyClick(table, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
        self.assertEqual(load_schedule(self.path).active.courses, [self.original])
        QTest.keyClick(table, Qt.Key.Key_Y, Qt.KeyboardModifier.ControlModifier)
        self.assertEqual(load_schedule(self.path).active.courses, [course])

    def test_keyboard_undo_and_redo_return_to_the_affected_semester(self):
        window = self.window
        window.activateWindow()
        self.app.processEvents()
        first = window.semester
        second = make_semester("Another term", first.monday, 6)
        second.courses.append(Course(name="Different course", end_week=second.weeks))
        window.schedule.semesters.append(second)
        window.refresh()
        window.recolor_course(self.original.id, "lavender")
        edited = window.semester.courses[0]

        for shortcut, expected, notice in (
            (Qt.Key.Key_Z, self.original, "toast.undone"),
            (Qt.Key.Key_Y, edited, "toast.redone"),
        ):
            window.switch_semester(window.term_combo.findData(second.id))
            self.assertEqual(window.semester.id, second.id)
            window.set_week(4)
            window.table.setFocus()
            QTest.keyClick(window.table, shortcut, Qt.KeyboardModifier.ControlModifier)

            self.assertEqual(window.term_combo.currentData(), first.id)
            self.assertEqual(window.week, 2)
            self.assertEqual(window.table._cards[expected.id].course, expected)
            self.assertEqual(window.toast.message.text(), tr(notice))
            saved = load_schedule(self.path)
            self.assertEqual(saved.active_id, first.id)
            self.assertEqual(saved.active.courses, [expected])
            self.assertEqual(saved.semesters[1].courses, second.courses)

    def test_course_history_covers_create_edit_delete_and_csv_import(self):
        window = self.window
        self.drive_editor(window.add_course, lambda dialog: (
            dialog.name_edit.setText("Created"), dialog.save.click()
        ))
        created = window.semester.courses[-1]
        self.assertEqual(created.name, "Created")
        self.drive_editor(lambda: window.edit_course(created.id), lambda dialog: (
            dialog.name_edit.setText("Edited"), dialog.save.click()
        ))
        self.assertEqual(window.semester.courses[-1].name, "Edited")
        with patch("ui.main_window.confirm_removal", return_value=True):
            window.remove_course(window.semester.courses[-1])
        self.assertEqual(load_schedule(self.path).active.courses, [self.original])
        source = make_semester("CSV", window.semester.monday, window.semester.weeks)
        source.courses.append(Course(name="Imported"))
        csv = self.path.with_name("courses.csv")
        export_csv(source, csv)
        with patch.object(QFileDialog, "getOpenFileName", return_value=(str(csv), "")):
            window.file_action("import")
        self.assertEqual(window.toast.message.text(), tr("main.import_added.one", count=1))

        def saved_names():
            return [course.name for course in load_schedule(self.path).active.courses]

        for expected in ([], ["Edited"], ["Created"], []):
            if window.toast.action_button.isVisible():
                self.assertEqual(window.toast.action_button.text(), tr("toast.undo"))
                window.toast.action_button.click()
            else:
                window.undo_course_change()
            self.assertEqual(saved_names(), [self.original.name, *expected])
        for expected in (["Created"], ["Edited"], [], ["Imported"]):
            window.redo_course_change()
            self.assertEqual(saved_names(), [self.original.name, *expected])
        window.undo_course_change()
        window.recolor_course(self.original.id, "lavender")
        self.assertFalse(window._redo)

    def test_list_sort_filters_menu_and_shortcuts_preserve_text_editing(self):
        window = self.window
        window.activateWindow()
        self.app.processEvents()
        window.semester.courses.extend([
            Course(name="Session 10", weekday=4, start_period=10, end_period=10,
                   start_week=10, kind="event", location="Lab 10"),
            Course(name="Session 2", weekday=4, start_period=2, end_period=2,
                   start_week=2, kind="event", location="Lab 2"),
            Course(name="Read syllabus", weekday=1, kind="note"),
        ])
        window.refresh()
        window.recolor_course(self.original.id, "lavender")
        window.table.setFocus()
        QTest.keyClick(window.table, Qt.Key.Key_F, Qt.KeyboardModifier.ControlModifier)
        self.assertEqual(window.pages.currentIndex(), 1)
        self.assertTrue(window.search.hasFocus())
        QTest.keyClicks(window.search, "tt")
        QTest.keyClick(window.search, Qt.Key.Key_Left)
        self.assertEqual(window.search.cursorPosition(), 1)
        QTest.keyClick(window.search, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
        self.assertEqual(window.search.text(), "")
        self.assertEqual(self.window.semester.courses[0].color, "lavender")

        window.type_filter.setCurrentIndex(window.type_filter.findData("event"))
        window.day_filter.setCurrentIndex(window.day_filter.findData(4))
        table = window.records
        self.assertEqual(table.rowCount(), 2)
        for column in (0, 1, 2, 4):
            table.sortItems(column, Qt.SortOrder.DescendingOrder)
            header = table.horizontalHeader()
            position = QPoint(header.sectionViewportPosition(column) + header.sectionSize(column) // 2,
                              header.height() // 2)
            QTest.mouseClick(header.viewport(), Qt.MouseButton.LeftButton, pos=position)
            self.assertEqual([table.item(i, 0).text() for i in range(2)], ["Session 2", "Session 10"])
        menu = self.context_menu(table.viewport(), table.visualItemRect(table.item(0, 0)).center())
        self.assertEqual([action.text() for action in menu.actions() if not action.isSeparator()],
                         [tr("main.context.edit"), tr("main.context.copy"), tr("main.context.locate"), tr("editor.delete")])
        menu.close()
        table.setFocus()
        table.setCurrentCell(0, 1)
        QTest.keyClick(table, Qt.Key.Key_Right)
        self.assertEqual(window.pages.currentIndex(), 1)
        self.assertEqual(window.week, 2)
        self.assertEqual(table.currentColumn(), 2)
        QTest.keyClick(table, Qt.Key.Key_Left)
        self.assertEqual(table.currentColumn(), 1)
        self.assertEqual(window.pages.currentIndex(), 1)
        window.search.setText("Lab 10")
        self.assertEqual(table.rowCount(), 1)
        self.assertEqual(table.item(0, 0).text(), "Session 10")

        window.select_page(0)
        window.table.setFocus()
        QTest.keyClick(window.table, Qt.Key.Key_Left, Qt.KeyboardModifier.AltModifier)
        self.assertEqual(window.week, 1)
        QTest.keyClick(window.table, Qt.Key.Key_Right)
        self.assertEqual(window.week, 2)
        QTest.keyClick(window.table, Qt.Key.Key_Right, Qt.KeyboardModifier.AltModifier)
        self.assertEqual(window.week, 3)
        QTest.keyClick(window.table, Qt.Key.Key_T, Qt.KeyboardModifier.ControlModifier)
        self.assertEqual(window.week, 2)
        window.set_week(3)
        QTest.keyClick(window.table, Qt.Key.Key_T)
        self.assertEqual(window.week, 2)

    def test_off_week_context_and_records_locate_an_actual_teaching_week(self):
        window = self.window
        course = Course(name="Planning & Design", weekday=4, start_period=1, end_period=2,
                        start_week=1, end_week=5, parity="odd")
        window.semester.courses.append(course)
        window.refresh()
        window.toggle_outside_week(True)
        self.app.processEvents()
        viewport = window.table.viewport()
        position = self.cell_point(4, 1)
        menu = self.context_menu(viewport, position)
        names = [action.text() for action in menu.actions()]
        edit = tr("main.context.edit_named", name="Planning && Design")
        jump = tr("main.context.jump_to_week", name="Planning && Design")
        self.assertIn(tr("course.title.new.course"), names)
        self.assertIn(edit, names)
        self.assertIn(jump, names)
        self.drive_editor(lambda: QTest.mouseClick(menu, Qt.MouseButton.LeftButton,
                                                  pos=menu.actionGeometry(menu.actions()[names.index(edit)]).center()),
                          lambda dialog: self.assertEqual(dialog.name_edit.text(), course.name))

        menu = self.context_menu(viewport, position)
        next(action for action in menu.actions() if action.text() == jump).trigger()
        menu.close()
        self.assertEqual(window.week, 3)
        self.assertTrue(window.table._cards[course.id].flashing)

        window.set_week(7)
        window.select_page(1)
        self.app.processEvents()
        table = window.records
        item = table.findItems(course.name, Qt.MatchFlag.MatchExactly)[0]
        menu = self.context_menu(table.viewport(), table.visualItemRect(item).center())
        next(action for action in menu.actions() if action.text() == tr("main.context.locate")).trigger()
        menu.close()
        self.assertEqual(window.week, 5)
        self.assertEqual(window.pages.currentIndex(), 0)
        self.assertTrue(window.table._cards[course.id].flashing)

    def test_list_empty_states_batch_delete_and_undo(self):
        window = self.window
        window.semester.courses.append(Course(name="Lab event", weekday=4, kind="event"))
        window.refresh()
        window.select_page(1)
        self.app.processEvents()
        self.assertFalse(window.search_icon.icon().isNull())
        window.type_filter.setCurrentIndex(window.type_filter.findData("event"))
        window.day_filter.setCurrentIndex(window.day_filter.findData(4))
        window.search.setText("no matches")
        self.assertTrue(window.record_empty.isVisible())
        self.assertEqual(window.record_empty_button.text(), tr("main.list.clear_filters"))
        window.record_empty_button.click()
        self.assertEqual(window.search.text(), "")
        self.assertIsNone(window.type_filter.currentData())
        self.assertIsNone(window.day_filter.currentData())
        table = window.records
        self.assertEqual({table.item(i, 5).data(RECORD_KIND_ROLE) for i in range(2)}, {"course", "event"})
        for index, mods in ((0, Qt.KeyboardModifier.NoModifier), (1, Qt.KeyboardModifier.ControlModifier)):
            QTest.mouseClick(table.viewport(), Qt.MouseButton.LeftButton, mods,
                             pos=table.visualItemRect(table.item(index, 0)).center())
        self.assertEqual(len(window.selected_record_ids()), 2)
        window.set_theme_mode("dark")
        self.assertEqual(len(window.selected_record_ids()), 2)
        point = table.visualItemRect(table.item(0, 0)).center()
        QTest.mouseClick(table.viewport(), Qt.MouseButton.RightButton, pos=point)
        menu = QApplication.activePopupWidget() or self.context_menu(table.viewport(), point)
        self.assertEqual([action.text() for action in menu.actions()], [tr("main.context.delete_selected", count=2)])
        remove = menu.actions()[0]
        with patch("ui.main_window.confirm_removal", return_value=True) as confirm:
            QTest.mouseClick(menu, Qt.MouseButton.LeftButton, pos=menu.actionGeometry(remove).center())
        confirm.assert_called_once()
        self.assertEqual(load_schedule(self.path).active.courses, [])
        self.assertEqual(len(window._undo), 1)
        self.assertEqual(window.toast.message.text(), tr("toast.courses_deleted", count=2))
        self.assertTrue(window.record_empty.isVisible())
        self.assertEqual(window.record_empty_button.text(), tr("main.new_course"))
        self.drive_editor(window.record_empty_button.click, lambda dialog: self.assertEqual(dialog.name_edit.text(), ""))
        window.toggle_language()
        self.assertEqual(window.toast.action_button.text(), "Undo")
        window.toast.action_button.click()
        self.assertEqual(len(load_schedule(self.path).active.courses), 2)
        self.assertTrue(table.isVisible())

    def test_editor_delete_and_csv_batch_import_offer_undo(self):
        window = self.window
        with patch("ui.course_dialog.confirm_removal", return_value=True):
            self.drive_editor(lambda: window.edit_course(self.original.id), lambda dialog: dialog.delete.click())
        self.assertEqual(window.toast.message.text(), tr("toast.course_deleted", name=self.original.name))
        window.toast.action_button.click()
        self.assertEqual(load_schedule(self.path).active.courses, [self.original])

        source = make_semester("CSV", window.semester.monday, window.semester.weeks)
        source.courses.extend([Course(name="First import"), Course(name="Second import")])
        csv = self.path.with_name("courses.csv")
        export_csv(source, csv)
        with patch.object(QFileDialog, "getOpenFileName", return_value=(str(csv), "")):
            window.file_action("import")
        self.assertEqual(window.toast.message.text(), tr("main.import_added", count=2))
        window.toast.action_button.click()
        self.assertEqual(load_schedule(self.path).active.courses, [self.original])
        window.move_course(self.original.id, 3, 1, 2)
        window.recolor_course(self.original.id, "lavender")
        self.assertFalse(window.toast.isVisible())

    def test_saved_periods_and_lunch_can_be_inherited_by_a_new_term(self):
        window = self.window
        original_id = window.semester.id

        def change_periods(dialog):
            dialog._time(0, 1).setTime(QTime(7, 40))
            dialog.lunch_edit.setValue(4)
            dialog.lunch_rows_edit.setValue(3)
            dialog.save.click()

        self.drive_editor(window.edit_periods, change_periods, PeriodsDialog)
        original = load_schedule(self.path).active
        self.assertEqual((original.periods[0].start, original.lunch_after, original.lunch_rows), ("07:40", 4, 3))
        self.assertEqual(window.table._lunch_height, 3 * 17)

        def create_with_periods(dialog):
            self.assertTrue(dialog.inherit_periods.isChecked())
            dialog.name_edit.setText("Inherited periods")
            dialog.save.click()

        self.drive_editor(lambda: window.term_dialog(True), create_with_periods, SemesterDialog)
        copied = load_schedule(self.path).active
        self.assertNotEqual(copied.id, original_id)
        self.assertEqual((copied.periods, copied.lunch_after, copied.lunch_rows), (original.periods, 4, 3))
        self.assertEqual(copied.courses, [])

        def create_with_defaults(dialog):
            dialog.inherit_periods.click()
            dialog.name_edit.setText("Default periods")
            dialog.save.click()

        self.drive_editor(lambda: window.term_dialog(True), create_with_defaults, SemesterDialog)
        self.assertEqual(load_schedule(self.path).active.periods, default_periods())

    def test_exports_and_out_of_term_messages_use_translated_nonmodal_toast(self):
        window = self.window
        target = self.path.with_name("backup.json")
        with patch.object(QFileDialog, "getSaveFileName", return_value=(str(target), "")):
            window.file_action("backup")
        self.assertTrue(target.is_file())
        self.assertTrue(window.toast.isVisible())
        self.assertTrue(window.toast.action_button.isVisible())
        self.assertFalse(QApplication.activeModalWidget())
        self.assertIn(str(target), window.toast.message.text())
        window.toggle_language()
        self.assertEqual(window.toast.action_button.text(), "Open Folder")
        with patch("ui.main_window.QDesktopServices.openUrl") as opened:
            window.toast.action_button.click()
        self.assertEqual(Path(opened.call_args.args[0].toLocalFile()), target.parent)

        window.semester.monday += timedelta(weeks=80)
        window.go_today()
        self.assertEqual(window.toast.message.text(), tr("main.today_outside_terms"))
        self.assertFalse(window.toast.action_button.isVisible())

    def test_theme_and_widget_visual_preferences_persist(self):
        window = self.window
        window.set_theme_mode("dark")
        self.assertTrue(is_dark())
        window.toggle_widget()
        window.compact.slider.setValue(65)
        self.assertEqual(window.base.opacity, 65)
        self.assertEqual(window.windowOpacity(), 1.0)
        window.set_widget_background_only(False)
        self.assertEqual(window.base.opacity, 100)
        self.assertAlmostEqual(window.windowOpacity(), .65, delta=.01)
        window.set_widget_auto_hide(True)
        window.toggle_outside_week(True)
        window.set_theme_mode("light")
        self.assertFalse(is_dark())
        window.set_theme_mode("dark")
        window.save_window_geometry()
        window.hide()
        restored = self.open_window(window.schedule)
        self.assertEqual(restored.theme_combo.currentData(), "dark")
        self.assertFalse(restored.widget_background_only)
        self.assertTrue(restored.widget_auto_hide)
        self.assertTrue(restored.show_outside_week)
        self.assertEqual(restored.compact.slider.value(), 65)

    def test_widget_lock_prevents_geometry_changes_and_only_applies_in_widget_mode(self):
        window = self.window
        window.toggle_widget()
        controls = window.compact
        geometry = window.widget_screen_geometry()
        window.start_widget_resize(RIGHT, QPoint())
        controls.lock.click()
        self.assertTrue(window.widget_locked)
        self.assertTrue(controls.lock.isChecked())
        self.assertEqual(controls.lock.toolTip(), tr("widget.unlock"))
        self.assertTrue(controls.grip.isHidden())
        self.assertTrue(window.table.read_only)
        self.assertFalse(window.new_course_shortcut.isEnabled())
        self.assertTrue(all(handle.isHidden() for handle in window.resize_handles.values()))
        window.resize_widget(QPoint(30, 0))
        window.start_widget_resize(RIGHT, QPoint())
        window.resize_widget(QPoint(30, 0))
        point = controls.rect().center()
        QTest.mousePress(controls, Qt.MouseButton.LeftButton, pos=point)
        QTest.mouseMove(controls, point + QPoint(30, 0))
        QTest.mouseRelease(controls, Qt.MouseButton.LeftButton, pos=point)
        self.assertIsNone(window._drag)
        self.assertEqual(window.widget_screen_geometry(), geometry)
        controls.next.click()
        self.assertEqual(window.week, 3)
        self.assertTrue(window.table.read_only)

        window.toggle_widget()
        self.assertFalse(window.table.read_only)
        self.assertTrue(window.new_course_shortcut.isEnabled())
        window.hide()
        restored = self.open_window(window.schedule)
        restored.toggle_widget()
        self.assertTrue(restored.compact.lock.isChecked())
        self.assertTrue(restored.table.read_only)
        restored.compact.lock.click()
        self.assertFalse(restored.table.read_only)
        self.assertFalse(restored.resize_handles[RIGHT | BOTTOM].isHidden())
        self.assertFalse(restored.window_settings.value("widget/locked", type=bool))

    def test_widget_lock_dismisses_move_undo_and_guards_course_history(self):
        window = self.window
        window.toggle_widget()
        window.move_course(self.original.id, 3, 2, 3)
        self.assertTrue(window.toast.action_button.isVisible())
        self.assertEqual(window.toast.action_button.text(), tr("toast.undo"))

        window.compact.lock.click()
        self.assertFalse(window.toast.isVisible())
        self.assertFalse(window.undo_shortcut.isEnabled())
        window.toast.action_button.click()
        window.undo_course_change()
        self.assertEqual(load_schedule(self.path).active.courses[0].weekday, 3)

        window.compact.lock.click()
        window.undo_course_change()
        self.assertEqual(load_schedule(self.path).active.courses[0].weekday, self.original.weekday)
        window.compact.lock.click()
        self.assertFalse(window.redo_shortcut.isEnabled())
        window.redo_course_change()
        self.assertEqual(load_schedule(self.path).active.courses[0].weekday, self.original.weekday)

        window.compact.lock.click()
        window.redo_course_change()
        self.assertEqual(load_schedule(self.path).active.courses[0].weekday, 3)

    def test_widget_menu_and_main_toolbar_share_view_preferences(self):
        window = self.window
        controls = window.compact
        window.lunch_button.click()
        window.weekend_button.click()
        self.assertTrue(controls.lunch_action.isChecked())
        self.assertTrue(controls.weekends_action.isChecked())
        self.assertEqual(window.table._day_count, 5)

        window.toggle_widget()
        controls.lock.click()
        controls.lunch_action.trigger()
        controls.weekends_action.trigger()
        self.assertFalse(window.lunch_collapsed)
        self.assertFalse(window.table.lunch_collapsed)
        self.assertFalse(window.hide_empty_weekends)
        self.assertEqual(window.table._day_count, 7)
        self.assertFalse(window.window_settings.value("view/lunchCollapsed", type=bool))
        self.assertFalse(window.window_settings.value("view/hideEmptyWeekends", type=bool))
        window.toggle_language()
        self.assertEqual(controls.lunch_action.text(), "Fold Lunch")
        self.assertEqual(controls.weekends_action.text(), "Hide Empty Weekends")
        window.toggle_widget()
        self.assertEqual(window.lunch_button.text(), tr("main.collapse_noon"))
        self.assertFalse(window.weekend_button.isChecked())

    def test_widget_starts_without_button_focus_and_keeps_tab_navigation(self):
        window = self.window
        window.activateWindow()
        self.app.processEvents()
        QTest.mouseClick(window.widget_button, Qt.MouseButton.LeftButton)
        self.app.processEvents()
        self.assertTrue(window.widget_mode)
        self.assertIs(window.focusWidget(), window.base)

        window.hide()
        window.show_from_tray()
        self.check_widget_focus_after_activation(window)

    def test_startup_widget_keeps_focus_off_buttons_after_activation(self):
        self.window.window_settings.setValue("widget/active", True)
        self.window.window_settings.sync()
        self.window.hide()
        restored = self.open_window(self.window.schedule, show=False)
        restored.show_at_startup()
        self.assertTrue(restored.widget_mode)
        self.check_widget_focus_after_activation(restored)

    def check_widget_focus_after_activation(self, window):
        other = QWidget()
        other.show()
        other.activateWindow()
        self.assertTrue(QTest.qWaitForWindowActive(other, 1000))
        QTimer.singleShot(0, window.activateWindow)
        self.assertTrue(QTest.qWaitForWindowActive(window, 1000))
        self.assertIs(self.app.focusWidget(), window.base)
        QTest.keyClick(window.base, Qt.Key.Key_Tab)
        self.assertIs(self.app.focusWidget(), window.compact.previous)
        QTest.keyClick(window.compact.previous, Qt.Key.Key_Tab)
        self.assertIs(self.app.focusWidget(), window.compact.next)

    def test_startup_restores_widget_modes_and_tray_actions(self):
        window = self.window
        window.toggle_widget()
        window.layer = Mock(attached=True)
        window.save_window_geometry()
        window.hide()

        restored = self.open_window(window.schedule, show=False)
        layer = Mock(attached=False)
        layer.attach.side_effect = lambda hwnd: setattr(layer, "attached", True)
        layer.detach.side_effect = lambda: setattr(layer, "attached", False)
        restored.layer = layer
        with patch("main.QSystemTrayIcon.isSystemTrayAvailable", return_value=False):
            tray = Tray(self.app, restored)
        self.addCleanup(tray.menu.deleteLater)
        restored.show_at_startup()
        tray.menu.aboutToShow.emit()
        layer.attach.assert_called_once()
        self.assertTrue(restored.compact.desktop_action.isChecked())
        self.assertTrue(restored.window_settings.value("widget/embedded", type=bool))
        self.assertEqual(tray.toggle_action.text(), tr("tray.hide"))
        self.assertEqual(tray.mode_action.text(), tr("widget.return"))

        tray.toggle_action.trigger()
        tray.menu.aboutToShow.emit()
        self.assertFalse(restored.isVisible())
        self.assertEqual(tray.toggle_action.text(), tr("tray.show"))
        tray.toggle_action.trigger()
        self.assertTrue(restored.isVisible())
        self.assertTrue(restored.widget_mode)
        self.assertTrue(layer.attached)
        layer.detach.assert_not_called()
        tray.mode_action.trigger()
        tray.menu.aboutToShow.emit()
        layer.detach.assert_called_once()
        self.assertFalse(restored.widget_mode)
        self.assertEqual(tray.mode_action.text(), tr("tray.widget"))
        restored.hide()
        normal = self.open_window(window.schedule, show=False)
        normal.show_at_startup()
        self.assertTrue(normal.isVisible())
        self.assertFalse(normal.widget_mode)

    def test_launch_activation_restores_embedded_widget_to_main_window(self):
        window = self.window
        window.select_page(1)
        window.toggle_widget()
        layer = Mock(attached=True)
        layer.detach.side_effect = lambda: setattr(layer, "attached", False)
        window.layer = layer

        with (patch.object(window, "raise_") as raise_window,
              patch.object(window, "activateWindow") as activate):
            window.activate_from_launch()
        layer.detach.assert_called_once()
        raise_window.assert_called_once()
        activate.assert_called_once()
        self.assertTrue(window.isVisible())
        self.assertFalse(window.widget_mode)
        self.assertEqual(window.pages.currentIndex(), 1)
        self.assertFalse(window.window_settings.value("widget/active", type=bool))

    def test_launch_activation_shows_and_raises_normal_and_floating_windows(self):
        window = self.window
        for widget_mode in (False, True):
            with self.subTest(widget_mode=widget_mode):
                if widget_mode:
                    window.toggle_widget()
                window.hide()
                with (patch.object(window.layer, "detach") as detach,
                      patch.object(window, "raise_") as raise_window,
                      patch.object(window, "activateWindow") as activate):
                    window.activate_from_launch()
                detach.assert_not_called()
                raise_window.assert_called_once()
                activate.assert_called_once()
                self.assertTrue(window.isVisible())
                self.assertEqual(window.widget_mode, widget_mode)

    def test_startup_embedding_failure_falls_back_to_floating_without_warning(self):
        window = self.window
        window.toggle_widget()
        window.set_widget_locked(True)
        window.window_settings.setValue("widget/embedded", True)
        window.window_settings.sync()
        window.hide()
        restored = self.open_window(window.schedule, show=False)
        with (patch.object(restored.layer, "attach", side_effect=OSError("desktop unavailable")) as attach,
              patch("ui.main_window.QMessageBox.warning") as warning):
            restored.show_at_startup()
        attach.assert_called_once()
        warning.assert_not_called()
        self.assertTrue(restored.isVisible())
        self.assertTrue(restored.widget_mode)
        self.assertTrue(restored.table.read_only)
        self.assertTrue(restored.compact.pin.isChecked())
        self.assertFalse(restored.compact.desktop_action.isChecked())
        self.assertFalse(restored.window_settings.value("widget/embedded", type=bool))
        restored.hide()
        floating = self.open_window(window.schedule, show=False)
        with patch.object(floating.layer, "attach") as attach:
            floating.show_at_startup()
        attach.assert_not_called()
        self.assertTrue(floating.isVisible())
        self.assertTrue(floating.widget_mode)

    def test_widget_opacity_clamps_and_persists_when_switching_modes(self):
        window = self.window
        window.toggle_widget()
        controls = window.compact
        self.assertEqual((controls.slider.minimum(), controls.slider.maximum()), (10, 100))
        controls.slider.setValue(10)
        self.assertEqual(window.base.opacity, 10)
        self.assertEqual(window.windowOpacity(), 1.0)
        self.assertEqual(window.window_settings.value("widget/opacity", type=int), 10)

        controls.background_only_action.trigger()
        self.assertFalse(window.widget_background_only)
        self.assertEqual((controls.slider.minimum(), controls.slider.value()), (60, 60))
        self.assertEqual(controls.percent.text(), "60%")
        self.assertEqual(window.base.opacity, 100)
        self.assertAlmostEqual(window.windowOpacity(), .60, delta=.01)
        self.assertEqual(window.window_settings.value("widget/opacity", type=int), 60)

        controls.background_only_action.trigger()
        self.assertTrue(window.widget_background_only)
        self.assertEqual((controls.slider.minimum(), controls.slider.value()), (10, 60))
        self.assertEqual(window.base.opacity, 60)
        self.assertEqual(window.windowOpacity(), 1.0)

    def test_widget_restores_legacy_whole_window_opacity_at_the_new_minimum(self):
        window = self.window
        window.window_settings.setValue("widget/backgroundOnly", False)
        window.window_settings.setValue("widget/opacity", 35)
        window.hide()
        restored = self.open_window(window.schedule)
        self.assertFalse(restored.widget_background_only)
        self.assertEqual((restored.compact.slider.minimum(), restored.compact.slider.value()), (60, 60))
        self.assertEqual(restored.compact.percent.text(), "60%")
        self.assertEqual(restored.window_settings.value("widget/opacity", type=int), 60)
        restored.toggle_widget()
        self.assertAlmostEqual(restored.windowOpacity(), .60, delta=.01)


if __name__ == "__main__":
    unittest.main()
