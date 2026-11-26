import contextlib
import copy
import io
import json
import os
import re
import tempfile
import unittest
import zipfile
from datetime import date
from pathlib import Path
from unittest import mock
from xml.etree import ElementTree as ET

from ctt import devtest
from ctt.cli import main

NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}


def case(module, group, screen, kind, text, expected, description="Mô tả màn hình"):
    return {"module": module, "group": group, "screen": screen, "description": description,
            "type": kind, "case": text, "expected": expected}


SPEC = {
    "project": "Demo", "task": "Quản lý đơn hàng & Thanh toán", "tester": "Nguyễn Văn A",
    "devtest": {"sheets": [
        {"name": "Web", "cases": [
            case("Đơn hàng", "Danh sách", "Danh sách đơn", "Main", "Mở danh sách", "Hiện bảng «Đơn hàng»"),
            case("Đơn hàng", "Danh sách", "Danh sách đơn", "Exception", "Danh sách rỗng", "Hiện «Chưa có đơn»"),
            case("Đơn hàng", "Chi tiết", "Chi tiết đơn", "Main", "Mở chi tiết", "Hiện mã đơn", "Chi tiết"),
            case("Thanh toán", "Thanh toán", "Form thanh toán", "Main", "Thanh toán thẻ", "Báo \"Thành công\""),
            case("Thanh toán", "Thanh toán", "Form thanh toán", "Sub", "Bấm Huỷ", "Quay lại danh sách"),
        ]},
        {"name": "APP", "cases": [case("Đơn hàng", "Danh sách", "Danh sách", "Main", "Kéo làm mới", "Tải lại")]},
    ]},
    "smoke": {"sections": [
        {"id": "2.2.4.", "title": "Dashboard <tổng quan> & báo cáo", "cases": [
            {"id": "TC-01", "case": "Đăng nhập", "expected": "Vào dashboard", "note": "P0 - Chạy mọi lần"},
            {"id": "TC-02", "case": "Xem báo cáo", "expected": "Hiện biểu đồ", "note": "P1 - Chạy khi đổi báo cáo"}]},
    ]},
}


def read_zip(data_or_path):
    archive = zipfile.ZipFile(data_or_path)
    return {name: archive.read(name).decode("utf-8") for name in archive.namelist()}


def sheet_cells(xml):
    """{ref: (type, text/value, style)} của một worksheet."""
    root = ET.fromstring(xml)
    cells = {}
    for c in root.iter(f"{{{NS['m']}}}c"):
        text = "".join(t.text or "" for t in c.iter(f"{{{NS['m']}}}t"))
        value = c.find("m:v", NS)
        formula = c.find("m:f", NS)
        cells[c.get("r")] = (c.get("t"), formula.text if formula is not None else (text or (value.text if value is not None else "")),
                             c.get("s"))
    return cells


def merges(xml):
    return {m.get("ref") for m in ET.fromstring(xml).iter(f"{{{NS['m']}}}mergeCell")}


class BuildTest(unittest.TestCase):
    def setUp(self):
        self.spec = devtest.validate_spec(SPEC)
        self.parts = read_zip(io.BytesIO(devtest.build_workbook(self.spec, "Nguyễn Văn A")))

    def test_valid_zip_and_every_xml_part_parses(self):
        self.assertIn("[Content_Types].xml", self.parts)
        for name, text in self.parts.items():
            ET.fromstring(text.encode("utf-8"))   # ném lỗi nếu XML hỏng
        sheets = [n for n in self.parts if n.startswith("xl/worksheets/")]
        self.assertEqual(len(sheets), 3)   # Web, APP, Smoke test
        workbook = ET.fromstring(self.parts["xl/workbook.xml"])
        names = [s.get("name") for s in workbook.iter(f"{{{NS['m']}}}sheet")]
        self.assertEqual(names, ["Web", "APP", "Smoke test"])

    def test_headers_exact(self):
        cells = sheet_cells(self.parts["xl/worksheets/sheet1.xml"])
        row1 = [cells[f"{devtest.col_letter(i)}1"][1] for i in range(1, 13)]
        row2 = [cells[f"{devtest.col_letter(i)}2"][1] for i in range(1, 13)]
        self.assertEqual(row1, devtest.DEV_HEADER_1)
        self.assertEqual(row2, devtest.DEV_HEADER_2)
        self.assertEqual(row1[:5] + row1[7:11], ["Module", "Nhóm tính năng", "Màn hình / Tính năng", "Mô tả",
                                                  "Case cần xử lý", "Kết quả", "Người thực hiện",
                                                  "Người thực hiện Dev test chéo", "Trạng thái công việc"])
        self.assertEqual((row2[4:7], row2[10:]), (["Loại", "Trường hợp", "Kết quả mong đợi"],
                                                  ["Dev Done", "Test (MT dev-staging)"]))

    def test_merged_ranges_for_two_modules(self):
        xml = self.parts["xl/worksheets/sheet1.xml"]
        expected = {
            # tiêu đề
            "A1:A2", "B1:B2", "C1:C2", "D1:D2", "E1:G1", "H1:H2", "I1:I2", "J1:J2", "K1:L1",
            # Đơn hàng: hàng 3-5; nhóm Danh sách 3-4; chi tiết 5 đơn lẻ; hàng 6 trống; Thanh toán 7-8
            "A3:A5", "B3:B4", "C3:C4", "D3:D4", "A7:A8", "B7:B8", "C7:C8", "D7:D8",
        }
        self.assertEqual(merges(xml), expected)
        cells = sheet_cells(xml)
        self.assertEqual(cells["A3"][1], "Đơn hàng")
        self.assertEqual(cells["A7"][1], "Thanh toán")
        self.assertFalse(any(ref.endswith("6") and cells[ref][1] for ref in cells if re.fullmatch(r"[A-L]6", ref)))
        self.assertNotIn("A9", cells)   # không còn hàng sau hàng 8

    def test_blank_row_between_modules_and_row_values(self):
        cells = sheet_cells(self.parts["xl/worksheets/sheet1.xml"])
        self.assertEqual(cells["H3"][1], "Done")
        self.assertEqual(cells["I3"][1], "Nguyễn Văn A")
        self.assertEqual(cells["J3"][1], "")
        self.assertEqual(cells["L3"][1], "")
        self.assertEqual(cells["G7"][1], "Báo \"Thành công\"")
        self.assertNotIn("F6", cells)

    def test_boolean_dev_done_is_boolean_cell(self):
        cells = sheet_cells(self.parts["xl/worksheets/sheet1.xml"])
        for ref in ("K3", "K4", "K5", "K7", "K8"):
            self.assertEqual(cells[ref][:2], ("b", "1"), ref)
        self.assertNotIn("K6", cells)
        self.assertIn('<c r="K3" s="3" t="b"><v>1</v></c>', self.parts["xl/worksheets/sheet1.xml"])

    def test_header_frozen_and_widths(self):
        xml = self.parts["xl/worksheets/sheet1.xml"]
        self.assertIn('<pane ySplit="2"', xml)
        self.assertIn('state="frozen"', xml)
        self.assertEqual(len(re.findall(r"<col ", xml)), 12)

    def test_xml_special_characters_escaped(self):
        cells = sheet_cells(self.parts["xl/worksheets/sheet3.xml"])
        self.assertEqual(cells["B3"][1], "Dashboard <tổng quan> & báo cáo")
        title = self.spec["task"]
        self.assertIn("Quản lý đơn hàng &amp; Thanh toán", self.parts["docProps/core.xml"])
        self.assertEqual(ET.fromstring(self.parts["docProps/core.xml"].encode()).find(
            "{http://purl.org/dc/elements/1.1/}title").text, title)

    def test_smoke_layout_and_formulas(self):
        xml = self.parts["xl/worksheets/sheet3.xml"]
        cells = sheet_cells(xml)
        self.assertEqual(cells["A1"][1], "SMOKE TEST SAU DEPLOY")
        self.assertEqual([cells[f"{devtest.col_letter(i)}2"][1] for i in range(1, 10)], devtest.SMOKE_HEADER)
        self.assertEqual((cells["A3"][1], cells["B3"][1]), ("2.2.4.", "Dashboard <tổng quan> & báo cáo"))
        self.assertEqual(cells["A4"][1], "[TC-01]")
        self.assertEqual(cells["E4"][1], "Nguyễn Văn A")
        self.assertEqual(cells["G4"][1], "P0 - Chạy mọi lần")
        self.assertEqual(cells["D4"][1], "")
        self.assertEqual(cells["H4"][1], "")
        self.assertIn("A1:G1", merges(xml))
        self.assertIn("B3:I3", merges(xml))
        # khối tổng hợp: hàng 5 là case cuối, 6 trống, 7 tiêu đề, 8-11 trạng thái, 12 tổng
        self.assertEqual((cells["A7"][1], cells["B7"][1]), ("Kết quả", "Round 1"))  # cột A / B như mẫu
        self.assertEqual([cells[f"A{r}"][1] for r in range(8, 13)], ["OK", "NOK", "PENDING", "N/A", "Tổng"])
        self.assertEqual(cells["B8"][1], 'COUNTIF($D$3:$D$5,"OK")')
        self.assertEqual(cells["B9"][1], 'COUNTIF($D$3:$D$5,"NOK")')
        self.assertEqual(cells["B10"][1], 'COUNTIF($D$3:$D$5,"PENDING")')
        self.assertEqual(cells["B11"][1], 'COUNTIF($D$3:$D$5,"N/A")')
        self.assertEqual(cells["B12"][1], "SUM(B8:B11)")
        self.assertIn("<f>COUNTIF(", xml)
        self.assertIn('fullCalcOnLoad="1"', self.parts["xl/workbook.xml"])

    def test_no_smoke_sheet_when_spec_has_none(self):
        spec = copy.deepcopy(SPEC)
        del spec["smoke"]
        parts = read_zip(io.BytesIO(devtest.build_workbook(devtest.validate_spec(spec), "x")))
        self.assertEqual(len([n for n in parts if n.startswith("xl/worksheets/")]), 2)

    def test_empty_group_and_description_still_build(self):
        spec = copy.deepcopy(SPEC)
        for entry in spec["devtest"]["sheets"][0]["cases"]:
            del entry["group"], entry["description"]
        parts = read_zip(io.BytesIO(devtest.build_workbook(devtest.validate_spec(spec), "x")))
        for text in parts.values():
            ET.fromstring(text.encode("utf-8"))


class ValidationTest(unittest.TestCase):
    def fails(self, change, *needles):
        spec = copy.deepcopy(SPEC)
        change(spec)
        with self.assertRaises(devtest.SpecError) as raised:
            devtest.validate_spec(spec)
        for needle in needles:
            self.assertIn(needle, str(raised.exception))

    def test_missing_fields_named(self):
        self.fails(lambda s: s.pop("task"), "spec.task")
        self.fails(lambda s: s.pop("devtest"), "devtest")
        self.fails(lambda s: s["devtest"]["sheets"][0].pop("name"), "devtest.sheets[0].name")
        self.fails(lambda s: s["devtest"]["sheets"][1]["cases"][0].pop("expected"),
                   "devtest.sheets[1].cases[0].expected", "thiếu")
        self.fails(lambda s: s["devtest"]["sheets"][0]["cases"][2].pop("screen"), "cases[2].screen")
        self.fails(lambda s: s["smoke"]["sections"][0]["cases"][1].pop("id"), "smoke.sections[0].cases[1].id")
        self.fails(lambda s: s["smoke"]["sections"][0].pop("title"), "smoke.sections[0].title")

    def test_bad_type_and_values(self):
        self.fails(lambda s: s["devtest"]["sheets"][0]["cases"][1].update(type="Critical"),
                   "cases[1].type", "Main, Sub, Exception")
        self.fails(lambda s: s["devtest"]["sheets"][0]["cases"][0].update(case="  "), "cases[0].case", "trống")
        self.fails(lambda s: s["devtest"]["sheets"][0]["cases"][0].update(case=5), "cases[0].case", "chuỗi")
        self.fails(lambda s: s["devtest"]["sheets"][0].update(cases=[]), "devtest.sheets[0].cases", "ít nhất 1")
        self.fails(lambda s: s["devtest"].update(sheets="Web"), "devtest.sheets")
        self.fails(lambda s: s["devtest"]["sheets"][0].update(name="A/B"), "devtest.sheets[0].name")
        self.fails(lambda s: s["devtest"]["sheets"][1].update(name="web"), "trùng")
        self.fails(lambda s: s["devtest"]["sheets"][1].update(name="Smoke test"), "Smoke test")

    def test_spec_not_object(self):
        with self.assertRaises(devtest.SpecError):
            devtest.validate_spec([])


class FilesTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.env = mock.patch.dict(os.environ, {"CTT_HOME": str(self.root / "home")})
        self.env.start()

    def tearDown(self):
        self.env.stop()
        self.temp.cleanup()

    def test_never_overwrites(self):
        out = self.root / "out"
        today = date(2026, 11, 26)
        paths = [devtest.generate(SPEC, str(out), cwd=self.root, today=today)[0] for _ in range(3)]
        self.assertEqual([p.name for p in paths], ["2026-11-26-quan-ly-don-hang-thanh-toan-devtest.xlsx",
                                                   "2026-11-26-quan-ly-don-hang-thanh-toan-devtest-2.xlsx",
                                                   "2026-11-26-quan-ly-don-hang-thanh-toan-devtest-3.xlsx"])
        self.assertEqual(len({p.read_bytes() for p in paths}), 1)

    def test_existing_file_is_kept(self):
        out = self.root / "out"
        out.mkdir()
        name = f"{date.today().isoformat()}-quan-ly-don-hang-thanh-toan-devtest.xlsx"
        (out / name).write_bytes(b"cu")
        path = devtest.generate(SPEC, str(out), cwd=self.root)[0]
        self.assertEqual((out / name).read_bytes(), b"cu")
        self.assertTrue(path.name.endswith("-2.xlsx"))

    def test_tester_order(self):
        policy = {"devtest": {"tester": "Từ policy"}}
        self.assertEqual(devtest.resolve_tester({"tester": "Từ spec"}, "Từ cờ", policy, self.root), "Từ spec")
        self.assertEqual(devtest.resolve_tester({}, "Từ cờ", policy, self.root), "Từ cờ")
        self.assertEqual(devtest.resolve_tester({}, None, policy, self.root), "Từ policy")
        with mock.patch.object(devtest, "_git", return_value="Từ git"):
            self.assertEqual(devtest.resolve_tester({}, None, {}, self.root), "Từ git")

    def test_out_dir_order(self):
        self.assertEqual(devtest.resolve_out_dir(None, {}, self.root).parts[-2:], ("docs", "devtest"))
        self.assertEqual(devtest.resolve_out_dir("cli", {"devtest": {"out_dir": "pol"}}, self.root).name, "cli")
        self.assertEqual(devtest.resolve_out_dir(None, {"devtest": {"out_dir": "pol"}}, self.root).name, "pol")
        absolute = str(self.root / "abs")
        self.assertEqual(devtest.resolve_out_dir(absolute, {}, self.root), Path(absolute))

    def test_default_policy_has_devtest_section(self):
        from ctt import config
        section = config.load_toml(config.DEFAULTS_DIR / "policy.toml")["devtest"]
        self.assertEqual(section, {"tester": "", "out_dir": ""})


class CliTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.env = mock.patch.dict(os.environ, {"CTT_HOME": str(self.root / "home")})
        self.env.start()

    def tearDown(self):
        self.env.stop()
        self.temp.cleanup()

    def run_cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        code = 0
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                main(list(argv))
            except SystemExit as exit_:
                code = exit_.code
        return code, out.getvalue(), err.getvalue()

    def spec_file(self, spec=SPEC):
        path = self.root / "spec.json"
        path.write_text(json.dumps(spec, ensure_ascii=False), encoding="utf-8")
        return str(path)

    def test_end_to_end(self):
        out = self.root / "docs-out"
        code, stdout, _ = self.run_cli("devtest", "--spec", self.spec_file(), "--out", str(out), "--cwd", str(self.root))
        self.assertEqual(code, 0)
        files = list(out.glob("*-devtest.xlsx"))
        self.assertEqual(len(files), 1)
        self.assertIn(str(files[0]), stdout)
        self.assertIn("Web: 5 case (Main 3, Sub 1, Exception 1)", stdout)
        self.assertIn("APP: 1 case", stdout)
        self.assertIn("Smoke test: 2 case trong 1 mục", stdout)
        self.assertIn("Nguyễn Văn A", stdout)
        for text in read_zip(files[0]).values():
            ET.fromstring(text.encode("utf-8"))

    def test_default_dir_and_tester_flag(self):
        spec = copy.deepcopy(SPEC)
        del spec["tester"]
        code, stdout, _ = self.run_cli("devtest", "--spec", self.spec_file(spec), "--tester", "Trần B",
                                       "--cwd", str(self.root))
        self.assertEqual(code, 0)
        files = list((self.root / "docs" / "devtest").glob("*.xlsx"))
        self.assertEqual(len(files), 1)
        cells = sheet_cells(read_zip(files[0])["xl/worksheets/sheet1.xml"])
        self.assertEqual(cells["I3"][1], "Trần B")

    def test_validation_error_exit_2_names_field(self):
        spec = copy.deepcopy(SPEC)
        spec["devtest"]["sheets"][0]["cases"][1]["type"] = "Khác"
        code, stdout, stderr = self.run_cli("devtest", "--spec", self.spec_file(spec), "--out", str(self.root / "o"))
        self.assertEqual(code, 2)
        self.assertIn("devtest.sheets[0].cases[1].type", stderr)
        self.assertFalse((self.root / "o").exists())

    def test_bad_json_and_missing_file_exit_2(self):
        bad = self.root / "bad.json"
        bad.write_text("{không phải json", encoding="utf-8")
        code, _, stderr = self.run_cli("devtest", "--spec", str(bad), "--out", str(self.root / "o"))
        self.assertEqual(code, 2)
        self.assertIn("JSON", stderr)
        code, _, stderr = self.run_cli("devtest", "--spec", str(self.root / "none.json"))
        self.assertEqual(code, 2)


if __name__ == "__main__":
    unittest.main()
