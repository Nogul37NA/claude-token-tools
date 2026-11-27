"""/token-tools:autotest — file test case (.xlsx / .csv / .md) → script tự động → chạy → ghi kết quả ngược vào file.

Không dùng thư viện ngoài. Bốn phần, đều gọi từ `ctt autotest <việc>`:

- `parse`     đọc file test case bất kỳ (tự dò dòng tiêu đề, tiêu đề gộp nhiều tầng, cột kết quả theo vòng / nền tảng,
              dòng mục "I." / "1.") → JSON chung; gợi ý nền tảng và mức tự động hoá cho từng case.
- `preflight` xem repo automation có gì (Playwright / Maestro / Appium / Postman…), máy có công cụ gì, còn thiếu thông
              tin gì (URL, build, tài khoản, OTP…) → phiếu xin thông tin soạn sẵn.
- `collect`   đọc báo cáo JUnit XML của bộ chạy bất kỳ → kết quả theo mã case.
- `result`    ghi kết quả vào **bản sao** file .xlsx gốc (cột Result / Tester / Date của vòng, cột kết quả hiện tại,
              ghi chú lỗi). File gốc không bao giờ bị ghi đè.
"""
import csv
import io
import json
import re
import shutil
import subprocess
import unicodedata
import zipfile
from datetime import date
from pathlib import Path, PurePosixPath
from xml.etree import ElementTree as ET
from xml.sax.saxutils import escape

from ctt import config

NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main",
      "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
      "p": "http://schemas.openxmlformats.org/package/2006/relationships"}
HEADER_SCAN_ROWS = 60
PLATFORMS = ("android", "ios", "web", "api")
STATUSES = ("pass", "fail", "skip", "manual")


class AutotestError(ValueError):
    """Lỗi đầu vào: thông báo tiếng Việt, nêu rõ file / sheet / trường."""


# ---------------------------------------------------------------- chuẩn hoá chữ

def plain(text):
    """'Kết quả mong đợi' → 'ket qua mong doi' (bỏ dấu, chữ thường, gộp khoảng trắng)."""
    text = str(text or "").replace("đ", "d").replace("Đ", "D")
    text = unicodedata.normalize("NFKD", text)
    text = "".join(ch for ch in text if not unicodedata.combining(ch)).lower()
    return re.sub(r"\s+", " ", text).strip()


def slug(text, limit=40):
    return re.sub(r"[^a-z0-9]+", "-", plain(text)).strip("-")[:limit].rstrip("-") or "sheet"


def col_number(letters):
    number = 0
    for ch in letters:
        number = number * 26 + ord(ch) - 64
    return number


def col_letter(number):
    letters = ""
    while number:
        number, rest = divmod(number - 1, 26)
        letters = chr(65 + rest) + letters
    return letters


def split_ref(ref):
    match = re.fullmatch(r"\$?([A-Z]+)\$?(\d+)", ref.strip())
    if not match:
        raise AutotestError(f"địa chỉ ô không hợp lệ: {ref}")
    return int(match.group(2)), col_number(match.group(1))


def split_range(ref):
    first, _, last = ref.partition(":")
    r1, c1 = split_ref(first)
    r2, c2 = split_ref(last) if last else (r1, c1)
    return r1, c1, r2, c2


# ---------------------------------------------------------------- bảng dữ liệu chung

class Sheet:
    """Một bảng: ô (hàng, cột) → chữ; vùng gộp; danh sách chọn (data validation)."""

    def __init__(self, name, cells, merges=(), validations=(), xml_path=None):
        self.name = name
        self.cells = cells
        self.merges = list(merges)
        self.validations = list(validations)   # [(r1, c1, r2, c2, [giá trị])]
        self.xml_path = xml_path
        self.formula_cells = set()
        self.max_row = max((r for r, _ in cells), default=0)
        self.max_col = max((c for _, c in cells), default=0)
        self._owner = {}
        for r1, c1, r2, c2 in self.merges:
            if (r2 - r1 + 1) * (c2 - c1 + 1) > 5000:
                continue
            for r in range(r1, r2 + 1):
                for c in range(c1, c2 + 1):
                    self._owner[(r, c)] = (r1, c1)

    def raw(self, row, col):
        return self.cells.get((row, col), "")

    def value(self, row, col):
        """Giá trị nhìn thấy: ô nằm trong vùng gộp lấy giá trị ô góc trên trái."""
        return self.cells.get(self._owner.get((row, col), (row, col)), "")

    def merge_of(self, row, col):
        for r1, c1, r2, c2 in self.merges:
            if r1 <= row <= r2 and c1 <= col <= c2:
                return r1, c1, r2, c2
        return None

    def allowed(self, row, col):
        for r1, c1, r2, c2, values in self.validations:
            if r1 <= row <= r2 and c1 <= col <= c2:
                return values
        return []


def _text_of(node):
    return "".join(t.text or "" for t in node.iter(f"{{{NS['m']}}}t"))


def _number_text(text):
    try:
        number = float(text)
    except ValueError:
        return text
    return str(int(number)) if number.is_integer() and abs(number) < 1e15 else text


def _rels(archive, part):
    folder = PurePosixPath(part).parent
    rels_path = str(folder / "_rels" / (PurePosixPath(part).name + ".rels"))
    if rels_path not in archive.namelist():
        return {}
    out = {}
    for rel in ET.fromstring(archive.read(rels_path)).findall("p:Relationship", NS):
        target = rel.get("Target", "")
        if target.startswith("/"):
            path = target.lstrip("/")
        else:
            parts = []
            for piece in (str(folder) + "/" + target).split("/"):
                if piece == "..":
                    if parts:
                        parts.pop()
                elif piece and piece != ".":
                    parts.append(piece)
            path = "/".join(parts)
        out[rel.get("Id")] = path
    return out


def _validation_values(node):
    formula = node.find("m:formula1", NS)
    if node.get("type") != "list" or formula is None or not formula.text:
        return []
    text = formula.text.strip()
    if not (text.startswith('"') and text.endswith('"')):
        return []
    return [v.strip() for v in text.strip('"').split(",") if v.strip()]


def read_xlsx(path):
    """Đọc mọi sheet của .xlsx (giá trị đã tính sẵn của ô công thức, chuỗi chia sẻ, vùng gộp, danh sách chọn)."""
    try:
        archive = zipfile.ZipFile(path)
    except (zipfile.BadZipFile, OSError) as error:
        raise AutotestError(f"{path}: không mở được như file .xlsx ({error})")
    with archive:
        names = set(archive.namelist())
        if "xl/workbook.xml" not in names:
            raise AutotestError(f"{path}: thiếu xl/workbook.xml — không phải file Excel .xlsx")
        shared = []
        if "xl/sharedStrings.xml" in names:
            root = ET.fromstring(archive.read("xl/sharedStrings.xml"))
            shared = [_text_of(si) for si in root.findall("m:si", NS)]
        rels = _rels(archive, "xl/workbook.xml")
        workbook = ET.fromstring(archive.read("xl/workbook.xml"))
        sheets = []
        for node in workbook.findall("m:sheets/m:sheet", NS):
            target = rels.get(node.get(f"{{{NS['r']}}}id"))
            if not target or target not in names:
                continue
            sheets.append(_read_sheet(node.get("name"), target, archive.read(target), shared))
        return sheets


def _read_sheet(name, xml_path, data, shared):
    root = ET.fromstring(data)
    cells, formulas = {}, set()
    for row_index, row in enumerate(root.iterfind("m:sheetData/m:row", NS), start=1):
        r = int(row.get("r") or row_index)
        col = 0
        for cell in row.findall("m:c", NS):
            ref = cell.get("r")
            col = split_ref(ref)[1] if ref else col + 1
            kind = cell.get("t", "n")
            value_node = cell.find("m:v", NS)
            raw_value = value_node.text if value_node is not None and value_node.text is not None else ""
            if cell.find("m:f", NS) is not None:
                formulas.add((r, col))
            if kind == "s":
                text = shared[int(raw_value)] if raw_value.isdigit() and int(raw_value) < len(shared) else ""
            elif kind == "inlineStr":
                inline = cell.find("m:is", NS)
                text = _text_of(inline) if inline is not None else ""
            elif kind == "b":
                text = "TRUE" if raw_value == "1" else ("FALSE" if raw_value == "0" else "")
            elif kind in ("str", "e"):
                text = raw_value
            else:
                text = _number_text(raw_value) if raw_value else ""
            text = text.strip()
            if text:
                cells[(r, col)] = text
    merges = [split_range(m.get("ref")) for m in root.iterfind("m:mergeCells/m:mergeCell", NS) if m.get("ref")]
    validations = []
    for node in root.iterfind(".//m:dataValidation", NS):
        values = _validation_values(node)
        for ref in (node.get("sqref") or "").split():
            if values:
                validations.append((*split_range(ref), values))
    sheet = Sheet(name, cells, merges, validations, xml_path)
    sheet.formula_cells = formulas
    return sheet


def read_csv(path):
    text = Path(path).read_text(encoding="utf-8-sig")
    try:
        dialect = csv.Sniffer().sniff(text[:4096], delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel
    cells = {}
    for r, row in enumerate(csv.reader(io.StringIO(text), dialect), start=1):
        for c, value in enumerate(row, start=1):
            if value.strip():
                cells[(r, c)] = value.strip()
    return [Sheet(Path(path).stem, cells)]


def read_markdown(path):
    """Mỗi bảng Markdown `| … |` là một sheet; dòng `#` ngay trước bảng là tên sheet."""
    sheets, rows, title = [], [], ""

    def flush():
        if rows:
            cells = {(r, c): v for r, row in enumerate(rows, start=1) for c, v in enumerate(row, start=1) if v}
            sheets.append(Sheet(title or f"Bảng {len(sheets) + 1}", cells))
        rows.clear()

    for line in Path(path).read_text(encoding="utf-8-sig").splitlines():
        stripped = line.strip()
        if stripped.startswith("|"):
            cols = [c.strip().replace("<br>", "\n").replace("<br/>", "\n") for c in stripped.strip("|").split("|")]
            if all(re.fullmatch(r":?-{2,}:?", c) for c in cols if c):
                continue
            rows.append(cols)
            continue
        flush()
        if stripped.startswith("#"):
            title = stripped.lstrip("#").strip()
    flush()
    return sheets


def read_any(path):
    path = Path(path)
    if not path.exists():
        raise AutotestError(f"không thấy file: {path}")
    suffix = path.suffix.lower()
    if suffix in (".xlsx", ".xlsm"):
        return read_xlsx(path)
    if suffix in (".csv", ".tsv", ".txt"):
        return read_csv(path)
    if suffix in (".md", ".markdown"):
        return read_markdown(path)
    if suffix == ".xls":
        raise AutotestError(f"{path.name}: định dạng .xls cũ — mở bằng Excel rồi lưu lại dạng .xlsx")
    raise AutotestError(f"{path.name}: chưa hỗ trợ đuôi {suffix} (dùng .xlsx, .csv hoặc .md)")


# ---------------------------------------------------------------- nhận diện cột

ROLE_RULES = [   # (vai trò, mẫu khớp trên chữ đã bỏ dấu) — thứ tự quan trọng: khớp vai trò đầu tiên
    ("expected", r"expected|mong doi|mong muon"),
    ("actual", r"actual|thuc te"),                   # "Kết quả thực tế": chữ mô tả, không phải ô Pass / Fail
    ("current", r"cur+ent result|final result|ket qua hien tai|ket qua cuoi"),
    ("severity", r"severity|muc do loi|muc do nghiem trong"),
    ("bug", r"\bbug\b|ma loi|defect"),
    ("precondition", r"dependence|condition|dieu kien|tien quyet"),
    ("data", r"test data|du lieu"),
    ("steps", r"procedure|\bsteps?\b|cac buoc|buoc thuc hien|thao tac|truong hop"),
    ("title", r"description|mo ta|test ?case$|ten (test )?case|\btc name|ten tc|tieu de|\btitle\b|summary|muc dich|"
              r"test case name"),
    ("id", r"^(id|ma|ma tc|tc ?id|test ?case ?id|case ?id|ma (test )?case|ma kich ban|no\.?)$"),
    ("priority", r"priori|uu tien|muc do"),          # "priori": cả lỗi gõ "Prioriry" trong mẫu thật
    ("type", r"^loai$|^type$"),
    ("module", r"^module$|phan he"),
    ("group", r"nhom|feature|group"),
    ("screen", r"man hinh|screen"),
    ("note", r"\bnote\b|ghi chu"),
    ("tester", r"tester|nguoi thuc hien|nguoi test|executed by|thuc hien boi|^qa$"),
    ("date", r"\bdate\b|^ngay|ngay test|ngay thuc hien"),
    ("result", r"\bresult\b|ket qua|^r\d+$|^round\s*\d+$|^lan\s*\d+$|test \(mt|status|trang thai test"),
]
ROUND_RE = re.compile(r"round\s*(\d+)|\br(\d+)\b|lan\s*(\d+)|vong\s*(\d+)")
RESULT_STRONG = re.compile(r"round\s*\d|\br\d+\b|lan\s*\d|vong\s*\d|test \(mt")
CASE_ROLES = ("id", "title", "steps", "expected", "precondition", "data", "priority", "type", "module", "group",
              "screen", "note", "bug", "severity", "current", "actual")
STATUS_WORD = re.compile(r"^(pass|passed|fail|failed|ok|nok|dat|khong dat|ko dat)$")


def _has_status_list(col):
    """Cột có danh sách chọn kiểu Pass / Fail (data validation) — dấu hiệu chắc nhất của cột kết quả."""
    return any(STATUS_WORD.match(plain(value)) for value in col.get("allowed", []))


def _role(label):
    text = plain(label)
    if not text:
        return None
    for role, pattern in ROLE_RULES:
        if re.search(pattern, text):
            return role
    return None


def _platforms(text):
    found = [p for p in PLATFORMS if re.search(rf"\b{p}\b", text)]
    return found


def find_header(sheet):
    """Tìm dòng tiêu đề: dòng có cột kết quả mong đợi và ít nhất một cột mô tả / các bước / mã. → (top, bottom) hoặc None."""
    best = None
    for r in range(1, min(sheet.max_row, HEADER_SCAN_ROWS) + 1):
        roles = {_role(sheet.value(r, c)) for c in range(1, sheet.max_col + 1)}
        if "expected" not in roles or not roles & {"title", "steps", "id"}:
            continue
        score = len(roles & set(CASE_ROLES))
        if best is None or score > best[1]:
            best = (r, score)
    if best is None:
        return None
    row = best[0]
    top = bottom = row
    for c in range(1, sheet.max_col + 1):
        span = sheet.merge_of(row, c)
        if span and span[2] > span[0]:
            top, bottom = min(top, span[0]), max(bottom, span[2])
    return top, bottom


def header_paths(sheet, top, bottom):
    """Nhãn từng cột ghép các tầng tiêu đề: 'Round 1 / Mobile App / Result / Android'."""
    paths = {}
    for c in range(1, sheet.max_col + 1):
        parts = []
        for r in range(top, bottom + 1):
            text = sheet.value(r, c)
            if text and text not in parts:
                parts.append(text)
        if parts:
            paths[c] = " / ".join(parts)
    return paths


def map_columns(paths):
    """→ (vai trò → cột, [cột kết quả theo vòng / nền tảng / loại])."""
    roles, run_cols = {}, []
    for c, path in sorted(paths.items()):
        leaf = path.split(" / ")[-1]
        text = plain(path)
        role = _role(leaf) or _role(path)
        platforms = _platforms(text)
        match = ROUND_RE.search(text)
        rnd = int(next(g for g in match.groups() if g)) if match else None
        # Cột dưới "Round N" chỉ ghi tên nền tảng / trình duyệt (ô "Result" phía trên không gộp sang) vẫn là cột kết quả.
        variant = platforms or any(name in text for name in BROWSERS)
        if role in ("tester", "date") or (role == "result") or (role is None and variant and rnd):
            kind = role if role in ("tester", "date") else "result"
            # Cột Tester / Date không ghi vòng (một cột "QA" chung) → round None: dùng cho mọi vòng.
            run_cols.append({"col": c, "letter": col_letter(c), "kind": kind,
                             "round": rnd or (1 if kind == "result" else None),
                             "platforms": [p for p in platforms if p != "api"] or platforms,
                             "strong": bool(RESULT_STRONG.search(text)), "label": path})
            continue
        if role in CASE_ROLES and role not in roles:
            roles[role] = c
    results = [x for x in run_cols if x["kind"] == "result"]
    if any(x["strong"] for x in results):
        run_cols = [x for x in run_cols if x["kind"] != "result" or x["strong"]]
    return roles, run_cols


# ---------------------------------------------------------------- đọc case

SECTION_RE = re.compile(r"^([IVXLC]+)[.)]\s+")
GROUP_RE = re.compile(r"^(\d+(?:\.\d+)*)[.)]\s+")

AUTO_HINTS = {
    "mobile": r"\bapp\b|ung dung|android|\bios\b|thiet bi|\bcham\b|vuot|cai moi|cai dat ung dung|push|thong bao day|"
              r"man hinh dien thoai|ban phim|quet ma|mo app",
    "web": r"trinh duyet|browser|\burl\b|portal|trang web|click|nhap url|tab moi|website",
    "api": r"\bapi\b|endpoint|request|response|status code|\b(get|post|put|patch|delete)\s+/|json|header authorization",
}
# Khớp trọn từ (\b…\b): chữ đã bỏ dấu nên từ ngắn dễ nằm trong từ khác ("rung" trong "trung tâm").
MANUAL_HINTS = (r"\b(?:2 thiet bi|hai thiet bi|thiet bi khac|so sanh giua|giao dien dep|font chu|mau sac|rung|"
                r"am thanh|camera|chup anh|van tay|face ?id|sinh trac|cuoc goi|sms that|khoi dong lai thiet bi|"
                r"het pin|pin yeu|thu cong|bang mat|cam nhan|do muot|hieu nang cam quan)\b")
DATA_HINTS = (r"\b(?:otp|ma xac thuc|thanh toan|so du|vi dien tu|du lieu co san|da co (?:don|khach|giao dich|sim)|"
              r"ton tai san|nhan tin|email that)\b")
LOGIN_HINTS = r"(?<!chua )(?<!khong )(da )?dang nhap|tai khoan|mat khau"


def classify(case):
    """Gợi ý cho model (model rà lại): nền tảng, mức tự động hoá (auto / needs_data / manual), cần đăng nhập không."""
    text = plain(" ".join(case.get(k, "") for k in ("title", "precondition", "steps", "data", "expected")))
    hints = [name for name, pattern in AUTO_HINTS.items() if re.search(pattern, text)]
    manual = sorted({m if isinstance(m, str) else m[0] for m in re.findall(MANUAL_HINTS, text)})
    data = sorted({m.group(0) for m in re.finditer(DATA_HINTS, text)})
    if manual:
        level, reasons = "manual", manual
    elif data:
        level, reasons = "needs_data", data
    else:
        level, reasons = "auto", []
    setup = plain(" ".join(case.get(k, "") for k in ("precondition", "steps", "data")))
    return {"hints": hints, "automation": level, "reasons": reasons,
            "login": bool(re.search(LOGIN_HINTS, setup))}


def _priority(text, column=False):
    """'P0 - luôn chạy' → P0; cột Priority ghi số trần (1, 2.0) → P1, P2."""
    if column:
        bare = re.fullmatch(r"\s*P?([0-4])(?:\.0)?\s*", text or "", re.I)
        if bare:
            return f"P{bare.group(1)}"
        named = {"critical": "P0", "highest": "P0", "high": "P1", "cao": "P1", "medium": "P2", "trung binh": "P2",
                 "low": "P3", "thap": "P3"}.get(plain(text))
        if named:
            return named
    match = re.search(r"\bP([0-4])\b", text or "")
    return f"P{match.group(1)}" if match else ""


def _vertical_part(sheet, row, col):
    """Ô nằm dưới ô đầu của vùng gộp dọc bắt đầu ở chính cột này (nội dung kéo dài nhiều hàng) — không tính vùng gộp
    ngang từ cột khác sang (dòng mục kéo hết bề ngang bảng)."""
    span = sheet.merge_of(row, col)
    return bool(span and span[1] == col and span[0] < row and sheet.value(row, col))


def read_cases(sheet):
    """Đọc một sheet → dict mô tả bảng + danh sách case; None nếu sheet không có bảng test case."""
    header = find_header(sheet)
    if not header:
        return None
    top, bottom = header
    paths = header_paths(sheet, top, bottom)
    roles, run_cols = map_columns(paths)
    if "expected" not in roles:
        return None
    fill_down = {k: "" for k in ("module", "group", "screen") if k in roles}
    section = group = ""
    cases, seen = [], {}
    sheet_slug = slug(sheet.name)
    for r in range(bottom + 1, sheet.max_row + 1):
        values = {k: sheet.value(r, c) for k, c in roles.items()}
        for key in fill_down:
            if values.get(key):
                fill_down[key] = values[key]
            else:
                values[key] = fill_down[key]
        # Dòng test case = có Kết quả mong đợi. Dòng "Tiền điều kiện" (môi trường / URL ở cột các bước) và dòng mục
        # không có cột đó.
        expected_col = roles["expected"]
        has_body = bool(sheet.raw(r, expected_col) or _vertical_part(sheet, r, expected_col))
        if not has_body:
            texts = [sheet.raw(r, c) for c in range(1, sheet.max_col + 1) if sheet.raw(r, c)]
            label = " ".join(texts)
            if texts and len(texts) <= 3 and len(label) <= 200:
                if SECTION_RE.match(label):
                    section, group = label, ""
                elif GROUP_RE.match(label) or section:
                    group = label
                else:
                    section, group = label, ""
            continue
        case_id = values.get("id", "").strip().strip("[]").strip() or f"{sheet_slug}-r{r}"
        if case_id in seen:
            case_id = f"{case_id}-r{r}"
        seen[case_id] = r
        case = {"id": case_id, "row": r, "section": section, "group": group}
        for key in ("title", "precondition", "steps", "data", "expected", "type", "module", "screen", "note"):
            if values.get(key):
                case[key] = values[key]
        if values.get("group") and "group" in roles:
            case["group"] = values["group"]
        case["priority"] = (_priority(values.get("priority"), column=True) if values.get("priority")
                            else _priority(values.get("note", "")))
        case.update(classify(case))
        cases.append(case)
    if not cases:
        return None
    allowed = []
    for col in run_cols:
        if col["kind"] == "result":
            col["allowed"] = sheet.allowed(cases[0]["row"], col["col"])
            allowed = allowed or col["allowed"]
    # Nhiều cột "Kết quả" không ghi vòng: cột nào có danh sách chọn Pass / Fail mới là cột kết quả; cột còn lại là
    # chữ tự do (mô tả kết quả, ghi chú) — không ghi Pass / Fail vào đó.
    loose = [c for c in run_cols if c["kind"] == "result" and not c["strong"]]
    if any(_has_status_list(c) for c in loose) and not all(_has_status_list(c) for c in loose):
        run_cols = [c for c in run_cols if c["kind"] != "result" or c["strong"] or _has_status_list(c)]
    return {"name": sheet.name, "header_rows": [top, bottom],
            "columns": {k: col_letter(c) for k, c in roles.items()},
            "run_columns": [{k: v for k, v in x.items() if k != "strong"} for x in run_cols],
            "platform": sheet_platform(cases, run_cols), "cases": cases}


def sheet_platform(cases, run_cols):
    declared = {p for x in run_cols for p in x["platforms"]}
    if declared & {"android", "ios"}:
        return "mobile"
    if "web" in declared:
        return "web"
    if "api" in declared:
        return "api"
    votes = {}
    for case in cases:
        for hint in case["hints"]:
            votes[hint] = votes.get(hint, 0) + 1
    return max(votes, key=votes.get) if votes else "unknown"


def unique_ids(tables):
    """Mã case trùng giữa các sheet (mẫu đánh "[1]", "[2]"… lại từ đầu ở mỗi sheet) hoặc toàn số → thêm tên sheet:
    "3-2-doi-tuong-pty-1". Mã gốc giữ ở `source_id`. Ghi kết quả dùng đúng hàm này nên hai bên luôn khớp."""
    seen = {}
    for table in tables:
        for case in table["cases"]:
            seen[case["id"]] = seen.get(case["id"], 0) + 1
    for table in tables:
        prefix = slug(table["name"])
        for case in table["cases"]:
            if seen[case["id"]] > 1 or not _distinctive(case["id"]):
                case["source_id"] = case["id"]
                case["id"] = f"{prefix}-{case['id']}"
    return tables


def parse(path, only_sheets=None):
    sheets = read_any(path)
    wanted = {plain(s) for s in only_sheets or []}
    tables, skipped = [], []
    for sheet in sheets:
        table = read_cases(sheet)
        (tables.append(table) if table else skipped.append(sheet.name))
    unique_ids(tables)        # trên toàn file, trước khi lọc sheet: mã không đổi theo --sheet
    if wanted:
        skipped = [name for name in skipped if plain(name) in wanted]
        tables = [t for t in tables if plain(t["name"]) in wanted]
    if wanted and not tables:
        raise AutotestError(f"không sheet nào trong {sorted(only_sheets)} có bảng test case")
    if not tables:
        raise AutotestError(f"{Path(path).name}: không tìm thấy bảng test case nào (cần cột «Kết quả mong đợi» / "
                            f"«Expected» và cột mô tả / các bước / ID ở cùng một dòng tiêu đề)")
    return {"source": str(Path(path).resolve()), "sheets": tables, "skipped_sheets": skipped,
            "summary": summarize(tables)}


def summarize(tables):
    out = {"total": 0, "auto": 0, "needs_data": 0, "manual": 0, "platforms": {}}
    for table in tables:
        for case in table["cases"]:
            out["total"] += 1
            out[case["automation"]] += 1
        out["platforms"][table["platform"]] = out["platforms"].get(table["platform"], 0) + len(table["cases"])
    return out


def parse_text(data):
    lines = [f"Nguồn: {data['source']}"]
    total = data["summary"]
    lines.append(f"Tổng {total['total']} case — tự động được {total['auto']}, cần dữ liệu / tài khoản "
                 f"{total['needs_data']}, chỉ test tay {total['manual']}")
    lines.append("Nền tảng: " + ", ".join(f"{k} {v}" for k, v in total["platforms"].items()))
    for table in data["sheets"]:
        count = {k: sum(1 for c in table["cases"] if c["automation"] == k) for k in ("auto", "needs_data", "manual")}
        results = ", ".join(f"{x['letter']}=vòng {x['round']}" + (f" {'/'.join(x['platforms'])}" if x["platforms"] else "")
                            for x in table["run_columns"] if x["kind"] == "result") or "không có cột kết quả"
        lines.append(f"  · {table['name']} [{table['platform']}]: {len(table['cases'])} case "
                     f"(auto {count['auto']}, cần dữ liệu {count['needs_data']}, tay {count['manual']}) — "
                     f"kết quả: {results}")
    if data["skipped_sheets"]:
        lines.append("Bỏ qua (không có bảng test case): " + ", ".join(data["skipped_sheets"]))
    return "\n".join(lines)


# ---------------------------------------------------------------- preflight

FRAMEWORKS = {
    "playwright": ("playwright.config.ts", "playwright.config.js", "playwright.config.mjs"),
    "cypress": ("cypress.config.ts", "cypress.config.js"),
    "wdio-appium": ("wdio.conf.ts", "wdio.conf.js", "wdio.android.conf.ts", "wdio.ios.conf.ts"),
}
SECRET_RE = re.compile(r"pass|secret|token|key|otp|pwd|cookie|session", re.I)
URL_KEY_RE = re.compile(r"url|host|domain|endpoint", re.I)
ACCOUNT_KEY_RE = re.compile(r"user|email|account|login|phone|sdt", re.I)
TOOLS = ("node", "npx", "yarn", "java", "adb", "emulator", "maestro", "appium", "xcrun", "postman", "newman")


def _env_keys(repo):
    keys = {}
    for path in sorted(repo.glob(".env*")):
        if path.is_dir():
            continue
        try:
            lines = path.read_text(encoding="utf-8-sig", errors="replace").splitlines()
        except OSError:
            continue
        for line in lines:
            match = re.match(r"\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)", line)
            if not match:
                continue
            key, value = match.group(1), match.group(2).strip().strip("'\"")
            example = path.name.endswith((".example", ".sample", ".template"))
            entry = keys.setdefault(key, {"files": [], "filled": False, "value": ""})
            entry["files"].append(path.name)
            if value and not example:
                entry["filled"] = True
                if not SECRET_RE.search(key) and URL_KEY_RE.search(key) and not entry["value"]:
                    entry["value"] = safe_url(value)
    return keys


def safe_url(value):
    """URL để in ra: bỏ user:pass@, bỏ ?query và #fragment (hay chứa token / key). Giữ scheme, host, cổng, đường dẫn."""
    value = re.split(r"[?#]", value.strip(), maxsplit=1)[0]
    return re.sub(r"^([A-Za-z][A-Za-z0-9+.\-]*://)?[^/@\s]*@", lambda m: m.group(1) or "", value)


def detect_frameworks(repo):
    found = []
    for name, files in FRAMEWORKS.items():
        if any((repo / f).exists() for f in files):
            found.append(name)
    package = repo / "package.json"
    if package.exists():
        try:
            deps = json.loads(package.read_text(encoding="utf-8-sig"))
            names = {**deps.get("dependencies", {}), **deps.get("devDependencies", {})}
        except (OSError, ValueError):
            names = {}
        if "@playwright/test" in names and "playwright" not in found:
            found.append("playwright")
        if ({"webdriverio", "appium"} & set(names) or any(n.startswith("@wdio/") for n in names)) \
                and "wdio-appium" not in found:
            found.append("wdio-appium")
    if (repo / ".maestro").is_dir() or any(_is_maestro(p) for p in _limited_glob(repo, "*.yaml", 3)):
        found.append("maestro")
    if (repo / "postman").is_dir() or any(_limited_glob(repo, "*.postman_collection.json", 3)):
        found.append("postman")
    return found


def _limited_glob(root, pattern, depth):
    skip = {"node_modules", ".git", "dist", "build", ".gradle", "Pods", "test-results", "playwright-report"}
    stack = [(root, 0)]
    while stack:
        folder, level = stack.pop()
        try:
            entries = list(folder.iterdir())
        except OSError:
            continue
        for entry in entries:
            if entry.is_dir():
                if level < depth and entry.name not in skip:
                    stack.append((entry, level + 1))
            elif entry.match(pattern):
                yield entry


def _is_maestro(path):
    try:
        head = path.read_text(encoding="utf-8", errors="replace")[:400]
    except OSError:
        return False
    return bool(re.search(r"^appId\s*:", head, re.M))


def _run(*args):
    try:
        ran = subprocess.run(list(args), capture_output=True, text=True, encoding="utf-8", errors="replace",
                             timeout=15)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return ran.stdout if ran.returncode == 0 else None


def machine_tools():
    tools = {name: bool(shutil.which(name)) for name in TOOLS}
    devices = []
    if tools["adb"]:
        out = _run("adb", "devices") or ""
        devices = [line.split()[0] for line in out.splitlines()[1:] if line.strip().endswith("device")]
    return tools, devices


def _find_builds(repo, extra):
    builds = [Path(p) for p in extra or [] if Path(p).exists()]
    for pattern in ("*.apk", "*.aab", "*.ipa"):
        builds.extend(_limited_glob(repo, pattern, 4))
    builds.extend(p for p in _limited_glob(repo, "*.app", 4))
    return [str(p) for p in builds]


def preflight(cases_data, repo, builds=None, tools=None, devices=None):
    """→ dict: nền tảng cần, framework có sẵn, các mục kiểm tra (ok / missing / ask) và phiếu xin thông tin."""
    repo = Path(repo).resolve()
    platforms = {t["platform"] for t in cases_data["sheets"]}
    all_cases = [c for t in cases_data["sheets"] for c in t["cases"]]
    reasons = {r for c in all_cases for r in c.get("reasons", [])}
    if tools is None:
        tools, devices = machine_tools()
    frameworks = detect_frameworks(repo) if repo.exists() else []
    env = _env_keys(repo) if repo.exists() else {}
    url_keys = [k for k in env if URL_KEY_RE.search(k) and not SECRET_RE.search(k)]
    account_keys = [k for k in env if ACCOUNT_KEY_RE.search(k) and not SECRET_RE.search(k)]
    secret_keys = [k for k in env if SECRET_RE.search(k)]
    checks = []

    def check(area, item, state, detail, who):
        checks.append({"area": area, "item": item, "state": state, "detail": detail, "who": who})

    check("chung", "Repo automation", "ok" if repo.exists() else "missing",
          str(repo) if repo.exists() else f"không thấy {repo} — sẽ dựng khung mới", "bạn")
    check("chung", "Framework sẵn có", "ok" if frameworks else "missing",
          ", ".join(frameworks) or "chưa có — sẽ dựng khung theo nền tảng", "bạn")
    filled_urls = [k for k in url_keys if env[k]["filled"]]
    check("chung", "URL môi trường test", "ok" if filled_urls else "missing",
          ", ".join(f"{k}={env[k]['value']}" for k in filled_urls[:5]) or "chưa có biến URL nào trong .env*",
          "dev/PM")
    empty_secrets = [k for k in secret_keys if not env[k]["filled"]]
    if account_keys or secret_keys:
        check("chung", "Tài khoản test", "missing" if empty_secrets else "ok",
              ("chưa điền: " + ", ".join(empty_secrets[:8])) if empty_secrets else
              f"{len(account_keys)} biến tài khoản, {len(secret_keys)} biến mật khẩu đã điền (không in giá trị)",
              "dev/PM")
    else:
        check("chung", "Tài khoản test", "ask", "cần tài khoản theo từng vai trò mà test case nhắc tới", "dev/PM")
    otp = {r for r in reasons if "otp" in r or "xac thuc" in r}
    if otp:
        check("chung", "OTP", "ask", "có case cần OTP — xin OTP cố định cho môi trường test hoặc API lấy OTP", "dev/PM")
    if reasons - otp:
        check("chung", "Dữ liệu mẫu", "ask", "có case cần dữ liệu sẵn (đơn, số dư, thanh toán…) — xin dữ liệu "
              "seed hoặc API tạo / xoá dữ liệu test", "dev/PM")
    check("chung", "Node.js", "ok" if tools.get("node") else "missing", "cần cho Playwright / WebdriverIO", "bạn")

    if "web" in platforms or "unknown" in platforms:
        check("web", "Playwright", "ok" if "playwright" in frameworks else "missing",
              "đã có trong repo" if "playwright" in frameworks else "sẽ thêm @playwright/test", "bạn")
    if "api" in platforms:
        has_spec = any(_limited_glob(repo, "*openapi*.*", 3)) or any(_limited_glob(repo, "*swagger*.*", 3)) \
            if repo.exists() else False
        check("api", "Tài liệu API", "ok" if has_spec or "postman" in frameworks else "ask",
              "có OpenAPI / Postman collection" if has_spec or "postman" in frameworks else
              "xin OpenAPI (swagger) hoặc Postman collection và cách lấy token", "dev/PM")
    if "mobile" in platforms:
        builds = _find_builds(repo, builds) if repo.exists() else list(builds or [])
        check("mobile", "File build app", "ok" if builds else "missing",
              ", ".join(builds[:3]) or "xin .apk (Android) / .app-.ipa (iOS) bản staging, kèm package name / "
              "bundle id", "dev/PM")
        check("mobile", "Công nghệ app", "ask", "native / Flutter / React Native / WebView — quyết định cách "
              "tìm element", "dev/PM")
        check("mobile", "testID trên element", "ask", "nhờ dev gắn resource-id / accessibilityIdentifier / "
              "testID (Flutter: Key + Semantics) cho nút, ô nhập, nhãn chính", "dev/PM")
        mobile_repo = sorted(set(frameworks) & {"maestro", "wdio-appium"})
        check("mobile", "Khung test mobile trong repo", "ok" if mobile_repo else "missing",
              ", ".join(mobile_repo) or (f"repo chỉ có {', '.join(frameworks)} (web) — " if frameworks else "") +
              "sẽ dựng khung mobile riêng", "bạn")
        mobile_tool = "maestro" if tools.get("maestro") else ("appium" if tools.get("appium") else "")
        check("mobile", "Bộ chạy mobile trên máy", "ok" if mobile_tool else "missing",
              mobile_tool or "chưa cài Maestro / Appium", "bạn")
        check("mobile", "Java (JDK)", "ok" if tools.get("java") else "missing", "Maestro và Appium cần JDK", "bạn")
        check("mobile", "Thiết bị Android", "ok" if devices else "missing",
              ", ".join(devices) or "chưa có máy ảo / điện thoại nào trong `adb devices`", "bạn")
        check("mobile", "iOS", "ok" if tools.get("xcrun") else "missing",
              "có Xcode" if tools.get("xcrun") else "chạy iOS cần máy Mac có Xcode — không có thì chỉ chạy Android",
              "bạn")
    blockers = [c for c in checks if c["state"] == "missing" and c["who"] == "dev/PM"]
    return {"repo": str(repo), "platforms": sorted(platforms), "frameworks": frameworks, "checks": checks,
            "tools": tools, "devices": devices, "ready": not blockers, "request": request_message(checks, cases_data)}


def request_message(checks, cases_data):
    asks = [c for c in checks if c["who"] == "dev/PM" and c["state"] != "ok"]
    if not asks:
        return ""
    total = cases_data["summary"]["total"]
    names = ", ".join(t["name"] for t in cases_data["sheets"][:6])
    lines = [f"Chào anh/chị, em đang tự động hoá {total} test case ({names}"
             f"{'…' if len(cases_data['sheets']) > 6 else ''}). Nhờ anh/chị cung cấp giúp:"]
    for number, item in enumerate(asks, start=1):
        lines.append(f"{number}. {item['item']}: {item['detail']}")
    lines.append("Mật khẩu / OTP xin gửi riêng, em sẽ để trong file .env.local (không đưa lên git). Cảm ơn anh/chị!")
    return "\n".join(lines)


def preflight_text(report):
    marks = {"ok": "✓", "missing": "✗", "ask": "?"}
    lines = [f"Repo: {report['repo']}", f"Nền tảng trong file: {', '.join(report['platforms'])}",
             f"Framework sẵn có: {', '.join(report['frameworks']) or 'chưa có'}"]
    area = None
    for item in report["checks"]:
        if item["area"] != area:
            area = item["area"]
            lines.append(f"[{area}]")
        lines.append(f"  {marks[item['state']]} {item['item']} — {item['detail']} ({item['who']})")
    lines.append("Sẵn sàng chạy: " + ("có" if report["ready"] else "chưa — còn thiếu thông tin từ dev/PM"))
    if report["request"]:
        lines += ["", "Phiếu xin thông tin (gửi dev/PM):", report["request"]]
    return "\n".join(lines)


# ---------------------------------------------------------------- collect: JUnit → kết quả

def _known_ids(cases_data):
    return {c["id"] for t in cases_data["sheets"] for c in t["cases"]}


def match_id(text, known):
    """Tìm mã case trong tên test: ưu tiên trong [ ], rồi @tag, rồi một từ trùng mã. Mã chỉ toàn số hoặc quá ngắn
    (cột ID là STT 1, 2, 3…) chỉ nhận khi nằm trong [ ] hoặc sau @ — "Test 1 bước 2" không được ghép vào case 1."""
    for index, pattern in enumerate((r"\[([^\]\s]+)\]", r"@([\w.\-]+)", r"([\w.\-]+)")):
        for token in re.findall(pattern, text or ""):
            for candidate in (token, token.strip(".-"), token.split(".")[0]):   # "Login_05.yaml" → "Login_05"
                if candidate in known and (index < 2 or _distinctive(candidate)):
                    return candidate
    return None


def _distinctive(case_id):
    return len(case_id) >= 3 and bool(re.search(r"[A-Za-z]", case_id)) and bool(re.search(r"\d|[_\-]", case_id))


RANK = {"fail": 3, "pass": 2, "skip": 1, "manual": 0}


def collect(cases_data, report_paths, platform, browser=""):
    """`browser` (chrome, firefox…): file có cột kết quả riêng từng trình duyệt thì kết quả chỉ ghi vào cột đó."""
    known = _known_ids(cases_data)
    results, unmatched = {}, []
    for path in report_paths:
        try:
            root = ET.parse(path).getroot()
        except (ET.ParseError, OSError) as error:
            raise AutotestError(f"{path}: không đọc được báo cáo JUnit XML ({error})")
        suite_of = {child: suite for suite in root.iter("testsuite") for child in suite.findall("testcase")}
        for node in root.iter("testcase"):
            name = f"{node.get('classname', '')} {node.get('name', '')} {node.get('file', '')}"
            # Postman CLI: mỗi request là một <testsuite name="… [mã case]">, từng assertion là một <testcase>.
            suite = suite_of.get(node)
            case_id = match_id(name, known) or (match_id(suite.get("name", ""), known) if suite is not None else None)
            if not case_id:
                unmatched.append(node.get("name", "").strip())
                continue
            problem = node.find("failure")
            if problem is None:
                problem = node.find("error")
            if problem is not None:
                status = "fail"
                message = (problem.get("message") or problem.text or "").strip().splitlines()
                message = message[0][:300] if message else ""
            elif node.find("skipped") is not None:
                status, message = "skip", ""
            else:
                status, message = "pass", ""
            old = results.get(case_id)
            if old is None or RANK[status] > RANK[old["status"]]:
                results[case_id] = {"status": status, "message": message}
    run = {"platform": platform, "results": results}
    if browser and browser.strip():
        run["browser"] = plain(browser)
    return {"runs": [run], "unmatched": unmatched}


# ---------------------------------------------------------------- result: ghi vào bản sao .xlsx

def load_results(paths):
    runs = []
    for path in paths:
        try:
            data = json.loads(Path(path).read_text(encoding="utf-8-sig"))
        except (OSError, ValueError) as error:
            raise AutotestError(f"{path}: không đọc được file kết quả JSON ({error})")
        for index, run in enumerate(data.get("runs", []) if isinstance(data, dict) else []):
            where = f"{path}: runs[{index}]"
            platform = run.get("platform", "")
            if platform and platform not in PLATFORMS:
                raise AutotestError(f"{where}.platform: chỉ nhận {', '.join(PLATFORMS)} (đang «{platform}»)")
            results = run.get("results")
            if not isinstance(results, dict):
                raise AutotestError(f"{where}.results: cần là đối tượng {{mã case: {{status, message}}}}")
            for case_id, item in results.items():
                status = item.get("status") if isinstance(item, dict) else item
                if status not in STATUSES:
                    raise AutotestError(f"{where}.results.{case_id}.status: chỉ nhận {', '.join(STATUSES)}")
            browser = run.get("browser", "")
            if not isinstance(browser, str):
                raise AutotestError(f"{where}.browser: cần là chuỗi (chrome, firefox…)")
            runs.append({"platform": platform, "browser": plain(browser), "results": {
                k: (v if isinstance(v, dict) else {"status": v}) for k, v in results.items()}})
    if not runs:
        raise AutotestError("không có kết quả nào (cần {\"runs\": [{\"platform\", \"results\"}]})")
    return runs


def display_value(status, allowed):
    """Đổi pass/fail/skip sang chữ của danh sách chọn trong file (Pass / OK, Fail / NOK, Untest / PENDING…)."""
    # Thứ tự ưu tiên trong từng nhóm: case chưa chạy là "Untest / Pending", chỉ dùng "N/A" (không áp dụng) khi file
    # không có giá trị nào cho "chưa test".
    wanted = {"pass": [r"^(pass|passed|ok|dat|done)$"], "fail": [r"^(fail|failed|nok|ko dat|khong dat)$"],
              "skip": [r"^(untest|untested|not tested|pending|skip|skipped|chua test)$", r"^n/?a$"]}.get(status)
    if wanted is None:
        return ""
    for pattern in wanted:
        for value in allowed:
            if re.match(pattern, plain(value)):
                return value
    return {"pass": "Pass", "fail": "Fail", "skip": "Untested"}[status]


def combine(statuses):
    present = [s for s in statuses if s in ("pass", "fail", "skip")]
    if not present:
        return None
    if "fail" in present:
        return "fail"
    return "pass" if all(s == "pass" for s in present) else "skip"


BROWSERS = ("chrome", "firefox", "edge", "safari", "opera", "coc coc", "coccoc")


def _run_label(run):
    return "/".join(x for x in (run.get("platform"), run.get("browser")) if x) or "chung"


def _column_takes(col, run):
    """Cột kết quả này có nhận lượt chạy `run` không: đúng nền tảng, và đúng trình duyệt khi cột ghi tên trình duyệt
    (Chrome / Firefox…) còn lượt chạy nêu `browser`. Lượt chạy không nêu trình duyệt thì ghi vào mọi cột của nền tảng."""
    if col["platforms"] and run.get("platform") not in col["platforms"]:
        return False
    browser = plain(run.get("browser", ""))
    label = plain(col.get("label", ""))
    if browser and any(name in label for name in BROWSERS):
        return browser in label
    return True


def plan_writes(table, runs, round_no, tester, today, filled=None, force=False):
    """→ ([(hàng, cột, chữ, ghi đè?)], {"homeless": mã case không có cột để ghi, "kept": ô kết quả đã có dữ liệu được
    giữ nguyên, "partial": mã case ghi vào cột gộp nhiều nền tảng nhưng mới chạy một phần}).

    `filled(hàng, cột)` cho biết ô đã có dữ liệu chưa. Ô kết quả đã có dữ liệu (QC điền tay, hoặc lượt chạy trước) thì
    giữ nguyên trừ khi `force` — case đó cũng không bị đổi Tester / Date / kết quả hiện tại."""
    cols = [c for c in table["run_columns"] if c["round"] in (round_no, None)]
    results = [c for c in cols if c["kind"] == "result"]
    writes, info = [], {"homeless": [], "kept": [], "partial": []}
    letters = table["columns"]
    for case in table["cases"]:
        entries = [(run, run["results"][case["id"]]) for run in runs if case["id"] in run["results"]]
        if not entries:
            continue
        row, matched, wrote, notes = case["row"], False, False, []
        for col in results:
            taken = [(run, res) for run, res in entries if _column_takes(col, run)]
            status = combine([res["status"] for _, res in taken])
            if not status:
                continue
            matched = True
            if filled and filled(row, col["col"]) and not force:
                info["kept"].append(f"{col['letter']}{row}")
                continue
            writes.append((row, col["col"], display_value(status, col.get("allowed", [])), True))
            wrote = True
            missing = [p for p in col["platforms"] if p not in {run.get("platform") for run, _ in taken}]
            if len(col["platforms"]) > 1 and missing:
                info["partial"].append(case["id"])
                notes.append(f"cột {col['letter']} mới chạy {', '.join(sorted({r.get('platform') for r, _ in taken}))}"
                             f" — chưa chạy {', '.join(missing)}")
        if not matched:
            info["homeless"].append(case["id"])
        if not wrote:
            continue
        for col in cols:
            if col["kind"] == "tester" and tester:
                writes.append((row, col["col"], tester, False))
            elif col["kind"] == "date":
                writes.append((row, col["col"], today.strftime("%d/%m/%Y"), False))
        overall = combine([res["status"] for _, res in entries])
        if "current" in letters and overall:
            allowed = results[0].get("allowed", []) if results else []
            writes.append((row, col_number(letters["current"]), display_value(overall, allowed), True))
        notes = [f"{_run_label(run)}: {res['message']}" for run, res in entries
                 if res["status"] == "fail" and res.get("message")] + notes
        if notes and "note" in letters:
            writes.append((row, col_number(letters["note"]), "Auto: " + " | ".join(notes)[:500], False))
    return writes, info


CELL_RE = re.compile(r"<c\b([^>]*?)(/>|>(.*?)</c>)", re.S)


def _cell_xml(ref, attrs, text):
    style = re.search(r'\bs="(\d+)"', attrs or "")
    style_attr = f' s="{style.group(1)}"' if style else ""
    return f'<c r="{ref}"{style_attr} t="inlineStr"><is><t xml:space="preserve">{escape(text)}</t></is></c>'


def _set_in_row(row_xml, row, col, text, overwrite):
    """→ (row_xml mới, đã ghi?, lý do bỏ qua)."""
    ref = f"{col_letter(col)}{row}"
    open_end = row_xml.index(">") + 1
    if row_xml[open_end - 2] == "/":        # <row …/>
        return row_xml[:open_end - 2] + ">" + _cell_xml(ref, "", text) + "</row>", True, ""
    body_end = row_xml.rindex("</row>")
    body = row_xml[open_end:body_end]
    insert_at = len(body)
    for match in CELL_RE.finditer(body):
        attrs = match.group(1)
        found = re.search(r'\br="([A-Z]+)\d+"', attrs)
        if not found:
            continue
        number = col_number(found.group(1))
        if number == col:
            inner = match.group(3) or ""
            if "<f" in inner:
                return row_xml, False, "ô có công thức"
            if not overwrite and re.search(r"<v>[^<]+</v>|<t[^>]*>[^<]+</t>", inner):
                return row_xml, False, "ô đã có dữ liệu"
            body = body[:match.start()] + _cell_xml(ref, attrs, text) + body[match.end():]
            return row_xml[:open_end] + body + row_xml[body_end:], True, ""
        if number > col:
            insert_at = match.start()
            break
    body = body[:insert_at] + _cell_xml(ref, "", text) + body[insert_at:]
    return row_xml[:open_end] + body + row_xml[body_end:], True, ""


ROW_RE = re.compile(r'<row\b[^>]*?\br="(\d+)"[^>]*?(?:/>|>.*?</row>)', re.S)


def apply_writes(sheet_xml, writes):
    """Ghi các ô vào XML của sheet, giữ nguyên mọi thứ khác. → (xml mới, số ô đã ghi, [ô bỏ qua])."""
    by_row = {}
    for row, col, text, overwrite in writes:
        by_row.setdefault(row, []).append((col, text, overwrite))
    done, skipped = 0, []
    pieces, last = [], 0
    existing = {int(m.group(1)): m for m in ROW_RE.finditer(sheet_xml)}
    for row in sorted(by_row):
        match = existing.get(row)
        if not match:
            continue
        row_xml = match.group(0)
        for col, text, overwrite in by_row[row]:
            row_xml, ok, reason = _set_in_row(row_xml, row, col, text, overwrite)
            if ok:
                done += 1
            else:
                skipped.append(f"{col_letter(col)}{row} ({reason})")
        pieces.append(sheet_xml[last:match.start()])
        pieces.append(row_xml)
        last = match.end()
    pieces.append(sheet_xml[last:])
    out = "".join(pieces)
    missing_rows = sorted(r for r in by_row if r not in existing)
    if missing_rows:
        out, done = _insert_rows(out, missing_rows, done, by_row)
    return out, done, skipped


def _insert_rows(xml, rows, done, by_row):
    """Hàng chưa có trong sheetData: chèn đúng thứ tự (hiếm — file thường có sẵn hàng trống)."""
    for row in rows:
        snippet = f'<row r="{row}">' + "".join(_cell_xml(f"{col_letter(c)}{row}", "", t)
                                               for c, t, _ in sorted(by_row[row])) + "</row>"
        after = [m for m in ROW_RE.finditer(xml) if int(m.group(1)) > row]
        if after:
            xml = xml[:after[0].start()] + snippet + xml[after[0].start():]
        elif "<sheetData/>" in xml:
            xml = xml.replace("<sheetData/>", f"<sheetData>{snippet}</sheetData>", 1)
        else:
            xml = xml.replace("</sheetData>", snippet + "</sheetData>", 1)
        done += len(by_row[row])
    return xml, done


def _force_recalc(workbook_xml):
    if re.search(r"<calcPr\b", workbook_xml):
        def fix(match):
            tag = match.group(0)
            tag = re.sub(r'\sfullCalcOnLoad="[^"]*"', "", tag)
            return tag.replace("<calcPr", '<calcPr fullCalcOnLoad="1"', 1)
        return re.sub(r"<calcPr\b[^>]*?/?>", fix, workbook_xml, count=1)
    for anchor in ("</definedNames>", "</sheets>"):
        if anchor in workbook_xml:
            return workbook_xml.replace(anchor, anchor + '<calcPr fullCalcOnLoad="1"/>', 1)
    return workbook_xml


def write_results(source, runs, round_no=1, tester="", out_dir=None, today=None, force=False):
    source = Path(source)
    if source.suffix.lower() not in (".xlsx", ".xlsm"):
        raise AutotestError(f"{source.name}: chỉ ghi kết quả được vào file .xlsx — với .csv / .md, xem bảng kết "
                            f"quả trong báo cáo")
    today = today or date.today()
    sheets = read_xlsx(source)
    edits, report = {}, {"written": 0, "cases": 0, "skipped_cells": [], "homeless": [], "unknown_ids": [],
                         "kept": [], "partial": []}
    known = set()
    pairs = [(sheet, read_cases(sheet)) for sheet in sheets]
    pairs = [(sheet, table) for sheet, table in pairs if table]
    unique_ids([table for _, table in pairs])
    for sheet, table in pairs:
        known |= {c["id"] for c in table["cases"]}
        writes, info = plan_writes(table, runs, round_no, tester, today,
                                   filled=lambda row, col, sheet=sheet: bool(sheet.raw(row, col)), force=force)
        report["homeless"] += info["homeless"]
        report["partial"] += info["partial"]
        report["kept"] += [f"{sheet.name}!{cell}" for cell in info["kept"]]
        if writes:
            edits[sheet.xml_path] = (sheet.name, writes)
            report["cases"] += len({w[0] for w in writes})
    for run in runs:
        report["unknown_ids"] += sorted(set(run["results"]) - known)
    if not edits and report["kept"]:
        raise AutotestError(f"không ghi ô nào: {len(report['kept'])} ô kết quả vòng {round_no} đã có dữ liệu "
                            f"({', '.join(report['kept'][:5])}…) — thêm --force để ghi đè, hoặc ghi vào vòng khác "
                            f"(--round)")
    if not edits:
        raise AutotestError("không ghi được ô nào: mã case trong kết quả không khớp file, hoặc file không có cột "
                            f"kết quả cho vòng {round_no} (đúng nền tảng / trình duyệt)")
    buffer = io.BytesIO()
    with zipfile.ZipFile(source) as archive, zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as target:
        for info in archive.infolist():
            data = archive.read(info.filename)
            if info.filename in edits:
                name, writes = edits[info.filename]
                xml, done, skipped = apply_writes(data.decode("utf-8"), writes)
                report["written"] += done
                report["formula_cells"] = report.get("formula_cells", 0) + sum("công thức" in s for s in skipped)
                report["skipped_cells"] += [f"{name}!{cell}" for cell in skipped if "công thức" not in cell]
                data = xml.encode("utf-8")
            elif info.filename == "xl/workbook.xml":
                data = _force_recalc(data.decode("utf-8")).encode("utf-8")
            elif info.filename == "xl/calcChain.xml":
                pass
            target.writestr(info, data)
    folder = Path(out_dir) if out_dir else source.parent
    stem = f"{source.stem}-ket-qua-vong-{round_no}-{today.isoformat()}"
    report["path"] = str(_write_unique(folder, stem, source.suffix, buffer.getvalue()))
    return report


def _write_unique(folder, stem, suffix, data):
    folder.mkdir(parents=True, exist_ok=True)
    number = 1
    while True:
        path = folder / (f"{stem}{suffix}" if number == 1 else f"{stem}-{number}{suffix}")
        try:
            with open(path, "xb") as handle:
                handle.write(data)
            return path
        except FileExistsError:
            number += 1


# ---------------------------------------------------------------- cấu hình

DEFAULTS = {"repo": "", "tester": "", "out_dir": "", "mobile_tool": "maestro", "heal_rounds": 3, "scope": "all"}


def settings(policy=None):
    policy = policy if policy is not None else config.load_layered("policy.toml")
    merged = dict(DEFAULTS)
    merged.update({k: v for k, v in policy.get("autotest", {}).items() if k in DEFAULTS})
    if merged["mobile_tool"] not in ("maestro", "appium"):
        merged["mobile_tool"] = "maestro"
    if merged["scope"] not in ("all", "p0p1", "auto"):
        merged["scope"] = "all"
    return merged
