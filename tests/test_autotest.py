import contextlib
import io
import json
import tempfile
import unittest
import zipfile
from datetime import date
from pathlib import Path

from ctt import autotest, devtest
from ctt.cli import main

CT = ('<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
      '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
      '<Default Extension="xml" ContentType="application/xml"/>'
      '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
      '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
      '<Override PartName="/xl/worksheets/sheet2.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
      '<Override PartName="/xl/sharedStrings.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sharedStrings+xml"/>'
      '</Types>')
MAIN = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
WORKBOOK = (f'<?xml version="1.0" encoding="UTF-8"?><workbook {MAIN} '
            'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets>'
            '<sheet name="Report" sheetId="1" r:id="rId1"/><sheet name="01. Onboarding" sheetId="2" r:id="rId2"/>'
            '</sheets><calcPr/></workbook>')
WB_RELS = ('<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
           '<Relationship Id="rId1" Type="x" Target="worksheets/sheet1.xml"/>'
           '<Relationship Id="rId2" Type="x" Target="/xl/worksheets/sheet2.xml"/>'
           '<Relationship Id="rId3" Type="x" Target="sharedStrings.xml"/></Relationships>')
SHARED = ["ID", "Test Case Description", "Test Case Procedure", "Expected Output", "Round 1", "Mobile App", "Result",
          "Tester", "Date", "Android", "iOS", "Curent Result", "Note", "I. Màn hình Chào mừng", "Mở app lần đầu",
          "1. Mở ứng dụng", "Hiện «Chào mừng»", "Chạm Tiếp tục", "1. Chạm \"Tiếp tục\"", "Sang WEL-02",
          "So sánh giữa 2 thiết bị", "Mở trên 2 thiết bị", "Giống nhau", "Nhập OTP", "1. Nhập OTP 123456", "Vào trang chủ",
          "Report", "Lan"]


def s(text):
    return SHARED.index(text)


def cell_s(ref, text, style=1):
    return f'<c r="{ref}" s="{style}" t="s"><v>{s(text)}</v></c>'


def formula_id(ref, value):
    return f'<c r="{ref}" t="str"><f>$B$2&amp;"_"&amp;ROW()</f><v>{value}</v></c>'


SHEET2 = (f'<?xml version="1.0" encoding="UTF-8"?><worksheet {MAIN}><sheetData>'
          '<row r="1">' + cell_s("A1", "ID") + cell_s("B1", "Test Case Description") + cell_s("C1", "Test Case Procedure")
          + cell_s("D1", "Expected Output") + cell_s("E1", "Round 1") + cell_s("H1", "Curent Result") + cell_s("I1", "Note")
          + '</row><row r="2">' + cell_s("E2", "Mobile App") + '</row>'
          '<row r="3">' + cell_s("E3", "Result") + cell_s("G3", "Tester") + '<c r="H3" s="1"/></row>'
          '<row r="4">' + cell_s("E4", "Android") + cell_s("F4", "iOS") + '</row>'
          '<row r="5">' + cell_s("B5", "I. Màn hình Chào mừng") + '</row>'
          '<row r="6">' + formula_id("A6", "Onb_1") + cell_s("B6", "Mở app lần đầu") + cell_s("C6", "1. Mở ứng dụng")
          + cell_s("D6", "Hiện «Chào mừng»") + '<c r="E6" s="7"/><c r="H6" s="7"><f>IF(E6="","",E6)</f><v></v></c></row>'
          '<row r="7">' + formula_id("A7", "Onb_2") + cell_s("B7", "Chạm Tiếp tục") + cell_s("C7", "1. Chạm \"Tiếp tục\"")
          + cell_s("D7", "Sang WEL-02") + cell_s("G7", "Lan") + '</row>'
          '<row r="8">' + formula_id("A8", "Onb_3") + cell_s("B8", "So sánh giữa 2 thiết bị")
          + cell_s("C8", "Mở trên 2 thiết bị") + cell_s("D8", "Giống nhau") + '</row>'
          '<row r="9">' + formula_id("A9", "Onb_4") + cell_s("B9", "Nhập OTP") + cell_s("C9", "1. Nhập OTP 123456")
          + cell_s("D9", "Vào trang chủ") + '</row>'
          '</sheetData><mergeCells count="6"><mergeCell ref="A1:A4"/><mergeCell ref="B1:B4"/><mergeCell ref="C1:C4"/>'
          '<mergeCell ref="D1:D4"/><mergeCell ref="E1:G1"/><mergeCell ref="E2:G2"/></mergeCells>'
          '<dataValidations count="1"><dataValidation type="list" allowBlank="1" sqref="E6:F20">'
          '<formula1>"Pass,Fail,Untest,N/A"</formula1></dataValidation></dataValidations></worksheet>')
SHEET1 = (f'<?xml version="1.0" encoding="UTF-8"?><worksheet {MAIN}><sheetData><row r="1">'
          + cell_s("A1", "Report") + '<c r="B1"><f>COUNTIF(\'01. Onboarding\'!H6:H9,"Pass")</f><v>0</v></c>'
          '</row></sheetData></worksheet>')


def shared_xml():
    items = "".join(f'<si><t>{autotest.escape(t)}</t></si>' for t in SHARED)
    return f'<?xml version="1.0" encoding="UTF-8"?><sst {MAIN} count="{len(SHARED)}">{items}</sst>'


def make_xlsx(path):
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("[Content_Types].xml", CT)
        archive.writestr("xl/workbook.xml", WORKBOOK)
        archive.writestr("xl/_rels/workbook.xml.rels", WB_RELS)
        archive.writestr("xl/sharedStrings.xml", shared_xml())
        archive.writestr("xl/worksheets/sheet1.xml", SHEET1)
        archive.writestr("xl/worksheets/sheet2.xml", SHEET2)
        archive.writestr("xl/calcChain.xml", "<calcChain/>")
    return path


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.file = make_xlsx(self.dir / "cases.xlsx")

    def tearDown(self):
        self.tmp.cleanup()


class ParseTest(Base):
    def test_multi_level_header_and_cases(self):
        data = autotest.parse(self.file)
        self.assertEqual(data["skipped_sheets"], ["Report"])
        table = data["sheets"][0]
        self.assertEqual(table["header_rows"], [1, 4])
        self.assertEqual(table["columns"]["id"], "A")
        self.assertEqual(table["columns"]["expected"], "D")
        self.assertEqual(table["columns"]["current"], "H")
        runs = {(c["letter"], c["kind"]): c for c in table["run_columns"]}
        self.assertEqual(runs[("E", "result")]["platforms"], ["android"])
        self.assertEqual(runs[("F", "result")]["platforms"], ["ios"])
        self.assertEqual(runs[("E", "result")]["allowed"], ["Pass", "Fail", "Untest", "N/A"])
        self.assertIn(("G", "tester"), runs)
        self.assertEqual(table["platform"], "mobile")
        cases = {c["id"]: c for c in table["cases"]}
        self.assertEqual(list(cases), ["Onb_1", "Onb_2", "Onb_3", "Onb_4"])
        self.assertEqual(cases["Onb_1"]["section"], "I. Màn hình Chào mừng")
        self.assertEqual(cases["Onb_1"]["row"], 6)
        self.assertEqual(cases["Onb_3"]["automation"], "manual")
        self.assertEqual(cases["Onb_4"]["automation"], "needs_data")
        self.assertEqual(cases["Onb_2"]["automation"], "auto")

    def test_devtest_output_is_readable(self):
        spec = {"project": "Demo", "task": "Đơn hàng", "tester": "A", "devtest": {"sheets": [{"name": "Web", "cases": [
            {"module": "Đơn", "group": "DS", "screen": "Danh sách", "description": "x", "type": "Main",
             "case": "Mở danh sách", "expected": "Hiện bảng"},
            {"module": "Đơn", "group": "DS", "screen": "Danh sách", "description": "x", "type": "Exception",
             "case": "Rỗng", "expected": "Hiện «Chưa có đơn»"}]}]},
            "smoke": {"sections": [{"id": "1.", "title": "Đăng nhập", "cases": [
                {"id": "TC-01", "case": "Đăng nhập", "expected": "Vào dashboard", "note": "P0 - luôn chạy"}]}]}}
        path, _, _ = devtest.generate(spec, str(self.dir), cwd=self.dir, policy={}, today=date(2026, 1, 2))
        data = autotest.parse(path)
        tables = {t["name"]: t for t in data["sheets"]}
        web = tables["Web"]["cases"]
        self.assertEqual(len(web), 2)
        self.assertEqual(web[0]["module"], "Đơn")
        self.assertTrue(web[0]["id"].startswith("web-r"))
        smoke = tables["Smoke test"]
        self.assertEqual(smoke["cases"][0]["priority"], "P0")
        self.assertTrue(any(c["kind"] == "result" and c["round"] == 1 for c in smoke["run_columns"]))

    def test_csv_and_markdown(self):
        csv_file = self.dir / "c.csv"
        csv_file.write_text("Mã TC;Mô tả;Các bước;Kết quả mong đợi\nTC1;Login;Nhập;Vào trang chủ\n", encoding="utf-8")
        self.assertEqual(autotest.parse(csv_file)["sheets"][0]["cases"][0]["id"], "TC1")
        md = self.dir / "c.md"
        md.write_text("# API\n\n| ID | Title | Steps | Expected |\n|---|---|---|---|\n"
                      "| A1 | Lấy đơn | GET /orders | status code 200 |\n", encoding="utf-8")
        table = autotest.parse(md)["sheets"][0]
        self.assertEqual(table["name"], "API")
        self.assertEqual(table["platform"], "api")

    def test_errors(self):
        with self.assertRaises(autotest.AutotestError):
            autotest.parse(self.dir / "missing.xlsx")
        bad = self.dir / "x.xlsx"
        bad.write_text("không phải zip", encoding="utf-8")
        with self.assertRaises(autotest.AutotestError):
            autotest.parse(bad)
        empty = self.dir / "e.csv"
        empty.write_text("a,b\n1,2\n", encoding="utf-8")
        with self.assertRaisesRegex(autotest.AutotestError, "không tìm thấy bảng"):
            autotest.parse(empty)

    def test_classify_not_logged_in(self):
        info = autotest.classify({"precondition": "Chưa đăng nhập", "steps": "Chạm Bỏ qua", "expected": "Sang đăng nhập"})
        self.assertFalse(info["login"])
        self.assertEqual(info["automation"], "auto")
        self.assertTrue(autotest.classify({"precondition": "Đã đăng nhập tài khoản CTV"})["login"])


class CollectAndResultTest(Base):
    def junit(self, body):
        path = self.dir / "junit.xml"
        path.write_text(f"<testsuites><testsuite>{body}</testsuite></testsuites>", encoding="utf-8")
        return path

    def test_collect_matches_ids_and_fail_wins(self):
        cases = autotest.parse(self.file)
        report = self.junit('<testcase name="mở [Onb_1]"/><testcase name="mở lại [Onb_1]"><failure message="boom"/>'
                            '</testcase><testcase name="@Onb_2 tiếp"><skipped/></testcase><testcase name="khác"/>')
        data = autotest.collect(cases, [report], "android")
        results = data["runs"][0]["results"]
        self.assertEqual(results["Onb_1"], {"status": "fail", "message": "boom"})
        self.assertEqual(results["Onb_2"]["status"], "skip")
        self.assertEqual(data["unmatched"], ["khác"])

    def test_write_results_to_copy(self):
        before = self.file.read_bytes()
        runs = [{"platform": "android", "results": {"Onb_1": {"status": "pass"},
                                                    "Onb_2": {"status": "fail", "message": "Không thấy nút"}}},
                {"platform": "ios", "results": {"Onb_1": {"status": "fail", "message": "lệch"}, "Ghost": {"status": "pass"}}}]
        report = autotest.write_results(self.file, runs, 1, "QA Bot", self.dir / "out", today=date(2026, 3, 4))
        self.assertEqual(self.file.read_bytes(), before)
        out = Path(report["path"])
        self.assertEqual(out.name, "cases-ket-qua-vong-1-2026-03-04.xlsx")
        self.assertEqual(report["unknown_ids"], ["Ghost"])
        self.assertEqual(report["formula_cells"], 1)          # H6 giữ công thức
        sheet = {c: v for c, v in autotest.read_xlsx(out)[1].cells.items()}
        self.assertEqual(sheet[(6, 5)], "Pass")               # E6 Android
        self.assertEqual(sheet[(6, 6)], "Fail")               # F6 iOS
        self.assertEqual(sheet[(6, 7)], "QA Bot")             # G6 tester (ô mới, chèn đúng thứ tự)
        self.assertEqual(sheet[(7, 5)], "Fail")
        self.assertEqual(sheet[(7, 7)], "Lan")                # tester sẵn có không bị ghi đè
        self.assertEqual(sheet[(7, 9)], "Auto: android: Không thấy nút")
        self.assertNotIn((8, 5), sheet)
        with zipfile.ZipFile(out) as archive:
            self.assertIn('fullCalcOnLoad="1"', archive.read("xl/workbook.xml").decode())
            xml = archive.read("xl/worksheets/sheet2.xml").decode()
        self.assertIn('<f>IF(E6="","",E6)</f>', xml)
        row6 = xml[xml.index('<row r="6"'):xml.index("</row>", xml.index('<row r="6"'))]
        refs = [r for r in __import__("re").findall(r'<c r="([A-Z]+)6"', row6)]
        self.assertEqual(refs, sorted(refs, key=autotest.col_number))
        again = autotest.write_results(self.file, runs, 1, "QA Bot", self.dir / "out", today=date(2026, 3, 4))
        self.assertTrue(again["path"].endswith("-2.xlsx"))

    def test_value_mapping_and_validation(self):
        self.assertEqual(autotest.display_value("pass", ["OK", "NOK", "PENDING"]), "OK")
        self.assertEqual(autotest.display_value("fail", ["OK", "NOK"]), "NOK")
        self.assertEqual(autotest.display_value("skip", []), "Untested")
        bad = self.dir / "r.json"
        bad.write_text(json.dumps({"runs": [{"platform": "android", "results": {"A": {"status": "ok"}}}]}), "utf-8")
        with self.assertRaisesRegex(autotest.AutotestError, "status"):
            autotest.load_results([bad])
        with self.assertRaises(autotest.AutotestError):
            autotest.write_results(self.file, [{"platform": "web", "results": {"Nope": {"status": "pass"}}}])


class PreflightTest(Base):
    def test_checks_and_request(self):
        repo = self.dir / "repo"
        repo.mkdir()
        (repo / "playwright.config.ts").write_text("export default {}", encoding="utf-8")
        (repo / ".env").write_text("BASE_URL=https://staging.example.com\nADMIN_USERNAME=admin\n", encoding="utf-8")
        (repo / ".env.local.example").write_text("ADMIN_PASSWORD=\n", encoding="utf-8")
        cases = autotest.parse(self.file)
        tools = {name: False for name in autotest.TOOLS}
        tools.update(node=True, java=True)
        report = autotest.preflight(cases, repo, tools=tools, devices=[])
        checks = {c["item"]: c for c in report["checks"]}
        self.assertEqual(report["frameworks"], ["playwright"])
        self.assertIn("https://staging.example.com", checks["URL môi trường test"]["detail"])
        self.assertEqual(checks["Tài khoản test"]["state"], "missing")
        self.assertEqual(checks["File build app"]["state"], "missing")
        self.assertEqual(checks["Khung test mobile trong repo"]["state"], "missing")
        self.assertIn("OTP", checks)
        self.assertFalse(report["ready"])
        self.assertIn("File build app", report["request"])
        (repo / "app-staging.apk").write_bytes(b"x")
        (repo / ".env.local").write_text("ADMIN_PASSWORD=bimat123\n", encoding="utf-8")
        report = autotest.preflight(cases, repo, tools=tools, devices=["emulator-5554"])
        text = autotest.preflight_text(report)
        self.assertNotIn("bimat123", text)
        self.assertIn("app-staging.apk", text)


class FixesTest(unittest.TestCase):
    def test_short_keywords_match_whole_words(self):
        info = autotest.classify({"title": "Kiểm tra màn hình Trung tâm hỗ trợ", "steps": "Chạm Hỗ trợ",
                                  "expected": "Hiện trang Trung tâm hỗ trợ"})
        self.assertEqual(info["automation"], "auto")
        self.assertEqual(autotest.classify({"steps": "Bật rung khi có thông báo"})["automation"], "manual")
        self.assertEqual(autotest.classify({"steps": "Nhập mã OTP"})["reasons"], ["otp"])

    def test_untested_preferred_over_na(self):
        self.assertEqual(autotest.display_value("skip", ["Pass", "Fail", "N/A", "Untest"]), "Untest")
        self.assertEqual(autotest.display_value("skip", ["OK", "NOK", "N/A"]), "N/A")

    def test_numeric_ids_need_brackets(self):
        known = {"1", "2", "TC-01", "Login_05"}
        self.assertIsNone(autotest.match_id("Test 1 bước 2", known))
        self.assertEqual(autotest.match_id("Mở trang [2]", known), "2")
        self.assertEqual(autotest.match_id("@1 smoke", known), "1")
        self.assertEqual(autotest.match_id("TC-01 đăng nhập", known), "TC-01")
        self.assertEqual(autotest.match_id("Login_05.yaml", known), "Login_05")

    def test_automation_role(self):
        from ctt import config, permissions
        role = permissions.load_permissions()["roles"]["automation"]
        self.assertIn("**/page-objects/**", role["write"])
        self.assertIn("**/.maestro/**", role["write"])
        self.assertIn("maestro", role["bash"])
        self.assertIn("**/.env*", role["ask_write"])
        self.assertEqual(role["outside"], "deny")
        policy = config.load_layered("policy.toml")
        self.assertEqual(policy["agent_role"]["automation"], "automation")
        self.assertIn("automation", policy["roles"])
        agent = Path(__file__).resolve().parent.parent / "agents" / "automation.md"
        self.assertIn("name: automation", agent.read_text(encoding="utf-8"))


def table(header, rows, validations=()):
    """Sheet tối giản từ danh sách hàng — để thử nhận diện cột."""
    cells = {(r, c): v for r, row in enumerate([header, *rows], 1) for c, v in enumerate(row, 1) if v}
    return autotest.Sheet("S", cells, validations=validations)


class SafeWriteTest(Base):
    """0.31.3: giữ ô kết quả đã điền, chọn đúng cột Pass / Fail, che token trong URL, cột gộp, cột theo trình duyệt."""

    def test_filled_result_cells_are_kept_unless_forced(self):
        first = autotest.write_results(self.file, [{"platform": "android", "results": {"Onb_1": {"status": "pass"}}}],
                                       1, "QA A", self.dir / "o1", today=date(2026, 3, 4))
        runs = [{"platform": "android", "results": {"Onb_1": {"status": "fail"}, "Onb_2": {"status": "pass"}}}]
        second = autotest.write_results(first["path"], runs, 1, "QA B", self.dir / "o2", today=date(2026, 3, 5))
        cells = autotest.read_xlsx(second["path"])[1].cells
        self.assertEqual(cells[(6, 5)], "Pass")                   # QC / lượt trước đã điền → giữ
        self.assertEqual(cells[(6, 7)], "QA A")                   # không đổi người thực hiện của case được giữ
        self.assertEqual(cells[(7, 5)], "Pass")                   # ô trống → ghi
        self.assertEqual(second["kept"], ["01. Onboarding!E6"])
        forced = autotest.write_results(first["path"], runs, 1, "QA B", self.dir / "o3", today=date(2026, 3, 5),
                                        force=True)
        self.assertEqual(autotest.read_xlsx(forced["path"])[1].cells[(6, 5)], "Fail")
        self.assertEqual(forced["kept"], [])
        only_kept = [{"platform": "android", "results": {"Onb_1": {"status": "fail"}}}]
        with self.assertRaisesRegex(autotest.AutotestError, "--force"):
            autotest.write_results(first["path"], only_kept, 1, "QA B", self.dir / "o4")

    def test_actual_result_column_is_not_a_result_column(self):
        sheet = table(["ID", "Mô tả", "Các bước", "Kết quả mong đợi", "Kết quả thực tế", "Kết quả"],
                      [["TC_1", "Đăng nhập", "Nhập", "Vào trang chủ", "", ""]])
        data = autotest.read_cases(sheet)
        self.assertEqual(data["columns"]["actual"], "E")
        self.assertEqual([c["letter"] for c in data["run_columns"] if c["kind"] == "result"], ["F"])

    def test_status_list_picks_the_result_column(self):
        header = ["ID", "Title", "Steps", "Expected", "Result", "Status"]
        rows = [["TC_1", "Login", "Type", "Home", "", ""]]
        plain_sheet = autotest.read_cases(table(header, rows))
        self.assertEqual(len([c for c in plain_sheet["run_columns"] if c["kind"] == "result"]), 2)
        listed = autotest.read_cases(table(header, rows, validations=[(2, 6, 50, 6, ["Pass", "Fail", "N/A"])]))
        self.assertEqual([c["letter"] for c in listed["run_columns"] if c["kind"] == "result"], ["F"])
        other = autotest.read_cases(table(header, rows, validations=[(2, 5, 50, 5, ["High", "Low"])]))
        self.assertEqual(len([c for c in other["run_columns"] if c["kind"] == "result"]), 2)   # không phải Pass / Fail

    def test_browser_column_without_result_label(self):
        # Mẫu thật: "Result" ở E2 không gộp sang F → cột F chỉ có "Round 1" phía trên và "Firefox" phía dưới.
        cells = {(1, 1): "ID", (1, 2): "Description", (1, 3): "Steps", (1, 4): "Expected", (1, 5): "Round 1",
                 (2, 5): "Result", (3, 5): "Chrome(Ver 87 )", (3, 6): "Firefox(Ver 84)",
                 (4, 1): "TC_1", (4, 2): "Login", (4, 3): "Type", (4, 4): "Home"}
        merges = [(1, c, 3, c) for c in (1, 2, 3, 4)] + [(1, 5, 1, 6)]
        data = autotest.read_cases(autotest.Sheet("S", cells, merges))
        self.assertEqual([(c["letter"], c["round"]) for c in data["run_columns"] if c["kind"] == "result"],
                         [("E", 1), ("F", 1)])

    def test_urls_are_printed_without_secrets(self):
        self.assertEqual(autotest.safe_url("https://user:matkhau@api.example.com:8443/v1?token=abc#x"),
                         "https://api.example.com:8443/v1")
        self.assertEqual(autotest.safe_url("https://staging.example.com/hook?key=abc"), "https://staging.example.com/hook")
        self.assertEqual(autotest.safe_url("staging.example.com"), "staging.example.com")
        repo = self.dir / "repo"
        repo.mkdir()
        (repo / ".env").write_text("WEBHOOK_URL=https://bot:s3cr3t@hooks.example.com/x?token=tok123\n", encoding="utf-8")
        tools = {name: False for name in autotest.TOOLS}
        text = autotest.preflight_text(autotest.preflight(autotest.parse(self.file), repo, tools=tools, devices=[]))
        self.assertIn("https://hooks.example.com/x", text)
        for secret in ("tok123", "s3cr3t", "bot:"):
            self.assertNotIn(secret, text)

    def build(self, platform):
        from ctt import testcase
        spec = {"project": {"name": "Demo"}, "platform": platform, "modules": [{"code": "Demo", "sections": [
            {"title": "I. Mục", "level": 1, "cases": [
                {"description": "A", "procedure": "Mở", "expected": "1. Hiện"},
                {"description": "B", "procedure": "Bấm", "expected": "1. Sang trang"}]}]}]}
        path, _ = testcase.generate(spec, out_dir=str(self.dir / platform), policy={}, today=date(2026, 3, 4))
        return path

    def test_combined_column_run_on_one_platform_is_flagged(self):
        path = self.build("mobile")                                # vòng 2: một cột "Android / iOS"
        runs = [{"platform": "android", "results": {"Demo_1": {"status": "pass"}}}]
        report = autotest.write_results(path, runs, 2, "QA", self.dir / "o", today=date(2026, 3, 4))
        self.assertEqual(report["partial"], ["Demo_1"])
        sheet = autotest.read_xlsx(report["path"])[1]
        self.assertEqual(sheet.raw(13, 11), "Pass")               # K = Round 2 Android / iOS
        self.assertIn("chưa chạy ios", sheet.raw(13, 16))         # P = Note
        both = runs + [{"platform": "ios", "results": {"Demo_1": {"status": "pass"}}}]
        self.assertEqual(autotest.write_results(path, both, 2, "QA", self.dir / "o2")["partial"], [])
        self.assertEqual(autotest.write_results(path, runs, 1, "QA", self.dir / "o3")["partial"], [])  # cột riêng

    def test_results_go_to_the_matching_browser_column(self):
        path = self.build("web")                                   # vòng 1: G Chrome, H Firefox; vòng 2: K Chrome
        cases = autotest.parse(path)
        junit = self.dir / "j.xml"
        junit.write_text('<testsuite><testcase name="a [Demo_1]"/></testsuite>', encoding="utf-8")
        chrome = autotest.collect(cases, [junit], "web", "Chrome")["runs"][0]
        self.assertEqual(chrome["browser"], "chrome")
        firefox = {"platform": "web", "browser": "firefox", "results": {"Demo_1": {"status": "fail", "message": "lệch"}}}
        report = autotest.write_results(path, [chrome, firefox], 1, "QA", self.dir / "o", today=date(2026, 3, 4))
        sheet = autotest.read_xlsx(report["path"])[1]
        self.assertEqual((sheet.raw(13, 7), sheet.raw(13, 8)), ("Pass", "Fail"))
        self.assertIn("web/firefox: lệch", sheet.raw(13, 16))
        plain_run = [{"platform": "web", "results": {"Demo_2": {"status": "pass"}}}]   # không nêu trình duyệt → cả hai
        sheet = autotest.read_xlsx(autotest.write_results(path, plain_run, 1, "QA", self.dir / "o2")["path"])[1]
        self.assertEqual((sheet.raw(14, 7), sheet.raw(14, 8)), ("Pass", "Pass"))
        with self.assertRaisesRegex(autotest.AutotestError, "trình duyệt"):
            autotest.write_results(path, [firefox], 2, "QA", self.dir / "o3")       # vòng 2 không có cột Firefox
        bad = self.dir / "bad.json"
        bad.write_text(json.dumps({"runs": [{"platform": "web", "browser": 1, "results": {}}]}), "utf-8")
        with self.assertRaisesRegex(autotest.AutotestError, "browser"):
            autotest.load_results([bad])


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

    def test_parse_collect_result(self):
        cases = self.dir / "cases.json"
        code, out, _ = self.run_cli("autotest-parse", "--file", str(self.file), "--out", str(cases))
        self.assertEqual(code, 0)
        self.assertIn("Tổng 4 case", out)
        junit = self.dir / "j.xml"
        junit.write_text('<testsuite><testcase name="[Onb_1]"/></testsuite>', encoding="utf-8")
        res = self.dir / "r.json"
        code, out, _ = self.run_cli("autotest-collect", "--cases", str(cases), "--report", str(junit),
                                    "--platform", "android", "--out", str(res))
        self.assertEqual(code, 0)
        code, out, _ = self.run_cli("autotest-result", "--file", str(self.file), "--results", str(res),
                                    "--tester", "Bot", "--out", str(self.dir / "o"))
        self.assertEqual(code, 0, out)
        self.assertIn("Đã ghi kết quả vòng 1", out)

    def test_bad_file_exit_2(self):
        code, _, err = self.run_cli("autotest-parse", "--file", str(self.dir / "none.xlsx"))
        self.assertEqual(code, 2)
        self.assertIn("không thấy file", err)


if __name__ == "__main__":
    unittest.main()
