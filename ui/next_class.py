"""侧栏中的今日课程提醒，按所选学期和本机时钟计算。"""

from datetime import date, datetime, time
from math import ceil

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QSizePolicy, QVBoxLayout

from i18n import tr
from models import Course, Semester
from ui.theme import colors
from ui.widgets import icon


class _DetailLabel(QLabel):
    """狭窄侧栏最多显示两行，完整文本随时可通过悬停或读屏查看。"""

    def __init__(self, name):
        super().__init__()
        self.setObjectName(name)
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.full_text = ""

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
        # 尽量把校区、楼名或英文单词留作一个整体；连续中文可按字折行。
        end = 1
        while end < len(text) and metrics.horizontalAdvance(text[:end + 1]) <= width:
            end += 1
        space = text.rfind(" ", 1, end + 1)
        if space >= end // 2 and space > 0:
            end = space
        last_line = metrics.elidedText(text[end:].lstrip(), Qt.TextElideMode.ElideRight, width)
        self.setText(text[:end].rstrip() + "\n" + last_line)


class NextClassCard(QFrame):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.semester: Semester | None = None
        self._date: date | None = None
        self._entries: list[tuple[datetime, Course]] = []
        self._last_end: datetime | None = None
        self.setObjectName("nextClassCard")
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
        c = colors()
        self.setStyleSheet(f"""
            QFrame#nextClassCard {{ background: {c['surface']}; border: 1px solid {c['divider']};
                border-radius: 10px; }}
            QFrame#nextClassCard QLabel {{ border: none; background: transparent; padding: 0; }}
            QLabel#nextHeading {{ color: {c['muted']}; font-size: 12px; font-weight: 600; }}
            QLabel#nextCourse {{ color: {c['text']}; font-size: 14px; font-weight: 600; }}
            QLabel#nextRoom, QLabel#nextEmpty {{ color: {c['muted']}; font-size: 12px; }}
            QLabel#nextClock {{ color: {c['accent']}; font-size: 19px; font-weight: 600; }}
            QLabel#nextUnit, QLabel#nextTotal {{ color: {c['muted']}; font-size: 11px; }}
        """)
        body = QVBoxLayout(self)
        body.setContentsMargins(12, 10, 12, 10)
        body.setSpacing(3)
        heading = QHBoxLayout()
        heading.setSpacing(5)
        clock = QLabel()
        clock.setPixmap(icon("clock", c["accent"], 15).pixmap(15, 15))
        heading.addWidget(clock)
        self.title = QLabel()
        self.title.setObjectName("nextHeading")
        heading.addWidget(self.title)
        heading.addStretch()
        body.addLayout(heading)
        self.name_label = _DetailLabel("nextCourse")
        self.location_label = _DetailLabel("nextRoom")
        body.addWidget(self.name_label)
        body.addWidget(self.location_label)
        timer_row = QHBoxLayout()
        timer_row.setSpacing(4)
        self.clock_label = QLabel()
        self.clock_label.setObjectName("nextClock")
        self.unit_label = QLabel()
        self.unit_label.setObjectName("nextUnit")
        timer_row.addWidget(self.clock_label)
        timer_row.addWidget(self.unit_label)
        timer_row.addStretch()
        body.addLayout(timer_row)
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
        self.retranslate()

    def retranslate(self):
        self.title.setText(tr("next.heading"))
        self.clock_label.setAccessibleName(tr("next.countdown"))
        self.unit_label.setText(tr("next.until_start"))
        self.total_label.setToolTip(tr("next.total_tip"))
        self.refresh()

    def set_semester(self, semester: Semester):
        self.semester = semester
        self._date = None
        self.refresh()

    def _load_day(self, day: date):
        self._date = day
        self._entries.clear()
        self._last_end = None
        sem = self.semester
        if sem is None:
            return
        week = sem.week_of(day)
        if 1 <= week <= sem.weeks:
            for course in sem.courses:
                if course.kind != "course" or course.weekday != day.isoweekday() or not course.occurs(week):
                    continue
                start = datetime.combine(day, time.fromisoformat(sem.periods[course.start_period - 1].start))
                end = datetime.combine(day, time.fromisoformat(sem.periods[course.end_period - 1].end))
                self._entries.append((start, course))
                self._last_end = max(self._last_end or end, end)
        self._entries.sort(key=lambda item: (item[0], item[1].name, item[1].id))

    def refresh(self, now: datetime | None = None):
        now = now or datetime.now()
        day = now.date()
        if day != self._date:
            self._load_day(day)
        future = [(start, course) for start, course in self._entries if start > now]
        count = len(future)
        self.total_label.setText(tr("next.total.one" if count == 1 else "next.total", count=count))
        for item in (self.name_label, self.location_label, self.clock_label, self.unit_label):
            item.setVisible(bool(future))
        self.empty_label.setVisible(not future)
        if future:
            start, course = future[0]
            self.name_label.set_detail(course.name)
            self.location_label.set_detail(course.location or tr("next.location_tbd"))
            seconds = ceil((start - now).total_seconds())
            hours, rest = divmod(seconds, 3600)
            minutes, seconds = divmod(rest, 60)
            self.clock_label.setText(f"{hours:02d}:{minutes:02d}:{seconds:02d}")
            self.clock_label.setToolTip(tr("next.start_time", time=f"{start:%H:%M}"))
        else:
            if self.semester is None or not 1 <= self.semester.week_of(day) <= self.semester.weeks:
                key = "next.outside_term"
            elif not self._entries:
                key = "next.none_scheduled"
            elif now < self._last_end:
                key = "next.none_upcoming"
            else:
                key = "next.finished"
            self.empty_label.setText(tr(key))

    def showEvent(self, event):
        super().showEvent(event)
        self.refresh()
        self._timer.start()

    def hideEvent(self, event):
        self._timer.stop()
        super().hideEvent(event)
