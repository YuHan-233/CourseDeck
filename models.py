"""课表的数据结构和日历计算。所有节次、星期和周次都从 1 开始。"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from uuid import uuid4

from i18n import DEFAULT_LANGUAGE, SUPPORTED_LANGUAGES, tr


PARITIES = ("all", "odd", "even")
COURSE_COLOR_LABELS = {
    "sky_blue": "晴空蓝", "mint_green": "薄荷绿", "lavender": "薰衣草紫",
    "coral_orange": "珊瑚橙", "cherry_pink": "樱花粉", "amber_yellow": "琥珀黄",
    "jade_teal": "青碧色", "mist_blue": "雾霾灰蓝",
}
COLORS = tuple(COURSE_COLOR_LABELS)
DEFAULT_COURSE_COLOR = "sky_blue"
# 旧版 JSON 使用英文键，CSV 导出和编辑器曾使用不同的中文色名。
_COLOR_ALIASES = {
    "blue": "sky_blue", "雾蓝": "sky_blue",
    "sage": "mint_green", "鼠尾草绿": "mint_green",
    "purple": "lavender", "丁香紫": "lavender", "淡紫": "lavender",
    "coral": "coral_orange", "珊瑚": "coral_orange",
    "rose": "cherry_pink", "玫瑰": "cherry_pink", "玫瑰粉": "cherry_pink",
    "amber": "amber_yellow", "琥珀": "amber_yellow",
    "teal": "jade_teal", "青绿": "jade_teal",
    "slate": "mist_blue", "岩灰": "mist_blue",
    **{label: key for key, label in COURSE_COLOR_LABELS.items()},
}
KINDS = ("course", "event", "note")
_CLOCK = re.compile(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]")


def normalize_color(key: str) -> str:
    if isinstance(key, str):
        value = key.strip().lower()
        canonical = _COLOR_ALIASES.get(value, value)
        if canonical in COURSE_COLOR_LABELS:
            return canonical
    raise ValueError(tr("validation.invalid_color", colors=", ".join(COLORS)))


def new_id() -> str:
    return uuid4().hex


@dataclass
class Period:
    start: str
    end: str


@dataclass
class Course:
    id: str = field(default_factory=new_id)
    name: str = ""
    location: str = ""
    teacher: str = ""
    weekday: int = 1
    start_period: int = 1
    end_period: int = 1
    start_week: int = 1
    end_week: int = 18
    parity: str = "all"
    color: str = DEFAULT_COURSE_COLOR
    notes: str = ""
    kind: str = "course"

    def __post_init__(self) -> None:
        self.color = normalize_color(self.color)

    def occurs(self, week: int) -> bool:
        if not self.start_week <= week <= self.end_week:
            return False
        return self.parity == "all" or self.parity == ("odd" if week % 2 else "even")

    def overlaps_periods(self, weekday: int, first: int, last: int) -> bool:
        return self.weekday == weekday and self.start_period <= last and first <= self.end_period


@dataclass
class Semester:
    id: str
    name: str
    monday: date
    weeks: int
    periods: list[Period]
    courses: list[Course] = field(default_factory=list)
    lunch_after: int = 5
    lunch_rows: int = 2

    def week_of(self, day: date) -> int:
        return (day - self.monday).days // 7 + 1

    def week_start(self, week: int) -> date:
        return self.monday + timedelta(weeks=week - 1)


@dataclass
class ScheduleSettings:
    language: str = DEFAULT_LANGUAGE


@dataclass
class Schedule:
    semesters: list[Semester]
    active_id: str
    settings: ScheduleSettings = field(default_factory=ScheduleSettings)

    @property
    def active(self) -> Semester:
        for semester in self.semesters:
            if semester.id == self.active_id:
                return semester
        raise ValueError(tr("validation.active_missing"))


def default_periods() -> list[Period]:
    return [
        Period("08:00", "08:45"), Period("08:55", "09:40"),
        Period("10:00", "10:45"), Period("10:55", "11:40"),
        Period("11:50", "12:35"), Period("14:00", "14:45"),
        Period("14:55", "15:40"), Period("16:00", "16:45"),
        Period("16:55", "17:40"), Period("17:50", "18:35"),
        Period("19:00", "19:45"), Period("19:55", "20:40"),
        Period("20:50", "21:35"),
    ]


def make_semester(name: str, monday: date, weeks: int) -> Semester:
    semester = Semester(new_id(), name.strip(), monday, weeks, default_periods())
    validate_semester(semester)
    return semester


def _text(value: object, label: str, *, required: bool = False) -> None:
    if not isinstance(value, str) or (required and not value.strip()):
        key = "validation.text_required" if required else "validation.text"
        raise ValueError(tr(key, field=tr(label)))


def _integer(value: object, label: str, minimum: int, maximum: int | None = None) -> None:
    if type(value) is not int or value < minimum or (maximum is not None and value > maximum):
        key = "validation.integer_min" if maximum is None else "validation.integer_range"
        raise ValueError(tr(key, field=tr(label), minimum=minimum, maximum=maximum))


def validate_course(course: Course, semester: Semester) -> None:
    _text(course.id, "validation.field.item_id", required=True)
    _text(course.name, "validation.field.item_name", required=True)
    _text(course.location, "validation.field.location")
    _text(course.teacher, "validation.field.teacher")
    _text(course.notes, "validation.field.notes")
    _integer(course.weekday, "validation.field.weekday", 1, 7)
    _integer(course.start_period, "validation.field.start_period", 1, len(semester.periods))
    _integer(course.end_period, "validation.field.end_period", course.start_period, len(semester.periods))
    _integer(course.start_week, "validation.field.start_week", 1, semester.weeks)
    _integer(course.end_week, "validation.field.end_week", course.start_week, semester.weeks)
    if course.parity not in PARITIES or course.kind not in KINDS or course.color not in COLORS:
        raise ValueError(tr("validation.item_options"))
    if course.start_week == course.end_week and not course.occurs(course.start_week):
        raise ValueError(tr("validation.week_parity"))


def validate_semester(semester: Semester) -> None:
    _text(semester.id, "validation.field.term_id", required=True)
    _text(semester.name, "validation.field.term_name", required=True)
    if type(semester.monday) is not date or semester.monday.weekday() != 0:
        raise ValueError(tr("validation.first_monday"))
    _integer(semester.weeks, "validation.field.term_weeks", 1, 53)
    try:
        semester.week_start(semester.weeks) + timedelta(days=6)
    except OverflowError as exc:
        raise ValueError(tr("validation.term_end_range")) from exc
    if not isinstance(semester.periods, list) or not semester.periods:
        raise ValueError(tr("validation.periods_required"))
    _integer(semester.lunch_after, "validation.field.periods_before_noon", 0, len(semester.periods))
    _integer(semester.lunch_rows, "validation.field.noon_rows", 0, 13)
    previous_end = ""
    for number, period in enumerate(semester.periods, 1):
        if not isinstance(period, Period) or not all(
            isinstance(t, str) and _CLOCK.fullmatch(t) for t in (period.start, period.end)
        ):
            raise ValueError(tr("validation.period_format", period=number))
        if not previous_end <= period.start < period.end:
            raise ValueError(tr("validation.period_order", period=number))
        previous_end = period.end
    if not isinstance(semester.courses, list):
        raise ValueError(tr("validation.invalid_items"))
    ids: set[str] = set()
    for course in semester.courses:
        if not isinstance(course, Course):
            raise ValueError(tr("validation.invalid_item"))
        validate_course(course, semester)
        if course.id in ids:
            raise ValueError(tr("validation.duplicate_item"))
        ids.add(course.id)


def validate_schedule(schedule: Schedule) -> None:
    if not isinstance(schedule.semesters, list) or not schedule.semesters:
        raise ValueError(tr("validation.terms_required"))
    ids: set[str] = set()
    for semester in schedule.semesters:
        if not isinstance(semester, Semester):
            raise ValueError(tr("validation.invalid_term"))
        validate_semester(semester)
        if semester.id in ids:
            raise ValueError(tr("validation.duplicate_term"))
        ids.add(semester.id)
    _text(schedule.active_id, "validation.field.active_term_id", required=True)
    if schedule.active_id not in ids:
        raise ValueError(tr("validation.active_mismatch"))
    if not isinstance(schedule.settings, ScheduleSettings) or schedule.settings.language not in SUPPORTED_LANGUAGES:
        raise ValueError(tr("validation.language"))
