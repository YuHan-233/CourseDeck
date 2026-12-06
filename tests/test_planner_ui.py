import unittest
from datetime import date, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from PySide6.QtCore import QCoreApplication, QEvent, QMimeData, QPoint, QPointF, QRect, QTimer, QUrl, Qt
from PySide6.QtGui import QColor, QDragEnterEvent, QDropEvent, QMouseEvent, QWheelEvent
from PySide6.QtTest import QSignalSpy, QTest
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QDialog, QFrame, QLabel, QListView, QScrollArea, QStyle, QStyleOptionButton,
    QStyleOptionSlider,
)

from i18n import set_language, tr
from models import Course, Schedule, make_semester
from planner import Session, TeachingClass, example_library, load_planner, write_template
from storage import load_schedule
from ui.main_window import DATA_PAGE, LIST_PAGE, PLANNER_PAGE, TERM_PAGE, WEEK_PAGE, MainWindow
from ui.planner_dialogs import ApplyDialog, DetailDialog, ExportDialog, ImportDialog, ManualClassDialog, PlannerDialog, SelectionDialog
from ui.planner_grid import _slot_text
from ui.settings_dialog import PeriodsDialog
from ui.smooth_scroll import AnimatedScrollBar
from ui.theme import colors, is_dark


class PlannerUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        set_language("zh_CN")
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "schedule.json"
        today = date.today()
        self.semester = make_semester("第一学期", today - timedelta(days=today.weekday()), 14)
        self.semester.periods = self.semester.periods[:12]
        self.semester.courses = [
            Course(name="正式课程", start_period=2, end_period=2, end_week=14),
            Course(name="临时记录", kind="note", end_week=14),
        ]
        self.schedule = Schedule([self.semester], self.semester.id)
        self.window = self.open_window(self.schedule)
        self.page = self.window.planner
        self.page._update_library(example_library().classes, append=False)
        self.window.nav_buttons[PLANNER_PAGE].click()
        self.app.processEvents()

    def open_window(self, schedule):
        window = MainWindow(schedule, self.path)
        window.resize(840, 565)
        window.show()
        window.activateWindow()
        self.app.processEvents()
        self.addCleanup(self.dispose_window, window)
        return window

    def dispose_window(self, window):
        window.geometry_timer.stop()
        window.hide()
        window.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.app.processEvents()

    def drive_dialog(self, action, dialog_type, callback):
        result = []
        seen = []
        timer = QTimer()
        timer.setInterval(10)

        def check():
            dialog = self.app.activeModalWidget()
            if dialog is None:
                return
            timer.stop()
            seen.append(dialog)
            try:
                self.assertIsInstance(dialog, dialog_type)
                callback(dialog)
                self.assertFalse(dialog.isVisible(), "The dialog did not close")
            except Exception as error:
                result.append(error)
                if isinstance(dialog, QDialog):
                    dialog.reject()

        timer.timeout.connect(check)
        timer.start()
        try:
            action()
        finally:
            timer.stop()
        self.app.processEvents()
        if result:
            raise result[0]
        self.assertTrue(seen, f"{dialog_type.__name__} did not open")

    def entry_index(self, code, section="001"):
        for row, entry in enumerate(self.page.library_model.entries):
            if (entry.item.code, entry.item.section) == (code, section):
                return self.page.library_model.index(row)
        self.fail(f"No class {code} {section} in the filtered model")

    def click_class(self, code, section="001"):
        index = self.entry_index(code, section)
        view = self.page.library
        entry = self.page.library_model.entries[index.row()]
        view.scrollTo(index, QAbstractItemView.ScrollHint.PositionAtCenter)
        self.app.processEvents()
        point = view.itemDelegate().action_rect(view.visualRect(index), entry).center()
        self.assertTrue(view.viewport().rect().contains(point))
        QTest.mouseClick(view.viewport(), Qt.MouseButton.LeftButton, pos=point)
        self.app.processEvents()

    def hover_class(self, code, section="001", *, action=False):
        index = self.entry_index(code, section)
        view = self.page.library
        view.scrollTo(index, QAbstractItemView.ScrollHint.PositionAtCenter)
        self.app.processEvents()
        rect = view.visualRect(index)
        if action:
            rect = view.itemDelegate().action_rect(rect, self.page.library_model.entries[index.row()])
        point = rect.intersected(view.viewport().rect()).center()
        event = QMouseEvent(QEvent.Type.MouseMove, QPointF(point), QPointF(view.viewport().mapToGlobal(point)),
                            Qt.MouseButton.NoButton, Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier)
        self.app.sendEvent(view.viewport(), event)
        self.app.processEvents()

    def grade(self, value):
        return next(item for item in self.page.grade_group.buttons() if item.property("grade") == value)

    def wheel(self, widget, *, angle=QPoint(0, -120), pixel=QPoint(), shift=False, pos=None):
        point = pos if pos is not None else widget.rect().center()
        modifiers = Qt.KeyboardModifier.ShiftModifier if shift else Qt.KeyboardModifier.NoModifier
        event = QWheelEvent(QPointF(point), QPointF(widget.mapToGlobal(point)), pixel, angle,
                            Qt.MouseButton.NoButton, modifiers, Qt.ScrollPhase.NoScrollPhase, False)
        self.app.sendEvent(widget, event)
        return event.isAccepted()

    @staticmethod
    def scrollbar_part(bar, part):
        option = QStyleOptionSlider()
        bar.initStyleOption(option)
        return bar.style().subControlRect(QStyle.ComplexControl.CC_ScrollBar, option, part, bar)

    def test_list_wheel_animates_accumulates_and_clamps(self):
        view = self.page.library
        bar = view.verticalScrollBar()
        with patch.object(QApplication, "wheelScrollLines", return_value=3):
            self.assertTrue(self.wheel(view.viewport()))
            self.assertEqual(bar.value(), 0)
            self.assertTrue(view.smooth_scroll.is_animating)
            QTest.qWait(50)
            self.assertGreater(bar.value(), 0)
            self.assertLess(bar.value(), 84)
            self.assertTrue(self.wheel(view.viewport()))
        QTest.qWait(230)
        self.assertEqual(bar.value(), 168)
        bar.setValue(bar.maximum() - 20)
        self.assertTrue(self.wheel(view.viewport(), angle=QPoint(0, -360)))
        QTest.qWait(230)
        self.assertEqual(bar.value(), bar.maximum())
        self.assertFalse(self.wheel(view.viewport()))
        self.assertFalse(view.smooth_scroll.is_animating)

    def test_list_wheel_keeps_advancing_during_an_eight_millisecond_burst(self):
        view = self.page.library
        bar = view.verticalScrollBar()
        samples = []
        burst = QTimer(self.window, interval=8, timerType=Qt.TimerType.PreciseTimer)

        def feed_wheel():
            samples.append(bar.value())
            self.wheel(view.viewport(), angle=QPoint(0, -60))
            if len(samples) == 9:
                burst.stop()

        burst.timeout.connect(feed_wheel)
        with patch.object(QApplication, "wheelScrollLines", return_value=3):
            burst.start()
            QTest.qWait(150)
            burst.stop()
        self.assertEqual(len(samples), 9)
        self.assertGreaterEqual(len(set(samples)), 4)
        self.assertGreater(samples[-1], 42)
        QTest.qWait(250)
        self.assertEqual(bar.value(), min(9 * 42, bar.maximum()))
        self.assertFalse(view.smooth_scroll.is_animating)

    def test_pixel_wheel_interrupts_angle_animation_and_uses_pixel_distance(self):
        view = self.page.library
        bar = view.verticalScrollBar()
        bar.setValue(20)
        self.assertTrue(self.wheel(view.viewport()))
        QTest.qWait(45)
        previous = bar.value()
        self.assertTrue(self.wheel(view.viewport(), pixel=QPoint(0, -13), angle=QPoint(0, 120)))
        self.assertEqual(bar.value(), previous + 13)
        self.assertFalse(view.smooth_scroll.is_animating)
        QTest.qWait(230)
        self.assertEqual(bar.value(), previous + 13)

    def test_grid_header_scrolls_both_axes_and_stays_fixed(self):
        grid = self.page.grid
        left, top = grid.horizontalScrollBar(), grid.verticalScrollBar()
        self.page.weekends.setChecked(True)
        self.app.processEvents()
        self.assertGreater(left.maximum(), 0)
        header_rect = grid.header.geometry()
        with patch.object(QApplication, "wheelScrollLines", return_value=3):
            self.assertTrue(self.wheel(grid.header))
            self.assertTrue(self.wheel(grid.header, shift=True))
        self.assertEqual((left.value(), top.value()), (0, 0))
        QTest.qWait(230)
        self.assertEqual((left.value(), top.value()), (min(72, left.maximum()), 72))
        self.assertEqual(grid.header.geometry(), header_rect)
        left.setValue(0)
        self.assertTrue(self.wheel(grid.header, pixel=QPoint(-11, -7)))
        self.assertEqual((left.value(), top.value()), (11, 79))

    def test_grid_horizontal_scrollbar_drag_preserves_vertical_wheel_motion(self):
        grid = self.page.grid
        left, top = grid.horizontalScrollBar(), grid.verticalScrollBar()
        grid.canvas.setMinimumWidth(grid.viewport().width() + 300)
        self.app.processEvents()
        with patch.object(QApplication, "wheelScrollLines", return_value=3):
            self.assertTrue(self.wheel(grid.header))
            self.assertTrue(self.wheel(grid.header, shift=True))
        left.setValue(10)
        self.assertTrue(grid.smooth_scroll.is_animating)
        thumb = self.scrollbar_part(left, QStyle.SubControl.SC_ScrollBarSlider)
        QTest.mousePress(left, Qt.MouseButton.LeftButton, pos=thumb.center())
        self.assertTrue(left.isSliderDown())
        self.assertTrue(grid.smooth_scroll.is_animating)
        end = thumb.center() + QPoint(15, 0)
        QTest.mouseMove(left, end)
        QTest.mouseRelease(left, Qt.MouseButton.LeftButton, pos=end)
        dragged = left.value()
        self.assertGreater(dragged, 10)
        QTest.qWait(230)
        self.assertEqual((left.value(), top.value()), (dragged, 72))
        self.assertFalse(grid.smooth_scroll.is_animating)

    def test_list_wheel_yields_to_native_and_programmatic_scrolls(self):
        view = self.page.library
        bar = view.verticalScrollBar()
        viewport = view.viewport()
        left_button = Qt.MouseButton.LeftButton
        thumb = self.scrollbar_part(bar, QStyle.SubControl.SC_ScrollBarSlider)
        groove = self.scrollbar_part(bar, QStyle.SubControl.SC_ScrollBarGroove)
        self.assertTrue(self.wheel(viewport))
        QTest.mousePress(bar, left_button, pos=thumb.center())
        self.assertTrue(bar.isSliderDown())
        self.assertFalse(view.smooth_scroll.is_animating)
        point = thumb.center() + QPoint(0, 15)
        QTest.mouseMove(bar, point)
        expected = QStyle.sliderValueFromPosition(bar.minimum(), bar.maximum(), 15, groove.height() - thumb.height())
        self.assertEqual(bar.value(), expected)
        QTest.mouseRelease(bar, left_button, pos=point)
        QTest.qWait(200)
        self.assertEqual(bar.value(), expected)

        for interrupt in (
            lambda: QTest.mouseClick(bar, left_button, pos=groove.bottomLeft() + QPoint(5, -3)),
            lambda: QTest.keyClick(view, Qt.Key.Key_PageDown),
            lambda: bar.setValue(bar.value()),
            lambda: view.scrollTo(view.model().index(0), QAbstractItemView.ScrollHint.PositionAtTop),
            lambda: bar.setMaximum(bar.maximum() - 1),
            lambda: self.page.search.setText("001"),
            lambda: self.window.select_page(WEEK_PAGE),
        ):
            bar.setValue(0)
            self.assertTrue(self.wheel(viewport))
            self.assertTrue(view.smooth_scroll.is_animating)
            interrupt()
            self.assertFalse(view.smooth_scroll.is_animating)
        stopped = bar.value()
        QTest.qWait(230)
        self.assertEqual(bar.value(), stopped)

    def test_list_wheel_refreshes_cross_card_preview_in_the_settled_frame(self):
        view = self.page.library
        viewport = view.viewport()
        self.hover_class("GE203")
        canvas = self.page.grid.canvas
        self.assertEqual(canvas.days, 7)
        point = view.visualRect(self.entry_index("GE203")).intersected(viewport.rect()).center()
        seen = QSignalSpy(view.hovered)
        previews_at_settle = []
        view.smooth_scroll.settled.connect(lambda: previews_at_settle.append(canvas.preview))
        with (patch.object(viewport, "underMouse", return_value=True),
              patch("ui.planner_page.QCursor.pos", return_value=viewport.mapToGlobal(point))):
            self.assertTrue(self.wheel(viewport, angle=QPoint(0, 240), pos=point))
            QTest.qWait(90)
            self.assertEqual(seen.count(), 1)
            self.assertIsNone(canvas.preview)
            self.assertEqual(canvas.days, 5)
            QTest.qWait(160)
        self.assertEqual(seen.count(), 2)
        expected = self.page.library_model.entries[view.indexAt(point).row()]
        self.assertEqual(seen.at(1)[0], expected)
        self.assertEqual(previews_at_settle, [expected.item])
        self.assertEqual(canvas.preview, expected.item)
        self.hover_class("GE203")
        self.assertEqual(canvas.days, 7)

    def test_list_wheel_keeps_preview_while_the_pointer_stays_on_the_same_card(self):
        view = self.page.library
        viewport = view.viewport()
        self.hover_class("GE203")
        canvas = self.page.grid.canvas
        preview = canvas.preview
        point = view.visualRect(self.entry_index("GE203")).intersected(viewport.rect()).center()
        seen = QSignalSpy(view.hovered)
        with (patch.object(viewport, "underMouse", return_value=True),
              patch("ui.planner_page.QCursor.pos", return_value=viewport.mapToGlobal(point))):
            self.assertTrue(self.wheel(viewport, angle=QPoint(0, 12), pos=point))
            QTest.qWait(120)
            self.assertEqual(canvas.preview, preview)
            self.assertEqual(seen.count(), 1)
            self.assertTrue(self.wheel(viewport, pixel=QPoint(0, 3), pos=point))
            self.assertEqual(seen.count(), 1)
            self.assertEqual(canvas.preview, preview)
            QTest.qWait(100)
        self.assertEqual(seen.count(), 2)
        self.assertEqual([seen.at(i)[0].item for i in range(seen.count())], [preview, preview])

    def test_navigation_shortcuts_geometry_and_widget_return(self):
        self.assertEqual(self.window.pages.currentIndex(), PLANNER_PAGE)
        self.assertTrue(self.window.add_button.isHidden())
        self.assertEqual(self.window.title.text(), tr("main.course_planner"))
        self.assertEqual(self.window.size().width(), 840)
        self.assertEqual(self.window.size().height(), 565)
        self.assertEqual(len(self.page.findChildren(QFrame, "contentCard")), 2)
        left, right = self.page.splitter.sizes()
        self.assertAlmostEqual(left / (left + right), .39, delta=.04)
        self.assertGreater(self.page.library.viewport().height(), 110)
        self.window.nav_buttons[PLANNER_PAGE].setFocus()
        QTest.keyClick(self.window.nav_buttons[PLANNER_PAGE], Qt.Key.Key_F, Qt.KeyboardModifier.ControlModifier)
        self.assertTrue(self.page.search.hasFocus())
        self.assertTrue(self.window.planner_new_shortcut.isEnabled())
        self.assertFalse(self.window.new_course_shortcut.isEnabled())
        for index, key in ((LIST_PAGE, "main.course_list"), (TERM_PAGE, "main.term_periods"),
                           (DATA_PAGE, "main.data_management"), (PLANNER_PAGE, "main.course_planner")):
            self.window.nav_buttons[index].click()
            self.assertEqual(self.window.title.text(), tr(key))
        self.window.toggle_widget()
        self.assertEqual(self.window.pages.currentIndex(), WEEK_PAGE)
        self.window.toggle_widget()
        self.assertEqual(self.window.pages.currentIndex(), PLANNER_PAGE)
        self.assertEqual(self.window.size().width(), 840)

    def test_selection_filters_and_clear_are_independent_across_plans(self):
        self.grade("24级").click()
        self.assertEqual(self.page.state.grade, "24级")
        self.assertEqual(self.page.campus.count(), 3)
        self.page.campus.setCurrentIndex(self.page.campus.findData("北校区"))
        self.assertEqual(self.page.course.count(), 3)
        self.page.course.setCurrentIndex(self.page.course.findData("计算思维"))
        self.assertEqual(self.page.library_model.rowCount(), 2)
        self.assertIn("2 个班", self.page.course.currentText())
        self.click_class("CS101")
        self.page.hide_same.setChecked(True)
        self.assertEqual(self.page.library_model.rowCount(), 1)
        self.assertIn("3", self.page.plan_stats.text())
        self.page.plan_buttons[1].click()
        self.assertEqual(self.page.library_model.rowCount(), 2)
        self.click_class("CS101", "002")
        self.assertEqual(self.page.state.selected[0].section, "002")
        self.click_class("CS101", "002")
        self.assertFalse(self.page.state.selected)
        self.click_class("CS101", "002")
        self.drive_dialog(self.page.clear_action.trigger, PlannerDialog, lambda dialog: dialog.save.click())
        self.assertFalse(self.page.state.selected)
        self.assertEqual(len(self.page.state.classes), 6)
        self.page.plan_buttons[0].click()
        self.assertEqual(self.page.state.selected[0].section, "001")
        self.page.plan_buttons[2].click()
        self.page.weekends.setChecked(True)
        self.page.splitter.setSizes([470, 530])
        self.page._save_ratio()
        left, right = self.page.splitter.sizes()
        restored_window = self.open_window(self.schedule)
        restored_window.select_page(PLANNER_PAGE)
        self.app.processEvents()
        reopened = restored_window.planner
        self.assertEqual(reopened.state.active_plan, 2)
        self.assertEqual(reopened.state.grade, "24级")
        self.assertTrue(reopened.weekends.isChecked())
        restored_left, restored_right = reopened.splitter.sizes()
        self.assertAlmostEqual(left / (left + right), restored_left / (restored_left + restored_right), delta=.02)

    def test_hover_weekend_parity_lanes_and_exact_conflict_replacement(self):
        canvas = self.page.grid.canvas
        self.assertEqual(canvas.days, 5)
        self.hover_class("GE203")
        self.assertEqual(canvas.preview.code, "GE203")
        self.assertEqual(canvas.days, 7)
        self.assertEqual(len(canvas._preview_rects), 1)
        self.app.sendEvent(self.page.library.viewport(), QEvent(QEvent.Type.Leave))
        self.assertIsNone(canvas.preview)
        self.assertEqual(canvas.days, 5)
        self.click_class("CS101")
        self.assertEqual(len(canvas.slots), 2)
        self.click_class("GE201")
        monday = [slot for slot in canvas.slots if slot.session.day == 1]
        self.assertEqual(len(monday), 2)
        self.assertLess(monday[0].geometry().right(), monday[1].geometry().left())
        self.hover_class("GE202")
        self.assertEqual(canvas.preview.code, "GE202")
        self.assertEqual({hit.other.name for hit in canvas.preview_matches.conflicts}, {"计算思维"})
        self.page.no_conflicts.setChecked(True)
        self.assertNotIn("GE202", {entry.item.code for entry in self.page.library_model.entries})
        self.assertIn("GE201", {entry.item.code for entry in self.page.library_model.entries})
        self.page.no_conflicts.setChecked(False)

        def check(dialog):
            text = "\n".join(widget.text() for widget in dialog.findChildren(QLabel))
            for part in ("计算思维", "001", "周一", "单周"):
                self.assertIn(part, text)
            dialog.save.click()

        self.drive_dialog(lambda: self.click_class("GE202"), SelectionDialog, check)
        self.assertEqual({item.code for item in self.page.state.selected}, {"GE201", "GE202"})
        self.assertIsNone(canvas.preview)
        self.click_class("GE203")
        self.assertEqual(canvas.days, 7)
        self.drive_dialog(next(slot for slot in canvas.slots if slot.item.code == "GE203").click,
                          DetailDialog, lambda dialog: dialog.save.click())
        self.assertEqual(canvas.days, 5)

    def test_selecting_a_preview_keeps_evening_weekend_scroll_and_action_cursor(self):
        item = TeachingClass("周日晚间课程", code="SUN", section="001", sessions=(Session(7, 11, 13, (1, 3, 5)),))
        self.page._update_library((item,), append=True)
        grid = self.page.grid
        view = self.page.library
        left = grid.horizontalScrollBar()
        top = grid.verticalScrollBar()

        self.hover_class("SUN")
        self.assertEqual(view.viewport().cursor().shape(), Qt.CursorShape.ArrowCursor)
        self.assertGreater(top.value(), 0)
        self.app.sendEvent(view.viewport(), QEvent(QEvent.Type.Leave))
        self.assertEqual((left.value(), top.value()), (0, 0))

        self.hover_class("SUN", action=True)
        self.assertEqual(view.viewport().cursor().shape(), Qt.CursorShape.PointingHandCursor)
        position = (left.value(), top.value())
        self.assertGreater(position[0], 0)
        self.assertGreater(position[1], 0)
        self.click_class("SUN")
        self.assertEqual(self.page.state.selected, (item,))
        self.assertIsNone(grid.canvas.preview)
        self.assertIsNone(self.page._preview_scroll)
        self.assertEqual((left.value(), top.value()), position)
        self.app.sendEvent(view.viewport(), QEvent(QEvent.Type.Leave))
        self.assertEqual(view.viewport().cursor().shape(), Qt.CursorShape.ArrowCursor)

    def test_import_confirmation_manual_practice_and_export(self):
        path = self.path.with_name("import.csv")
        write_template(path)
        mime = QMimeData()
        mime.setUrls([QUrl.fromLocalFile(str(path))])
        action = Qt.DropAction.CopyAction
        mouse = Qt.MouseButton.LeftButton
        modifiers = Qt.KeyboardModifier.NoModifier
        target = self.page.import_button
        enter = QDragEnterEvent(QPoint(5, 5), action, mime, mouse, modifiers)
        target.dragEnterEvent(enter)
        self.assertTrue(enter.isAccepted())
        drop = QDropEvent(QPointF(5, 5), action, mime, mouse, modifiers)
        self.drive_dialog(lambda: target.dropEvent(drop), ImportDialog, lambda dialog: dialog.save.click())
        self.assertTrue(drop.isAccepted())
        self.assertEqual(len(self.page.state.classes), 6)

        def enter(dialog):
            dialog.fields["name"].setText("ART Workshop")
            dialog.fields["code"].setText("ART101")
            dialog.fields["section"].setText("7")
            dialog.fields["credits"].setText("1.5")
            first = dialog.sessions[0]
            self.assertEqual(first.day.currentData(), "1")
            self.assertTrue(first.period.isEnabled() and first.weeks.isEnabled() and first.parity.isEnabled())
            first.day.setCurrentIndex(first.day.findData(""))
            self.assertFalse(first.period.isEnabled() or first.weeks.isEnabled() or first.parity.isEnabled())
            first.location.setText("Lab 4")
            dialog.save.click()

        self.drive_dialog(self.page.manual_action.trigger, ManualClassDialog, enter)
        self.page.search.setText("ART101 007")
        self.assertEqual(self.page.library_model.rowCount(), 1)
        self.click_class("ART101", "007")
        self.assertTrue(self.page.practice_panel.isVisible())
        self.assertIn("1.5", self.page.plan_stats.text())
        self.assertFalse(self.page.grid.canvas.slots)
        clipboard = Mock()
        clipboard.ownsClipboard.return_value = False
        clipboard.text.return_value = ""

        def copy(dialog):
            dialog.save.click()
            self.assertTrue(dialog.isVisible())
            self.assertEqual(dialog.error.text(), tr("planner.copy_failed"))
            clipboard.ownsClipboard.return_value = True
            dialog.save.click()

        with patch("ui.planner_dialogs.QApplication.clipboard", return_value=clipboard):
            self.drive_dialog(self.page.export_button.click, ExportDialog, copy)
        self.assertEqual(clipboard.setText.call_count, 2)
        copied = clipboard.setText.call_args.args[0]
        for text in ("ART Workshop", "ART101", "007", "1.5", "Lab 4", tr("planner.practice")):
            self.assertIn(text, copied)
        target = self.path.with_name("plan.txt")
        with patch("ui.planner_dialogs.QFileDialog.getSaveFileName", return_value=(str(target), "")):
            self.drive_dialog(self.page.export_button.click, ExportDialog, lambda dialog: dialog._save_file())
        self.assertIn("ART101", target.read_text(encoding="utf-8"))
        self.assertEqual(self.window.toast.action_button.text(), tr("toast.open_folder"))

    def test_practice_pills_fit_above_the_horizontal_scrollbar(self):
        long_name = TeachingClass("工程实践与课程设计" * 5, code="LONGPR", section="001", unscheduled=True)
        self.page._update_library((long_name,), append=True)
        self.click_class("PR101")
        self.click_class("LONGPR")
        area = self.page.practice_panel.findChild(QScrollArea)
        self.app.processEvents()
        scrollbar = area.horizontalScrollBar()
        self.assertGreater(scrollbar.maximum(), 0)
        self.assertTrue(scrollbar.isVisible())
        for index in range(self.page.practice_row.count()):
            pill = self.page.practice_row.itemAt(index).widget()
            self.assertEqual((pill.height(), pill.minimumHeight(), pill.maximumHeight()), (27, 27, 27))
            self.assertLess(pill.mapTo(area.viewport(), pill.rect().bottomLeft()).y(), area.viewport().height())

    def test_pill_strips_scroll_horizontally_and_scrollbars_render_in_every_theme(self):
        long_name = TeachingClass("工程实践与课程设计" * 5, code="LONGPR", section="001", unscheduled=True,
                                  audience=" ".join(f"{year}级" for year in range(20, 29)))
        self.page._update_library((long_name,), append=True)
        self.click_class("LONGPR")
        self.page.weekends.setChecked(True)
        grade = self.page.grade_scroller
        practice = self.page.practice_panel.findChild(QScrollArea)
        strips = ((grade, self.grade("")), (practice, self.page.practice_row.itemAt(0).widget()))
        bars = [area.horizontalScrollBar() for area, _ in strips]
        grid = self.page.grid
        bars.extend((self.page.library.verticalScrollBar(), grid.horizontalScrollBar(), grid.verticalScrollBar()))
        self.app.processEvents()

        handle = self.window.windowHandle()
        for area, pill in strips:
            bar = area.horizontalScrollBar()
            self.assertGreater(bar.maximum(), 8)
            # QtTest injects window wheel positions in device pixels.
            point = QPointF(pill.mapTo(self.window, QPoint(4, pill.rect().center().y()))) * handle.devicePixelRatio()
            QTest.wheelEvent(handle, point, QPoint(0, -120))
            self.assertEqual(bar.value(), 0)
            QTest.qWait(225)
            self.assertGreater(bar.value(), 0)
            bar.setValue(0)
            QTest.wheelEvent(handle, point, QPoint(), pixelDelta=QPoint(-8, -23))
            self.assertEqual(bar.value(), 8)

        thumb_colors = {}
        for mode in ("light", "dark", "system"):
            self.window.set_theme_mode(mode)
            self.app.processEvents()
            for area, pill in strips:
                self.assertEqual(area.height(), 41)
                self.assertEqual(pill.height(), 27)
                self.assertLess(pill.mapTo(area.viewport(), pill.rect().bottomLeft()).y(), area.viewport().height())
            for bar in bars:
                self.assertIsInstance(bar, AnimatedScrollBar)
                self.assertTrue(bar.isVisible())
                thumb = self.scrollbar_part(bar, QStyle.SubControl.SC_ScrollBarSlider)
                groove = self.scrollbar_part(bar, QStyle.SubControl.SC_ScrollBarGroove)
                horizontal = bar.orientation() == Qt.Orientation.Horizontal
                self.assertEqual((groove.left(), groove.right()) if horizontal else (groove.top(), groove.bottom()),
                                 (2, (bar.width() if horizontal else bar.height()) - 3))
                self.assertGreaterEqual(thumb.width() if horizontal else thumb.height(), 28)
                self.assertEqual(bar.height() if horizontal else bar.width(), 10 if horizontal else 12)
                image = bar.grab().toImage()
                scale = image.devicePixelRatio()
                center = thumb.center()
                edge = QPoint(center.x(), 0) if horizontal else QPoint(0, center.y())
                fill = image.pixelColor(round(center.x() * scale), round(center.y() * scale))
                self.assertNotEqual(fill, image.pixelColor(round(edge.x() * scale), round(edge.y() * scale)))
                if bar is bars[0]:
                    thumb_colors[mode] = fill
            corner = grid.cornerWidget().grab().toImage()
            self.assertEqual(corner.pixelColor(corner.rect().center()), QColor(colors()["surface"]))
        self.assertNotEqual(thumb_colors["light"], thumb_colors["dark"])

    def test_apply_replace_expand_crop_new_term_and_keyboard_undo(self):
        long = TeachingClass("扩展排课", code="EXT", section="001", credits="3", sessions=(
            Session(7, 12, 15, (3, 5, 7, 18), "A201"),
        ))
        self.page._update_library((long,), append=True)
        self.click_class("EXT")
        self.click_class("PR101")

        def apply_with(mode, *, expand=True):
            def check(dialog):
                dialog.mode.setCurrentIndex(dialog.mode.findData(mode))
                self.assertFalse(dialog.range_field.isHidden())
                dialog.range_choice.setCurrentIndex(dialog.range_choice.findData(expand))
                dialog.save.click()
            self.drive_dialog(self.page.apply_button.click, ApplyDialog, check)

        def shortcut(key):
            self.window.activateWindow()
            self.app.processEvents()
            self.page.apply_button.setFocus()
            QTest.keyClick(self.page.apply_button, key, Qt.KeyboardModifier.ControlModifier)
            self.app.processEvents()

        apply_with("append", expand=False)
        self.assertEqual(len(self.window.semester.periods), 12)
        self.assertEqual([c.end_period for c in self.window.semester.courses if c.name == "扩展排课"], [12])
        shortcut(Qt.Key.Key_Z)
        self.assertEqual(load_schedule(self.path).active, self.semester)
        apply_with("replace")
        changed = load_schedule(self.path).active
        self.assertEqual((len(changed.periods), changed.weeks), (15, 18))
        self.assertNotIn("正式课程", [course.name for course in changed.courses])
        self.assertIn("临时记录", [course.name for course in changed.courses])
        self.assertNotIn("工程实践", [course.name for course in changed.courses])
        self.assertEqual(len(load_planner(self.page.path)[0].selected), 2)
        shortcut(Qt.Key.Key_Z)
        self.assertEqual(load_schedule(self.path).active, self.semester)
        apply_with("new")
        added = load_schedule(self.path)
        self.assertEqual(len(added.semesters), 2)
        self.assertNotEqual(added.active_id, self.semester.id)
        self.assertEqual({course.name for course in added.active.courses}, {"扩展排课"})
        shortcut(Qt.Key.Key_Z)
        self.assertEqual(load_schedule(self.path), self.schedule)
        shortcut(Qt.Key.Key_Y)
        self.assertEqual(load_schedule(self.path), added)

    def test_undo_and_redo_period_expansion_after_moving_lunch(self):
        item = TeachingClass("晚间扩展课程", code="EVENING", section="001", sessions=(Session(2, 14, 15, (1,)),))
        self.page._update_library((item,), append=True)
        self.click_class("EVENING")
        self.drive_dialog(self.page.apply_button.click, ApplyDialog, lambda dialog: dialog.save.click())

        def move_lunch(dialog):
            dialog.lunch_edit.setValue(14)
            dialog.save.click()

        self.drive_dialog(self.window.edit_periods, PeriodsDialog, move_lunch)
        self.assertEqual((len(self.window.semester.periods), self.window.semester.lunch_after), (15, 14))
        self.window.undo_course_change()
        undone = load_schedule(self.path).active
        self.assertEqual((len(undone.periods), undone.lunch_after), (12, 12))
        self.assertEqual(undone.courses, self.semester.courses)
        self.window.redo_course_change()
        redone = load_schedule(self.path).active
        self.assertEqual((len(redone.periods), redone.lunch_after), (15, 12))
        self.assertIn("晚间扩展课程", [course.name for course in redone.courses])

    def test_slot_footer_and_themed_day_part_bands(self):
        self.click_class("CS101")
        canvas = self.page.grid.canvas
        monday, wednesday = canvas.slots
        self.assertEqual(monday.footer, "001 · 单周")
        self.assertIn("1–16", wednesday.footer)
        monday.resize(140, 80)
        with_footer = monday.grab().toImage()
        with patch.object(monday, "footer", ""):
            self.assertNotEqual(with_footer, monday.grab().toImage())
        monday.resize(140, 26)
        short_card = monday.grab().toImage()
        with patch.object(monday, "footer", ""):
            self.assertEqual(short_card, monday.grab().toImage())

        for mode in ("light", "dark", "system"):
            self.window.set_theme_mode(mode)
            self.app.processEvents()
            self.assertEqual(set(canvas._bands.values()), {"planner.afternoon", "planner.evening"})
            for period in canvas._bands:
                row = canvas._positions[period - 1]
                band = canvas.grab(QRect(canvas.width() - 12, row + 2, 6, 6)).toImage()
                self.assertEqual(band.pixelColor(2, 2), QColor(colors()["header"]))

    def test_preview_and_selected_cards_show_instructor_and_target_groups(self):
        item = TeachingClass("大数据基础", code="DATA101", section="005", teacher_raw="[1001]示例教师",
                             audience="24级示例班", sessions=(Session(1, 1, 1, (1, 2)),))
        self.page._update_library((item,), append=True)
        canvas = self.page.grid.canvas
        details = (("任课教师", "示例教师"), ("面向班级", "24级示例班"))
        self.hover_class("DATA101", "005")
        drawn_details = []

        def record(painter, widget, box, title, subtitle, **options):
            drawn_details.append(options.get("details"))
            _slot_text(painter, widget, box, title, subtitle, **options)

        with patch("ui.planner_grid._slot_text", new=record):
            canvas.grab()
        self.assertIn(details, drawn_details)

        self.click_class("DATA101", "005")
        slot = canvas.slots[0]
        for text in ("任课教师：示例教师", "面向班级：24级示例班"):
            self.assertIn(text, slot.toolTip())
        # Use the one-period card height, with enough width to distinguish the rendered fields.
        slot.resize(140, slot.height())
        with patch.object(slot, "footer", ""):
            full_card = slot.grab().toImage()
            for remaining in (details[:1], details[1:]):
                with patch.object(slot, "details", remaining):
                    self.assertNotEqual(full_card, slot.grab().toImage())
        self.window.toggle_language()
        self.assertIn("Instructor: 示例教师", slot.toolTip())
        self.assertIn("Target groups: 24级示例班", slot.accessibleName())

    def test_dark_unchecked_checkbox_has_a_visible_themed_border(self):
        self.window.set_theme_mode("dark")
        self.app.processEvents()
        checkbox = self.page.weekends
        self.assertFalse(checkbox.isChecked())
        option = QStyleOptionButton()
        checkbox.initStyleOption(option)
        rect = checkbox.style().subElementRect(QStyle.SubElement.SE_CheckBoxIndicator, option, checkbox)
        image = checkbox.grab(rect).toImage()
        ink = {image.pixelColor(x, y).name() for x in range(image.width()) for y in range(image.height())}
        palette = colors()
        self.assertTrue(ink & {palette["hint"].lower(), palette["accent"].lower()})
        self.assertIn(palette["surface"].lower(), ink)
        checkbox.setChecked(True)
        self.assertNotEqual(checkbox.grab(rect).toImage(), image)

    def test_themes_languages_and_virtualized_thousand_class_search(self):
        library = tuple(TeachingClass(f"Class {i:04}", section="001", audience="2024示例班", unscheduled=True)
                        for i in range(1200))
        self.page._update_library(library, append=True)
        self.assertIsInstance(self.page.library, QListView)
        self.assertEqual(self.page.library_model.rowCount(), 1206)
        self.page.library.scrollToBottom()
        self.page.search.setText("Class 1199")
        self.assertEqual(self.page.library_model.rowCount(), 1)
        self.page.search.clear()
        for mode in ("light", "dark", "system"):
            self.window.set_theme_mode(mode)
            self.app.processEvents()
            if mode != "system":
                self.assertEqual(is_dark(), mode == "dark")
            self.assertFalse(self.window.grab().isNull())
        self.window.toggle_language()
        self.assertEqual(self.window.title.text(), "Course Planner")
        self.assertEqual(self.page.search.placeholderText(), "Search courses, teachers, or sections")
        self.assertEqual(self.grade("24级").text(), "Class of ’24")
        QTest.qWait(30)
        self.assertGreater(self.page.grade_scroller.horizontalScrollBar().maximum(), 0)
        self.grade("other").click()
        QTest.qWait(30)
        self.assertGreater(self.page.grade_scroller.horizontalScrollBar().value(), 0)
        self.window.toggle_language()
        self.assertEqual(self.window.title.text(), "模拟选课")
