"""/token-tools:devtest — hồ sơ bàn giao cho QC dạng .xlsx (sheet "Dev test" theo từng nền tảng + "Smoke test").

Không dùng thư viện ngoài: file .xlsx là một zip các phần XML (OOXML), viết thẳng bằng zipfile.
Spec JSON do model soạn: xem `validate_spec`.
"""
import io
import re
import subprocess
import unicodedata
import zipfile
from datetime import date
from pathlib import Path
from xml.sax.saxutils import escape

from ctt import config

TYPES = ("Main", "Sub", "Exception")
SMOKE_SHEET = "Smoke test"
SMOKE_STATUSES = ("OK", "NOK", "PENDING", "N/A")

DEV_HEADER_1 = ["Module", "Nhóm tính năng", "Màn hình / Tính năng", "Mô tả", "Case cần xử lý", "", "",
                "Kết quả", "Người thực hiện", "Người thực hiện Dev test chéo", "Trạng thái công việc", ""]
DEV_HEADER_2 = ["", "", "", "", "Loại", "Trường hợp", "Kết quả mong đợi", "", "", "", "Dev Done",
                "Test (MT dev-staging)"]
DEV_WIDTHS = [16, 22, 24, 30, 11, 42, 52, 11, 18, 20, 11, 20]
SMOKE_HEADER = ["ID", "Test case", "Kết quả mong đợi", "R1", "Dev thực hiện", "Dev fix", "Dev Note", "QA verify",
                "QA Note"]
SMOKE_WIDTHS = [11, 44, 52, 11, 18, 14, 34, 14, 26]

# Chỉ số kiểu ô trong styles.xml
S_DEFAULT, S_HEADER, S_BODY, S_CENTER, S_TITLE, S_SECTION = range(6)


class SpecError(ValueError):
    """Spec sai: thông báo tiếng Việt, luôn nêu tên trường."""


# ---------------------------------------------------------------- kiểm tra spec

def _text(value, path, required=True):
    if value is None and not required:
        return ""
    if not isinstance(value, str):
        raise SpecError(f"{path}: cần là chuỗi văn bản" + ("" if required else " (hoặc bỏ trống)"))
    value = value.strip()
    if required and not value:
        raise SpecError(f"{path}: không được để trống")
    return value


def _field(obj, key, path, required=True):
    if not isinstance(obj, dict):
        raise SpecError(f"{path}: cần là một đối tượng JSON {{…}}")
    if key not in obj or obj[key] is None:
        if required:
            raise SpecError(f"{path}.{key}: thiếu trường bắt buộc")
        return ""
    return _text(obj[key], f"{path}.{key}", required)


def _list(obj, key, path):
    if not isinstance(obj, dict):
        raise SpecError(f"{path}: cần là một đối tượng JSON {{…}}")
    if key not in obj:
        raise SpecError(f"{path}.{key}: thiếu trường bắt buộc")
    items = obj[key]
    if not isinstance(items, list) or not items:
        raise SpecError(f"{path}.{key}: cần là danh sách có ít nhất 1 phần tử")
    return items


def _sheet_name(name, path, seen):
    if re.search(r"[\[\]:*?/\\]", name):
        raise SpecError(f"{path}.name: tên sheet không được chứa [ ] : * ? / \\ (đang là «{name}»)")
    if len(name) > 31:
        raise SpecError(f"{path}.name: tên sheet tối đa 31 ký tự (đang {len(name)})")
    if name.lower() in seen:
        raise SpecError(f"{path}.name: trùng tên sheet «{name}»")
    seen.add(name.lower())


def validate_spec(spec):
    """Trả về spec đã chuẩn hoá (chuỗi đã strip). Ném SpecError nêu tên trường sai.

    Bắt buộc: task, devtest.sheets[].name, .cases[].module/screen/type/case/expected (type ∈ Main|Sub|Exception),
    smoke.sections[].id/title, .cases[].id/case/expected. Tuỳ chọn: project, tester, group, description, note,
    cả khối smoke."""
    if not isinstance(spec, dict):
        raise SpecError("spec: cần là một đối tượng JSON {…}")
    clean = {"project": _field(spec, "project", "spec", False), "task": _field(spec, "task", "spec"),
             "tester": _field(spec, "tester", "spec", False)}
    seen = set()
    sheets = []
    block = spec.get("devtest")
    if block is None:
        raise SpecError("devtest: thiếu trường bắt buộc")
    for i, sheet in enumerate(_list(block, "sheets", "devtest")):
        path = f"devtest.sheets[{i}]"
        name = _field(sheet, "name", path)
        _sheet_name(name, path, seen)
        cases = []
        for j, case in enumerate(_list(sheet, "cases", path)):
            cpath = f"{path}.cases[{j}]"
            row = {key: _field(case, key, cpath) for key in ("module", "screen", "case", "expected")}
            row["group"] = _field(case, "group", cpath, False)
            row["description"] = _field(case, "description", cpath, False)
            kind = _field(case, "type", cpath)
            if kind not in TYPES:
                raise SpecError(f"{cpath}.type: «{kind}» không hợp lệ — chỉ nhận {', '.join(TYPES)}")
            row["type"] = kind
            cases.append(row)
        sheets.append({"name": name, "cases": cases})
    clean["devtest"] = {"sheets": sheets}
    if SMOKE_SHEET.lower() in seen:
        raise SpecError(f"devtest.sheets: không đặt tên sheet «{SMOKE_SHEET}» (tên này dành cho smoke test)")
    smoke = spec.get("smoke")
    if smoke is not None:
        sections = []
        for i, section in enumerate(_list(smoke, "sections", "smoke")):
            path = f"smoke.sections[{i}]"
            cases = []
            for j, case in enumerate(_list(section, "cases", path)):
                cpath = f"{path}.cases[{j}]"
                cases.append({"id": _field(case, "id", cpath), "case": _field(case, "case", cpath),
                              "expected": _field(case, "expected", cpath), "note": _field(case, "note", cpath, False)})
            sections.append({"id": _field(section, "id", path), "title": _field(section, "title", path),
                             "cases": cases})
        clean["smoke"] = {"sections": sections}
    return clean


# ---------------------------------------------------------------- bảng tính tối giản

def col_letter(number):
    """1 → A, 27 → AA."""
    letters = ""
    while number:
        number, rest = divmod(number - 1, 26)
        letters = chr(65 + rest) + letters
    return letters


def quote(text):
    """Giá trị thuộc tính XML (không kèm dấu nháy ngoài)."""
    return escape(_clean(text), {chr(34): "&quot;"})


def _clean(text):
    """Bỏ ký tự điều khiển mà XML 1.0 không cho phép."""
    return re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f￾￿]", "", text)


class Sheet:
    def __init__(self, name, widths):
        self.name, self.widths = name, widths
        self.cells = {}      # (hàng, cột) → (loại, giá trị, kiểu)
        self.merges = []
        self.freeze_rows = 0
        self.row_heights = {}
        self.validations = []   # (vùng, danh sách)

    def put(self, row, col, value, style, kind=None):
        if kind is None:
            kind = "empty" if value in (None, "") else "bool" if isinstance(value, bool) else \
                "num" if isinstance(value, (int, float)) else "str"
        self.cells[(row, col)] = (kind, value, style)

    def fill(self, r1, c1, r2, c2, style):
        """Ô trống có kiểu (để viền / nền phủ hết vùng gộp)."""
        for row in range(r1, r2 + 1):
            for col in range(c1, c2 + 1):
                self.cells.setdefault((row, col), ("empty", None, style))

    def merge(self, r1, c1, r2, c2, style=None):
        if (r1, c1) == (r2, c2):
            return
        if style is not None:
            self.fill(r1, c1, r2, c2, style)
        self.merges.append(f"{col_letter(c1)}{r1}:{col_letter(c2)}{r2}")

    def xml(self, selected=False):
        rows = {}
        for (row, col), cell in self.cells.items():
            rows.setdefault(row, {})[col] = cell
        last_row = max(rows, default=1)
        last_col = max((col for (_, col) in self.cells), default=1)
        out = ['<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
               '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">',
               f'<dimension ref="A1:{col_letter(last_col)}{last_row}"/>']
        view = '<sheetView workbookViewId="0"' + (' tabSelected="1"' if selected else "")
        if self.freeze_rows:
            out.append(f'<sheetViews>{view}><pane ySplit="{self.freeze_rows}" topLeftCell="A{self.freeze_rows + 1}" '
                       'activePane="bottomLeft" state="frozen"/><selection pane="bottomLeft" '
                       f'activeCell="A{self.freeze_rows + 1}" sqref="A{self.freeze_rows + 1}"/></sheetView></sheetViews>')
        else:
            out.append(f"<sheetViews>{view}/></sheetViews>")
        out.append('<sheetFormatPr defaultRowHeight="15"/>')
        out.append("<cols>" + "".join(
            f'<col min="{i}" max="{i}" width="{width}" customWidth="1"/>' for i, width in enumerate(self.widths, 1))
            + "</cols>")
        out.append("<sheetData>")
        for row in sorted(rows):
            height = self.row_heights.get(row)
            attrs = f' ht="{height}" customHeight="1"' if height else ""
            out.append(f'<row r="{row}"{attrs}>')
            for col in sorted(rows[row]):
                kind, value, style = rows[row][col]
                ref = f"{col_letter(col)}{row}"
                if kind == "str":
                    out.append(f'<c r="{ref}" s="{style}" t="inlineStr"><is><t xml:space="preserve">'
                               f"{escape(_clean(str(value)))}</t></is></c>")
                elif kind == "bool":
                    out.append(f'<c r="{ref}" s="{style}" t="b"><v>{1 if value else 0}</v></c>')
                elif kind == "num":
                    out.append(f'<c r="{ref}" s="{style}"><v>{value}</v></c>')
                elif kind == "formula":
                    formula, cached = value
                    if isinstance(cached, str):     # công thức trả chữ: ghi sẵn giá trị để trình xem trước hiện đúng
                        out.append(f'<c r="{ref}" s="{style}" t="str"><f>{escape(formula)}</f>'
                                   f"<v>{escape(_clean(cached))}</v></c>")
                    else:
                        out.append(f'<c r="{ref}" s="{style}"><f>{escape(formula)}</f><v>{cached}</v></c>')
                else:
                    out.append(f'<c r="{ref}" s="{style}"/>')
            out.append("</row>")
        out.append("</sheetData>")
        if self.merges:
            out.append(f'<mergeCells count="{len(self.merges)}">'
                       + "".join(f'<mergeCell ref="{ref}"/>' for ref in self.merges) + "</mergeCells>")
        if self.validations:
            out.append(f'<dataValidations count="{len(self.validations)}">' + "".join(
                f'<dataValidation type="list" allowBlank="1" showErrorMessage="1" sqref="{ref}">'
                f'<formula1>"{escape(",".join(items))}"</formula1></dataValidation>'
                for ref, items in self.validations) + "</dataValidations>")
        out.append('<pageMargins left="0.7" right="0.7" top="0.75" bottom="0.75" header="0.3" footer="0.3"/>')
        out.append("</worksheet>")
        return "".join(out)


STYLES_XML = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">
<fonts count="3">
<font><sz val="10"/><name val="Arial"/><family val="2"/></font>
<font><b/><sz val="10"/><name val="Arial"/><family val="2"/></font>
<font><b/><sz val="14"/><name val="Arial"/><family val="2"/></font>
</fonts>
<fills count="4">
<fill><patternFill patternType="none"/></fill>
<fill><patternFill patternType="gray125"/></fill>
<fill><patternFill patternType="solid"><fgColor rgb="FFD9E1F2"/><bgColor indexed="64"/></patternFill></fill>
<fill><patternFill patternType="solid"><fgColor rgb="FFF2F2F2"/><bgColor indexed="64"/></patternFill></fill>
</fills>
<borders count="2">
<border><left/><right/><top/><bottom/><diagonal/></border>
<border><left style="thin"><color auto="1"/></left><right style="thin"><color auto="1"/></right><top style="thin"><color auto="1"/></top><bottom style="thin"><color auto="1"/></bottom><diagonal/></border>
</borders>
<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>
<cellXfs count="6">
<xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>
<xf numFmtId="0" fontId="1" fillId="2" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment horizontal="center" vertical="center" wrapText="1"/></xf>
<xf numFmtId="0" fontId="0" fillId="0" borderId="1" xfId="0" applyBorder="1" applyAlignment="1"><alignment horizontal="left" vertical="top" wrapText="1"/></xf>
<xf numFmtId="0" fontId="0" fillId="0" borderId="1" xfId="0" applyBorder="1" applyAlignment="1"><alignment horizontal="center" vertical="top" wrapText="1"/></xf>
<xf numFmtId="0" fontId="2" fillId="0" borderId="0" xfId="0" applyFont="1" applyAlignment="1"><alignment horizontal="center" vertical="center"/></xf>
<xf numFmtId="0" fontId="1" fillId="3" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment horizontal="left" vertical="top" wrapText="1"/></xf>
</cellXfs>
<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles>
</styleSheet>"""


# ---------------------------------------------------------------- bố cục hai mẫu của team

def build_dev_sheet(entry, tester):
    sheet = Sheet(entry["name"], DEV_WIDTHS)
    sheet.freeze_rows = 2
    sheet.row_heights = {1: 24, 2: 24}
    for col, (top, bottom) in enumerate(zip(DEV_HEADER_1, DEV_HEADER_2), 1):
        sheet.put(1, col, top, S_HEADER)
        sheet.put(2, col, bottom, S_HEADER)
    for col in (1, 2, 3, 4, 8, 9, 10):
        sheet.merge(1, col, 2, col, S_HEADER)
    sheet.merge(1, 5, 1, 7, S_HEADER)
    sheet.merge(1, 11, 1, 12, S_HEADER)

    row = 3
    previous = None
    start = {}      # cột → hàng đầu của đoạn gộp đang mở
    keys = {}       # cột → khoá của đoạn gộp đang mở

    def close(upto):
        for col, first in start.items():
            sheet.merge(first, col, upto, col, S_BODY)
        start.clear()
        keys.clear()

    for case in entry["cases"]:
        if previous is not None and case["module"] != previous["module"]:
            close(row - 1)
            row += 1    # một hàng trống giữa các module
        key_a = (case["module"],)
        key_b = key_a + (case["group"],)
        key_c = key_b + (case["screen"],)
        wanted = {1: key_a, 2: key_b, 3: key_c, 4: key_c}
        for col, key in wanted.items():
            if col in keys and keys[col] != key:
                sheet.merge(start[col], col, row - 1, col, S_BODY)
                del start[col], keys[col]
            if col not in keys:
                keys[col], start[col] = key, row
                value = {1: case["module"], 2: case["group"], 3: case["screen"], 4: case["description"]}[col]
                sheet.put(row, col, value, S_BODY)
            elif col == 4 and case["description"] and not sheet.cells[(start[4], 4)][1]:
                sheet.put(start[4], 4, case["description"], S_BODY)
        for col, value, style in ((5, case["type"], S_CENTER), (6, case["case"], S_BODY),
                                  (7, case["expected"], S_BODY), (8, "Done", S_CENTER), (9, tester, S_BODY),
                                  (10, "", S_BODY), (11, True, S_CENTER), (12, "", S_BODY)):
            sheet.put(row, col, value, style, "empty" if value == "" else None)
        for col in (1, 2, 3, 4):
            sheet.fill(row, col, row, col, S_BODY)
        previous = case
        row += 1
    close(row - 1)
    return sheet


def smoke_id(value):
    return value if value.startswith("[") else f"[{value}]"


def build_smoke_sheet(smoke, tester):
    sheet = Sheet(SMOKE_SHEET, SMOKE_WIDTHS)
    sheet.freeze_rows = 2
    sheet.row_heights = {1: 28, 2: 24}
    sheet.put(1, 1, "SMOKE TEST SAU DEPLOY", S_TITLE)
    sheet.merge(1, 1, 1, 7)
    for col, text in enumerate(SMOKE_HEADER, 1):
        sheet.put(2, col, text, S_HEADER)
    row = 3
    for section in smoke["sections"]:
        sheet.put(row, 1, section["id"], S_SECTION)
        sheet.put(row, 2, section["title"], S_SECTION)
        sheet.merge(row, 2, row, len(SMOKE_HEADER), S_SECTION)
        sheet.fill(row, 1, row, 1, S_SECTION)
        row += 1
        for case in section["cases"]:
            for col, value, style in ((1, smoke_id(case["id"]), S_CENTER), (2, case["case"], S_BODY),
                                      (3, case["expected"], S_BODY), (4, "", S_CENTER), (5, tester, S_BODY),
                                      (6, "", S_BODY), (7, case["note"], S_BODY), (8, "", S_CENTER),
                                      (9, "", S_BODY)):
                sheet.put(row, col, value, style)
            row += 1
    last = row - 1
    sheet.validations.append((f"D3:D{last}", SMOKE_STATUSES))
    row += 1    # hàng trống rồi khối tổng hợp
    sheet.put(row, 1, "Kết quả", S_HEADER)    # cột A / B như mẫu
    sheet.put(row, 2, "Round 1", S_HEADER)
    first = row + 1
    for label in SMOKE_STATUSES:
        row += 1
        sheet.put(row, 1, label, S_BODY)
        sheet.put(row, 2, (f'COUNTIF($D$3:$D${last},"{label}")', 0), S_CENTER, "formula")
    row += 1
    sheet.put(row, 1, "Tổng", S_SECTION)
    sheet.put(row, 2, (f"SUM(B{first}:B{row - 1})", 0), S_SECTION, "formula")
    return sheet


# ---------------------------------------------------------------- đóng gói .xlsx

def build_workbook(spec, tester):
    """Bytes của file .xlsx."""
    sheets = [build_dev_sheet(entry, tester) for entry in spec["devtest"]["sheets"]]
    if spec.get("smoke"):
        sheets.append(build_smoke_sheet(spec["smoke"], tester))
    return pack(sheets, STYLES_XML, spec["task"], tester)


def pack(sheets, styles_xml, title, creator, active=0):
    """Đóng gói các Sheet + styles.xml thành bytes .xlsx (dùng chung cho devtest và testcase)."""
    ns = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    rel = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    pkg = "http://schemas.openxmlformats.org/package/2006/relationships"
    head = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
    count = len(sheets)
    parts = {
        "[Content_Types].xml": head + '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
        + "".join(f'<Override PartName="/xl/worksheets/sheet{i}.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
                  for i in range(1, count + 1))
        + '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
        '<Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-package.core-properties+xml"/>'
        "</Types>",
        "_rels/.rels": head + f'<Relationships xmlns="{pkg}">'
        f'<Relationship Id="rId1" Type="{rel}/officeDocument" Target="xl/workbook.xml"/>'
        '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties" Target="docProps/core.xml"/>'
        "</Relationships>",
        "docProps/core.xml": head + '<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
        'xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:dcterms="http://purl.org/dc/terms/" '
        'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">'
        f"<dc:title>{escape(_clean(title))}</dc:title><dc:creator>{escape(_clean(creator))}</dc:creator>"
        f'<dcterms:created xsi:type="dcterms:W3CDTF">{date.today().isoformat()}T00:00:00Z</dcterms:created>'
        "</cp:coreProperties>",
        "xl/workbook.xml": head + f'<workbook xmlns="{ns}" xmlns:r="{rel}"><bookViews><workbookView activeTab="{active}"/></bookViews><sheets>'
        + "".join(f'<sheet name="{quote(s.name)}" sheetId="{i}" r:id="rId{i}"/>'
                  for i, s in enumerate(sheets, 1))
        + '</sheets><calcPr calcId="191029" fullCalcOnLoad="1"/></workbook>',
        "xl/_rels/workbook.xml.rels": head + f'<Relationships xmlns="{pkg}">'
        + "".join(f'<Relationship Id="rId{i}" Type="{rel}/worksheet" Target="worksheets/sheet{i}.xml"/>'
                  for i in range(1, count + 1))
        + f'<Relationship Id="rId{count + 1}" Type="{rel}/styles" Target="styles.xml"/></Relationships>',
        "xl/styles.xml": styles_xml,
    }
    for i, sheet in enumerate(sheets, 1):
        parts[f"xl/worksheets/sheet{i}.xml"] = sheet.xml(selected=(i == active + 1))
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, text in parts.items():
            archive.writestr(name, text.encode("utf-8"))
    return buffer.getvalue()


# ---------------------------------------------------------------- tester, thư mục, tên file

def _git(cwd, *args):
    try:
        ran = subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True, encoding="utf-8",
                             errors="replace", timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return ran.stdout.strip() if ran.returncode == 0 else None


def _setting(policy, key):
    value = policy.get("devtest", {}).get(key, "")
    return value.strip() if isinstance(value, str) else ""


def resolve_tester(spec, cli_value, policy, cwd):
    """spec → --tester → [devtest] tester → git config user.name → rỗng."""
    for value in (spec.get("tester"), cli_value, _setting(policy, "tester")):
        if value and value.strip():
            return value.strip()
    return _git(cwd, "config", "user.name") or ""


def resolve_out_dir(cli_value, policy, cwd):
    """--out → [devtest] out_dir → <repo>/docs/devtest (ngoài repo git: <cwd>/docs/devtest)."""
    repo = Path(_git(cwd, "rev-parse", "--show-toplevel") or cwd)
    chosen = cli_value or _setting(policy, "out_dir")
    if not chosen:
        return repo / "docs" / "devtest"
    path = Path(chosen).expanduser()
    return path if path.is_absolute() else repo / path


def slugify(text):
    plain = unicodedata.normalize("NFKD", text.replace("đ", "d").replace("Đ", "D"))
    plain = "".join(ch for ch in plain if not unicodedata.combining(ch)).lower()
    return re.sub(r"[^a-z0-9]+", "-", plain).strip("-")[:50].rstrip("-") or "task"


def write_unique(folder, stem, data):
    """Ghi <stem>.xlsx; trùng tên thì <stem>-2.xlsx, -3… Không bao giờ ghi đè (mở chế độ 'x')."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    number = 1
    while True:
        path = folder / (f"{stem}.xlsx" if number == 1 else f"{stem}-{number}.xlsx")
        try:
            with open(path, "xb") as handle:
                handle.write(data)
            return path
        except FileExistsError:
            number += 1


def generate(raw_spec, out_dir, tester_cli=None, policy=None, cwd=None, today=None):
    """Kiểm tra spec, dựng và lưu file. Trả về (đường dẫn, tester, thống kê). Ném SpecError."""
    policy = policy if policy is not None else config.load_layered("policy.toml")
    cwd = cwd or Path.cwd()
    spec = validate_spec(raw_spec)
    tester = resolve_tester(spec, tester_cli, policy, cwd)
    folder = resolve_out_dir(out_dir, policy, cwd)
    stem = f"{(today or date.today()).isoformat()}-{slugify(spec['task'])}-devtest"
    path = write_unique(folder, stem, build_workbook(spec, tester))
    return path, tester, stats(spec)


def stats(spec):
    sheets = []
    for entry in spec["devtest"]["sheets"]:
        by_type = {kind: sum(1 for c in entry["cases"] if c["type"] == kind) for kind in TYPES}
        sheets.append({"name": entry["name"], "total": len(entry["cases"]), **by_type})
    smoke = spec.get("smoke")
    return {"sheets": sheets,
            "smoke_cases": sum(len(s["cases"]) for s in smoke["sections"]) if smoke else 0,
            "smoke_sections": len(smoke["sections"]) if smoke else 0}
