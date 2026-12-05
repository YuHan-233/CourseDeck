"""Teaching-class imports, selection plans, and conversion to the official schedule."""

from __future__ import annotations

import csv
import io
import json
import posixpath
import re
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime
from decimal import Decimal, InvalidOperation
from hashlib import blake2b
from itertools import chain, islice
from pathlib import Path
from xml.etree import ElementTree as ET
from zipfile import BadZipFile, ZipFile

from i18n import tr
from models import COLORS, PARITIES, Course, Period, Semester, default_periods, new_id, validate_course
from storage import _write_atomic


MAX_WEEK = 53
MAX_PERIOD = 99
PLAN_KEYS = ("planner.plan.1", "planner.plan.2", "planner.plan.3")
OTHER_GRADE = "other"
_DASHES = str.maketrans("－–—～~至到", "-------")
_SPAN_SEPARATORS = r"[,，、;；]"

HEADERS = {
    "campus": ("校区",),
    "department": ("承担单位", "开课学院", "学院", "开课单位"),
    "name": ("课程名称", "课程", "课程名"),
    "code": ("课程代码", "课程号"),
    "credits": ("学分",),
    "section": ("上课班号", "班号", "教学班号"),
    "weeks": ("周次", "起止周", "上课周次"),
    "parity": ("单双周",),
    "day": ("星期", "上课星期"),
    "period": ("节次", "上课节次", "开始节次", "起始节次"),
    "length": ("连上节数", "节数"),
    "location": ("上课地点", "教室", "地点"),
    "capacity": ("选课名额", "容量", "名额"),
    "teacher": ("任课教师", "教师", "老师"),
    "audience": ("上课班级名称", "面向班级", "上课班级", "班级"),
}
_HEADER_KEYS = {alias: key for key, aliases in HEADERS.items() for alias in aliases}


@dataclass(frozen=True)
class Session:
    day: int
    start_period: int
    end_period: int
    weeks: tuple[int, ...]
    location: str = ""

    def __post_init__(self):
        if (type(self.day) is not int or not 1 <= self.day <= 7 or
                type(self.start_period) is not int or type(self.end_period) is not int or
                not 1 <= self.start_period <= self.end_period <= MAX_PERIOD or
                not self.weeks or any(type(w) is not int or not 1 <= w <= MAX_WEEK for w in self.weeks) or
                tuple(sorted(set(self.weeks))) != self.weeks or not isinstance(self.location, str)):
            raise ValueError(tr("planner.invalid_session"))


@dataclass(frozen=True)
class TeachingClass:
    name: str
    section: str = ""
    code: str = ""
    campus: str = ""
    department: str = ""
    credits: str = ""
    teacher_raw: str = ""
    audience: str = ""
    capacity: str = ""
    sessions: tuple[Session, ...] = ()
    unscheduled: bool = False
    unscheduled_locations: tuple[str, ...] = ()
    id: str = field(default_factory=new_id)

    def __post_init__(self):
        values = (self.name, self.section, self.code, self.campus, self.department, self.credits,
                  self.teacher_raw, self.audience, self.capacity, self.id, *self.unscheduled_locations)
        if (not all(isinstance(value, str) for value in values) or not self.name.strip() or not self.id.strip() or
                not isinstance(self.sessions, tuple) or not all(isinstance(s, Session) for s in self.sessions) or
                type(self.unscheduled) is not bool or (not self.unscheduled and
                                                      (not self.sessions or self.unscheduled_locations))):
            raise ValueError(tr("planner.invalid_class"))
        credits = _credits(self.credits)
        object.__setattr__(self, "credits", "" if credits is None else format(credits, "f"))

    @property
    def teacher(self):
        return re.sub(r"(?:\[|【)[^\]】]+(?:\]|】)\s*", "", self.teacher_raw).strip()

    @property
    def course_key(self):
        return (self.code or self.name).casefold()

    @property
    def key(self):
        return self.campus.casefold(), self.course_key, self.section.casefold()

    @property
    def grades(self):
        return extract_grades(self.audience) or (OTHER_GRADE,)

    @property
    def color(self):
        digest = blake2b(self.course_key.encode(), digest_size=1).digest()
        return COLORS[digest[0] % len(COLORS)]


@dataclass(frozen=True)
class ImportResult:
    classes: tuple[TeachingClass, ...]
    rows: int


@dataclass
class PlannerState:
    classes: tuple[TeachingClass, ...] = ()
    plans: tuple[tuple[str, ...], ...] = ((), (), ())
    active_plan: int = 0
    grade: str = ""
    weekends: bool = False

    @property
    def selected(self):
        ids = self.plans[self.active_plan]
        by_id = {item.id: item for item in self.classes}
        return tuple(by_id[key] for key in ids)

    def with_selection(self, ids):
        plans = list(self.plans)
        plans[self.active_plan] = tuple(ids)
        return replace(self, plans=tuple(plans))

    def with_library(self, classes, *, append):
        existing = {item.key: item for item in self.classes}
        if append:
            classes = merge_classes((*self.classes, *classes))
        else:
            classes = tuple(replace(item, id=existing[item.key].id) if item.key in existing else item
                            for item in classes)
        by_id = {item.id: item for item in classes}
        plans = []
        for plan in self.plans:
            kept = []
            occupied = SelectionIndex()
            for key in plan:
                item = by_id.get(key)
                if item and not occupied.matches(item).blocked:
                    occupied.add(item)
                    kept.append(key)
            plans.append(tuple(kept))
        grades = {grade for item in classes for grade in item.grades}
        return replace(self, classes=classes, plans=tuple(plans), grade=self.grade if self.grade in grades else "")


def _credits(value):
    text = re.sub(r"\s*(?:学分|分)$", "", value.strip()).strip()
    if text.casefold() in ("", "-", "--", "－", "—", "/", "待定", "n/a"):
        return None
    try:
        number = Decimal(text)
        if number.is_finite() and 0 <= number <= 1000 and (not number or number.adjusted() >= -10):
            # Remove the extra digits that spreadsheet floating-point values can carry.
            return number.quantize(Decimal("0.0000000001")).normalize()
    except InvalidOperation:
        pass
    raise ValueError(tr("planner.invalid_credits"))


def credit_total(classes):
    return format(sum((Decimal(item.credits or "0") for item in classes), Decimal(0)).normalize(), "f")


def extract_grades(audience):
    year = r"1[5-9]|2[0-9]|3[0-5]"
    pattern = (rf"(?<!\d)(?:20({year})(?!\d)|({year})\s*级)"
               rf"|(?:^|[\s+＋,，、;；/／|&＆()（）【\[：:])\s*({year})(?!\d)(?=[^\W\d_])")
    return tuple(sorted({next(group for group in match.groups() if group) + "级"
                         for match in re.finditer(pattern, audience)}))


def parse_parity(value):
    token = re.sub(r"\s+", "", value).casefold()
    if token in ("", "all", "每周", "全周", "单双周", "全部", "0"):
        return "all"
    if token in ("odd", "单", "单周", "仅单周", "1"):
        return "odd"
    if token in ("even", "双", "双周", "仅双周", "2"):
        return "even"
    raise ValueError(tr("planner.invalid_parity", value=value))


def parse_weeks(value, parity="all", *, default=18):
    if parity not in PARITIES:
        raise ValueError(tr("planner.invalid_parity", value=parity))
    text = re.sub(r"\s+|第|周", "", value.casefold()).translate(_DASHES).replace("（", "(").replace("）", ")")
    pieces = [piece for piece in re.split(_SPAN_SEPARATORS, text) if piece] or [f"1-{default}"]
    ranges = []
    tag = r"仅?[单双]|odd|even"
    for piece in pieces:
        span = re.fullmatch(rf"([0-9]{{1,2}})(?:-([0-9]{{1,2}}))?(?:\(({tag})\)|({tag}))?", piece)
        if span:
            first, last = int(span[1]), int(span[2] or span[1])
            if 1 <= first <= last <= MAX_WEEK:
                inline = parse_parity((span[3] or span[4] or "").removeprefix("仅"))
                ranges.append((first, last, inline))
                continue
        raise ValueError(tr("planner.invalid_weeks", value=value, maximum=MAX_WEEK))
    # A lone trailing qualifier applies to the expression. Multiple qualifiers describe individual ranges.
    trailing = ranges[-1][2] if all(inline == "all" for _, _, inline in ranges[:-1]) else "all"
    weeks = set()
    for first, last, inline in ranges:
        effective = trailing if inline == "all" else inline
        weeks.update(w for w in range(first, last + 1)
                     if (parity == "all" or w % 2 == (parity == "odd"))
                     and (effective == "all" or w % 2 == (effective == "odd")))
    if not weeks:
        raise ValueError(tr("planner.empty_weeks", value=value))
    return tuple(sorted(weeks))


def parse_periods(value, length=""):
    text = re.sub(r"\s+|第|小?节", "", value).translate(_DASHES)
    span = re.fullmatch(r"([0-9]{1,2})(?:-([0-9]{1,2}))?", text)
    length = re.sub(r"\s*小?节$", "", length.strip())
    if span and (span[2] or not length or re.fullmatch(r"[1-9][0-9]?", length)):
        first = int(span[1])
        last = int(span[2]) if span[2] else first + int(length or 1) - 1
        if 1 <= first <= last <= MAX_PERIOD:
            return first, last
    pieces = re.split(_SPAN_SEPARATORS, text)
    if len(pieces) > 1 and all(re.fullmatch(r"[0-9]{1,2}", piece) for piece in pieces):
        periods = [int(piece) for piece in pieces]
        first, last = periods[0], periods[-1]
        if 1 <= first <= last <= MAX_PERIOD and periods == list(range(first, last + 1)):
            return first, last
    raise ValueError(tr("planner.invalid_periods", value=" / ".join(filter(None, (value, length)))))


def _weekday(value):
    token = re.sub(r"\s+", "", value).casefold()
    token = re.sub(r"^(星期|周|礼拜)", "", token)
    labels = ("一 mon monday", "二 tue tuesday", "三 wed wednesday", "四 thu thursday",
              "五 fri friday", "六 sat saturday", "日 天 七 sun sunday")
    for day, names in enumerate(labels, 1):
        if token == str(day) or token in names.split():
            return day
    raise ValueError(tr("planner.invalid_day", value=value))


def _missing(value):
    return value.strip().casefold() in ("", "-", "--", "—", "/", "无", "未安排", "待定", "实践", "0", "n/a")


def _name_code(value):
    match = re.fullmatch(r"(?:\[|【)([^\]】]+)(?:\]|】)\s*(.*)", value, re.DOTALL)
    return (match[2].strip(), match[1].strip()) if match else (value, "")


def _section(value):
    match = re.fullmatch(r"([0-9]+)(?:\.0+)?", value)
    return match[1].lstrip("0").zfill(3) if match else value


def class_from_row(fields, *, default_weeks=18):
    name, code = _name_code(fields["name"])
    day, period = fields.get("day", ""), fields.get("period", "")
    location = fields.get("location", "")
    unscheduled = _missing(day) or _missing(period)
    sessions = ()
    if not unscheduled:
        first, last = parse_periods(period, fields.get("length", ""))
        weeks = parse_weeks(fields.get("weeks", ""), parse_parity(fields.get("parity", "")), default=default_weeks)
        sessions = (Session(_weekday(day), first, last, weeks, location),)
    return TeachingClass(
        name=name, section=_section(fields.get("section", "")), code=fields.get("code", "") or code,
        campus=fields.get("campus", ""), department=fields.get("department", ""), credits=fields.get("credits", ""),
        teacher_raw=fields.get("teacher", ""), audience=fields.get("audience", ""), capacity=fields.get("capacity", ""),
        sessions=sessions, unscheduled=unscheduled, unscheduled_locations=(location,) if unscheduled and location else (),
    )


def merge_classes(classes):
    grouped = {}
    for item in classes:
        grouped.setdefault(item.key, []).append(item)
    output = []
    for group in grouped.values():
        first = group[0]
        sessions = {session for item in group for session in item.sessions}
        locations = tuple(dict.fromkeys(location for item in group for location in item.unscheduled_locations))
        values = {key: next((getattr(item, key) for item in group if getattr(item, key)), "")
                  for key in ("department", "credits", "capacity")}
        for key in ("teacher_raw", "audience"):
            values[key] = " / ".join(dict.fromkeys(
                part for item in group for part in getattr(item, key).split(" / ") if part))
        output.append(replace(first, **values, sessions=tuple(sorted(
            sessions, key=lambda s: (s.day, s.start_period, s.end_period, s.weeks, s.location))),
            unscheduled=any(item.unscheduled for item in group), unscheduled_locations=locations))
    return tuple(output)


def _columns(row):
    columns = {}
    for index, label in enumerate(row):
        key = _HEADER_KEYS.get(re.sub(r"[\s\ufeff]+", "", label))
        if key:
            columns.setdefault(key, index)
    return columns if "name" in columns else {}


def _import_rows(rows, default_weeks):
    rows = iter(rows)
    sample = []
    for number, row in rows:
        sample.append((number, row))
        if number >= 20:
            break
    header, columns = max(((number, _columns(row)) for number, row in sample if number <= 20),
                          key=lambda result: len(result[1]), default=(0, {}))
    if not columns:
        raise ValueError(tr("planner.no_header"))
    classes = []
    for number, row in chain(sample, rows):
        if number <= header:
            continue
        fields = {key: row[index].strip() if index < len(row) else "" for key, index in columns.items()}
        if fields["name"]:
            try:
                classes.append(class_from_row(fields, default_weeks=default_weeks))
            except ValueError as error:
                raise ValueError(tr("planner.bad_row", line=number, error=str(error))) from error
    if not classes:
        raise ValueError(tr("planner.no_rows"))
    return ImportResult(merge_classes(classes), len(classes))


def _csv_rows(path):
    raw = path.read_bytes()
    for encoding in ("utf-8-sig", "gb18030"):
        try:
            contents = raw.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    else:
        raise ValueError(tr("planner.csv_encoding"))
    def header_score(delimiter):
        reader = csv.reader(io.StringIO(contents, newline=""), delimiter=delimiter)
        return max((len(_columns(row)) for row in islice(reader, 20)), default=0)

    delimiter = max((",", "\t", ";"), key=header_score)
    return enumerate(csv.reader(io.StringIO(contents, newline=""), delimiter=delimiter, strict=True), 1)


def _xlsx_strings(element):
    # Phonetic annotations are separate from the displayed rich-text runs.
    return "".join(child.text or "" for child in (*element.findall("{*}t"), *element.findall("{*}r/{*}t")))


def _xlsx_sheet(book):
    root = ET.fromstring(book.read("xl/workbook.xml"))
    rels = ET.fromstring(book.read("xl/_rels/workbook.xml.rels"))
    targets = {rel.get("Id"): rel.get("Target") for rel in rels
               if rel.get("Type", "").endswith("/worksheet") and rel.get("TargetMode") != "External"}
    for sheet in root.findall("{*}sheets/{*}sheet"):
        identifier = next((value for key, value in sheet.attrib.items() if key.endswith("}id")), None)
        if target := targets.get(identifier):
            target = target.replace("\\", "/")
            return posixpath.normpath(target.lstrip("/") if target.startswith("/") else posixpath.join("xl", target))
    raise ValueError(tr("planner.no_sheet"))


def _xlsx_rows(path):
    with ZipFile(path) as book:
        strings = []
        if "xl/sharedStrings.xml" in book.namelist():
            table = ET.fromstring(book.read("xl/sharedStrings.xml"))
            strings = [_xlsx_strings(entry) for entry in table.findall("{*}si")]
        with book.open(_xlsx_sheet(book)) as sheet:
            row_number = 0
            for _, element in ET.iterparse(sheet, events=("end",)):
                if element.tag.rsplit("}", 1)[-1] != "row":
                    continue
                reference_number = element.get("r", str(row_number + 1))
                if not re.fullmatch(r"[1-9][0-9]*", reference_number):
                    raise ValueError(tr("planner.bad_file"))
                row_number = int(reference_number)
                row = []
                for cell in element.findall("{*}c"):
                    reference = re.fullmatch(r"\$?([A-Za-z]{1,3})\$?[0-9]+", cell.get("r", ""))
                    column = len(row)
                    if reference:
                        column = 0
                        for letter in reference[1].upper():
                            column = column * 26 + ord(letter) - ord("A") + 1
                        column -= 1
                    row.extend([""] * max(0, column + 1 - len(row)))
                    kind = cell.get("t")
                    value = cell.findtext("{*}v", "")
                    if kind == "s" and value:
                        if not re.fullmatch(r"[0-9]+", value):
                            raise ValueError(tr("planner.bad_file"))
                        index = int(value)
                        if not 0 <= index < len(strings):
                            raise IndexError(index)
                        value = strings[index]
                    elif kind == "inlineStr":
                        inline = cell.find("{*}is")
                        value = _xlsx_strings(inline) if inline is not None else ""
                    elif kind in (None, "n") and re.fullmatch(r"-?[0-9]+\.0+", value):
                        value = value.split(".")[0]
                    row[column] = value
                yield row_number, row
                element.clear()


def import_library(path, *, default_weeks=18):
    path = Path(path)
    suffix = path.suffix.lower()
    if suffix == ".xls":
        raise ValueError(tr("planner.xls"))
    if suffix not in (".xlsx", ".csv"):
        raise ValueError(tr("planner.file_type"))
    try:
        rows = _xlsx_rows(path) if suffix == ".xlsx" else _csv_rows(path)
        return _import_rows(rows, default_weeks)
    except (BadZipFile, ET.ParseError, KeyError, IndexError, csv.Error) as error:
        raise ValueError(tr("planner.bad_file")) from error


_EXAMPLE_ROWS = (
    ("北校区", "信息学院", "[CS101]计算思维", "", "3", "1", "1-8,10-16", "单周", "一", "1-2", "", "教学楼 A201", "45", "教师甲", "24级示例班"),
    ("北校区", "信息学院", "[CS101]计算思维", "", "3", "1", "1-16", "每周", "三", "3", "2", "实验楼 B103", "45", "教师甲", "24级示例班"),
    ("北校区", "信息学院", "[CS101]计算思维", "", "3", "2", "1-16", "每周", "二", "3-4", "", "教学楼 A205", "40", "教师乙", "24级示例班+25级示例班"),
    ("南校区", "通识中心", "[GE201]视觉设计", "", "2", "1", "1-16", "双周", "一", "1-2", "", "教学楼 C104", "30", "教师丙", "2024示例班"),
    ("南校区", "通识中心", "[GE202]设计导论", "", "2", "1", "1-16", "单周", "一", "1-2", "", "教学楼 C105", "30", "教师丁", "2025示例班"),
    ("北校区", "实践中心", "[PR101]工程实践", "", "1", "1", "", "", "", "", "", "实践中心", "25", "教师戊", "24示例班+25示例班"),
    ("南校区", "通识中心", "[GE203]阅读与写作", "", "2", "1", "3,5,7", "每周", "六", "9-10", "", "教学楼 C204", "35", "教师己", ""),
)


def example_library():
    rows = (tuple(aliases[0] for aliases in HEADERS.values()), *_EXAMPLE_ROWS)
    return _import_rows(enumerate(rows, 1), 18)


def write_template(path):
    stream = io.StringIO(newline="")
    writer = csv.writer(stream)
    writer.writerow(aliases[0] for aliases in HEADERS.values())
    writer.writerows(_EXAMPLE_ROWS)
    _write_atomic(Path(path), stream.getvalue(), encoding="utf-8-sig")


@dataclass(frozen=True)
class Conflict:
    other: TeachingClass
    day: int
    first: int
    last: int
    weeks: tuple[int, ...]


@dataclass(frozen=True)
class Matches:
    same_course: tuple[TeachingClass, ...] = ()
    conflicts: tuple[Conflict, ...] = ()

    @property
    def blocked(self):
        return bool(self.same_course or self.conflicts)

    @property
    def remove_ids(self):
        return {item.id for item in self.same_course} | {hit.other.id for hit in self.conflicts}


class SelectionIndex:
    def __init__(self, classes=()):
        self.by_name = {}
        self.by_code = {}
        self.by_day = {}
        for item in classes:
            self.add(item)

    def add(self, item):
        self.by_name.setdefault(item.name.casefold(), []).append(item)
        if item.code:
            self.by_code.setdefault(item.code.casefold(), []).append(item)
        for session in item.sessions:
            self.by_day.setdefault(session.day, []).append((item, session, set(session.weeks)))

    def matches(self, candidate):
        same = {item.id: item for item in (*self.by_name.get(candidate.name.casefold(), ()),
                                          *self.by_code.get(candidate.code.casefold(), ()))
                if item.id != candidate.id}
        hits = []
        seen = set()
        for session in candidate.sessions:
            weeks = set(session.weeks)
            for other, occupied, occupied_weeks in self.by_day.get(session.day, ()):
                if other.id == candidate.id:
                    continue
                first = max(session.start_period, occupied.start_period)
                last = min(session.end_period, occupied.end_period)
                if first <= last and (shared := weeks & occupied_weeks):
                    key = (other.id, session.day, first, last, tuple(sorted(shared)))
                    if key not in seen:
                        seen.add(key)
                        hits.append(Conflict(other, *key[1:]))
        return Matches(tuple(same.values()), tuple(hits))


def week_segments(weeks):
    """Yield exact contiguous or alternating spans without filling missing weeks."""
    values = sorted(set(weeks))
    index = 0
    while index < len(values):
        first = values[index]
        last = first
        step = values[index + 1] - first if index + 1 < len(values) else 0
        index += 1
        if step in (1, 2):
            while index < len(values) and values[index] == last + step:
                last = values[index]
                index += 1
        parity = ("odd" if first % 2 else "even") if step == 2 else "all"
        yield first, last, parity


def week_summary(weeks):
    spans = []
    for first, last, parity in week_segments(weeks):
        if first == last:
            spans.append(str(first))
        else:
            span = f"{first}–{last}"
            spans.append(span if parity == "all" else tr("planner.qualified_weeks",
                                                         range=span, parity=tr(f"main.list.parity.{parity}")))
    return tr("planner.week_summary", weeks=", ".join(spans))


def grade_label(grade):
    if grade == OTHER_GRADE:
        return tr("planner.other_grade")
    return tr("planner.grade", year=grade.removesuffix("级"))


def section_label(item):
    return tr("planner.section_value", section=item.section or "—")


def session_text(session):
    return tr("planner.session", day=tr(f"weekday.{session.day}"),
              first=session.start_period, last=session.end_period, weeks=week_summary(session.weeks))


def conflict_text(hit):
    time = tr("planner.session", day=tr(f"weekday.{hit.day}"), first=hit.first,
              last=hit.last, weeks=week_summary(hit.weeks))
    return tr("planner.conflict_line", name=hit.other.name, section=section_label(hit.other), time=time)


def class_times(item):
    times = [tr("planner.time_location", time=session_text(s), location=s.location or "—") for s in item.sessions]
    if item.unscheduled:
        times.append(tr("planner.time_location", time=tr("planner.practice"),
                        location=" / ".join(item.unscheduled_locations) or "—"))
    return times


def class_metadata(item):
    return (
        (tr("planner.field.code"), item.code), (tr("planner.field.section"), item.section),
        (tr("planner.field.credits"), item.credits), (tr("planner.field.campus"), item.campus),
        (tr("planner.field.department"), item.department), (tr("planner.field.teacher"), item.teacher_raw),
        (tr("planner.field.audience"), item.audience), (tr("planner.field.capacity"), item.capacity),
    )


def enrollment_text(classes, plan, *, generated=None):
    generated = generated or datetime.now()
    lines = [tr("planner.export_heading", plan=tr(PLAN_KEYS[plan])),
             tr("planner.totals", count=len(classes), credits=credit_total(classes)),
             tr("planner.generated", time=generated.isoformat(sep=" ", timespec="seconds"))]
    for index, item in enumerate(classes, 1):
        lines.extend(("", f"{index}. {item.name}"))
        lines.extend(tr("planner.field_value", field=label, value=value or "—")
                     for label, value in class_metadata(item))
        lines.extend(f"   {time}" for time in class_times(item))
    return "\n".join(lines) + "\n"


def schedule_bounds(classes):
    sessions = [s for item in classes for s in item.sessions]
    return (max((s.end_period for s in sessions), default=0),
            max((s.weeks[-1] for s in sessions), default=0))


def extend_periods(periods, count):
    """Keep configured times and add legal intervals after the existing day."""
    output = list(periods)
    defaults = default_periods()
    while len(output) < min(count, len(defaults)) and defaults[len(output)].start >= output[-1].end:
        output.append(defaults[len(output)])
    extra = count - len(output)
    if extra <= 0:
        return output
    hour, minute = map(int, output[-1].end.split(":"))
    end = hour * 60 + minute
    slot = min(55, (23 * 60 + 59 - end) // extra)
    if slot < 1:
        raise ValueError(tr("planner.cannot_extend"))
    gap = min(10, slot // 5)
    for _ in range(extra):
        start = end + gap
        end += slot
        output.append(Period(f"{start // 60:02d}:{start % 60:02d}", f"{end // 60:02d}:{end % 60:02d}"))
    return output


def to_courses(classes, semester: Semester):
    courses = []
    for item in classes:
        notes = "\n".join(tr("planner.field_value", field=label, value=value)
                          for label, value in class_metadata(item) if value)
        for session in item.sessions:
            if session.start_period > len(semester.periods):
                continue
            for first, last, parity in week_segments(w for w in session.weeks if w <= semester.weeks):
                course = Course(name=item.name, teacher=item.teacher, location=session.location, weekday=session.day,
                                start_period=session.start_period, end_period=min(session.end_period, len(semester.periods)),
                                start_week=first, end_week=last, parity=parity, color=item.color, notes=notes)
                validate_course(course, semester)
                courses.append(course)
    return courses


def _state_from_document(document):
    if not isinstance(document, dict) or type(document.get("schema_version")) is not int or document["schema_version"] != 1:
        raise ValueError()
    if not isinstance(document["classes"], list) or not isinstance(document["plans"], list):
        raise ValueError()
    classes = []
    for entry in document["classes"]:
        item = dict(entry)
        item["sessions"] = tuple(Session(**{**s, "weeks": tuple(s["weeks"])}) for s in item["sessions"])
        if not isinstance(item["unscheduled_locations"], list):
            raise ValueError()
        item["unscheduled_locations"] = tuple(item["unscheduled_locations"])
        classes.append(TeachingClass(**item))
    plans = document["plans"]
    if any(not isinstance(plan, list) for plan in plans):
        raise ValueError()
    state = PlannerState(tuple(classes), tuple(tuple(plan) for plan in plans), document["active_plan"],
                         document["grade"], document["weekends"])
    _validate_state(state)
    return state


def _validate_state(state):
    classes = {item.id: item for item in state.classes}
    if (len(classes) != len(state.classes) or len({item.key for item in state.classes}) != len(classes) or
            type(state.active_plan) is not int or not 0 <= state.active_plan < len(PLAN_KEYS) or
            len(state.plans) != len(PLAN_KEYS) or not isinstance(state.grade, str) or type(state.weekends) is not bool):
        raise ValueError(tr("planner.invalid_state"))
    for plan in state.plans:
        selected = set()
        occupied = SelectionIndex()
        for key in plan:
            item = classes.get(key)
            if item is None or key in selected or occupied.matches(item).blocked:
                raise ValueError(tr("planner.invalid_state"))
            selected.add(key)
            occupied.add(item)


def load_planner(path):
    """Return the fallback and a flag so the page can report a damaged file."""
    try:
        document = json.loads(Path(path).read_text(encoding="utf-8"))
        return _state_from_document(document), False
    except FileNotFoundError:
        return PlannerState(), False
    except (OSError, ValueError, TypeError, KeyError, AttributeError, RecursionError):
        return PlannerState(), True


def save_planner(path, state):
    _validate_state(state)
    contents = json.dumps({"schema_version": 1, **asdict(state)}, ensure_ascii=False, indent=2)
    _write_atomic(Path(path), contents + "\n", encoding="utf-8")
