"""UTF-8 JSON 课表及兼容 Excel 的 UTF-8 BOM CSV 文件。"""

from __future__ import annotations

import csv
import io
import json
import os
import sys
import tempfile
from dataclasses import asdict, fields
from datetime import date
from pathlib import Path
from typing import Any

from i18n import DEFAULT_LANGUAGE, SUPPORTED_LANGUAGES, tr
from models import (
    COURSE_COLOR_LABELS, DEFAULT_COURSE_COLOR, Course, Period, Schedule, ScheduleSettings, Semester,
    validate_course, validate_schedule,
)


_RESOURCE_DIR = Path(__file__).resolve().parent
_APP_DIR = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else _RESOURCE_DIR
DEFAULT_PATH = _APP_DIR / "data" / "schedule.json"
EXAMPLE_PATH = _RESOURCE_DIR / "data" / "schedule.example.json"
_VERSION = 1
_COLUMNS = (
    "课程名称", "地点", "教师", "星期", "开始节次", "结束节次", "起始周", "结束周",
    "单双周", "主题色", "类型", "备注",
)
_PARITY_LABELS = {"all": "每周", "odd": "仅单周", "even": "仅双周"}
_KIND_LABELS = {"course": "课程", "event": "临时日程", "note": "格子备注"}
_WEEKDAYS = ("周一", "周二", "周三", "周四", "周五", "周六", "周日")
_REQUIRED_COLUMNS = ("课程名称", "星期", "开始节次", "结束节次")


def _write_atomic(path: Path, contents: str, *, encoding: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding=encoding, newline="", dir=path.parent,
            prefix=f".{path.name}.", suffix=".tmp", delete=False,
        ) as stream:
            temporary = Path(stream.name)
            stream.write(contents)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def save_schedule(schedule: Schedule, path: str | Path = DEFAULT_PATH) -> None:
    validate_schedule(schedule)
    document = asdict(schedule)
    document["schema_version"] = _VERSION
    for semester in document["semesters"]:
        semester["monday"] = semester["monday"].isoformat()
    _write_atomic(Path(path), json.dumps(document, ensure_ascii=False, indent=2) + "\n",
                  encoding="utf-8")


def export_backup(schedule: Schedule, path: str | Path) -> None:
    save_schedule(schedule, path)


def _from_document(document: Any) -> Schedule:
    if not isinstance(document, dict):
        raise ValueError(tr("storage.json_object"))
    version = document.get("schema_version", 1)
    if type(version) is not int or version != _VERSION:
        raise ValueError(tr("storage.json_version"))
    try:
        items = document["semesters"]
        if not isinstance(items, list):
            raise ValueError(tr("storage.term_list"))
        semesters = []
        for item in items:
            if not isinstance(item, dict):
                raise ValueError(tr("storage.term_object"))
            if not isinstance(item["periods"], list) or not isinstance(item["courses"], list):
                raise ValueError(tr("storage.period_course_lists"))
            try:
                monday = date.fromisoformat(item["monday"])
            except (ValueError, TypeError) as exc:
                raise ValueError(tr("storage.date_format")) from exc
            courses = []
            for entry in item["courses"]:
                if not isinstance(entry, dict) or not {
                    "id", "name", "weekday", "start_period", "end_period", "start_week", "end_week"
                }.issubset(entry):
                    raise ValueError(tr("storage.course_fields"))
                # 早期备份省略颜色时沿用绿色，已写入的颜色由 Course 统一转换。
                courses.append(Course(**{"color": "mint_green", **entry}))
            periods = [Period(**period) for period in item["periods"]]
            semesters.append(Semester(
                id=item["id"], name=item["name"], monday=monday, weeks=item["weeks"],
                courses=courses, periods=periods,
                lunch_after=item.get("lunch_after", min(5, len(periods))),
                lunch_rows=item.get("lunch_rows", 2),
            ))
        settings = document.get("settings")
        language = settings.get("language") if isinstance(settings, dict) else DEFAULT_LANGUAGE
        if language not in SUPPORTED_LANGUAGES:
            language = DEFAULT_LANGUAGE
        schedule = Schedule(semesters, document["active_id"], ScheduleSettings(language=language))
    except KeyError as exc:
        raise ValueError(tr("storage.json_missing_field", field=exc.args[0])) from exc
    except TypeError as exc:
        raise ValueError(tr("storage.json_invalid_field")) from exc
    validate_schedule(schedule)
    return schedule


def import_backup(path: str | Path) -> Schedule:
    try:
        with Path(path).open(encoding="utf-8-sig") as stream:
            return _from_document(json.load(stream))
    except json.JSONDecodeError as exc:
        raise ValueError(tr("storage.json_syntax", line=exc.lineno, column=exc.colno)) from exc
    except UnicodeDecodeError as exc:
        raise ValueError(tr("storage.json_encoding")) from exc


def load_schedule(path: str | Path = DEFAULT_PATH) -> Schedule:
    try:
        return import_backup(path)
    except FileNotFoundError:
        pass
    try:
        schedule = import_backup(EXAMPLE_PATH)
    except FileNotFoundError as exc:
        raise FileNotFoundError(tr("storage.example_missing", path=EXAMPLE_PATH)) from exc
    save_schedule(schedule, path)
    return schedule


def _write_csv(path: str | Path, courses: list[Course]) -> None:
    buf = io.StringIO(newline="")
    writer = csv.writer(buf)
    writer.writerow(_COLUMNS)
    for c in courses:
        writer.writerow((
            c.name, c.location, c.teacher, _WEEKDAYS[c.weekday - 1],
            c.start_period, c.end_period, c.start_week, c.end_week,
            _PARITY_LABELS[c.parity], COURSE_COLOR_LABELS[c.color], _KIND_LABELS[c.kind], c.notes,
        ))
    _write_atomic(Path(path), buf.getvalue(), encoding="utf-8-sig")


def write_csv_template(path: str | Path) -> None:
    _write_csv(path, [Course(name="示例课程", location="综合楼 301", teacher="任老师",
                             weekday=1, start_period=1, end_period=2, notes="可替换或删除此示例行。")])


def export_csv(semester: Semester, path: str | Path) -> None:
    _write_csv(path, semester.courses)


def _choice(value: str, choices: dict[str, str], default: str, label: str) -> str:
    if not value:
        return default
    for key, display in choices.items():
        if value == display or value.lower() == key:
            return key
    raise ValueError(tr("storage.choice", field=tr(label), choices=", ".join(choices)))


def _number(value: str, label: str) -> int:
    try:
        return int(value)
    except ValueError as exc:
        raise ValueError(tr("storage.integer", field=tr(label))) from exc


def _csv_course(row: dict[str, str], semester: Semester) -> Course:
    weekday = row["星期"].strip().replace("星期", "周").replace("天", "日")
    if weekday in _WEEKDAYS:
        day = _WEEKDAYS.index(weekday) + 1
    else:
        day = _number(weekday, "storage.weekday_range")
    parity = row.get("单双周", "").strip()
    parity = {"单周": "仅单周", "双周": "仅双周"}.get(parity, parity)
    c = Course(
        name=row["课程名称"], location=row.get("地点", ""), teacher=row.get("教师", ""),
        weekday=day, start_period=_number(row["开始节次"], "validation.field.start_period"),
        end_period=_number(row["结束节次"], "validation.field.end_period"),
        start_week=_number(row.get("起始周", "").strip() or "1", "validation.field.start_week"),
        end_week=_number(row.get("结束周", "").strip() or str(semester.weeks), "validation.field.end_week"),
        parity=_choice(parity, _PARITY_LABELS, "all", "storage.parity"),
        color=row.get("主题色", "").strip() or DEFAULT_COURSE_COLOR,
        kind=_choice(row.get("类型", "").strip(), _KIND_LABELS, "course", "storage.kind"),
        notes=row.get("备注", ""),
    )
    validate_course(c, semester)
    return c


def import_csv(path: str | Path, semester: Semester) -> list[Course]:
    """验证整份文件后返回新增事项，不修改学期，完整重复行仅计一次。"""
    source = Path(path).read_bytes()
    try:
        contents = source.decode("utf-8-sig")
    except UnicodeDecodeError:
        try:
            contents = source.decode("gb18030")
        except UnicodeDecodeError as exc:
            raise ValueError(tr("storage.csv_encoding")) from exc
    reader = csv.reader(io.StringIO(contents, newline=""), strict=True)
    try:
        headers = [name.strip() for name in next(reader, [])]
        missing = [name for name in _REQUIRED_COLUMNS if name not in headers]
        if missing:
            raise ValueError(tr("storage.csv_missing_columns", columns=", ".join(missing)))
        if any(name not in _COLUMNS for name in headers) or len(set(headers)) != len(headers):
            raise ValueError(tr("storage.csv_headers"))
        value_fields = tuple(f.name for f in fields(Course) if f.name != "id")

        def course_key(c: Course) -> tuple:
            return tuple(getattr(c, name) for name in value_fields)

        existing = {course_key(c) for c in semester.courses}
        added = []
        for cells in reader:
            if not any(cell.strip() for cell in cells):
                continue
            if len(cells) != len(headers):
                raise ValueError(tr("storage.csv_row_length", line=reader.line_num))
            try:
                course = _csv_course(dict(zip(headers, cells)), semester)
            except ValueError as exc:
                raise ValueError(tr("storage.csv_row_value", line=reader.line_num, error=exc)) from exc
            key = course_key(course)
            if key not in existing:
                existing.add(key)
                added.append(course)
        return added
    except csv.Error as exc:
        raise ValueError(tr("storage.csv_syntax", line=reader.line_num)) from exc
