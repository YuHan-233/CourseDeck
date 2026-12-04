import os
import unittest
from datetime import date, datetime
from unittest.mock import Mock, patch

from PySide6.QtCore import QCoreApplication, QEvent, QPoint, Qt
from PySide6.QtGui import QColor, QContextMenuEvent, QHelpEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QWidget

from i18n import get_language, set_language
from models import Course, Semester, default_periods
from ui.theme import apply_application_theme, colors, course_colors, course_ink, is_dark
from ui.timetable import CARD_PAD_X, CARD_PAD_Y, PIN_SPACE, TEXT_GAP, Timetable


class TimetableTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.language = get_language()
        self.course = Course(name="Three periods", weekday=2, start_period=1, end_period=3,
                             end_week=16, location="Room 2", teacher="Q. Teacher", notes="First line")
        self.blocker = Course(name="Occupied", weekday=1, start_period=4, end_period=4, end_week=16)
        self.late = Course(name="Last period", weekday=1, start_period=13, end_period=13, end_week=16)
        self.weekend = Course(name="Sunday", weekday=7, start_period=6, end_period=6, start_week=2, end_week=8,
                              location="Gym", teacher="H. Teacher", notes="Bring <equipment>")
        self.semester = Semester("fall", "Fall", date(2026, 8, 31), 16, default_periods(),
                                 [self.course, self.blocker, self.late, self.weekend])
        self.table = Timetable()
        self.table.resize(960, 745)
        self.table.show()
        self.table.set_schedule(self.semester, 1, True, True)
        self.app.processEvents()
        self.viewport = self.table.viewport()

    def tearDown(self):
        set_language(self.language)
        self.table.close()
        self.table.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)

    def cell_point(self, weekday, period):
        day_edges = self.table._day_edges
        x = (day_edges[weekday - 1] + day_edges[weekday]) // 2
        y = self.table._row_tops[period - 1] + self.table._row_heights[period - 1] // 2
        return QPoint(x - self.table.horizontalScrollBar().value(), y - self.table.verticalScrollBar().value())

    def drag(self, start, finish, preview):
        window = self.table.windowHandle()
        QTest.mousePress(window, Qt.MouseButton.LeftButton, pos=self.viewport.mapTo(self.table, start))
        self.move_pointer(self.viewport, finish)
        self.assertEqual(self.table._drag_range, preview)
        self.viewport.grab()
        QTest.mouseRelease(window, Qt.MouseButton.LeftButton, pos=self.viewport.mapTo(self.table, finish))

    def move_pointer(self, widget, point):
        QTest.mouseMove(self.table.windowHandle(), widget.mapTo(self.table, point))

    def test_blank_click_and_drag_stay_in_one_column_and_stop_at_occupied_cell(self):
        clicks, ranges = [], []
        self.table.cellClicked.connect(lambda *args: clicks.append(args))
        self.table.cellRangeSelected.connect(lambda *args: ranges.append(args))
        first = self.cell_point(1, 1)
        self.move_pointer(self.viewport, first)
        self.assertEqual(self.viewport.cursor().shape(), Qt.CursorShape.PointingHandCursor)
        QTest.mouseClick(self.viewport, Qt.MouseButton.LeftButton, pos=first)
        self.drag(first, self.cell_point(1, 3), (1, 1, 3))
        self.drag(self.cell_point(1, 6), self.cell_point(1, 2), (1, 5, 6))
        self.drag(self.cell_point(3, 2), self.cell_point(4, 3), None)
        self.assertEqual(clicks, [(1, 1)])
        self.assertEqual(ranges, [(1, 1, 3), (1, 5, 6)])

    def test_read_only_blocks_edit_signals_and_retains_course_tooltips(self):
        table = self.table
        edit = Mock()
        for signal in (table.courseClicked, table.courseMoveRequested, table.courseContextRequested,
                       table.cellClicked, table.cellRangeSelected, table.cellContextRequested,
                       table.lunchExpandRequested):
            signal.connect(edit)
        first = self.cell_point(1, 1)
        QTest.mousePress(self.viewport, Qt.MouseButton.LeftButton, pos=first)
        table.set_read_only(True)
        QTest.mouseRelease(self.viewport, Qt.MouseButton.LeftButton, pos=self.cell_point(1, 3))
        self.drag(first, self.cell_point(1, 3), None)
        QTest.mouseClick(self.viewport, Qt.MouseButton.LeftButton, pos=first)
        self.assertFalse(table._lunch_handle.isEnabled())

        table.set_schedule(self.semester, 2, True, True)
        card = table._cards[self.course.id]
        point = card.rect().center()
        global_point = card.mapToGlobal(point)
        native_window = table.windowHandle()
        QTest.mouseClick(card, Qt.MouseButton.LeftButton, pos=point)
        QTest.mousePress(native_window, Qt.MouseButton.LeftButton, pos=card.mapTo(table, point))
        self.move_pointer(self.viewport, self.cell_point(3, 4))
        QTest.mouseRelease(native_window, Qt.MouseButton.LeftButton,
                           pos=self.viewport.mapTo(table, self.cell_point(3, 4)))
        for widget, position in ((card, point), (self.viewport, first)):
            QApplication.sendEvent(widget, QContextMenuEvent(QContextMenuEvent.Reason.Mouse, position,
                                                              widget.mapToGlobal(position)))
        card.click()
        edit.assert_not_called()
        self.assertEqual(card.focusPolicy(), Qt.FocusPolicy.NoFocus)
        with patch("ui.timetable.QToolTip.showText") as tooltip:
            QApplication.sendEvent(card, QHelpEvent(QEvent.Type.ToolTip, point, global_point))
            tooltip.assert_called_once_with(global_point, card.toolTip(), card, card.rect(), 20000)
            self.assertIn("Room 2", tooltip.call_args.args[1])

        table.set_read_only(False)
        QTest.mouseClick(card, Qt.MouseButton.LeftButton, pos=point)
        QTest.mouseClick(self.viewport, Qt.MouseButton.LeftButton, pos=first)
        self.assertEqual([call.args for call in edit.call_args_list], [(self.course.id,), (1, 1)])

    def test_context_targets_card_or_blank_cell(self):
        items, cells = [], []
        self.table.courseContextRequested.connect(lambda *args: items.append(args))
        self.table.cellContextRequested.connect(lambda *args: cells.append(args))

        def context(widget, point):
            position = widget.mapToGlobal(point)
            QApplication.sendEvent(widget, QContextMenuEvent(QContextMenuEvent.Reason.Mouse, point, position))
            return position

        first = self.cell_point(1, 1)
        self.move_pointer(self.viewport, first)
        blank_position = context(self.viewport, first)
        card = self.table._cards[self.course.id]
        card_position = context(card, card.rect().center())
        self.move_pointer(card, card.rect().center())
        self.assertEqual(self.viewport.cursor().shape(), Qt.CursorShape.ArrowCursor)
        self.assertEqual(items, [(self.course.id, card_position)])
        self.assertEqual(cells, [(1, 1, blank_position)])

    def test_card_drag_preserves_span_and_suppresses_the_edit_click(self):
        self.addCleanup(apply_application_theme, self.app, "light")
        moves, clicks = [], []
        self.table.courseMoveRequested.connect(lambda *args: moves.append(args))
        self.table.courseClicked.connect(clicks.append)
        window = self.table.windowHandle()

        def press_and_move(start, target):
            QTest.mousePress(window, Qt.MouseButton.LeftButton, pos=self.viewport.mapTo(self.table, start))
            self.move_pointer(self.viewport, target)

        def release(target):
            QTest.mouseRelease(window, Qt.MouseButton.LeftButton, pos=self.viewport.mapTo(self.table, target))

        start = self.cell_point(2, 1)
        slight_move = start + QPoint(1, 0)
        press_and_move(start, slight_move)
        self.assertFalse(self.table._move_preview.isVisible())
        release(slight_move)
        self.assertEqual(clicks, [self.course.id])

        target = self.cell_point(1, 3)
        press_and_move(start, target)
        self.assertEqual(self.table._move_target, (1, 3, 5))
        preview = self.table._move_preview
        card = self.table._cards[self.course.id]
        self.assertTrue(card.picked_up)
        self.assertTrue(preview.isVisible())
        self.assertEqual(preview.geometry(), self.table._span_preview_rect(1, 3, 5))
        self.assertEqual(preview.name, self.course.name)
        self.assertTrue(preview.conflicting)
        self.move_pointer(self.viewport, self.cell_point(3, 3))
        self.assertFalse(preview.conflicting)
        self.move_pointer(self.viewport, target)
        self.assertTrue(preview.conflicting)
        for theme in ("light", "dark", "system"):
            apply_application_theme(self.app, theme)
            self.table.apply_theme()
            image = preview.grab().toImage()
            pixel = image.pixelColor(round(6 * image.devicePixelRatio()), round(12 * image.devicePixelRatio()))
            expected = QColor(course_colors("coral_orange")[0])
            self.assertTrue(all(abs(a - b) <= 12 for a, b in zip(pixel.getRgb()[:3], expected.getRgb()[:3])))
        release(target)
        self.assertEqual(moves, [(self.course.id, 1, 3, 5)])
        self.assertEqual(clicks, [self.course.id])
        self.assertFalse(card.picked_up)
        self.assertFalse(preview.isVisible())

        invalid = QPoint(self.cell_point(3, 5).x(), self.table._lunch_top + self.table._lunch_height // 2)
        press_and_move(start, invalid)
        self.assertIsNone(self.table._move_target)
        release(invalid)
        self.assertEqual(len(moves), 1)
        self.assertEqual(len(clicks), 1)

    def test_move_conflicts_check_shared_teaching_weeks_with_hidden_cards(self):
        table = self.table
        odd = Course(name="Odd weeks", weekday=3, start_period=3, end_period=4, parity="odd", end_week=16)
        even = Course(name="Even weeks", weekday=4, start_period=1, end_period=3, parity="even", end_week=16)
        later = Course(name="Later odd weeks", weekday=5, start_period=1, end_period=3,
                       parity="odd", start_week=11, end_week=15)
        self.semester.courses.extend((odd, even, later))

        for week, parity, end_week, targets in (
            (8, "all", 16, ((3, True), (2, False))),
            (7, "odd", 9, ((4, False), (5, False), (3, True))),
        ):
            with self.subTest(week=week, parity=parity):
                self.course.parity = parity
                self.course.end_week = end_week
                table.set_schedule(self.semester, week, True, True, show_outside_week=False)
                self.assertNotIn((odd if week == 8 else even).id, table._cards)
                card = table._cards[self.course.id]
                start = self.cell_point(2, 1)
                handle = table.windowHandle()
                QTest.mousePress(handle, Qt.MouseButton.LeftButton, pos=self.viewport.mapTo(table, start))
                for day, conflicting in targets:
                    self.move_pointer(self.viewport, self.cell_point(day, 1))
                    self.assertTrue(table._move_preview.isVisible())
                    self.assertEqual(table._move_preview.conflicting, conflicting)
                QTest.keyClick(card, Qt.Key.Key_Escape)
                QTest.mouseRelease(handle, Qt.MouseButton.LeftButton, pos=self.viewport.mapTo(table, start))
                self.assertFalse(card.picked_up)
                self.assertFalse(table._move_preview.isVisible())

    def test_card_drag_keeps_the_grabbed_period_and_clamps_to_first_and_last_rows(self):
        moves = []
        self.table.courseMoveRequested.connect(lambda *args: moves.append(args))
        window = self.table.windowHandle()
        last = len(self.semester.periods)
        for grabbed, target, expected in (
            (3, self.cell_point(3, 3), (3, 1, 3)),
            (3, self.cell_point(4, 1), (4, 1, 3)),
            (1, self.cell_point(5, last), (5, last - 2, last)),
        ):
            with self.subTest(grabbed=grabbed, target=target):
                start = self.cell_point(2, grabbed)
                QTest.mousePress(window, Qt.MouseButton.LeftButton, pos=self.viewport.mapTo(self.table, start))
                self.move_pointer(self.viewport, target)
                self.assertEqual(self.table._move_target, expected)
                self.assertTrue(self.table._move_preview.isVisible())
                QTest.mouseRelease(window, Qt.MouseButton.LeftButton, pos=self.viewport.mapTo(self.table, target))
                self.assertEqual(moves[-1], (self.course.id, *expected))
        self.assertEqual(len(moves), 3)

    def test_card_drag_scrolls_at_viewport_edge_and_can_be_canceled(self):
        self.table.resize(640, 350)
        self.app.processEvents()
        window = self.table.windowHandle()
        start = self.cell_point(2, 1)
        edge = QPoint(self.cell_point(3, 1).x(), self.viewport.height() - 4)
        moves, clicks = [], []
        self.table.courseMoveRequested.connect(lambda *args: moves.append(args))
        self.table.courseClicked.connect(clicks.append)
        QTest.mousePress(window, Qt.MouseButton.LeftButton, pos=self.viewport.mapTo(self.table, start))
        self.move_pointer(self.viewport, edge)
        QTest.qWait(160)
        self.assertGreater(self.table.verticalScrollBar().value(), 0)
        card = self.table._cards[self.course.id]
        QTest.keyClick(card, Qt.Key.Key_Escape)
        self.assertFalse(self.table._move_preview.isVisible())
        QTest.mouseRelease(window, Qt.MouseButton.LeftButton, pos=self.viewport.mapTo(self.table, edge))
        self.assertFalse(moves)
        self.assertFalse(clicks)

    def test_off_week_cards_show_their_status_without_blocking_grid_actions(self):
        self.assertNotIn(self.weekend.id, self.table._cards)
        even_course = Course(name="Even weeks", weekday=3, parity="even", end_week=16)
        self.semester.courses.append(even_course)
        self.table.set_schedule(self.semester, 1, True, True, show_outside_week=True)
        off_week = self.table._cards[self.weekend.id]
        self.assertTrue(off_week.outside_week)
        self.assertEqual(self.table._day_count, 7)
        self.assertTrue(off_week.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents))
        self.assertFalse(self.table.flash_course(self.weekend.id))
        point = self.cell_point(7, 6)
        self.assertTrue(off_week.geometry().contains(point))
        for language, weeks, parity, tooltip_weeks in (
            ("en_US", "Off week · Wks 2–8", "Off week · Even", "Weeks 2–8 · Every week"),
            ("zh_CN", "非本周 · 2–8周", "非本周 · 双周", "第 2–8 周 · 每周"),
        ):
            set_language(language)
            self.table.retranslate()
            self.assertIn(weeks, off_week.accessibleDescription())
            self.assertIn(parity, self.table._cards[even_course.id].accessibleDescription())
            global_point = self.viewport.mapToGlobal(point)
            with patch("ui.timetable.QToolTip.showText") as show_tooltip:
                event = QHelpEvent(QEvent.Type.ToolTip, point, global_point)
                self.assertTrue(QApplication.sendEvent(self.viewport, event))
                show_tooltip.assert_called_once_with(global_point, off_week.toolTip(), self.viewport,
                                                     off_week.geometry(), off_week.toolTipDuration())
                for detail in ("Sunday", "Gym", "H. Teacher", "Bring &lt;equipment&gt;", tooltip_weeks):
                    self.assertIn(detail, show_tooltip.call_args.args[1])
        clicks, ranges = [], []
        self.table.cellClicked.connect(lambda *args: clicks.append(args))
        self.table.cellRangeSelected.connect(lambda *args: ranges.append(args))
        QTest.mouseClick(self.table.windowHandle(), Qt.MouseButton.LeftButton, pos=self.viewport.mapTo(self.table, point))
        self.drag(point, self.cell_point(7, 7), (7, 6, 7))
        self.assertEqual(clicks, [(7, 6)])
        self.assertEqual(ranges, [(7, 6, 7)])
        self.table.refresh_clock(datetime(2026, 9, 6, 14, 10))
        self.assertFalse(off_week.active)
        self.table.set_schedule(self.semester, 2, True, True, show_outside_week=True)
        self.assertFalse(self.table._cards[self.weekend.id].outside_week)

    def test_transparent_canvas_preserves_opaque_cards(self):
        host = QWidget()
        host.setObjectName("timetableHost")
        host.setStyleSheet("QWidget#timetableHost { background: #234567; }")
        host.resize(self.table.size())
        self.table.setParent(host)
        self.table.move(0, 0)
        self.table.show()
        host.show()
        self.addCleanup(host.deleteLater)
        self.app.processEvents()
        surface = self.viewport.mapTo(host, self.cell_point(1, 1))
        corner = self.table._corner.mapTo(host, QPoint(5, 5))
        card = self.table._cards[self.course.id]
        swatch = card.mapTo(host, QPoint(2, card.height() // 2))

        def pixel(pixmap, point):
            return pixmap.toImage().pixelColor(point * pixmap.devicePixelRatio())

        original = host.grab()
        self.assertEqual(pixel(original, surface), QColor(colors()["surface"]))
        self.table.set_background_opacity(0)
        updated = host.grab()
        self.assertEqual(pixel(updated, surface), QColor("#234567"))
        self.assertEqual(pixel(updated, corner), QColor("#234567"))
        self.assertEqual(pixel(updated, swatch), pixel(original, swatch))

    def test_time_pill_leaves_no_partial_axis_labels_on_opaque_or_transparent_canvas(self):
        host = QWidget()
        host.setObjectName("timetableHost")
        host.setStyleSheet("QWidget#timetableHost { background: #234567; }")
        host.resize(self.table.size())
        self.table.setParent(host)
        self.table.move(0, 0)
        self.table.show()
        host.show()
        self.addCleanup(host.deleteLater)
        self.app.processEvents()
        axis_origin = self.table._axis.mapTo(host, QPoint())
        top, following_top = self.table._row_tops[:2]
        period_bottom = top + self.table._row_heights[0]

        def pixels(grab, x_values, y_values):
            image = grab.toImage()
            return [image.pixelColor((axis_origin + QPoint(x, y)) * grab.devicePixelRatio())
                    for y in y_values for x in x_values]

        for opacity, background in ((100, colors()["surface"]), (0, "#234567")):
            with self.subTest(opacity=opacity):
                self.table.set_background_opacity(opacity)
                self.table.refresh_clock(datetime(2026, 9, 2, 7, 55))
                before = host.grab()
                self.table.refresh_clock(datetime(2026, 9, 2, 8, 22, 30))
                after = host.grab()
                period_interior = range(top + 1, period_bottom - 1)
                outside_pill = [y for y in period_interior if abs(y + 0.5 - self.table._indicator_y) > 11]
                axis_interior = range(2, self.table._axis.width() - 2)
                self.assertIn(QColor(colors()["accent_solid"]), pixels(after, range(25, 70), period_interior))
                original_colors = {color.name() for color in pixels(before, axis_interior, outside_pill)}
                remaining_colors = {color.name() for color in pixels(after, axis_interior, outside_pill)}
                self.assertNotEqual(original_colors, {QColor(background).name()})
                self.assertEqual(remaining_colors, {QColor(background).name()})
                next_row = range(following_top, following_top + self.table._row_heights[1])
                self.assertEqual(pixels(before, range(4, 70), next_row), pixels(after, range(4, 70), next_row))

    def test_current_time_guide_connects_axis_and_grid_below_active_card_text(self):
        card = self.table._cards[self.course.id]
        axis_right = self.table._axis.geometry().right()
        grid_origin = self.viewport.mapTo(self.table, QPoint())
        current_time = datetime(2026, 9, 1, 8, 15)
        past_title = datetime(2026, 9, 1, 8, 35)
        before_period = datetime(2026, 9, 1, 7, 55)

        for opacity in (100, 0):
            with self.subTest(opacity=opacity):
                self.table.set_background_opacity(opacity)
                self.table.refresh_clock(before_period)
                before = self.table.grab()
                self.table.refresh_clock(current_time)
                after = self.table.grab()
                image, previous = after.toImage(), before.toImage()
                dpr = after.devicePixelRatio()
                row = int(self.table._indicator_y)
                y = grid_origin.y() + row
                today_left = grid_origin.x() + self.table._day_edges[1]
                self.assertTrue(card.active)
                self.assertLess(row - card.y(), CARD_PAD_Y + card._title_height)
                self.assertGreaterEqual(row - card.y(), CARD_PAD_Y)

                def column(x, source):
                    return [source.pixelColor(QPoint(x, y + offset) * dpr) for offset in (-1, 0, 1)]

                third_day = grid_origin.x() + self.cell_point(3, 1).x()
                for x in (axis_right, grid_origin.x(), third_day):
                    self.assertNotEqual(column(x, image), column(x, previous))
                    self.assertNotIn(QColor(colors()["accent"]), column(x, image))
                self.assertIn(QColor(colors()["accent"]), column(today_left + 1, image))

                self.table.refresh_clock(past_title)
                self.assertTrue(card.active)
                same_card = self.table.grab().toImage()
                for x in range(CARD_PAD_X, card.width() - CARD_PAD_X):
                    local = QPoint(x, row - card.y())
                    physical = card.mapTo(self.table, local) * dpr
                    self.assertEqual(image.pixelColor(physical), same_card.pixelColor(physical))

    def test_two_period_card_draws_left_aligned_summary_only_if_it_fits(self):
        course = Course(name="Lab", teacher="Teacher Y", location="Room B", weekday=3,
                        start_period=2, end_period=3, end_week=16)
        self.semester.courses.append(course)
        self.table.set_schedule(self.semester, 1, True)
        self.table.refresh_clock(datetime(2026, 9, 1, 7, 55))
        card = self.table._cards[course.id]
        summary = card.grab()
        self.assertEqual(card._summary, course.teacher)
        with patch.object(card, "_summary", ""):
            plain = card.grab()
        image, baseline = summary.toImage(), plain.toImage()
        dpr = summary.devicePixelRatio()
        changed = {(x, y) for y in range(image.height()) for x in range(image.width())
                   if image.pixel(x, y) != baseline.pixel(x, y)}
        self.assertTrue(changed)
        self.assertLess(min(x for x, _ in changed) / dpr, CARD_PAD_X + PIN_SPACE)
        summary_y = CARD_PAD_Y + card._title_height + card._place_height + 2 * TEXT_GAP
        self.assertGreaterEqual(min(y for _, y in changed) / dpr, summary_y - 1)

        card.resize(card.width(), summary_y + CARD_PAD_Y)
        compact = card.grab().toImage()
        with patch.object(card, "_summary", ""):
            self.assertEqual(compact, card.grab().toImage())

    def test_theme_refresh_recolors_the_existing_canvas_and_card(self):
        self.addCleanup(apply_application_theme, self.app, "dark" if is_dark() else "light")
        card = self.table._cards[self.course.id]
        seen = []
        for mode in ("light", "dark", "light"):
            apply_application_theme(self.app, mode)
            self.table.apply_theme()
            self.app.processEvents()
            sample = card.grab()
            image = sample.toImage()
            point = QPoint(2, card.height() // 2) * sample.devicePixelRatio()
            seen.append(image.pixelColor(point))
            _, accent = course_colors(self.course.color)
            self.assertEqual(seen[-1], QColor(accent))
            viewport = self.viewport.grab()
            probe = self.cell_point(3, 1) * viewport.devicePixelRatio()
            self.assertEqual(viewport.toImage().pixelColor(probe), QColor(colors()["surface"]))
            self.assertIn(course_ink(self.course.color), card.toolTip())
            self.assertIs(card, self.table._cards[self.course.id])
        self.assertEqual(seen[0], seen[2])
        self.assertNotEqual(seen[0], seen[1])

    def test_collapsed_lunch_is_clickable_and_weekends_hide_only_when_empty(self):
        expansions = []
        self.table.lunchExpandRequested.connect(lambda: expansions.append(True))
        collapsed_height = self.table._lunch_height
        self.assertEqual(collapsed_height, 22)
        y = self.table._lunch_top + collapsed_height // 2
        QTest.mouseClick(self.viewport, Qt.MouseButton.LeftButton, pos=QPoint(5, y))
        handle = self.table._lunch_handle
        QTest.mouseClick(handle, Qt.MouseButton.LeftButton, pos=handle.rect().center())
        self.assertEqual(expansions, [True, True])
        for language, caption in (("en_US", "Lunch 12:35–14:00"), ("zh_CN", "午休 12:35–14:00")):
            set_language(language)
            self.table.retranslate()
            self.assertIn(caption, handle.toolTip())
            self.table.grab()
        self.assertEqual(self.table._day_count, 5)
        self.table.set_schedule(self.semester, 2, False, True)
        self.assertEqual(self.table._day_count, 7)
        self.assertGreater(self.table._lunch_height, collapsed_height)
        self.assertFalse(handle.isVisible())
        self.table.refresh_clock(datetime(2026, 9, 13, 14, 10))
        self.table.set_schedule(self.semester, 1, True, True)
        self.assertEqual(self.table._day_count, 5)

    def test_course_stays_active_through_break_and_flash_reveals_card(self):
        card = self.table._cards[self.course.id]
        self.table.refresh_clock(datetime(2026, 9, 1, 8, 50))
        self.assertTrue(card.active)
        self.assertEqual(self.table._clock_text, "08:50")
        self.assertAlmostEqual(self.table._indicator_y, self.table._row_heights[0])
        self.table.refresh_clock(datetime(2026, 9, 1, 10, 45))
        self.assertFalse(card.active)
        self.table.resize(550, 350)
        self.app.processEvents()
        self.assertTrue(self.table.flash_course(self.late.id))
        late_card = self.table._cards[self.late.id]
        self.assertGreater(self.table.verticalScrollBar().value(), 0)
        self.assertTrue(self.viewport.rect().contains(late_card.geometry()))
        self.assertTrue(late_card.flashing)
        animation = self.table._flash_animation
        animation.setCurrentTime(animation.duration() // 2)
        self.assertGreater(late_card.flash_strength, 0.0)
        self.assertLess(late_card.flash_strength, 1.0)
        animation.setCurrentTime(animation.duration())
        self.assertFalse(late_card.flashing)


if __name__ == "__main__":
    unittest.main()
