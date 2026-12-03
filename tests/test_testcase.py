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


ROUND4 = {
    "template": "round4", "qa": ["QA1", "QA2"], "project": {"name": "Demo Doi soat"},
    "modules": [
        {"sheet": "3.1 Loại", "code": "OBJ", "requirement": "Quản lý loại", "environment": "staging",
         "links": {"docs": "https://docs.example.com", "account": "admin/<mật khẩu>"},
         "sections": [
             {"title": "Danh sách", "level": 1, "cases": [
                 {"description": "Kiểm tra giao diện", "procedure": ["Truy cập", "Chọn menu"], "expected": "2. Hiện bảng",
                  "priority": 2},
                 {"description": "Xuất CSV", "procedure": ["Bấm Xuất"], "expected": "1. Tải file", "priority": 1,
                  "test_data": "10 bản ghi", "dependence": "Có dữ liệu", "note": "ghi chú QA"}]},
             {"title": "Tạo mới", "level": 2, "cases": [
                 {"description": "Tạo loại mới", "procedure": "Nhập tên", "expected": "1. Lưu", "priority": "3"}]}]},
        {"sheet": "3.2 Đối tượng", "code": "PTY", "sections": [{"title": "Danh sách", "level": 1, "cases": [
            {"description": "Xem", "procedure": "Mở", "expected": "1. Hiện"}]}]},
    ],
}


class Round4Test(Base):
    def test_layout(self):
        path, stats = self.build(ROUND4)
        self.assertEqual(stats["template"], "round4")
        self.assertTrue(path.name.startswith("Test Report_demo_doi_soat"))
        sheets = {s.name: s for s in autotest.read_xlsx(path)}
        self.assertEqual(list(sheets), ["Summary", "3.1 Loại", "3.2 Đối tượng"])
        obj = sheets["3.1 Loại"]
        self.assertEqual([obj.raw(11, c) for c in (1, 2, 9, 13, 17)], ["ID", "TC Name", "Round 1", "Final Result",
                                                                     "Dev Note"])
        self.assertEqual(obj.raw(13, 1), "[1]")
        self.assertEqual(obj.raw(14, 3), "Có dữ liệu\nDữ liệu test: 10 bản ghi")
        self.assertEqual(obj.raw(14, 6), "High")
        self.assertEqual(obj.raw(16, 1), "[3]")                         # mục con ở hàng 15
        self.assertEqual(obj.raw(2, 7), "1")                            # đếm High
        self.assertEqual(obj.raw(8, 4), "admin/<mật khẩu>")
        self.assertEqual(obj.raw(13, 13), "-")
        self.assertEqual(sheets["Summary"].raw(17, 2), "1")             # tổng High
        with zipfile.ZipFile(path) as archive:
            xml = archive.read("xl/worksheets/sheet2.xml").decode()
        self.assertIn('<formula1>"QA1,QA2"</formula1>', xml)
        self.assertIn('<formula1>"Pass,Fail,ReOpen,Pending,N/A"</formula1>', xml)

    def test_autotest_round_trip(self):
        path, _ = self.build(ROUND4)
        data = autotest.parse(path)
        obj = data["sheets"][0]
        self.assertEqual([c["id"] for c in obj["cases"]], ["3-1-loai-1", "3-1-loai-2", "3-1-loai-3"])
        self.assertEqual(obj["cases"][0]["priority"], "P2")
        self.assertEqual([(c["letter"], c["round"]) for c in obj["run_columns"] if c["kind"] == "result"],
                         [("I", 1), ("J", 2), ("K", 3), ("L", 4)])
        self.assertEqual(data["sheets"][1]["cases"][0]["id"], "3-2-doi-tuong-1")   # "[1]" trùng → thêm tên sheet
        runs = [{"platform": "web", "results": {"3-1-loai-1": {"status": "pass"}, "3-2-doi-tuong-1": {"status": "fail"}}}]
        done = autotest.write_results(path, runs, 2, "QA1", self.dir / "out", today=date(2026, 11, 28))
        sheets = {s.name: s for s in autotest.read_xlsx(done["path"])}
        self.assertEqual(sheets["3.1 Loại"].raw(13, 10), "Pass")      # J = vòng 2
        self.assertEqual(sheets["3.1 Loại"].raw(13, 8), "QA1")        # cột QA chung mọi vòng
        self.assertEqual(sheets["3.2 Đối tượng"].raw(13, 10), "Fail")
        self.assertEqual(sheets["3.1 Loại"].raw(14, 10), "")           # không lan sang case khác
        spec = testcase.read_spec(path)
        self.assertEqual(spec["template"], "round4")
        self.assertEqual(spec["modules"][0]["sections"][0]["cases"][1]["priority"], "1")

    def test_validation(self):
        bad = copy.deepcopy(ROUND4)
        bad["template"] = "xyz"
        with self.assertRaisesRegex(testcase.SpecError, "template"):
            testcase.validate_spec(bad)
        bad = copy.deepcopy(ROUND4)
        bad["modules"][0]["links"] = {"password": "x"}
        with self.assertRaisesRegex(testcase.SpecError, "links.password"):
            testcase.validate_spec(bad)


class ProfileTest(Base):
    POLICY = {"testcase": {"template": "testreport", "platform": "web", "qa": [], "environments": {"chung": {"url": "c"}},
                           "profiles": {"web-app": {"template": "testreport", "platform": "api"},
                                        "agent-app": {"template": "round4", "qa": ["A"],
                                                      "environments": {"x": {"url": "u"}}},
                                        "hong": "không phải bảng"}}}

    def test_profile_selects_template_and_personal_values(self):
        self.assertEqual(testcase.profiles(self.POLICY), ["agent-app", "web-app"])
        conf = testcase.settings(self.POLICY, "Agent-App")                  # không phân biệt hoa thường
        self.assertEqual((conf["template"], conf["qa"], conf["platform"], conf["profile"]),
                         ("round4", ["A"], "web", "agent-app"))
        self.assertEqual(set(conf["environments"]), {"chung", "x"})          # gộp với cấu hình chung
        self.assertEqual(testcase.settings(self.POLICY, "web-app")["platform"], "api")
        self.assertEqual(testcase.settings(self.POLICY)["profile"], "")
        with self.assertRaisesRegex(testcase.SpecError, "agent-app, web-app"):
            testcase.settings(self.POLICY, "khac")

    def test_generate_with_profile(self):
        spec = copy.deepcopy(ROUND4)
        del spec["template"], spec["qa"]
        _, stats = testcase.generate(spec, out_dir=str(self.dir), policy=self.POLICY, profile="agent-app",
                                     today=date(2026, 1, 1))
        self.assertEqual(stats["template"], "round4")
        spec["profile"] = "web-app"                                            # profile ghi trong spec
        _, stats = testcase.generate(spec, out_dir=str(self.dir), policy=self.POLICY, today=date(2026, 1, 1))
        self.assertEqual(stats["template"], "testreport")

    def test_shipped_profiles(self):
        from ctt import config
        policy = config.load_toml(config.DEFAULTS_DIR / "policy.toml")
        self.assertEqual(testcase.settings(policy, "web-app")["template"], "testreport")
        agent = testcase.settings(policy, "agent-app")
        self.assertEqual((agent["template"], agent["platform"]), ("testreport", "mobile"))
        for name in testcase.profiles(policy):                               # plugin không mang tài khoản
            self.assertNotIn("environments", policy["testcase"]["profiles"][name])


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
            code, out, err = self.run_cli("testcase-env")
            self.assertEqual(json.loads(out)["environments"]["admin"]["url"], "https://x.test/admin")
            self.assertNotIn("ghi thẳng", err)  # <mật khẩu> là chỗ trống, không phải mật khẩu

    def test_accounts_by_environment_reference(self):
        # 0.36: mật khẩu trong policy là ${env:TÊN}; lệnh chỉ nói biến đã đặt hay chưa, giá trị không bao giờ được in
        home = self.dir / "home"
        home.mkdir(exist_ok=True)
        (home / "policy.toml").write_text(
            '[testcase.environments.admin]\nurl = "https://x.test/admin"\n'
            'account = "admin@x.test/${env:CTT_T_ADMIN_PW}"\n'
            '[testcase.environments.cu]\naccount = "qc@x.test/Abc@12345"\npassword = "hunter2"\n', encoding="utf-8")
        with mock.patch.dict(os.environ, {"CTT_HOME": str(home), "CTT_T_ADMIN_PW": "s3cret-value"}):
            code, out, err = self.run_cli("testcase-env")
            data = json.loads(out)
            self.assertEqual(data["env"], {"CTT_T_ADMIN_PW": "đã đặt"})
            self.assertEqual(data["environments"]["admin"]["account"], "admin@x.test/${env:CTT_T_ADMIN_PW}")
            self.assertNotIn("s3cret-value", out + err)
            self.assertIn("environments.cu.account: mật khẩu ghi thẳng", err)
            self.assertIn("environments.cu.password: mật khẩu ghi thẳng", err)
            self.assertNotIn("environments.admin", err)
            spec = copy.deepcopy(SPEC)
            spec["modules"][0]["sections"][1]["cases"][0]["test_data"] = "admin@x.test/${env:CTT_T_ADMIN_PW}"
            path = self.dir / "env.json"
            path.write_text(json.dumps(spec, ensure_ascii=False), encoding="utf-8")
            code, out, _ = self.run_cli("testcase-build", "--spec", str(path), "--out", str(self.dir / "a"))
            self.assertEqual((code, "File chứa giá trị thật" in out), (0, False))  # mặc định: giữ nguyên tham chiếu
            code, out, _ = self.run_cli("testcase-build", "--spec", str(path), "--out", str(self.dir / "b"), "--resolve-env")
            self.assertEqual((code, "File chứa giá trị thật" in out), (0, True))
        with mock.patch.dict(os.environ, {"CTT_HOME": str(home)}):
            os.environ.pop("CTT_T_ADMIN_PW", None)
            self.assertEqual(json.loads(self.run_cli("testcase-env")[1])["env"], {"CTT_T_ADMIN_PW": "CHƯA ĐẶT"})
            code, _, err = self.run_cli("testcase-build", "--spec", str(path), "--out", str(self.dir / "c"), "--resolve-env")
            self.assertEqual(code, 2)
            self.assertIn("chưa đặt biến môi trường: CTT_T_ADMIN_PW", err)
        self.assertEqual(testcase.resolve_env({"a": ["x ${env:K}"], "n": 1}, {"K": "v"}), {"a": ["x v"], "n": 1})
        self.assertEqual(testcase.env_report({"e": {"account": "a@b.c/<mật khẩu>", "url": "https://u/p"}}, {}),
                         {"refs": {}, "plain": []})

    def test_bad_spec_exit_2(self):
        bad = self.dir / "bad.json"
        bad.write_text('{"project": {"name": "x"}, "modules": []}', encoding="utf-8")
        code, _, err = self.run_cli("testcase-build", "--spec", str(bad), "--out", str(self.dir))
        self.assertEqual(code, 2)
        self.assertIn("modules", err)


if __name__ == "__main__":
    unittest.main()
