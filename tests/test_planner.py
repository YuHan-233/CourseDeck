import csv
import json
import unittest
from dataclasses import replace
from datetime import date, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from xml.sax.saxutils import escape
from zipfile import ZipFile

from i18n import set_language
from models import Schedule, make_semester, validate_course
from planner import (
    OTHER_GRADE, PlannerState, SelectionIndex, Session, TeachingClass, class_from_row, credit_total, enrollment_text,
    example_library, extend_periods, extract_grades, import_library, load_planner, parse_periods, parse_weeks,
    save_planner, to_courses, write_template,
)
from storage import load_schedule, save_schedule


class PlannerTests(unittest.TestCase):
    def setUp(self):
        set_language("zh_CN")
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def test_xlsx_first_sheet_shared_inline_formula_and_merged_class(self):
        main = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
        rel = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
        packaging_rel = "http://schemas.openxmlformats.org/package/2006/relationships"
        workbook = (f'<workbook xmlns="{main}" xmlns:r="{rel}"><sheets>'
                    '<sheet name="Class list" sheetId="3" r:id="schedule"/>'
                    '<sheet name="Unused" sheetId="1" r:id="other"/></sheets></workbook>')
        relationships = (f'<Relationships xmlns="{packaging_rel}">'
                         f'<Relationship Id="other" Type="{rel}/worksheet" Target="worksheets/sheet1.xml"/>'
                         f'<Relationship Id="schedule" Type="{rel}/worksheet" Target="/xl/worksheets/sheet3.xml"/>'
                         f'<Relationship Id="strings" Type="{rel}/sharedStrings" Target="sharedStrings.xml"/>'
                         '</Relationships>')
        content_types = (
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
            '<Override PartName="/xl/sharedStrings.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sharedStrings+xml"/>'
            '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
            '<Override PartName="/xl/worksheets/sheet3.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
            '</Types>'
        )
        strings = ["教务总表", "课\n程 名称", "上课班号", "星期", "上课节次", "连上节数", "周次", "单双周",
                   "地点", "任课教师", "面向班级", "校区", "学分", "[04500141]离散数学", "[10250041]测试教师"]
        sst = f'<sst xmlns="{main}">' + "".join(f"<si><t>{escape(s)}</t></si>" for s in strings[:-1])
        sst += "<si><r><t>[10250041]</t></r><r><t>测试教师</t></r><rPh sb=\"0\" eb=\"1\"><t>注音</t></rPh></si></sst>"

        def cell(reference, value, kind="s"):
            if value is None:
                body = ""
            elif kind == "inlineStr":
                body = f"<is><t>{escape(value)}</t></is>"
            elif kind == "formula":
                kind, body = "n", f"<f>1+1</f><v>{value}</v>"
            else:
                body = f"<v>{value}</v>"
            return f'<c r="{reference}" t="{kind}">{body}</c>'

        def row(number, values):
            return f'<row r="{number}">' + "".join(cell(f"{column}{number}", *value) for column, value in values) + "</row>"

        header = row(3, zip("ABCDEFGHIJKL", ((number,) for number in range(1, 13))))
        common = [("A", (13,)), ("B", ("1", "n")), ("F", ("1-8,10-16", "inlineStr")),
                  ("I", (14,)), ("J", ("24网工11+25网工12", "inlineStr")), ("K", ("北校区", "inlineStr")),
                  ("L", ("2.0000000000000004", "formula"))]
        monday = [("C", ("1", "n")), ("D", ("9-10节", "inlineStr")), ("G", ("单周", "inlineStr")),
                  ("H", ("A203", "inlineStr"))]
        tuesday = [("C", ("星期二", "inlineStr")), ("D", ("3", "n")), ("E", ("3", "n")),
                   ("G", ("双周", "inlineStr")), ("H", ("B301", "inlineStr"))]
        practice = [("A", ("工程实践", "inlineStr")), ("B", ("2", "n")), ("C", (None,)), ("D", ("",)),
                    ("H", ("实训室", "inlineStr"))]
        worksheet = (f'<worksheet xmlns="{main}"><sheetData>' + row(1, [("A", (0,))]) + header +
                     row(4, sorted(common + tuesday)) + row(5, sorted(common + monday)) +
                     row(6, sorted(common + monday)) + row(7, practice) +
                     '</sheetData><mergeCells count="1"><mergeCell ref="A1:L1"/></mergeCells></worksheet>')
        path = self.folder / "class-list.xlsx"
        for target in ("/xl/worksheets/sheet3.xml", r"worksheets\sheet3.xml", r"\xl\worksheets\sheet3.xml"):
            with self.subTest(target=target):
                with ZipFile(path, "w") as book:
                    book.writestr("[Content_Types].xml", content_types)
                    book.writestr("_rels/.rels", f'<Relationships xmlns="{packaging_rel}">'
                                  f'<Relationship Id="workbook" Type="{rel}/officeDocument" Target="xl/workbook.xml"/>'
                                  '</Relationships>')
                    book.writestr("xl/workbook.xml", workbook)
                    book.writestr("xl/_rels/workbook.xml.rels", relationships.replace("/xl/worksheets/sheet3.xml", target))
                    book.writestr("xl/sharedStrings.xml", sst)
                    book.writestr("xl/worksheets/sheet1.xml", f'<worksheet xmlns="{main}"><sheetData/></worksheet>')
                    book.writestr("xl/worksheets/sheet3.xml", worksheet)
                result = import_library(path)
                self.assertEqual(result.rows, 4)
                class_, lab = result.classes
                self.assertEqual((class_.name, class_.code, class_.section, class_.credits), ("离散数学", "04500141", "001", "2"))
                self.assertEqual((class_.teacher_raw, class_.teacher), ("[10250041]测试教师", "测试教师"))
                self.assertEqual(class_.grades, ("24级", "25级"))
                self.assertEqual(class_.sessions, (
                    Session(1, 9, 10, (1, 3, 5, 7, 11, 13, 15), "A203"),
                    Session(2, 3, 5, (2, 4, 6, 8, 10, 12, 14, 16), "B301"),
                ))
                self.assertTrue(lab.unscheduled)
                self.assertEqual((lab.section, lab.sessions, lab.grades, lab.unscheduled_locations),
                                 ("002", (), (OTHER_GRADE,), ("实训室",)))

    def test_csv_encodings_template_and_bad_rows(self):
        for encoding in ("utf-8-sig", "gb18030"):
            with self.subTest(encoding=encoding):
                path = self.folder / f"{encoding}.csv"
                with path.open("w", encoding=encoding, newline="") as stream:
                    writer = csv.writer(stream)
                    writer.writerow(("课程",))
                    writer.writerow(("课\n程 名", "上课班号", "上课星期", "节次", "起止周", "学分", "面向班级"))
                    writer.writerow(("课程甲", "004", "星期七", "8,9小节", " ,3到7周(单),, ", "3.5000000000000004学分", "(01班)"))
                entry = import_library(path).classes[0]
                self.assertEqual((entry.name, entry.section), ("课程甲", "004"))
                self.assertEqual(entry.sessions, (Session(7, 8, 9, (3, 5, 7)),))
                self.assertEqual((entry.credits, entry.grades), ("3.5", (OTHER_GRADE,)))
        path = self.folder / "template.csv"
        write_template(path)
        self.assertTrue(path.read_bytes().startswith(b"\xef\xbb\xbf"))
        self.assertEqual([item.sessions for item in import_library(path).classes],
                         [item.sessions for item in example_library().classes])
        path.write_text("课程,星期,节次\n无效课,星期九,3-4\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "第 2 行"):
            import_library(path)
        with self.assertRaisesRegex(ValueError, "另存为"):
            import_library(self.folder / "old.xls")
        path.write_text("说明\n" * 20 + "课程,星期,节次\n离散数学,一,3-4\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "前 20 行"):
            import_library(path)

    def test_inline_week_patterns_and_period_lists(self):
        for value in ("1-16周(单)", "1-16单", "，1到16周（单周）,,；"):
            with self.subTest(value=value):
                self.assertEqual(parse_weeks(value), tuple(range(1, 17, 2)))
        self.assertEqual(parse_weeks("1-16(双)"), tuple(range(2, 17, 2)))
        self.assertEqual(parse_weeks("1, ,3,；5,"), (1, 3, 5))
        self.assertEqual(parse_weeks("；,，", default=3), (1, 2, 3))
        self.assertEqual(parse_weeks("1-4,, 7-10双"), (2, 4, 8, 10))
        self.assertEqual(parse_weeks("1-4(单), 7-10(双)"), (1, 3, 8, 10))
        self.assertEqual(parse_weeks("1-16(双)", "even"), tuple(range(2, 17, 2)))
        with self.assertRaises(ValueError):
            parse_weeks("1-16(双)", "odd")
        with self.assertRaises(ValueError):
            parse_weeks("1-16(单")
        for value, length, expected in (("1,2节", "", (1, 2)), ("第3到5小节", "", (3, 5)),
                                        ("3小节", "2小节", (3, 4)), ("1、2，3小节", "", (1, 3))):
            with self.subTest(value=value):
                self.assertEqual(parse_periods(value, length), expected)
        for value in ("1,3节", "2,1节", "0,1节"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                parse_periods(value)

    def test_credit_normalization_and_year_limits(self):
        cases = (("-", ""), ("待定", ""), ("—", ""), ("2 分", "2"), ("3.50 学分", "3.5"),
                 ("0.30000000000000004", "0.3"), ("0", "0"))
        classes = tuple(class_from_row({"name": f"课程 {index}", "credits": value})
                        for index, (value, _) in enumerate(cases))
        self.assertEqual(tuple(item.credits for item in classes), tuple(expected for _, expected in cases))
        self.assertEqual(credit_total(classes), "5.8")
        with self.assertRaises(ValueError):
            class_from_row({"name": "课程", "credits": "-3分"})
        for audience in ("01班", "(01班)", "10周实训", "2000人", "2014级", "36级"):
            with self.subTest(audience=audience):
                self.assertEqual(extract_grades(audience), ())
        self.assertEqual(extract_grades("2015软件+24网工11+25网工12+2035级"), ("15级", "24级", "25级", "35级"))

    def test_example_wednesday_does_not_cross_lunch(self):
        sample = next(item for item in example_library().classes if item.code == "CS101" and item.section == "001")
        lunch = make_semester("Term", date(2026, 8, 31), 16).lunch_after
        wednesday = next(session for session in sample.sessions if session.day == 3)
        self.assertFalse(wednesday.start_period <= lunch < wednesday.end_period)

    def test_week_period_grade_parsing_and_exact_conversion(self):
        self.assertEqual(parse_weeks("1-18"), tuple(range(1, 19)))
        self.assertEqual(parse_weeks("1－8，10至16", "odd"), (1, 3, 5, 7, 11, 13, 15))
        self.assertEqual(parse_weeks("1-8,10-16", "even"), tuple(range(2, 17, 2)))
        self.assertEqual(parse_weeks("3,5,7"), (3, 5, 7))
        self.assertEqual(parse_periods("9-10节"), (9, 10))
        self.assertEqual(parse_periods("3", "3节"), (3, 5))
        self.assertEqual(extract_grades("2023人工智能"), ("23级",))
        self.assertEqual(extract_grades("工程 24级"), ("24级",))
        self.assertEqual(extract_grades("24网工11+25网工12"), ("24级", "25级"))
        self.assertEqual(extract_grades("未标注"), ())
        term = make_semester("Test", date(2026, 8, 31), 16)
        source = class_from_row({"name": "[AB100]课程甲", "campus": "南校区", "audience": "2024示例",
                                 "credits": "1.5", "section": "1", "weeks": "1-8,10-16", "parity": "odd",
                                 "day": "周一", "period": "2-3", "teacher": "[1001]教师甲"})
        term.periods = term.periods[:2]
        rows = to_courses((source,), term)
        self.assertEqual([(item.start_week, item.end_week, item.parity) for item in rows], [(1, 7, "odd"), (11, 15, "odd")])
        self.assertEqual({w for w in range(1, 17) if any(item.occurs(w) for item in rows)}, set(source.sessions[0].weeks))
        self.assertEqual({item.color for item in rows}, {source.color})
        for item in rows:
            validate_course(item, term)
            self.assertEqual((item.start_period, item.end_period, item.teacher), (2, 2, "教师甲"))
            for data in ("AB100", "001", "南校区", "1.5", "2024示例", "[1001]教师甲"):
                self.assertIn(data, item.notes)
        term.periods = extend_periods(term.periods, 15)
        self.assertEqual(len(term.periods), 15)
        self.assertEqual(term.periods[2].start, "10:00")

    def test_conflicts_require_same_day_overlapping_periods_and_real_weeks(self):
        def make(name, weeks, *, first=2, last=4, day=2, code="", section="001"):
            return TeachingClass(name=name, code=code, section=section, sessions=(Session(day, first, last, weeks),))

        odd = make("Odd", parse_weeks("1-8", "odd"), code="AA")
        index = SelectionIndex((odd,))
        for item in (make("Even", parse_weeks("1-8", "even")), make("Later", parse_weeks("9-16")),
                     make("Other day", (3,), day=3), make("Next period", (3,), first=5, last=5)):
            self.assertFalse(index.matches(item).blocked)
        hit = index.matches(make("Conflict", (2, 3, 5, 8), first=4, last=5)).conflicts[0]
        self.assertEqual((hit.other, hit.day, hit.first, hit.last, hit.weeks), (odd, 2, 4, 4, (3, 5)))
        for candidate in (make("Odd", (1,), day=3, section="002"), make("Alternate name", (2,), code="aa", section="002")):
            pair = index.matches(candidate)
            self.assertEqual(pair.same_course, (odd,))
            self.assertFalse(pair.conflicts)
            self.assertEqual(pair.remove_ids, {odd.id})

    def test_atomic_persistence_fallback_and_schema_v1_isolation(self):
        schedule_path = self.folder / "schedule.json"
        planner_path = schedule_path.with_name("course_planner.json")
        term = make_semester("Test", date(2026, 8, 31), 16)
        schedule = Schedule([term], term.id)
        save_schedule(schedule, schedule_path)
        original = schedule_path.read_bytes()
        self.assertEqual(load_planner(planner_path), (PlannerState(), False))
        library = example_library().classes
        state = PlannerState(library, ((library[0].id,), (), (library[-1].id,)), 2, "24级", True)
        save_planner(planner_path, state)
        self.assertEqual(load_planner(planner_path), (state, False))
        with patch("storage.os.replace", side_effect=PermissionError):
            with self.assertRaises(PermissionError):
                save_planner(planner_path, replace(state, weekends=False))
        self.assertEqual(load_planner(planner_path), (state, False))
        self.assertEqual(list(self.folder.glob(".course_planner.json.*.tmp")), [])
        self.assertEqual(schedule_path.read_bytes(), original)
        self.assertEqual(load_schedule(schedule_path), schedule)
        self.assertEqual(json.loads(original)["schema_version"], 1)
        for broken in ("{", '{"schema_version":2}', planner_path.read_text(encoding="utf-8").replace(
                library[0].id, library[-1].id, 1)):
            planner_path.write_text(broken, encoding="utf-8")
            self.assertEqual(load_planner(planner_path), (PlannerState(), True))

    def test_reimport_preserves_class_identity_and_export_includes_practice(self):
        library = example_library().classes
        selected = (library[0], next(item for item in library if item.unscheduled))
        state = PlannerState(classes=library).with_selection(item.id for item in selected)
        refreshed = state.with_library(example_library().classes, append=True)
        self.assertEqual(refreshed, state)
        self.assertEqual(state.with_library(example_library().classes, append=False).plans, state.plans)
        text = enrollment_text(selected, 0, generated=datetime(2026, 12, 5, 19, 30))
        for part in ("方案一", "已选 2 门", "总学分 4", "2026-12-05 19:30:00", "CS101", "001", "教师甲",
                     "北校区", "教学楼 A201", "实验楼 B103", "工程实践", "无固定时间"):
            self.assertIn(part, text)
