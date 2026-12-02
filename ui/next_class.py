"""侧栏中的今日课程和临时日程状态。"""

from datetime import date, datetime, time
from math import ceil

from PySide6.QtCore import QEvent, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QFontDatabase, QFontMetricsF, QPainter
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QProgressBar, QSizePolicy, QVBoxLayout

from i18n import tr
from models import Course, Semester
from ui.theme import colors, course_colors, course_ink, is_dark
from ui.widgets import IconLabel, icon


class _DetailLabel(QLabel):
    """狭窄侧栏截断长文字，悬停或读屏仍可读取全文。"""

    def __init__(self, name, *, wrap=True):
        super().__init__()
        self.setObjectName(name)
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.full_text = ""
        self.wrap = wrap

    def set_detail(self, text):
        if text == self.full_text:
            return
        self.full_text = text
        self.setToolTip(self.full_text)
        self.setAccessibleName(self.full_text)
        self._fit_text()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if event.size().width() != event.oldSize().width():
            self._fit_text()

    def _fit_text(self):
        text = " ".join(self.full_text.split())
        width = self.contentsRect().width()
        metrics = self.fontMetrics()
        if width <= 0 or metrics.horizontalAdvance(text) <= width:
            self.setText(text)
            return
        if not self.wrap:
            self.setText(metrics.elidedText(text, Qt.TextElideMode.ElideRight, width))
            return
        # 尽量把校区、楼名或英文单词留作一个整体；连续中文可按字折行。
        end = 1
        while end < len(text) and metrics.horizontalAdvance(text[:end + 1]) <= width:
            end += 1
        space = text.rfind(" ", 1, end + 1)
        if space > 0 and (space >= end // 2 or metrics.horizontalAdvance(text[space:].lstrip()) <= width):
            end = space
        last_line = metrics.elidedText(text[end:].lstrip(), Qt.TextElideMode.ElideRight, width)
        self.setText(text[:end].rstrip() + "\n" + last_line)


class NextClassCard(QFrame):
    course_activated = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.semester: Semester | None = None
        self._date: date | None = None
        self._entries: list[tuple[datetime, datetime, Course]] = []
        self._target_id: str | None = None
        self._pressed_id: str | None = None
        self._course_color: str | None = None
        self.setObjectName("nextClassCard")
        self.setProperty("actionable", False)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
        body = QVBoxLayout(self)
        body.setContentsMargins(12, 10, 12, 10)
        body.setSpacing(3)
        heading = QHBoxLayout()
        heading.setSpacing(5)
        self.heading_icon = IconLabel(15)
        heading.addWidget(self.heading_icon)
        self.title = QLabel()
        self.title.setObjectName("nextHeading")
        heading.addWidget(self.title)
        heading.addStretch()
        self.kind_label = QLabel()
        self.kind_label.setObjectName("nextKind")
        heading.addWidget(self.kind_label)
        self.action_icon = IconLabel(12)
        self.action_icon.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.action_icon.hide()
        heading.addWidget(self.action_icon)
        body.addLayout(heading)
        self.name_label = _DetailLabel("nextCourse")
        self.location_label = _DetailLabel("nextRoom")
        body.addWidget(self.name_label)
        body.addWidget(self.location_label)
        timer_row = QHBoxLayout()
        timer_row.setSpacing(4)
        self.clock_label = QLabel()
        self.clock_label.setObjectName("nextClock")
        self._configure_clock_font()
        self.unit_label = QLabel()
        self.unit_label.setObjectName("nextUnit")
        timer_row.addWidget(self.clock_label)
        timer_row.addWidget(self.unit_label)
        timer_row.addStretch()
        body.addLayout(timer_row)
        self.progress = QProgressBar()
        self.progress.setObjectName("nextProgress")
        self.progress.setTextVisible(False)
        self.progress.setRange(0, 1000)
        self.progress.setFixedHeight(4)
        body.addWidget(self.progress)
        self.preview_label = _DetailLabel("nextPreview", wrap=False)
        body.addWidget(self.preview_label)
        self.empty_label = QLabel()
        self.empty_label.setObjectName("nextEmpty")
        self.empty_label.setWordWrap(True)
        body.addWidget(self.empty_label)
        self.total_label = QLabel()
        self.total_label.setObjectName("nextTotal")
        body.addWidget(self.total_label)

        self._timer = QTimer(self)
        self._timer.setInterval(1000)
        self._timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._timer.timeout.connect(self.refresh)
        self.apply_theme()
        self.retranslate()

    def apply_theme(self):
        theme = (is_dark(), self._course_color)
        if getattr(self, "_applied_theme", None) == theme:
            return
        self._applied_theme = theme
        c = colors()
        course_accent = course_colors(self._course_color)[1] if self._course_color else c["accent"]
        progress_fill = course_ink(self._course_color) if self._course_color and not is_dark() else course_accent
        self._course_accent = QColor(course_accent)
        self.setStyleSheet(f"""
            QFrame#nextClassCard {{ background: {c['surface']}; border: 1px solid {c['divider']};
                border-radius: 10px; }}
            QFrame#nextClassCard[actionable="true"]:hover,
            QFrame#nextClassCard[actionable="true"]:focus {{ background: {c['today']};
                border-color: {c['accent']}; }}
            QFrame#nextClassCard QLabel {{ border: none; background: transparent; padding: 0; }}
            QLabel#nextHeading {{ color: {c['muted']}; font-size: 12px; font-weight: 600; }}
            QLabel#nextCourse {{ color: {c['text']}; font-size: 14px; font-weight: 600; }}
            QLabel#nextRoom, QLabel#nextEmpty {{ color: {c['muted']}; font-size: 12px; }}
            QLabel#nextClock {{ color: {c['accent']}; }}
            QLabel#nextUnit, QLabel#nextTotal, QLabel#nextPreview {{ color: {c['muted']}; font-size: 11px; }}
            QFrame#nextClassCard QLabel#nextKind {{ color: {c['accent']}; background: {c['accent_soft']};
                padding: 1px 5px; border-radius: 5px; font-size: 10px; }}
            QProgressBar#nextProgress {{ border: none; border-radius: 2px; background: {c['line']}; }}
            QProgressBar#nextProgress::chunk {{ border-radius: 2px; background: {progress_fill}; }}
        """)
        self.heading_icon.setIcon(icon("clock", c["accent"]))
        self.action_icon.setIcon(icon("right", c["muted"]))
        self.update()

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() in (QEvent.Type.PaletteChange, QEvent.Type.ApplicationPaletteChange) and hasattr(self, "_timer"):
            self.apply_theme()

    def _configure_clock_font(self):
        font = QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont)
        families = QFontDatabase.families()
        for preferred in ("Cascadia Mono", "Consolas"):
            if preferred in families and QFontDatabase.isFixedPitch(preferred):
                font.setFamily(preferred)
                break
        font.setPixelSize(19)
        font.setWeight(QFont.Weight.DemiBold)
        self.clock_label.setFont(font)
        metrics = QFontMetricsF(self.clock_label.font(), self.clock_label)
        widest_digit = max(metrics.horizontalAdvance(digit) for digit in "0123456789")
        self.clock_label.setFixedWidth(ceil(widest_digit * 6 + metrics.horizontalAdvance(":") * 2))

    def retranslate(self):
        self.kind_label.setText(tr("item.badge.event"))
        self.kind_label.setAccessibleName(tr("item.kind.event"))
        self.progress.setAccessibleName(tr("next.progress"))
        self.progress.setToolTip(tr("next.progress"))
        self.total_label.setToolTip(tr("next.total_tip"))
        self.refresh()

    def set_semester(self, semester: Semester):
        self.semester = semester
        self._date = None
        self.refresh()

    def _load_day(self, day: date):
        self._date = day
        self._entries.clear()
        sem = self.semester
        if sem is None:
            return
        week = sem.week_of(day)
        if 1 <= week <= sem.weeks:
            for course in sem.courses:
                if course.kind == "note" or course.weekday != day.isoweekday() or not course.occurs(week):
                    continue
                start = datetime.combine(day, time.fromisoformat(sem.periods[course.start_period - 1].start))
                end = datetime.combine(day, time.fromisoformat(sem.periods[course.end_period - 1].end))
                self._entries.append((start, end, course))
        self._entries.sort(key=lambda item: (item[0], item[2].name, item[2].id))

    def refresh(self, now: datetime | None = None):
        now = now or datetime.now()
        day = now.date()
        if day != self._date:
            self._load_day(day)
        active = next((item for item in self._entries if item[0] <= now < item[1]), None)
        future = [item for item in self._entries if item[0] > now]
        count = len(future)
        self.total_label.setText(tr("next.total.one" if count == 1 else "next.total", count=count))
        entry = active or (future[0] if future else None)
        for item in (self.name_label, self.location_label, self.clock_label, self.unit_label):
            item.setVisible(entry is not None)
        self.empty_label.setVisible(entry is None)
        self.kind_label.setVisible(entry is not None and entry[2].kind == "event")
        self.progress.setVisible(active is not None)
        self.preview_label.setVisible(active is not None and bool(future))
        self._set_target(entry[2] if entry else None)
        if entry is None:
            self.title.setText(tr("next.heading"))
            self.setAccessibleName(self.title.text())
            self._show_empty(day)
            return

        start, end, course = entry
        if active:
            self.title.setText(tr("item.in_class" if course.kind == "course" else "item.in_progress"))
            self.clock_label.setAccessibleName(tr("next.countdown_end"))
            self.unit_label.setText(tr("next.until_end"))
            self.clock_label.setToolTip(tr("next.end_time", time=f"{end:%H:%M}"))
            elapsed = (now - start).total_seconds() / (end - start).total_seconds()
            self.progress.setValue(int(elapsed * self.progress.maximum()))
            if future:
                next_start, _, next_course = future[0]
                self.preview_label.set_detail(tr("next.up_next", time=f"{next_start:%H:%M}", name=next_course.name))
        else:
            self.title.setText(tr("next.heading"))
            self.clock_label.setAccessibleName(tr("next.countdown"))
            self.unit_label.setText(tr("next.until_start"))
            self.clock_label.setToolTip(tr("next.start_time", time=f"{start:%H:%M}"))
        self.name_label.set_detail(course.name)
        self.location_label.set_detail(course.location or tr("next.location_tbd"))
        seconds = ceil(((end if active else start) - now).total_seconds())
        hours, rest = divmod(seconds, 3600)
        minutes, seconds = divmod(rest, 60)
        self.clock_label.setText(f"{hours:02d}:{minutes:02d}:{seconds:02d}")

    def _show_empty(self, day):
        if self.semester is None or not 1 <= self.semester.week_of(day) <= self.semester.weeks:
            key = "next.outside_term"
        elif not self._entries:
            key = "next.none_scheduled"
        else:
            key = "next.finished"
        self.empty_label.setText(tr(key))

    def _set_target(self, course):
        self._target_id = course.id if course else None
        hint = tr("next.show_in_timetable", name=course.name) if course else ""
        self.setToolTip(hint)
        self.setAccessibleDescription(hint)
        if course:
            self.setAccessibleName(course.name)
        course_color = course.color if course else None
        if course_color != self._course_color:
            self._course_color = course_color
            self.apply_theme()
        if bool(course) != self.property("actionable"):
            self.setProperty("actionable", bool(course))
            self.action_icon.setVisible(bool(course))
            self.setFocusPolicy(Qt.FocusPolicy.StrongFocus if course else Qt.FocusPolicy.NoFocus)
            if course:
                self.setCursor(Qt.CursorShape.PointingHandCursor)
            else:
                self.unsetCursor()
            self.style().unpolish(self)
            self.style().polish(self)
            self.update()

    def paintEvent(self, event):
        super().paintEvent(event)
        if self._course_color is not None:
            painter = QPainter(self)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(self._course_accent)
            painter.drawRoundedRect(QRectF(4, 9, 2, self.height() - 18), 1, 1)

    def mousePressEvent(self, event):
        if self._target_id and event.button() == Qt.MouseButton.LeftButton:
            self._pressed_id = self._target_id
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self._pressed_id:
            pressed_id = self._pressed_id
            self._pressed_id = None
            if pressed_id == self._target_id and self.rect().contains(event.position().toPoint()):
                self.course_activated.emit(pressed_id)
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def keyPressEvent(self, event):
        if self._target_id and event.key() in (Qt.Key.Key_Space, Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if not event.isAutoRepeat():
                self.course_activated.emit(self._target_id)
            event.accept()
            return
        super().keyPressEvent(event)

    def showEvent(self, event):
        super().showEvent(event)
        self.refresh()
        self._timer.start()

    def hideEvent(self, event):
        self._timer.stop()
        super().hideEvent(event)
