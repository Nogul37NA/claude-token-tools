"""Case API trong file test case → Postman collection chạy được bằng Postman CLI (cho /token-tools:autotest).

Hai bước, để phần đoán chữ tự do không lẫn vào phần dựng file:

- `draft(cases_data)`   đọc Procedure / Test data / Expected của từng case API (quy ước "Endpoint: <METHOD> <path>" …
                        "Trả về HTTP Code = 400") → bản nháp danh sách request, mỗi request kèm `todo` cho chỗ chưa
                        chắc. Model rà và sửa bản nháp này.
- `build(spec)`         danh sách request đã rà → collection v2.1: mỗi case một request tên "<tiêu đề> [<mã case>]",
                        test script kiểm mã HTTP, giá trị JSON, chuỗi trong body, thời gian phản hồi; lưu biến cho
                        luồng nhiều API nối nhau. Tên request mang mã case nên `autotest-collect` ghép được kết quả.

Bí mật không nằm trong collection: header xác thực phải dùng biến `{{…}}`, biến có tên kiểu token / password không có
giá trị mặc định — truyền lúc chạy bằng `--env-var` hoặc file environment của người dùng.
"""
import json
import re

from ctt.autotest import SECRET_RE, plain

METHODS = ("GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS")
ENDPOINT_RE = re.compile(r"\b(GET|POST|PUT|PATCH|DELETE|HEAD|OPTIONS)\s+(\S+)")
STATUS_RE = re.compile(r"(?:http|status|code|ma)\D{0,16}?\b([1-5]\d\d)\b", re.I)
AUTH_HEADERS = ("authorization", "x-api-key", "api-key", "cookie", "x-auth-token", "proxy-authorization")
VARIABLE_RE = re.compile(r"\{\{\s*([\w.\-]+)\s*\}\}")
PATH_RE = re.compile(r"^[A-Za-z_$][\w$\-]*(\[\d+\])*(\.[A-Za-z_$][\w$\-]*(\[\d+\])*)*$|^\[\d+\](\.[A-Za-z_$][\w$\-]*(\[\d+\])*)*$")
SCHEMA = "https://schema.getpostman.com/json/collection/v2.1.0/collection.json"
JS_AT = ("function at(o,p){return p.split('.').reduce(function(a,k){if(a===undefined||a===null){return undefined;}"
         "var m=k.match(/^(.*?)((?:\\[\\d+\\])+)$/);if(!m){return a[k];}if(m[1]){a=a[m[1]];}"
         "m[2].replace(/\\[(\\d+)\\]/g,function(_,i){a=(a===undefined||a===null)?undefined:a[+i];});return a;},o);}")


class PostmanError(ValueError):
    """Spec sai: thông báo tiếng Việt, luôn nêu đường dẫn trường."""


# ---------------------------------------------------------------- bản nháp từ chữ của test case

def first_json(text):
    """Khối `{…}` hoặc `[…]` đầu tiên đọc được thành JSON trong đoạn chữ; không có → None."""
    for start, ch in enumerate(text or ""):
        if ch not in "{[":
            continue
        depth, quote, escaped = 0, "", False
        for end in range(start, len(text)):
            c = text[end]
            if quote:
                if escaped:
                    escaped = False
                elif c == "\\":
                    escaped = True
                elif c == quote:
                    quote = ""
                continue
            if c == '"':
                quote = c
            elif c in "{[":
                depth += 1
            elif c in "}]":
                depth -= 1
                if depth == 0:
                    try:
                        return json.loads(text[start:end + 1])
                    except ValueError:
                        break
    return None


def _url(raw):
    raw = raw.rstrip(".,;)")
    if raw.startswith(("http://", "https://", "{{")):
        return raw
    return "{{base_url}}" + (raw if raw.startswith("/") else "/" + raw)


def draft_request(case):
    steps, data, expected = case.get("steps", ""), case.get("data", ""), case.get("expected", "")
    endpoint = ENDPOINT_RE.search(steps) or ENDPOINT_RE.search(case.get("title", ""))
    if not endpoint:
        return None
    todo = []
    request = {"id": case["id"], "title": case.get("title") or case["id"], "method": endpoint.group(1),
               "url": _url(endpoint.group(2)), "headers": {}, "expect": {}}
    folder = case.get("section") or ""
    if folder:
        request["folder"] = folder
    text = plain(f"{steps}\n{data}")
    no_auth = re.search(r"(khong gui|thieu|khong co|bo trong|khong truyen|sai|het han)[^\n]{0,40}"
                        r"(token|authorization|bearer|chu ky|signature)", text)
    if re.search(r"token|authorization|bearer", text) and not no_auth:
        request["headers"]["Authorization"] = "Bearer {{token}}"
    elif no_auth:
        todo.append("case về xác thực sai / thiếu: tự đặt header đúng ý case (biến {{token_sai}}, hoặc bỏ header)")
    body = first_json(steps[endpoint.end():]) if request["method"] not in ("GET", "HEAD") else None
    if body is None and request["method"] not in ("GET", "HEAD", "DELETE"):
        body = first_json(data)
        if body is None:
            todo.append("chưa đọc được body JSON từ Procedure / Test data")
    if body is not None:
        request["body"] = body
    status = STATUS_RE.search(plain(expected))
    if status:
        request["expect"]["status"] = int(status.group(1))
    else:
        todo.append("chưa thấy mã HTTP mong đợi trong Expected")
    envelope = first_json(expected)
    if isinstance(envelope, dict):
        flat = {k: v for k, v in envelope.items() if isinstance(v, (str, int, float, bool)) or v is None}
        if flat:
            request["expect"]["json"] = flat
    if not request["headers"]:
        del request["headers"]
    if todo:
        request["todo"] = todo
    return request


def draft(cases_data, only_sheets=None):
    """→ spec nháp {"name", "variables", "requests"} + danh sách case API không rút ra được request."""
    wanted = {plain(s) for s in only_sheets or []}
    requests, skipped = [], []
    for table in cases_data["sheets"]:
        if wanted and plain(table["name"]) not in wanted:
            continue
        for case in table["cases"]:
            request = draft_request(case)
            if request:
                requests.append(request)
            elif "api" in case.get("hints", []) or (table["platform"] == "api" and not case.get("hints")):
                skipped.append(case["id"])
    variables = {"base_url": ""}
    used = [{k: v for k, v in r.items() if k != "todo"} for r in requests]
    for name in sorted(set(VARIABLE_RE.findall(json.dumps(used, ensure_ascii=False)))):
        variables.setdefault(name, "")
    return {"name": "API test", "variables": variables, "requests": requests}, skipped


# ---------------------------------------------------------------- kiểm spec

def _str(value, path, required=True):
    if value in (None, ""):
        if required:
            raise PostmanError(f"{path}: không được để trống")
        return ""
    if not isinstance(value, str):
        raise PostmanError(f"{path}: cần là chuỗi")
    return value.strip()


def _paths(mapping, path):
    if not isinstance(mapping, dict):
        raise PostmanError(f"{path}: cần là đối tượng {{\"đường.dẫn\": giá trị}}")
    for key in mapping:
        if not PATH_RE.match(key):
            raise PostmanError(f"{path}.{key}: đường dẫn JSON chỉ gồm tên trường nối bằng dấu chấm và [số] "
                               f"(vd data.items[0].id)")
    return mapping


def validate(spec):
    if not isinstance(spec, dict):
        raise PostmanError("spec: cần là một đối tượng JSON {name, variables, requests}")
    variables = spec.get("variables") or {}
    if not isinstance(variables, dict):
        raise PostmanError("variables: cần là đối tượng {tên biến: giá trị mặc định}")
    for name, value in variables.items():
        if not isinstance(value, (str, int, float)) or isinstance(value, bool):
            raise PostmanError(f"variables.{name}: giá trị mặc định cần là chuỗi hoặc số")
        if SECRET_RE.search(name) and str(value) != "":
            raise PostmanError(f"variables.{name}: biến bí mật không được có giá trị mặc định trong collection — để "
                               f"\"\" và truyền lúc chạy (--env-var {name}=…)")
    requests = spec.get("requests")
    if not isinstance(requests, list) or not requests:
        raise PostmanError("requests: cần là danh sách có ít nhất 1 request")
    out, seen = [], set()
    for index, raw in enumerate(requests):
        where = f"requests[{index}]"
        if not isinstance(raw, dict):
            raise PostmanError(f"{where}: cần là đối tượng {{id, method, url, expect}}")
        case_id = _str(raw.get("id"), f"{where}.id")
        if re.search(r"[\[\]\s]", case_id):
            raise PostmanError(f"{where}.id: mã case không chứa khoảng trắng hay [ ] (đang «{case_id}»)")
        if case_id in seen:
            raise PostmanError(f"{where}.id: trùng mã case «{case_id}»")
        seen.add(case_id)
        if raw.get("todo"):
            raise PostmanError(f"{where}.todo ({case_id}): còn ghi chú chưa rà — «{raw['todo'][0]}». Sửa request cho "
                               f"đúng ý case rồi xoá trường todo")
        method = _str(raw.get("method"), f"{where}.method").upper()
        if method not in METHODS:
            raise PostmanError(f"{where}.method: chỉ nhận {', '.join(METHODS)} (đang «{method}»)")
        url = _str(raw.get("url"), f"{where}.url")
        if not url.startswith(("http://", "https://", "{{")):
            raise PostmanError(f"{where}.url: bắt đầu bằng {{{{base_url}}}} hoặc http(s):// (đang «{url}»)")
        if re.search(r"://[^/@\s]*:[^/@\s]*@", url):
            raise PostmanError(f"{where}.url: không ghi user:mật khẩu trong URL — dùng biến")
        headers = raw.get("headers") or {}
        if not isinstance(headers, dict) or not all(isinstance(v, str) for v in headers.values()):
            raise PostmanError(f"{where}.headers: cần là đối tượng {{tên: giá trị chuỗi}}")
        for name, value in headers.items():
            if name.lower() in AUTH_HEADERS and value and not VARIABLE_RE.search(value):
                raise PostmanError(f"{where}.headers.{name}: giá trị xác thực phải dùng biến (vd \"Bearer {{{{token}}}}\")"
                                   f" — không ghi token thật vào collection")
        expect = raw.get("expect") or {}
        if not isinstance(expect, dict):
            raise PostmanError(f"{where}.expect: cần là đối tượng {{status, json, json_not, exists, contains, max_ms}}")
        unknown = set(expect) - {"status", "json", "json_not", "exists", "contains", "max_ms"}
        if unknown:
            raise PostmanError(f"{where}.expect.{sorted(unknown)[0]}: không có kiểu kiểm tra này (status, json, json_not,"
                               f" exists, contains, max_ms)")
        status = expect.get("status")
        statuses = status if isinstance(status, list) else [status] if status is not None else []
        if not all(isinstance(s, int) and not isinstance(s, bool) and 100 <= s <= 599 for s in statuses):
            raise PostmanError(f"{where}.expect.status: mã HTTP 100–599, hoặc danh sách mã")
        checks = {"status": statuses, "json": _paths(expect.get("json") or {}, f"{where}.expect.json"),
                  "json_not": _paths(expect.get("json_not") or {}, f"{where}.expect.json_not"),
                  "exists": expect.get("exists") or [], "contains": expect.get("contains") or [],
                  "max_ms": expect.get("max_ms")}
        for key in ("exists", "contains"):
            if not isinstance(checks[key], list) or not all(isinstance(v, str) and v for v in checks[key]):
                raise PostmanError(f"{where}.expect.{key}: cần là danh sách chuỗi")
        _paths({p: 1 for p in checks["exists"]}, f"{where}.expect.exists")
        if checks["max_ms"] is not None and (not isinstance(checks["max_ms"], (int, float)) or checks["max_ms"] <= 0):
            raise PostmanError(f"{where}.expect.max_ms: số mili giây > 0")
        if not (statuses or checks["json"] or checks["json_not"] or checks["exists"] or checks["contains"]):
            raise PostmanError(f"{where}.expect: cần ít nhất một kiểm tra (thường là status) — request không có kiểm "
                               f"tra thì không cho ra kết quả Pass / Fail")
        save = _paths(raw.get("save") or {}, f"{where}.save")
        if not all(isinstance(v, str) and PATH_RE.match(v) for v in save.values()):
            raise PostmanError(f"{where}.save: {{tên biến: đường dẫn JSON trong response}}")
        out.append({"id": case_id, "title": _str(raw.get("title"), f"{where}.title", False) or case_id,
                    "method": method, "url": url, "headers": headers, "body": raw.get("body"),
                    "folder": _str(raw.get("folder"), f"{where}.folder", False), "expect": checks, "save": save})
    used = {m for r in out for m in VARIABLE_RE.findall(json.dumps([r["url"], r["headers"], r["body"]],
                                                                   ensure_ascii=False))}
    saved = {name for r in out for name in r["save"]}
    return {"name": _str(spec.get("name"), "name", False) or "API test", "requests": out,
            # chỉ giữ biến thật sự được dùng (bản nháp có thể khai thừa) — đỡ bắt người chạy điền biến vô ích
            "variables": {name: str(variables.get(name, "")) for name in sorted(used - saved)},
            "saved": sorted(saved)}


# ---------------------------------------------------------------- dựng collection

def test_script(request):
    """Các dòng JavaScript của tab Tests: mỗi kiểm tra một pm.test, tên mang mã case."""
    tag, expect, js = request["id"], request["expect"], json.dumps
    lines = []
    needs_json = expect["json"] or expect["json_not"] or expect["exists"] or request["save"]
    if needs_json:
        lines += [JS_AT, "var body; try { body = pm.response.json(); } catch (e) { body = undefined; }"]
    if expect["status"]:
        codes = expect["status"]
        label = " / ".join(str(c) for c in codes)
        lines.append(f"pm.test({js(f'[{tag}] HTTP {label}')}, function () {{ pm.expect(pm.response.code).to.be.oneOf("
                     f"{js(codes)}); }});")
    for path, value in expect["json"].items():
        lines.append(f"pm.test({js(f'[{tag}] {path} = {json.dumps(value, ensure_ascii=False)}')}, function () {{ "
                     f"pm.expect(at(body, {js(path)})).to.eql({js(value)}); }});")
    for path, value in expect["json_not"].items():
        lines.append(f"pm.test({js(f'[{tag}] {path} khác {json.dumps(value, ensure_ascii=False)}')}, function () {{ "
                     f"pm.expect(at(body, {js(path)})).to.not.eql({js(value)}); }});")
    for path in expect["exists"]:
        lines.append(f"pm.test({js(f'[{tag}] có {path}')}, function () {{ var v = at(body, {js(path)}); "
                     f"pm.expect(v).to.not.equal(undefined); pm.expect(v).to.not.equal(null); }});")
    for text in expect["contains"]:
        lines.append(f"pm.test({js(f'[{tag}] body chứa {text}')}, function () {{ "
                     f"pm.expect(pm.response.text()).to.include({js(text)}); }});")
    if expect["max_ms"]:
        limit = expect["max_ms"]
        lines.append(f"pm.test({js(f'[{tag}] phản hồi dưới {limit} ms')}, function () {{ "
                     f"pm.expect(pm.response.responseTime).to.be.below({js(limit)}); }});")
    for name, path in request["save"].items():
        lines.append(f"if (at(body, {js(path)}) !== undefined) {{ pm.collectionVariables.set({js(name)}, "
                     f"at(body, {js(path)})); }}")
    return lines


def item(request):
    headers = [{"key": k, "value": v} for k, v in request["headers"].items()]
    body = request["body"]
    entry = {"method": request["method"], "header": headers, "url": request["url"]}
    if body is not None:
        raw = body if isinstance(body, str) else json.dumps(body, ensure_ascii=False, indent=2)
        entry["body"] = {"mode": "raw", "raw": raw, "options": {"raw": {"language": "json"}}}
        if not isinstance(body, str) and not any(h["key"].lower() == "content-type" for h in headers):
            headers.append({"key": "Content-Type", "value": "application/json"})
    return {"name": f"{request['title']} [{request['id']}]", "request": entry,
            "event": [{"listen": "test", "script": {"type": "text/javascript", "exec": test_script(request)}}]}


def build(raw_spec):
    """→ (collection dict, spec đã kiểm). Thứ tự request giữ nguyên (luồng nối nhau chạy từ trên xuống)."""
    spec = validate(raw_spec)
    items, folders = [], {}
    for request in spec["requests"]:
        if request["folder"]:
            if request["folder"] not in folders:
                folders[request["folder"]] = {"name": request["folder"], "item": []}
                items.append(folders[request["folder"]])
            folders[request["folder"]]["item"].append(item(request))
        else:
            items.append(item(request))
    collection = {"info": {"name": spec["name"], "schema": SCHEMA,
                           "description": "Sinh bởi ctt autotest-postman-build — mỗi request một test case, tên mang "
                                          "[mã case]. Bí mật truyền lúc chạy, không nằm trong file này."},
                  "item": items,
                  "variable": [{"key": k, "value": v} for k, v in spec["variables"].items()]}
    return collection, spec


def run_command(collection_path, spec, junit_path):
    """Lệnh Postman CLI để người dùng / agent chạy; biến chưa có giá trị thì để chỗ điền."""
    missing = [name for name, value in spec["variables"].items() if value == ""]
    env = " ".join(f'--env-var "{name}=<{name}>"' for name in missing)
    return (f'postman collection run "{collection_path}" {env + " " if env else ""}-r cli,junit '
            f'--reporter-junit-export "{junit_path}" --no-report-events')
