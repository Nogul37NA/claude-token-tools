import contextlib
import copy
import io
import json
import os
import tempfile
import unittest
import zipfile
from datetime import date
from pathlib import Path
from unittest import mock

from ctt import autotest, testcase
from ctt.cli import main

SPEC = {
    "project": {"name": "Demo Login", "code": "DEMO", "creator": "QA"},
    "platform": "mobile",
    "modules": [
        {"sheet": "01. Đăng nhập", "code": "Demo_Login", "requirement": "Đăng nhập bằng SĐT",
         "precondition": ["Tiền điều kiện", "Đã cài app", "https://staging.example.com"],
         "sections": [
             {"title": "I. Màn hình đăng nhập", "level": 1, "cases": []},
             {"title": "1. Giao diện", "level": 2, "cases": [
                 {"description": "Kiểm tra hiển thị màn đăng nhập", "procedure": ["Mở app", "2. Quan sát"],
                  "expected": ["2. Hiển thị ô SĐT", "2. Nút \"Đăng nhập\""], "priority": 1, "evidence": True}]},
             {"title": "2. Chức năng", "level": 2, "cases": [
                 {"description": "Kiểm tra đăng nhập sai OTP", "procedure": ["Nhập SĐT", "Nhập OTP sai", "Bấm Xác nhận"],
                  "expected": "3. Báo \"Mã OTP không đúng\"", "test_data": "OTP: 000000\nLeader: Bổ sung case hết hạn",
                  "dependence": "Có SĐT đã đăng ký", "priority": "2", "note": "ghi chú"}]}]},
        {"sheet": "02. Hồ sơ", "code": "Demo_Profile",
         "sections": [{"title": "I. Hồ sơ", "level": 1, "cases": [
             {"description": "Xem hồ sơ", "procedure": "1. Mở Hồ sơ", "expected": "1. Hiện tên"}]}]},
    ],
}


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)

    def build(self, spec=None, **kw):
        return testcase.generate(copy.deepcopy(spec or SPEC), out_dir=str(self.dir), policy={},
                                 today=date(2026, 11, 27), **kw)


class BuildTest(Base):
    def test_layout_ids_and_counts(self):
        path, stats = self.build()
        self.assertEqual(path.name, "TestReport_demo_login_2026-11-27.xlsx")
        self.assertEqual(stats["total"], 3)
        self.assertEqual(stats["evidence"], 1)
        sheets = {s.name: s for s in autotest.read_xlsx(path)}
        self.assertEqual(list(sheets), ["Test Report", "01. Đăng nhập", "02. Hồ sơ", "Evidence"])
        login = sheets["01. Đăng nhập"]
        self.assertEqual(login.raw(2, 2), "Demo_Login")
        self.assertEqual(login.raw(14, 1), "Demo_Login_1")          # giá trị ID ghi sẵn
        self.assertEqual(login.raw(16, 1), "Demo_Login_2")
        self.assertEqual(login.raw(14, 4), "1. Mở app\n2. Quan sát")  # đánh số lại, bỏ số cũ
        self.assertEqual(login.raw(14, 7), "1")                       # cột Priority
        self.assertEqual(login.raw(5, 5), "2")
        self.assertIn((14, 1), login.formula_cells)
        self.assertIn("Android", [login.raw(10, c) for c in range(1, 20)])
        self.assertEqual(sheets["02. Hồ sơ"].raw(13, 1), "Demo_Profile_1")
        self.assertEqual(sheets["Test Report"].raw(11, 3), "01. Đăng nhập (Demo_Login)")
        self.assertIn("[Demo_Login_1]", sheets["Evidence"].raw(2, 2))
        with zipfile.ZipFile(path) as archive:
            xml = archive.read("xl/worksheets/sheet2.xml").decode()
        self.assertIn('t="str"><f>IF(AND(F14="",F14=""),"",$B$2&amp;"_"&amp;ROW()-12-COUNTBLANK($F$13:F14))</f>'
                      "<v>Demo_Login_1</v>", xml)
        self.assertIn('<formula1>"Pass,Fail,Untest,N/A"</formula1>', xml)

    def test_autotest_reads_the_output(self):
        path, _ = self.build()
        data = autotest.parse(path)
        self.assertEqual(data["summary"]["total"], 3)                  # dòng Tiền điều kiện không phải case
        login = data["sheets"][0]
        self.assertEqual([c["id"] for c in login["cases"]], ["Demo_Login_1", "Demo_Login_2"])
        self.assertEqual(login["cases"][1]["group"], "2. Chức năng")
        self.assertEqual(login["cases"][0]["priority"], "P1")
        platforms = {tuple(c["platforms"]) for c in login["run_columns"] if c["kind"] == "result"}
        self.assertEqual(platforms, {("android",), ("ios",), ("android", "ios")})

    def test_web_and_custom_rounds(self):
        spec = copy.deepcopy(SPEC)
        spec["platform"] = "web"
        spec["modules"] = spec["modules"][1:]
        path, _ = self.build(spec)
        sheet = autotest.read_xlsx(path)[1]
        self.assertEqual([sheet.raw(10, c) for c in (7, 8)], ["Chrome", "Firefox"])
        self.assertEqual(sheet.raw(7, 14), "Curent Result")           # N như mẫu gốc
        spec["rounds"] = {"results1": ["Chrome", "Edge", "Safari"]}
        path, _ = self.build(spec)
        sheet = autotest.read_xlsx(path)[1]
        self.assertEqual([sheet.raw(10, c) for c in (7, 8, 9)], ["Chrome", "Edge", "Safari"])

    def test_validation_errors(self):
        cases = [
            ({"modules": []}, "project.name"),
            ({"project": {"name": "x"}, "modules": []}, "modules"),
            ({"project": {"name": "x"}, "platform": "tv", "modules": [{}]}, "platform"),
            ({"project": {"name": "x"}, "modules": [{"code": "có dấu", "sections": []}]}, r"modules\[0\]\.code"),
            ({"project": {"name": "x"}, "modules": [{"code": "A", "sheet": "a/b", "sections": []}]}, "sheet"),
            ({"project": {"name": "x"}, "modules": [{"code": "A", "sections": [{"title": "I", "level": 3}]}]}, "level"),
            ({"project": {"name": "x"}, "modules": [{"code": "A", "sections": [{"title": "I", "cases": [
                {"description": "d", "procedure": [], "expected": "e"}]}]}]}, "procedure"),
            ({"project": {"name": "x"}, "modules": [{"code": "A", "sections": [{"title": "I", "cases": [
                {"description": "d", "procedure": "p", "expected": "e", "priority": 5}]}]}]}, "priority"),
            ({"project": {"name": "x"}, "modules": [{"code": "A", "sections": [{"title": "I", "cases": []}]}]},
             "chưa có test case"),
            ({"project": {"name": "x"}, "modules": [
                {"code": "A", "sections": [{"title": "I", "cases": [{"description": "d", "procedure": "p",
                                                                      "expected": "e"}]}]},
                {"code": "A", "sheet": "B", "sections": []}]}, "trùng"),
        ]
        for spec, pattern in cases:
            with self.subTest(pattern=pattern), self.assertRaisesRegex(testcase.SpecError, pattern):
                testcase.validate_spec(spec)

    def test_never_overwrites(self):
        first, _ = self.build()
        second, _ = self.build()
        self.assertNotEqual(first, second)
        self.assertTrue(second.name.endswith("-2.xlsx"))


class RoundTripTest(Base):
    def test_read_spec_keeps_review_comments(self):
        path, _ = self.build()
        spec = testcase.read_spec(path)
        self.assertEqual(spec["platform"], "mobile")
        self.assertEqual(spec["project"]["name"], "Demo Login")
        login = spec["modules"][0]
        self.assertEqual((login["sheet"], login["code"], login["requirement"]),
                         ("01. Đăng nhập", "Demo_Login", "Đăng nhập bằng SĐT"))
        self.assertEqual([(s["title"], s["level"]) for s in login["sections"]],
                         [("I. Màn hình đăng nhập", 1), ("1. Giao diện", 2), ("2. Chức năng", 2)])
        case = login["sections"][2]["cases"][0]
        self.assertEqual(case["procedure"], ["Nhập SĐT", "Nhập OTP sai", "Bấm Xác nhận"])
        self.assertEqual(case["test_data"], "OTP: 000000\nLeader: Bổ sung case hết hạn")
        self.assertEqual(case["dependence"], "Có SĐT đã đăng ký")
        self.assertEqual(case["priority"], "2")
        self.assertEqual(spec["filled_results"], 0)
        rebuilt, stats = self.build(spec)                              # dựng lại được nguyên trạng
        self.assertEqual(stats["total"], 3)
        self.assertEqual(autotest.read_xlsx(rebuilt)[1].raw(16, 5), "OTP: 000000\nLeader: Bổ sung case hết hạn")

    def test_filled_results_are_counted(self):
        path, _ = self.build()
        runs = [{"platform": "android", "results": {"Demo_Login_1": {"status": "pass"}}}]
        done = autotest.write_results(path, runs, 1, "QA", self.dir / "out", today=date(2026, 11, 28))
        self.assertEqual(testcase.read_spec(done["path"])["filled_results"], 1)


class CliTest(Base):
    def run_cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        code = 0
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                main(list(args))
            except SystemExit as stop:
                code = stop.code or 0
        return code, out.getvalue(), err.getvalue()

    def test_build_read_env(self):
        spec_file = self.dir / "spec.json"
        spec_file.write_text(json.dumps(SPEC, ensure_ascii=False), encoding="utf-8")
        with mock.patch.dict(os.environ, {"CTT_HOME": str(self.dir / "home")}):
            code, out, _ = self.run_cli("testcase-build", "--spec", str(spec_file), "--out", str(self.dir / "o"))
            self.assertEqual(code, 0, out)
            self.assertIn("Tổng 3 case", out)
            built = next((self.dir / "o").glob("*.xlsx"))
            code, out, _ = self.run_cli("testcase-read", "--file", str(built), "--out", str(self.dir / "r.json"))
            self.assertEqual(code, 0)
            self.assertIn("2 module, 3 case", out)
            code, out, err = self.run_cli("testcase-env")
            self.assertEqual(json.loads(out)["environments"], {})
            self.assertIn("chưa khai", err)
            home = self.dir / "home"
            home.mkdir(exist_ok=True)
            (home / "policy.toml").write_text('[testcase.environments.admin]\nurl = "https://x.test/admin"\n'
                                              'account = "admin@x.test/<mật khẩu>"\n', encoding="utf-8")
            code, out, _ = self.run_cli("testcase-env")
            self.assertEqual(json.loads(out)["environments"]["admin"]["url"], "https://x.test/admin")

    def test_bad_spec_exit_2(self):
        bad = self.dir / "bad.json"
        bad.write_text('{"project": {"name": "x"}, "modules": []}', encoding="utf-8")
        code, _, err = self.run_cli("testcase-build", "--spec", str(bad), "--out", str(self.dir))
        self.assertEqual(code, 2)
        self.assertIn("modules", err)


if __name__ == "__main__":
    unittest.main()
