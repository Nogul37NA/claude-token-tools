import contextlib
import copy
import io
import json
import tempfile
import unittest
from pathlib import Path

from ctt import autotest, postman
from ctt.cli import main


def case(case_id, steps, expected, data="", title="Kiểm tra", section="I. API Đơn hàng", hints=("api",)):
    return {"id": case_id, "row": 1, "section": section, "group": "", "title": title, "steps": steps, "data": data,
            "expected": expected, "hints": list(hints)}


CASES = {"sheets": [{"name": "Testcase", "platform": "api", "cases": [
    case("A_1", "1. Endpoint: GET /orders?page=0\n2. Cung cấp header Authorization: Bearer <token>\n3. Click Send",
         '3. Trả về HTTP Code = 200\nEnvelope: {"code": "OK", "data": {"items": []}}'),
    case("A_2", "1. Endpoint: GET /orders\n2. Không gửi header Authorization\n3. Click Send", "3. Trả về HTTP Code = 401"),
    case("A_3", '1. Endpoint: POST {{service}}/orders.\n2. Cung cấp body: {"name": "Đơn \\"A\\"", "items": [{"id": 1}]}\n'
                "3. Click Send", "3. Trả về Code = 201"),
    case("A_4", "1. Endpoint: POST /orders\n2. Body thiếu name\n3. Click Send", "3. Báo lỗi", data='{"note": "x"}'),
    case("A_5", "1. Endpoint: PUT /orders/1\n2. Click Send", "3. Trả về HTTP Code = 200"),
    case("A_6", "1. Mở Postman\n2. Quan sát", "Hiển thị danh sách"),
    case("UI_1", "1. Mở trang\n2. Click nút", "Hiện bảng", hints=("web",)),
]}]}

SPEC = {"name": "Demo Order API", "variables": {"base_url": "", "token": ""}, "requests": [
    {"id": "A_1", "title": "Lấy danh sách", "method": "get", "url": "{{base_url}}/orders?page=0",
     "headers": {"Authorization": "Bearer {{token}}"}, "folder": "I. API Đơn hàng",
     "expect": {"status": 200, "json": {"code": "OK"}, "exists": ["data.items[0].id"], "max_ms": 3000}},
    {"id": "A_3", "title": "Tạo đơn \"A\"", "method": "POST", "url": "{{base_url}}/orders", "folder": "I. API Đơn hàng",
     "body": {"name": "Đơn A"}, "expect": {"status": [200, 201], "json_not": {"code": "ERR"}},
     "save": {"order_id": "data.id"}},
    {"id": "A_7", "method": "GET", "url": "{{base_url}}/orders/{{order_id}}",
     "expect": {"contains": ["Đơn A"]}},
]}


class DraftTest(unittest.TestCase):
    def test_draft_reads_endpoint_body_status(self):
        spec, skipped = postman.draft(CASES)
        by_id = {r["id"]: r for r in spec["requests"]}
        self.assertEqual(list(by_id), ["A_1", "A_2", "A_3", "A_4", "A_5"])
        self.assertEqual(skipped, ["A_6"])                               # case API không có METHOD + path; UI bỏ qua
        first = by_id["A_1"]
        self.assertEqual((first["method"], first["url"]), ("GET", "{{base_url}}/orders?page=0"))
        self.assertEqual(first["headers"], {"Authorization": "Bearer {{token}}"})
        self.assertEqual(first["expect"], {"status": 200, "json": {"code": "OK"}})
        self.assertEqual(first["folder"], "I. API Đơn hàng")
        self.assertNotIn("todo", first)
        self.assertNotIn("headers", by_id["A_2"])                        # "không gửi header" → không tự thêm
        self.assertIn("xác thực", by_id["A_2"]["todo"][0])
        self.assertEqual(by_id["A_3"]["url"], "{{service}}/orders")       # bỏ dấu chấm cuối, giữ biến sẵn có
        self.assertEqual(by_id["A_3"]["body"], {"name": 'Đơn "A"', "items": [{"id": 1}]})
        self.assertEqual(by_id["A_3"]["expect"]["status"], 201)
        self.assertEqual(by_id["A_4"]["body"], {"note": "x"})            # body lấy từ Test data
        self.assertIn("mã HTTP", by_id["A_4"]["todo"][0])
        self.assertIn("body JSON", by_id["A_5"]["todo"][0])
        self.assertEqual(set(spec["variables"]), {"base_url", "token", "service"})   # không kể biến trong ghi chú todo

    def test_first_json(self):
        self.assertEqual(postman.first_json('body: {"a": "}"} và {"b": 2}'), {"a": "}"})
        self.assertEqual(postman.first_json("mảng [1, 2] ở đây"), [1, 2])
        self.assertIsNone(postman.first_json("không có {gì cả"))
        self.assertIsNone(postman.first_json(""))


class BuildTest(unittest.TestCase):
    def test_collection_shape_and_scripts(self):
        collection, spec = postman.build(copy.deepcopy(SPEC))
        self.assertEqual(collection["info"]["schema"], postman.SCHEMA)
        folder, loose = collection["item"]
        self.assertEqual((folder["name"], len(folder["item"])), ("I. API Đơn hàng", 2))
        first = folder["item"][0]
        self.assertEqual(first["name"], "Lấy danh sách [A_1]")
        self.assertEqual(first["request"]["method"], "GET")
        script = "\n".join(first["event"][0]["script"]["exec"])
        for piece in ('pm.test("[A_1] HTTP 200"', "to.be.oneOf([200])", 'at(body, "code")).to.eql("OK")',
                      'at(body, "data.items[0].id")', "responseTime).to.be.below(3000)"):
            self.assertIn(piece, script)
        second = folder["item"][1]
        self.assertEqual(second["name"], 'Tạo đơn "A" [A_3]')
        self.assertEqual(json.loads(second["request"]["body"]["raw"]), {"name": "Đơn A"})
        self.assertIn({"key": "Content-Type", "value": "application/json"}, second["request"]["header"])
        script = "\n".join(second["event"][0]["script"]["exec"])
        self.assertIn("oneOf([200, 201])", script)
        self.assertIn('pm.collectionVariables.set("order_id", at(body, "data.id"))', script)
        self.assertIn("to.not.eql(\"ERR\")", script)
        self.assertEqual(loose["name"], "A_7 [A_7]")
        self.assertEqual(spec["variables"], {"base_url": "", "token": ""})   # order_id lấy từ response, không phải khai
        self.assertEqual(spec["saved"], ["order_id"])
        self.assertEqual({v["key"] for v in collection["variable"]}, {"base_url", "token"})
        self.assertNotIn("test-token", json.dumps(collection))
        command = postman.run_command("c.json", spec, "out.xml")
        for piece in ('--env-var "base_url=<base_url>"', '--env-var "token=<token>"', "-r cli,junit",
                      '--reporter-junit-export "out.xml"', "--no-report-events"):
            self.assertIn(piece, command)

    def test_names_match_back_to_case_ids(self):
        collection, _ = postman.build(copy.deepcopy(SPEC))
        names = [i["name"] for i in collection["item"][0]["item"]]
        self.assertEqual([autotest.match_id(n, {"A_1", "A_3"}) for n in names], ["A_1", "A_3"])

    def test_validation(self):
        def broken(change):
            spec = copy.deepcopy(SPEC)
            change(spec)
            return spec
        cases = [
            (lambda s: s["requests"][0]["headers"].update(Authorization="Bearer abc123"), "headers.Authorization"),
            (lambda s: s["variables"].update(token="abc"), "variables.token"),
            (lambda s: s["requests"][0].update(url="https://u:p@x.test/a"), "user:mật khẩu"),
            (lambda s: s["requests"][0].update(url="/orders"), r"requests\[0\]\.url"),
            (lambda s: s["requests"][0].update(method="FETCH"), "method"),
            (lambda s: s["requests"][0].update(expect={}), "ít nhất một kiểm tra"),
            (lambda s: s["requests"][0]["expect"].update(status=99), "status"),
            (lambda s: s["requests"][0]["expect"].update(json={"a b": 1}), "đường dẫn JSON"),
            (lambda s: s["requests"][0]["expect"].update(regex="x"), "expect.regex"),
            (lambda s: s["requests"][1].update(id="A_1"), "trùng mã case"),
            (lambda s: s["requests"][0].update(id="A 1"), "khoảng trắng"),
            (lambda s: s["requests"][0].update(todo=["chưa rà"]), "todo"),
            (lambda s: s.update(requests=[]), "requests"),
        ]
        for change, pattern in cases:
            with self.subTest(pattern=pattern), self.assertRaisesRegex(postman.PostmanError, pattern):
                postman.build(broken(change))


class CollectTest(unittest.TestCase):
    def test_postman_junit_uses_the_request_name(self):
        junit = ('<testsuites name="t"><testsuite name="I. API / Lấy danh sách [A_1]" tests="2">'
                 '<testcase name="[A_1] HTTP 200" classname="X"/><testcase name="code = OK" classname="X"/></testsuite>'
                 '<testsuite name="Tạo đơn [A_3]" tests="2"><testcase name="mã HTTP" classname="Y"/>'
                 '<testcase name="có data.id" classname="Y"><failure message="expected undefined to not equal undefined"/>'
                 "</testcase></testsuite></testsuites>")
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "j.xml"
            path.write_text(junit, encoding="utf-8")
            data = autotest.collect(CASES, [path], "api")
        results = data["runs"][0]["results"]
        self.assertEqual(results["A_1"]["status"], "pass")
        self.assertEqual(results["A_3"]["status"], "fail")                # một assertion trượt → case trượt
        self.assertEqual(data["unmatched"], [])


class CliTest(unittest.TestCase):
    def run_cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        code = 0
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                main(list(args))
            except SystemExit as stop:
                code = stop.code or 0
        return code, out.getvalue(), err.getvalue()

    def test_draft_then_build(self):
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            (folder / "cases.json").write_text(json.dumps(CASES, ensure_ascii=False), encoding="utf-8")
            code, out, _ = self.run_cli("autotest-postman-draft", "--cases", str(folder / "cases.json"),
                                        "--out", str(folder / "req.json"))
            self.assertEqual(code, 0)
            self.assertIn("5 request nháp", out)
            self.assertIn("A_6", out)
            code, _, err = self.run_cli("autotest-postman-build", "--requests", str(folder / "req.json"),
                                        "--out", str(folder / "o"))
            self.assertEqual(code, 2)                                     # còn todo chưa rà
            self.assertIn("todo", err)
            (folder / "ok.json").write_text(json.dumps(SPEC, ensure_ascii=False), encoding="utf-8")
            code, out, _ = self.run_cli("autotest-postman-build", "--requests", str(folder / "ok.json"),
                                        "--out", str(folder / "o"))
            self.assertEqual(code, 0, out)
            built = folder / "o" / "Demo-Order-API.postman_collection.json"
            self.assertEqual(len(json.loads(built.read_text(encoding="utf-8"))["item"]), 2)
            self.assertIn("postman collection run", out)
            self.assertIn("order_id", out)

    def test_no_api_cases(self):
        with tempfile.TemporaryDirectory() as folder:
            cases = {"sheets": [{"name": "S", "platform": "web", "cases": [CASES["sheets"][0]["cases"][-1]]}]}
            (Path(folder) / "c.json").write_text(json.dumps(cases, ensure_ascii=False), encoding="utf-8")
            code, _, err = self.run_cli("autotest-postman-draft", "--cases", str(Path(folder) / "c.json"),
                                        "--out", str(Path(folder) / "r.json"))
            self.assertEqual(code, 2)
            self.assertIn("Endpoint", err)


if __name__ == "__main__":
    unittest.main()
