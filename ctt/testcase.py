"""/token-tools:testcase — bộ test case (.xlsx) theo mẫu TestReport: sheet "Test Report" tổng hợp, mỗi module một sheet
test case, sheet "Evidence". Không cần thư viện ngoài (bộ ghi OOXML của devtest).

- `build_workbook(spec)`  spec JSON (do model soạn, xem `validate_spec`) → bytes .xlsx. Cột ID và Current Result là công
  thức nhưng **ghi sẵn giá trị** (ID `<module>_1..N`) để trình xem trước / Protected View vẫn hiện ID.
- `read_spec(path)`       file test case có sẵn (đã qua review) → spec JSON để sửa vòng sau: giữ nguyên chữ cột
  Dependence / Test data (comment review) / Note, tách Procedure thành từng bước.
"""
import re
from datetime import date
from pathlib import Path

from ctt import autotest, config
from ctt.devtest import Sheet, col_letter, pack, slugify, write_unique

PRESETS = {   # nền tảng → (môi trường vòng 1, cột kết quả vòng 1, môi trường vòng 2, cột kết quả vòng 2)
    "web": ("Window 10", ["Chrome", "Firefox"], "Window 10", ["Chrome"]),
    "mobile": ("Mobile App", ["Android", "iOS"], "Mobile App", ["Android / iOS"]),
    "api": ("Postman", ["API"], "Postman", ["API"]),
}
RESULTS = ["Pass", "Fail", "Untest", "N/A"]
PRIORITIES = ["1", "2", "3"]
HEADER_TOP, HEADER_BOTTOM, PRE_ROW, DATA_START = 7, 10, 11, 12
SHEET_NAME_BAD = re.compile(r"[\[\]:*?/\\]")

# Chỉ số kiểu ô (cellXfs) trong STYLES_XML
(X_DEFAULT, X_LABEL, X_GREEN, X_TEXT, X_CENTER, X_TESTDATA, X_HDR, X_HDR_ROUND, X_L1, X_L1_TITLE, X_L2, X_L2_TITLE,
 X_PRE_B, X_PRE_C, X_PRE_D, X_TITLE, X_RLABEL, X_NAVY, X_NAVY_LEFT, X_RCELL, X_RCELL_LEFT, X_COVER_LABEL,
 X_COVER_VALUE, X_EVI_HDR, X_EVI_TEXT, X_EVI_IMG, X_EVI_NO, X_COUNT_HDR) = range(28)
# Mẫu "round4" (Times New Roman, 4 vòng + Final Result, Severity, cột Dev)
(R_TEXT, R_CENTER, R_HDR, R_PRIO_HDR, R_PRIO, R_PASS, R_FAIL, R_REOPEN, R_PENDING, R_NA, R_TOTAL, R_COVER, R_RESULT,
 R_OKNOK, R_L1, R_L2, R_LABEL, R_LINK, S_TITLE, S_BANNER, S_HDR, S_CELL, S_RESULT, S_PCT) = range(28, 52)
TEMPLATES = ("testreport", "round4")
R4_STATUSES = ["Pass", "Fail", "ReOpen", "Pending", "N/A"]
R4_PRIORITY = {"1": "High", "2": "Medium", "3": "Low"}
R4_SEVERITY = ["Critical", "Major", "Minor"]
R4_LINKS = [(3, "Link tài liệu ", "docs"), (4, "Link figma", "figma"), (6, "Link tài liệu:", "docs2"),
            (7, "Link giao diện trong tài liệu ", "ui"), (8, "Tài khoản ", "account"), (9, "Link MT", "mt")]

STYLES_XML = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">
<numFmts count="1"><numFmt numFmtId="164" formatCode="0.00"/></numFmts>
<fonts count="22">
<font><sz val="10"/><name val="Tahoma"/><family val="2"/></font>
<font><b/><sz val="10"/><name val="Tahoma"/><family val="2"/></font>
<font><b/><sz val="10"/><color rgb="FFFFFFFF"/><name val="Tahoma"/><family val="2"/></font>
<font><i/><sz val="10"/><color rgb="FF008000"/><name val="Tahoma"/><family val="2"/></font>
<font><b/><sz val="10"/><color rgb="FF3F3F76"/><name val="Tahoma"/><family val="2"/></font>
<font><sz val="10"/><color rgb="FF3F3F76"/><name val="Tahoma"/><family val="2"/></font>
<font><b/><i/><sz val="10"/><color rgb="FF3F3F76"/><name val="Tahoma"/><family val="2"/></font>
<font><b/><i/><sz val="10"/><color rgb="FF0563C1"/><name val="Tahoma"/><family val="2"/></font>
<font><b/><sz val="20"/><name val="Tahoma"/><family val="2"/></font>
<font><b/><sz val="10"/><color rgb="FF993300"/><name val="Tahoma"/><family val="2"/></font>
<font><b/><sz val="10"/><color rgb="FF0000FF"/><name val="Tahoma"/><family val="2"/></font>
<font><b/><sz val="11"/><color rgb="FFFFFFFF"/><name val="Tahoma"/><family val="2"/></font>
<font><i/><sz val="11"/><color rgb="FF808080"/><name val="Tahoma"/><family val="2"/></font>
<font><sz val="11"/><name val="Tahoma"/><family val="2"/></font>
<font><sz val="12"/><name val="Times New Roman"/><family val="1"/></font>
<font><b/><sz val="12"/><name val="Times New Roman"/><family val="1"/></font>
<font><b/><sz val="12"/><color rgb="FFCC0000"/><name val="Times New Roman"/><family val="1"/></font>
<font><b/><sz val="11"/><name val="Times New Roman"/><family val="1"/></font>
<font><b/><sz val="12"/><color rgb="FFFF0000"/><name val="Times New Roman"/><family val="1"/></font>
<font><sz val="11"/><name val="Times New Roman"/><family val="1"/></font>
<font><b/><sz val="15"/><name val="Tahoma"/><family val="2"/></font>
<font><b/><sz val="13"/><name val="Times New Roman"/><family val="1"/></font>
</fonts>
<fills count="22">
<fill><patternFill patternType="none"/></fill>
<fill><patternFill patternType="gray125"/></fill>
<fill><patternFill patternType="solid"><fgColor rgb="FFFFFFFF"/><bgColor indexed="64"/></patternFill></fill>
<fill><patternFill patternType="solid"><fgColor rgb="FFFFCC99"/><bgColor indexed="64"/></patternFill></fill>
<fill><patternFill patternType="solid"><fgColor rgb="FFE2EFD9"/><bgColor indexed="64"/></patternFill></fill>
<fill><patternFill patternType="solid"><fgColor rgb="FF4472C4"/><bgColor indexed="64"/></patternFill></fill>
<fill><patternFill patternType="solid"><fgColor rgb="FF5B9BD5"/><bgColor indexed="64"/></patternFill></fill>
<fill><patternFill patternType="solid"><fgColor rgb="FF000080"/><bgColor indexed="64"/></patternFill></fill>
<fill><patternFill patternType="solid"><fgColor rgb="FF2F5496"/><bgColor indexed="64"/></patternFill></fill>
<fill><patternFill patternType="solid"><fgColor rgb="FFFCE5CD"/><bgColor indexed="64"/></patternFill></fill>
<fill><patternFill patternType="solid"><fgColor rgb="FFB4E4E8"/><bgColor indexed="64"/></patternFill></fill>
<fill><patternFill patternType="solid"><fgColor rgb="FFCFE2F3"/><bgColor indexed="64"/></patternFill></fill>
<fill><patternFill patternType="solid"><fgColor rgb="FF7AD592"/><bgColor indexed="64"/></patternFill></fill>
<fill><patternFill patternType="solid"><fgColor rgb="FFFF0000"/><bgColor indexed="64"/></patternFill></fill>
<fill><patternFill patternType="solid"><fgColor rgb="FFC00000"/><bgColor indexed="64"/></patternFill></fill>
<fill><patternFill patternType="solid"><fgColor rgb="FFFFFF00"/><bgColor indexed="64"/></patternFill></fill>
<fill><patternFill patternType="solid"><fgColor rgb="FFD8D8D8"/><bgColor indexed="64"/></patternFill></fill>
<fill><patternFill patternType="solid"><fgColor rgb="FF6699FF"/><bgColor indexed="64"/></patternFill></fill>
<fill><patternFill patternType="solid"><fgColor rgb="FFD9EAD3"/><bgColor indexed="64"/></patternFill></fill>
<fill><patternFill patternType="solid"><fgColor rgb="FFC9DAF8"/><bgColor indexed="64"/></patternFill></fill>
<fill><patternFill patternType="solid"><fgColor rgb="FFFF9900"/><bgColor indexed="64"/></patternFill></fill>
<fill><patternFill patternType="solid"><fgColor rgb="FFFFC7CE"/><bgColor indexed="64"/></patternFill></fill>
</fills>
<borders count="2">
<border><left/><right/><top/><bottom/><diagonal/></border>
<border><left style="thin"><color auto="1"/></left><right style="thin"><color auto="1"/></right><top style="thin"><color auto="1"/></top><bottom style="thin"><color auto="1"/></bottom><diagonal/></border>
</borders>
<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>
<cellXfs count="52">
<xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>
<xf numFmtId="0" fontId="1" fillId="2" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment horizontal="left" vertical="bottom" wrapText="1"/></xf>
<xf numFmtId="0" fontId="3" fillId="2" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment horizontal="left" vertical="center" wrapText="1"/></xf>
<xf numFmtId="0" fontId="0" fillId="2" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment horizontal="left" vertical="center" wrapText="1"/></xf>
<xf numFmtId="0" fontId="0" fillId="2" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment horizontal="center" vertical="center" wrapText="1"/></xf>
<xf numFmtId="0" fontId="3" fillId="2" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment horizontal="left" vertical="center" wrapText="1"/></xf>
<xf numFmtId="0" fontId="2" fillId="5" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment horizontal="center" vertical="center" wrapText="1"/></xf>
<xf numFmtId="0" fontId="2" fillId="6" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment horizontal="center" vertical="center" wrapText="1"/></xf>
<xf numFmtId="0" fontId="5" fillId="3" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment horizontal="center" vertical="center" wrapText="1"/></xf>
<xf numFmtId="0" fontId="4" fillId="3" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment horizontal="left" vertical="center"/></xf>
<xf numFmtId="0" fontId="5" fillId="4" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment horizontal="center" vertical="center" wrapText="1"/></xf>
<xf numFmtId="0" fontId="4" fillId="4" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment horizontal="left" vertical="center"/></xf>
<xf numFmtId="0" fontId="4" fillId="2" borderId="0" xfId="0" applyFont="1" applyFill="1" applyAlignment="1"><alignment vertical="bottom" wrapText="1"/></xf>
<xf numFmtId="0" fontId="6" fillId="2" borderId="0" xfId="0" applyFont="1" applyFill="1" applyAlignment="1"><alignment vertical="bottom" wrapText="1"/></xf>
<xf numFmtId="0" fontId="7" fillId="2" borderId="0" xfId="0" applyFont="1" applyFill="1" applyAlignment="1"><alignment vertical="bottom" wrapText="1"/></xf>
<xf numFmtId="0" fontId="8" fillId="0" borderId="0" xfId="0" applyFont="1" applyAlignment="1"><alignment horizontal="center" vertical="bottom"/></xf>
<xf numFmtId="0" fontId="9" fillId="0" borderId="1" xfId="0" applyFont="1" applyBorder="1" applyAlignment="1"><alignment horizontal="left" vertical="center" wrapText="1"/></xf>
<xf numFmtId="0" fontId="2" fillId="7" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment horizontal="center" vertical="bottom" wrapText="1"/></xf>
<xf numFmtId="0" fontId="2" fillId="7" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment horizontal="left" vertical="bottom"/></xf>
<xf numFmtId="0" fontId="0" fillId="0" borderId="1" xfId="0" applyBorder="1" applyAlignment="1"><alignment horizontal="center" vertical="center"/></xf>
<xf numFmtId="0" fontId="0" fillId="0" borderId="1" xfId="0" applyBorder="1" applyAlignment="1"><alignment horizontal="left" vertical="center" wrapText="1"/></xf>
<xf numFmtId="0" fontId="9" fillId="0" borderId="0" xfId="0" applyFont="1"/>
<xf numFmtId="164" fontId="10" fillId="0" borderId="0" xfId="0" applyNumberFormat="1" applyFont="1" applyAlignment="1"><alignment horizontal="right" vertical="bottom"/></xf>
<xf numFmtId="0" fontId="11" fillId="8" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment horizontal="center" vertical="center" wrapText="1"/></xf>
<xf numFmtId="0" fontId="13" fillId="0" borderId="1" xfId="0" applyFont="1" applyBorder="1" applyAlignment="1"><alignment horizontal="left" vertical="center" wrapText="1"/></xf>
<xf numFmtId="0" fontId="12" fillId="0" borderId="1" xfId="0" applyFont="1" applyBorder="1" applyAlignment="1"><alignment horizontal="left" vertical="center" wrapText="1"/></xf>
<xf numFmtId="0" fontId="13" fillId="0" borderId="1" xfId="0" applyFont="1" applyBorder="1" applyAlignment="1"><alignment horizontal="center" vertical="center"/></xf>
<xf numFmtId="0" fontId="1" fillId="2" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment horizontal="center" vertical="center" wrapText="1"/></xf>
<xf numFmtId="0" fontId="14" fillId="2" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment horizontal="left" vertical="center" wrapText="1"/></xf>
<xf numFmtId="0" fontId="14" fillId="2" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment horizontal="center" vertical="center" wrapText="1"/></xf>
<xf numFmtId="0" fontId="15" fillId="10" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment horizontal="center" vertical="center" wrapText="1"/></xf>
<xf numFmtId="0" fontId="16" fillId="9" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment horizontal="center" vertical="center" wrapText="1"/></xf>
<xf numFmtId="0" fontId="15" fillId="11" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment horizontal="center" vertical="center" wrapText="1"/></xf>
<xf numFmtId="0" fontId="14" fillId="12" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment horizontal="center" vertical="center"/></xf>
<xf numFmtId="0" fontId="14" fillId="13" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment horizontal="center" vertical="center"/></xf>
<xf numFmtId="0" fontId="14" fillId="14" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment horizontal="center" vertical="center"/></xf>
<xf numFmtId="0" fontId="14" fillId="15" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment horizontal="center" vertical="center"/></xf>
<xf numFmtId="0" fontId="14" fillId="16" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment horizontal="center" vertical="center"/></xf>
<xf numFmtId="0" fontId="15" fillId="17" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment horizontal="center" vertical="center" wrapText="1"/></xf>
<xf numFmtId="0" fontId="15" fillId="18" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment horizontal="center" vertical="center" wrapText="1"/></xf>
<xf numFmtId="0" fontId="15" fillId="19" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment horizontal="center" vertical="center"/></xf>
<xf numFmtId="0" fontId="18" fillId="2" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment horizontal="center" vertical="center"/></xf>
<xf numFmtId="0" fontId="15" fillId="20" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment horizontal="left" vertical="center" wrapText="1"/></xf>
<xf numFmtId="0" fontId="15" fillId="11" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment horizontal="left" vertical="center" wrapText="1"/></xf>
<xf numFmtId="0" fontId="19" fillId="2" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment horizontal="left" vertical="center" wrapText="1"/></xf>
<xf numFmtId="0" fontId="14" fillId="0" borderId="0" xfId="0" applyFont="1" applyAlignment="1"><alignment horizontal="left" vertical="center" wrapText="1"/></xf>
<xf numFmtId="0" fontId="21" fillId="0" borderId="0" xfId="0" applyFont="1" applyAlignment="1"><alignment horizontal="center" vertical="center"/></xf>
<xf numFmtId="0" fontId="20" fillId="15" borderId="0" xfId="0" applyFont="1" applyFill="1" applyAlignment="1"><alignment horizontal="center" vertical="center"/></xf>
<xf numFmtId="0" fontId="1" fillId="10" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment horizontal="center" vertical="center" wrapText="1"/></xf>
<xf numFmtId="0" fontId="0" fillId="2" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment horizontal="center" vertical="center"/></xf>
<xf numFmtId="0" fontId="0" fillId="21" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment horizontal="center" vertical="center"/></xf>
<xf numFmtId="10" fontId="0" fillId="2" borderId="1" xfId="0" applyNumberFormat="1" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment horizontal="center" vertical="center"/></xf>
</cellXfs>
<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles>
</styleSheet>"""


class SpecError(ValueError):
    """Spec sai: thông báo tiếng Việt, luôn nêu đường dẫn trường."""


# ---------------------------------------------------------------- kiểm tra spec

def _text(value, path, required=True):
    if value is None or value == "":
        if required:
            raise SpecError(f"{path}: không được để trống")
        return ""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        value = str(value)
    if not isinstance(value, str):
        raise SpecError(f"{path}: cần là chuỗi văn bản")
    return value.strip()


def _lines(value, path, required=True):
    """Chuỗi hoặc danh sách chuỗi → danh sách dòng (bỏ dòng rỗng)."""
    if isinstance(value, str):
        items = [value]
    elif isinstance(value, list) and all(isinstance(x, str) for x in value):
        items = value
    elif value is None and not required:
        return []
    else:
        raise SpecError(f"{path}: cần là chuỗi hoặc danh sách chuỗi")
    items = [x.strip() for x in items if x and x.strip()]
    if required and not items:
        raise SpecError(f"{path}: không được để trống")
    return items


def _rounds(spec):
    platform = spec.get("platform", "web")
    if platform not in PRESETS:
        raise SpecError(f"platform: chỉ nhận {' | '.join(PRESETS)} (đang «{platform}»)")
    env1, res1, env2, res2 = PRESETS[platform]
    custom = spec.get("rounds") or {}
    if not isinstance(custom, dict):
        raise SpecError("rounds: cần là đối tượng {env1, results1, env2, results2}")
    env1 = _text(custom.get("env1", env1), "rounds.env1")
    env2 = _text(custom.get("env2", env2), "rounds.env2")
    res1 = _lines(custom.get("results1", res1), "rounds.results1")
    res2 = _lines(custom.get("results2", res2), "rounds.results2")
    if len(res1) > 6 or len(res2) > 6:
        raise SpecError("rounds: tối đa 6 cột kết quả mỗi vòng")
    return {"platform": platform, "env1": env1, "results1": res1, "env2": env2, "results2": res2}


def validate_spec(spec):
    if not isinstance(spec, dict):
        raise SpecError("spec: cần là một đối tượng JSON {…}")
    project = spec.get("project") or {}
    if not isinstance(project, dict):
        raise SpecError("project: cần là đối tượng {name, code, …}")
    template = spec.get("template") or "testreport"
    if template not in TEMPLATES:
        raise SpecError(f"template: chỉ nhận {' | '.join(TEMPLATES)} (đang «{template}»)")
    qa = _lines(spec.get("qa"), "qa", False) if spec.get("qa") is not None else []
    out = {"project": {k: _text(project.get(k), f"project.{k}", False)
                       for k in ("name", "code", "creator", "reviewer", "approver", "notes", "issue_date", "version")},
           "template": template, "qa": qa, "rounds": _rounds(spec), "modules": []}
    out["project"]["name"] = _text(project.get("name"), "project.name")
    modules = spec.get("modules")
    if not isinstance(modules, list) or not modules:
        raise SpecError("modules: cần là danh sách có ít nhất 1 module")
    names, codes = set(), set()
    for mi, module in enumerate(modules):
        where = f"modules[{mi}]"
        if not isinstance(module, dict):
            raise SpecError(f"{where}: cần là đối tượng {{sheet, code, sections}}")
        code = _text(module.get("code"), f"{where}.code")
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.\-]*", code):
            raise SpecError(f"{where}.code: chỉ chữ không dấu, số, _ . - (đang «{code}») — mã này là tiền tố ID case")
        sheet = _text(module.get("sheet") or code, f"{where}.sheet")
        if SHEET_NAME_BAD.search(sheet) or len(sheet) > 31:
            raise SpecError(f"{where}.sheet: tên sheet ≤ 31 ký tự, không chứa [ ] : * ? / \\ (đang «{sheet}»)")
        if sheet.lower() in names or sheet.lower() in ("test report", "evidence", "summary"):
            raise SpecError(f"{where}.sheet: trùng tên sheet «{sheet}»")
        if code in codes:
            raise SpecError(f"{where}.code: trùng mã module «{code}»")
        names.add(sheet.lower())
        codes.add(code)
        pre = module.get("precondition")
        pre = _lines(pre, f"{where}.precondition", False) if pre is not None else []
        entry = {"sheet": sheet, "code": code, "name": _text(module.get("name"), f"{where}.name", False) or sheet,
                 "requirement": _text(module.get("requirement"), f"{where}.requirement", False),
                 "creator": _text(module.get("creator"), f"{where}.creator", False) or out["project"]["creator"],
                 "create_date": _text(module.get("create_date"), f"{where}.create_date", False),
                 "precondition": (pre + ["", "", ""])[:3] if pre else ["Tiền điều kiện", "", ""],
                 "environment": _text(module.get("environment"), f"{where}.environment", False),
                 "links": {}, "sections": []}
        links = module.get("links") or {}
        if not isinstance(links, dict):
            raise SpecError(f"{where}.links: cần là đối tượng {{docs, figma, ui, account, mt}}")
        for key, value in links.items():
            if key not in {k for _, _, k in R4_LINKS}:
                raise SpecError(f"{where}.links.{key}: chỉ nhận " + ", ".join(k for _, _, k in R4_LINKS))
            entry["links"][key] = _text(value, f"{where}.links.{key}", False)
        sections = module.get("sections")
        if not isinstance(sections, list) or not sections:
            raise SpecError(f"{where}.sections: cần là danh sách có ít nhất 1 mục")
        total = 0
        for si, section in enumerate(sections):
            spath = f"{where}.sections[{si}]"
            if not isinstance(section, dict):
                raise SpecError(f"{spath}: cần là đối tượng {{title, level, cases}}")
            level = section.get("level", 1)
            if level not in (1, 2):
                raise SpecError(f"{spath}.level: chỉ nhận 1 (mục lớn I., II.) hoặc 2 (mục con 1., 2.)")
            cases = section.get("cases", [])
            if not isinstance(cases, list):
                raise SpecError(f"{spath}.cases: cần là danh sách")
            items = []
            for ci, case in enumerate(cases):
                cpath = f"{spath}.cases[{ci}]"
                if not isinstance(case, dict):
                    raise SpecError(f"{cpath}: cần là đối tượng {{description, procedure, expected}}")
                priority = case.get("priority")
                priority = _text(priority, f"{cpath}.priority", False)
                if priority and priority.split(".")[0] not in PRIORITIES:
                    raise SpecError(f"{cpath}.priority: chỉ nhận 1, 2, 3 (đang «{priority}»)")
                evidence = case.get("evidence")
                if evidence not in (None, False, True) and not isinstance(evidence, str):
                    raise SpecError(f"{cpath}.evidence: true hoặc chuỗi mô tả")
                items.append({"description": _text(case.get("description"), f"{cpath}.description"),
                              "dependence": _text(case.get("dependence"), f"{cpath}.dependence", False),
                              "procedure": _lines(case.get("procedure"), f"{cpath}.procedure"),
                              "test_data": _text(case.get("test_data"), f"{cpath}.test_data", False),
                              "expected": _lines(case.get("expected"), f"{cpath}.expected"),
                              "priority": priority.split(".")[0] if priority else "",
                              "note": _text(case.get("note"), f"{cpath}.note", False),
                              "evidence": evidence if evidence else None})
            total += len(items)
            entry["sections"].append({"title": _text(section.get("title"), f"{spath}.title"), "level": level,
                                      "cases": items})
        if not total:
            raise SpecError(f"{where}: chưa có test case nào")
        out["modules"].append(entry)
    return out


# ---------------------------------------------------------------- dựng sheet

def numbered(steps):
    """['Truy cập …', '2. Nhập …'] → '1. Truy cập …\\n2. Nhập …' (bỏ số cũ rồi đánh lại)."""
    strip = re.compile(r"^\s*\d+[.)]\s*")
    return "\n".join(f"{i}. {strip.sub('', step)}" for i, step in enumerate(steps, 1))


def height(texts, widths):
    lines = 1
    for text, width in zip(texts, widths):
        if text:
            lines = max(lines, sum(max(1, -(-len(seg) // max(1, int(width * 1.1)))) for seg in str(text).split("\n")))
    return round(min(409, max(30, 13.5 * lines + 6)), 2)


def layout(rounds, with_priority):
    """→ dict cột (số) và độ rộng: A..F cố định, [Priority], vòng 1, vòng 2, Current, Bug, Note."""
    cols = {"id": 1, "description": 2, "dependence": 3, "procedure": 4, "test_data": 5, "expected": 6}
    widths = [21, 34.13, 25.63, 49.13, 25.63, 33.38]
    nxt = 7
    if with_priority:
        cols["priority"] = nxt
        widths.append(9)
        nxt += 1
    for rnd in (1, 2):
        results = rounds[f"results{rnd}"]
        cols[f"r{rnd}"] = list(range(nxt, nxt + len(results)))
        widths += [11] * len(results)
        nxt += len(results)
        cols[f"r{rnd}_tester"], cols[f"r{rnd}_date"] = nxt, nxt + 1
        widths += [12, 10.25]
        nxt += 2
    for key, width in (("current", 11.75), ("bug", 21.25), ("note", 38.63)):
        cols[key] = nxt
        widths.append(width)
        nxt += 1
    return cols, widths


def current_formula(result_cols, row):
    first, last = col_letter(result_cols[0]), col_letter(result_cols[-1])
    if len(result_cols) == 1:
        return f'IF({first}{row}="","",{first}{row})'
    rng = f"{first}{row}:{last}{row}"
    return (f'IF(COUNTIF({rng},"Fail")>0,"Fail",IF(COUNTIF({rng},"Pass")>0,"Pass",'
            f'IF(COUNTIF({rng},"N/A")>0,"N/A","")))')


def build_module_sheet(module, rounds, today):
    with_priority = any(c["priority"] for s in module["sections"] for c in s["cases"])
    cols, widths = layout(rounds, with_priority)
    last = cols["note"]
    sheet = Sheet(module["sheet"], widths)
    sheet.freeze_rows = HEADER_BOTTOM
    put = sheet.put
    # khối thông tin hàng 2–3
    put(2, 1, "Module Code", X_LABEL)
    put(2, 2, module["code"], X_GREEN)
    sheet.merge(2, 2, 2, 3, X_GREEN)
    put(2, 4, "Create by", X_LABEL)
    put(2, 5, module["creator"], X_LABEL)
    put(2, 6, "Review by", X_LABEL)
    put(2, 7, "", X_LABEL)
    put(3, 1, "Test requirement", X_LABEL)
    put(3, 2, module["requirement"], X_TEXT)
    sheet.merge(3, 2, 3, 3, X_TEXT)
    put(3, 4, "Create date", X_LABEL)
    put(3, 5, module["create_date"] or today.strftime("%d/%m/%Y"), X_TEXT)
    put(3, 6, "Review date", X_LABEL)
    put(3, 7, "", X_LABEL)
    sheet.row_heights.update({2: 23.25, 3: max(24.75, 13.5 * (-(-len(module["requirement"]) // 40)) + 6)})
    # hàng tiêu đề 7–10
    for key, label in (("id", "ID"), ("description", "Test Case Description"),
                       ("dependence", "Inter-test case Dependence"), ("procedure", "Test Case Procedure"),
                       ("test_data", "Test data"), ("expected", "Expected Output"), ("priority", "Priority"),
                       ("current", "Curent Result"), ("bug", "Bug Code"), ("note", "Note")):
        if key in cols:
            put(HEADER_TOP, cols[key], label, X_HDR)
            sheet.merge(HEADER_TOP, cols[key], HEADER_BOTTOM, cols[key], X_HDR)
    for rnd in (1, 2):
        res = cols[f"r{rnd}"]
        first, tester, day = res[0], cols[f"r{rnd}_tester"], cols[f"r{rnd}_date"]
        put(7, first, f"Round {rnd}", X_HDR_ROUND)
        sheet.merge(7, first, 7, day, X_HDR_ROUND)
        put(8, first, rounds[f"env{rnd}"], X_HDR_ROUND)
        sheet.merge(8, first, 8, day, X_HDR_ROUND)
        put(9, first, "Result", X_HDR_ROUND)
        sheet.merge(9, first, 9, res[-1], X_HDR_ROUND)
        for col, label in zip(res, rounds[f"results{rnd}"]):
            put(10, col, label, X_HDR)
        put(9, tester, "Tester", X_HDR)
        sheet.merge(9, tester, 10, tester, X_HDR)
        put(9, day, "Date", X_HDR)
        sheet.merge(9, day, 10, day, X_HDR)
    sheet.row_heights[10] = 25.5
    # hàng 11: tiền điều kiện
    pre = module["precondition"]
    put(PRE_ROW, 2, pre[0], X_PRE_B)
    put(PRE_ROW, 3, pre[1], X_PRE_C)
    put(PRE_ROW, 4, pre[2], X_PRE_D)
    sheet.row_heights[PRE_ROW] = height(pre, [34, 25, 49])
    # dữ liệu
    row, number, evidence = DATA_START, 0, []
    result_cols = cols["r1"] + cols["r2"]
    for section in module["sections"]:
        fill, title = (X_L1, X_L1_TITLE) if section["level"] == 1 else (X_L2, X_L2_TITLE)
        for col in range(1, last + 1):
            put(row, col, "", fill)
        put(row, 2, section["title"], title)
        sheet.row_heights[row] = 15.75
        row += 1
        for case in section["cases"]:
            number += 1
            case_id = f"{module['code']}_{number}"
            procedure = numbered(case["procedure"])
            expected = "\n".join(case["expected"])
            f_col = col_letter(cols["expected"])
            put(row, 1, (f'IF(AND({f_col}{row}="",{f_col}{row}=""),"",$B$2&"_"&ROW()-{DATA_START}-'
                         f'COUNTBLANK(${f_col}${DATA_START + 1}:{f_col}{row}))', case_id), X_CENTER, "formula")
            put(row, 2, case["description"], X_TEXT)
            put(row, 3, case["dependence"], X_TEXT)
            put(row, 4, procedure, X_TEXT)
            put(row, 5, case["test_data"], X_TESTDATA)
            put(row, 6, expected, X_TEXT)
            if "priority" in cols:
                put(row, cols["priority"], int(case["priority"]) if case["priority"] else "", X_CENTER)
            for col in result_cols + [cols["r1_tester"], cols["r1_date"], cols["r2_tester"], cols["r2_date"]]:
                put(row, col, "", X_CENTER)
            put(row, cols["current"], (current_formula(cols["r1"], row), ""), X_CENTER, "formula")
            put(row, cols["bug"], "", X_TEXT)
            put(row, cols["note"], case["note"], X_TEXT)
            sheet.row_heights[row] = height([case["description"], case["dependence"], procedure, case["test_data"],
                                             expected], [34, 25, 49, 25, 33])
            if case["evidence"]:
                evidence.append((case_id, case))
            row += 1
    end = row - 1
    current = col_letter(cols["current"])
    for col, label in enumerate(["Pass", "Fail", "Untested", "N/A", "Number of Test cases"], 1):
        put(4, col, label, X_COUNT_HDR)
    put(5, 1, (f'COUNTIF({current}{DATA_START}:{current}{end},"Pass")', 0), X_RCELL, "formula")
    put(5, 2, (f'COUNTIF({current}{DATA_START}:{current}{end},"Fail")', 0), X_RCELL, "formula")
    put(5, 3, ("E5-A5-B5-D5", number), X_RCELL, "formula")
    put(5, 4, (f'COUNTIF({current}{DATA_START}:{current}{end},"N/A")', 0), X_RCELL, "formula")
    put(5, 5, (f"COUNTA($D${DATA_START}:$D${end})", number), X_RCELL, "formula")
    sheet.validations = [(" ".join(f"{col_letter(c)}{DATA_START}:{col_letter(c)}{end}" for c in result_cols),
                          RESULTS)]
    if "priority" in cols:
        sheet.validations.append((f"{col_letter(cols['priority'])}{DATA_START}:{col_letter(cols['priority'])}{end}",
                                  PRIORITIES))
    return sheet, number, evidence


def build_report_sheet(spec, modules, totals, today):
    sheet = Sheet("Test Report", [3, 16, 40, 14, 12, 12, 12, 16])
    put = sheet.put
    put(1, 2, "TEST REPORT", X_TITLE)
    sheet.merge(1, 2, 1, 8)
    project = spec["project"]
    version = project["version"] or "v1.0"
    rows = [("Project Name", project["name"], "Creator", project["creator"]),
            ("Project Code", project["code"], "Reviewer", project["reviewer"]),
            ("Document Code", (f'C4&"_"&"Test Report"&"_"&"{version}"', f"{project['code']}_Test Report_{version}"),
             "Approver", project["approver"]),
            ("Notes", project["notes"], "Issue Date", project["issue_date"] or today.strftime("%d/%m/%Y"))]
    for i, (a, b, c, d) in enumerate(rows):
        r = 3 + i
        put(r, 2, a, X_RLABEL)
        put(r, 3, b, X_GREEN, "formula" if isinstance(b, tuple) else None)
        sheet.merge(r, 3, r, 4, X_GREEN)
        put(r, 5, c, X_RLABEL)
        sheet.merge(r, 5, r, 6, X_RLABEL)
        put(r, 7, d, X_GREEN)
        sheet.merge(r, 7, r, 8, X_GREEN)
        sheet.row_heights[r] = 30
    for col, label in enumerate(["No", "Module code", "Pass", "Fail", "Untested", "N/A", "Number of  test cases"], 2):
        put(10, col, label, X_NAVY)
    row = 11
    for no, (module, count) in enumerate(zip(modules, totals), 1):
        ref = "'" + module["sheet"].replace("'", "''") + "'"
        put(row, 2, no, X_RCELL)
        put(row, 3, f"{module['name']} ({module['code']})", X_RCELL_LEFT)
        for col, (cell, cached) in enumerate((("A5", 0), ("B5", 0), ("C5", count), ("D5", 0), ("E5", count)), 4):
            put(row, col, (f"{ref}!{cell}", cached), X_RCELL, "formula")
        sheet.row_heights[row] = 30
        row += 1
    first, last = 11, row - 1
    row += 1
    total = sum(totals)
    put(row, 2, "", X_NAVY)
    put(row, 3, "Sub total", X_NAVY_LEFT)
    for col, cached in zip(range(4, 9), (0, 0, total, 0, total)):
        letter = col_letter(col)
        put(row, col, (f"SUM({letter}{first}:{letter}{last})", cached), X_NAVY, "formula")
    sub = row
    for offset, label, formula in ((2, "Test coverage", f"IFERROR((D{sub}+E{sub})*100/(H{sub}-G{sub}),0)"),
                                   (3, "Test successful coverage", f"IFERROR(D{sub}*100/(H{sub}-G{sub}),0)")):
        put(sub + offset, 3, label, X_COVER_LABEL)
        put(sub + offset, 5, (formula, 0), X_COVER_VALUE, "formula")
        put(sub + offset, 6, "%", X_COVER_LABEL)
    return sheet


def build_evidence_sheet(evidence):
    sheet = Sheet("Evidence", [6, 55, 70, 45])
    for col, label in enumerate(["STT", "Nội dung công việc", "Hình ảnh\n(Evidence Production)", "Ghi chú"], 1):
        sheet.put(1, col, label, X_EVI_HDR)
    sheet.row_heights[1] = 30
    for i, (case_id, case) in enumerate(evidence, 1):
        detail = case["evidence"] if isinstance(case["evidence"], str) else ""
        sheet.put(i + 1, 1, i, X_EVI_NO)
        sheet.put(i + 1, 2, f"[{case_id}] {case['description']}" + (f"\n{detail}" if detail else ""), X_EVI_TEXT)
        sheet.put(i + 1, 3, "<Chèn ảnh chụp khi thực thi>", X_EVI_IMG)
        sheet.put(i + 1, 4, "", X_EVI_TEXT)
        sheet.row_heights[i + 1] = 200 if i <= 20 else 60
    return sheet


# ---------------------------------------------------------------- mẫu "round4": 4 vòng + Final Result, Summary

R4_WIDTHS = [9.63, 31.25, 14.88, 29.25, 39.88, 12, 12, 12, 12.63, 12.63, 12.63, 12.63, 13, 26, 14, 14, 26]
R4_HEADER_ROW, R4_START = 11, 12
R4_ROUND_COLS = [9, 10, 11, 12]          # I..L
R4_FINAL = 13                           # M
R4_STATUS_STYLES = [R_PASS, R_FAIL, R_REOPEN, R_PENDING, R_NA]


def r4_condition(case):
    parts = [case["dependence"]] + ([f"Dữ liệu test: {case['test_data']}"] if case["test_data"] else [])
    return "\n".join(p for p in parts if p)


def build_round4_sheet(module, qa):
    sheet = Sheet(module["sheet"], R4_WIDTHS)
    sheet.freeze_rows = R4_HEADER_ROW
    put = sheet.put
    # khối thông tin + link
    put(2, 1, "Chi tiết", R_LABEL)
    put(2, 2, module["requirement"], R_LINK)
    put(3, 1, "Môi trường", R_LABEL)
    put(3, 2, module["environment"], R_LINK)
    for row, label, key in R4_LINKS:
        put(row, 3, label, R_LINK)
        put(row, 4, module["links"].get(key, ""), R_LINK)
    # dữ liệu
    row, number = R4_START, 0
    priorities = {"High": 0, "Medium": 0, "Low": 0}
    for section in module["sections"]:
        style = R_L1 if section["level"] == 1 else R_L2
        for col in range(2, 6):
            put(row, col, "", style)
        put(row, 2, section["title"], style)
        sheet.row_heights[row] = 18
        row += 1
        for case in section["cases"]:
            number += 1
            prio = R4_PRIORITY.get(case["priority"], "")
            if prio:
                priorities[prio] += 1
            condition, steps, expected = r4_condition(case), numbered(case["procedure"]), "\n".join(case["expected"])
            put(row, 1, (f'IF(E{row}="","","["&SUBTOTAL(3,$E${R4_START}:E{row})&"]")', f"[{number}]"), R_CENTER,
                "formula")
            put(row, 2, case["description"], R_TEXT)
            put(row, 3, condition, R_TEXT)
            put(row, 4, steps, R_TEXT)
            put(row, 5, expected, R_TEXT)
            put(row, 6, prio, R_CENTER)
            for col in (7, 8, *R4_ROUND_COLS):
                put(row, col, "", R_CENTER)
            put(row, R4_FINAL, (f'IFERROR(LOOKUP("zzz",I{row}:L{row}),"-")', "-"), R_CENTER, "formula")
            put(row, 14, case["note"], R_TEXT)
            for col in (15, 16, 17):
                put(row, col, "", R_TEXT)
            sheet.row_heights[row] = height([case["description"], condition, steps, expected], [31, 15, 29, 40])
            row += 1
    end = row - 1
    # khối thống kê hàng 1–10
    put(1, 6, "Priority", R_PRIO_HDR)
    put(1, 7, ("SUM(G2:G4)", sum(priorities.values())), R_PRIO_HDR, "formula")
    for r, label in zip((2, 3, 4), ("High", "Medium", "Low")):
        put(r, 6, label, R_PRIO)
        put(r, 7, (f"COUNTIF(F${R4_START}:F${end},$F{r})", priorities[label]), R_PRIO, "formula")
    put(5, 6, "Severity", R_PRIO_HDR)
    put(5, 7, ("SUM(G6:G8)", 0), R_PRIO_HDR, "formula")
    for r, label in zip((6, 7, 8), R4_SEVERITY):
        put(r, 6, label, R_PRIO)
        put(r, 7, (f"COUNTIF(G${R4_START}:G${end},$F{r})", 0), R_PRIO, "formula")
    put(1, 8, "TT/R", R_HDR)
    for col, label in zip([*R4_ROUND_COLS, R4_FINAL], ["Round 1", "Round 2", "Round 3", "Round 4", "Final Result"]):
        letter = col_letter(col)
        put(1, col, label, R_HDR)
        for r, status in enumerate(R4_STATUSES, 2):
            put(r, col, (f"COUNTIF({letter}${R4_START}:{letter}${end},$H{r})", 0), R_CENTER, "formula")
        put(7, col, (f"SUM({letter}2:{letter}6)", 0), R_CENTER, "formula")
        put(8, col, (f'IFERROR(ROUND(({letter}2+{letter}3+{letter}4)*100/({letter}7-{letter}6),2)&"%","-")', "-"),
            R_CENTER, "formula")
        put(9, col, (f'IFERROR(ROUND({letter}2*100/({letter}7-{letter}6-{letter}5),2)&"%","-")', "-"), R_CENTER,
            "formula")
        put(10, col, (f'IF({letter}8={letter}9,"OK","NOK")', "OK"), R_OKNOK, "formula")
    for r, (status, style) in enumerate(zip(R4_STATUSES, R4_STATUS_STYLES), 2):
        put(r, 8, status, style)
    put(7, 8, "Tổng", R_TOTAL)
    put(8, 8, "Test coverage", R_COVER)
    put(9, 8, "Test successful coverage", R_COVER)
    put(10, 8, "Result", R_RESULT)
    # tiêu đề bảng hàng 11
    for col, label in enumerate(["ID", "TC Name", "Condition", "Steps", "Expected Result", "TC Priority",
                                 "Bug Severity", "QA", "Round 1", "Round 2", "Round 3", "Round 4", "Final Result",
                                 "QA Note", "Dev Assign", "Fix Bug Status", "Dev Note"], 1):
        put(R4_HEADER_ROW, col, label, R_HDR)
    sheet.row_heights[R4_HEADER_ROW] = 33
    rng = lambda letter: f"{letter}{R4_START}:{letter}{end}"   # noqa: E731
    sheet.validations = [(" ".join(rng(col_letter(c)) for c in R4_ROUND_COLS), R4_STATUSES),
                         (rng("F"), list(R4_PRIORITY.values())), (rng("G"), R4_SEVERITY)]
    if qa:
        sheet.validations.append((rng("H"), qa))
    return sheet, number, priorities


def build_summary_sheet(spec, modules):
    sheet = Sheet("Summary", [26, 14, 14, 14, 14, 14])
    put = sheet.put
    put(1, 1, spec["project"]["name"], S_TITLE)
    sheet.merge(1, 1, 1, 6)
    put(3, 1, "Tổng hợp kết quả kiểm thử", S_BANNER)
    sheet.merge(3, 1, 3, 6, S_BANNER)
    refs = ["'" + m["sheet"].replace("'", "''") + "'" for m in modules]
    for col, label in enumerate(["Round code", "Round 1", "Round 2", "Round 3", "Round 4", "Final Result"], 1):
        put(4, col, label, S_HDR)
    for offset, (label, src_row) in enumerate(zip([*R4_STATUSES, "Total"], range(2, 8))):
        row = 5 + offset
        put(row, 1, label, S_HDR)
        for col, src in zip(range(2, 7), [*R4_ROUND_COLS, R4_FINAL]):
            letter = col_letter(src)
            put(row, col, ("+".join(f"{ref}!{letter}{src_row}" for ref in refs), 0), S_CELL, "formula")
    for row, label in ((11, "Test coverage"), (12, "Test successful coverage"), (13, "Result")):
        put(row, 1, label, S_HDR)
    for col in range(2, 7):
        c = col_letter(col)
        put(11, col, (f'IF({c}10=0,"-",ROUND(({c}5+{c}6+{c}7)/({c}10-{c}9),4))', "-"), S_PCT, "formula")
        put(12, col, (f'IF({c}10=0,"-",ROUND({c}5/({c}10-{c}9-{c}8),4))', "-"), S_PCT, "formula")
        put(13, col, (f'IF({c}12=1,"OK","NOK")', "NOK"), S_RESULT, "formula")
    for top, title, label, rows in ((15, "Tổng hợp mức độ ưu tiên", "Priority", (2, 3, 4)),
                                    (22, "Tổng hợp mức độ nghiêm trọng", "Severity", (6, 7, 8))):
        put(top, 1, title, S_BANNER)
        sheet.merge(top, 1, top, 3, S_BANNER)
        for col, text in enumerate([label, "Thống kê", "Tỉ lệ"], 1):
            put(top + 1, col, text, S_HDR)
        names = ["High", "Medium", "Low"] if label == "Priority" else R4_SEVERITY
        total_row = top + 5
        for i, (name, src_row) in enumerate(zip(names, rows)):
            row = top + 2 + i
            cached = sum(m["_priorities"].get(name, 0) for m in modules) if label == "Priority" else 0
            put(row, 1, name, S_CELL)
            put(row, 2, ("+".join(f"{ref}!G{src_row}" for ref in refs), cached), S_CELL, "formula")
            put(row, 3, (f"IFERROR(B{row}/$B${total_row},0)", 0), S_PCT, "formula")
        cached_total = sum(sum(m["_priorities"].values()) for m in modules) if label == "Priority" else 0
        put(total_row, 1, "Result", S_HDR)
        put(total_row, 2, (f"SUM(B{top + 2}:B{top + 4})", cached_total), S_CELL, "formula")
        put(total_row, 3, (f"SUM(C{top + 2}:C{top + 4})", 1 if cached_total else 0), S_PCT, "formula")
    return sheet


def build_round4_workbook(spec):
    sheets, totals = [], []
    for module in spec["modules"]:
        sheet, count, priorities = build_round4_sheet(module, spec["qa"])
        module["_priorities"] = priorities
        sheets.append(sheet)
        totals.append(count)
    data = pack([build_summary_sheet(spec, spec["modules"]), *sheets], STYLES_XML, spec["project"]["name"],
                spec["project"]["creator"], active=1)
    return data, totals


def build_workbook(raw_spec, today=None):
    """→ (bytes .xlsx, spec đã kiểm, thống kê)."""
    today = today or date.today()
    spec = validate_spec(raw_spec)
    if spec["template"] == "round4":
        data, totals = build_round4_workbook(spec)
        return data, spec, {"template": "round4", "evidence": 0, "total": sum(totals),
                            "modules": [{"sheet": m["sheet"], "code": m["code"], "cases": n,
                                         "sections": len(m["sections"]), "ids": f"[1]..[{n}]"}
                                        for m, n in zip(spec["modules"], totals)]}
    module_sheets, totals, evidence = [], [], []
    for module in spec["modules"]:
        sheet, count, items = build_module_sheet(module, spec["rounds"], today)
        module_sheets.append(sheet)
        totals.append(count)
        evidence += items
    sheets = [build_report_sheet(spec, spec["modules"], totals, today), *module_sheets,
              build_evidence_sheet(evidence)]
    data = pack(sheets, STYLES_XML, spec["project"]["name"], spec["project"]["creator"], active=1)
    return data, spec, {"template": "testreport",
                        "modules": [{"sheet": m["sheet"], "code": m["code"], "cases": n, "sections": len(m["sections"]),
                                     "ids": f"{m['code']}_1..{m['code']}_{n}"}
                                    for m, n in zip(spec["modules"], totals)],
                        "total": sum(totals), "evidence": len(evidence)}


# ---------------------------------------------------------------- cấu hình, ghi file

DEFAULTS = {"creator": "", "out_dir": "", "platform": "web", "template": "testreport", "qa": []}


def profiles(policy):
    """Tên các profile trong [testcase.profiles] (vd web-app, agent-app)."""
    found = (policy.get("testcase") or {}).get("profiles") or {}
    return sorted(k for k, v in found.items() if isinstance(v, dict)) if isinstance(found, dict) else []


def settings(policy=None, profile=None):
    """[testcase] chung, rồi [testcase.profiles.<profile>] đè lên. Profile chọn bằng tham số lệnh
    (`/token-tools:testcase web-app …`), không phụ thuộc tên thư mục repo trên từng máy. Mẫu / nền tảng của profile đi
    theo plugin (defaults); tài khoản, QA thì mỗi người khai thêm vào profile đó trong policy riêng của máy."""
    policy = policy if policy is not None else config.load_layered("policy.toml")
    base = dict(policy.get("testcase") or {})
    base.pop("profiles", None)
    override = {}
    if profile:
        available = profiles(policy)
        key = next((name for name in available if name.lower() == profile.lower()), None)
        if key is None:
            raise SpecError(f"profile «{profile}» chưa có — đang có: {', '.join(available) or '(chưa khai profile nào)'}"
                            " (khai trong [testcase.profiles.<tên>] của policy)")
        override = policy["testcase"]["profiles"][key]
        profile = key
    merged = config.deep_merge(base, override) if override else base
    out = {k: merged.get(k, v) for k, v in DEFAULTS.items()}
    out["environments"] = merged.get("environments", {}) if isinstance(merged.get("environments"), dict) else {}
    out["profile"] = profile or ""
    return out


# 0.36: tài khoản test bằng tham chiếu biến môi trường. Trong policy ghi `${env:TÊN_BIẾN}` thay cho mật khẩu; profile
# khi đó chép được cho cả nhóm, giá trị thật nằm ở biến môi trường của từng máy và không đi qua model.
ENV_REF = re.compile(r"\$\{env:([A-Za-z_][A-Za-z0-9_]*)\}")
_SECRET_KEY = re.compile(r"pass|mật\s*khẩu|mat_?khau|secret|token|otp", re.I)
_TYPED_PASSWORD = re.compile(r"\S+@\S+\s*/\s*[^\s<$]\S*")   # email/mật khẩu gõ thẳng (không phải <chỗ trống>, ${env:…})


def _strings(value, where=""):
    """(vị trí, chuỗi) của mọi chuỗi trong bảng / danh sách lồng nhau."""
    if isinstance(value, str):
        yield where, value
    elif isinstance(value, dict):
        for key, item in value.items():
            yield from _strings(item, f"{where}.{key}" if where else str(key))
    elif isinstance(value, list):
        for index, item in enumerate(value):
            yield from _strings(item, f"{where}[{index}]")


def env_report(environments, environ=None):
    """{"refs": {tên biến: đã đặt chưa}, "plain": [vị trí có mật khẩu gõ thẳng]} — không bao giờ trả giá trị."""
    import os
    environ = os.environ if environ is None else environ
    refs, plain = {}, []
    for where, text in _strings(environments):
        names = ENV_REF.findall(text)
        for name in names:
            refs[name] = bool(environ.get(name))
        key = where.rsplit(".", 1)[-1]
        if not names and text.strip() and "<" not in text and (_SECRET_KEY.search(key) or _TYPED_PASSWORD.search(text)):
            plain.append(where)
    return {"refs": dict(sorted(refs.items())), "plain": plain}


def resolve_env(value, environ=None):
    """`value` với mọi `${env:TÊN}` thay bằng giá trị biến môi trường. Thiếu biến → SpecError kể tên, không thay gì."""
    import os
    environ = os.environ if environ is None else environ
    missing = sorted({name for _, text in _strings(value) for name in ENV_REF.findall(text) if not environ.get(name)})
    if missing:
        raise SpecError(f"chưa đặt biến môi trường: {', '.join(missing)} — đặt biến rồi chạy lại, hoặc bỏ --resolve-env "
                        "để giữ nguyên tham chiếu trong file")

    def swap(item):
        if isinstance(item, str):
            return ENV_REF.sub(lambda match: environ[match.group(1)], item)
        if isinstance(item, dict):
            return {key: swap(inner) for key, inner in item.items()}
        if isinstance(item, list):
            return [swap(inner) for inner in item]
        return item
    return swap(value)


def generate(raw_spec, out_dir=None, policy=None, cwd=None, today=None, profile=None):
    """Kiểm spec, dựng và lưu file (không ghi đè). → (đường dẫn, thống kê). Ném SpecError.
    Profile: tham số `profile`, rồi trường "profile" trong spec."""
    today = today or date.today()
    cwd = Path(cwd or Path.cwd())
    if profile is None and isinstance(raw_spec, dict) and raw_spec.get("profile"):
        profile = str(raw_spec["profile"])
    conf = settings(policy, profile)
    if isinstance(raw_spec, dict):
        raw_spec = dict(raw_spec)
        raw_spec.setdefault("platform", conf["platform"])
        raw_spec.setdefault("template", conf["template"])
        if conf["qa"] and not raw_spec.get("qa"):
            raw_spec["qa"] = list(conf["qa"])
        project = dict(raw_spec.get("project") or {})
        if conf["creator"] and not project.get("creator"):
            project["creator"] = conf["creator"]
        raw_spec["project"] = project
    data, spec, stats = build_workbook(raw_spec, today)
    chosen = out_dir or conf["out_dir"]
    folder = Path(chosen).expanduser() if chosen else cwd / "docs" / "testcase"
    if not folder.is_absolute():
        folder = cwd / folder
    prefix = "TestReport" if spec["template"] == "testreport" else "Test Report"
    stem = f"{prefix}_{slugify(spec['project']['name']).replace('-', '_')}_{today.isoformat()}"
    return write_unique(folder, stem, data), stats


# ---------------------------------------------------------------- đọc ngược (vòng review)

STEP_SPLIT = re.compile(r"\n(?=\s*\d+[.)]\s)")


def split_steps(text):
    steps = [re.sub(r"^\s*\d+[.)]\s*", "", part).strip() for part in STEP_SPLIT.split(text or "")]
    return [s for s in steps if s]


def read_spec(path):
    """File test case có sẵn → spec JSON (để sửa theo review rồi dựng lại). Giữ nguyên chữ Dependence / Test data /
    Note / Expected; đếm ô kết quả đã điền để cảnh báo (dựng lại sẽ để trống vùng kết quả)."""
    sheets = autotest.read_xlsx(path) if str(path).lower().endswith((".xlsx", ".xlsm")) else autotest.read_any(path)
    spec = {"project": {}, "modules": [], "filled_results": 0}
    report = next((s for s in sheets if autotest.plain(s.name) == "test report"), None)
    if report:
        labels = {autotest.plain(report.value(r, 2)): report.value(r, 3) for r in range(1, 10)}
        spec["project"] = {k: v for k, v in (("name", labels.get("project name")), ("code", labels.get("project code")),
                                             ("notes", labels.get("notes"))) if v}
    platforms = set()
    for sheet in sheets:
        table = autotest.read_cases(sheet)
        if not table:
            continue
        code = sheet.value(2, 2) if autotest.plain(sheet.value(2, 1)) == "module code" else ""
        requirement = sheet.value(3, 2) if autotest.plain(sheet.value(3, 1)) == "test requirement" else ""
        sections, current, seen = [], None, (None, None)
        for case in table["cases"]:
            key = (case.get("section") or None, case.get("group") or None)
            if key != seen:
                if key[0] and key[0] != seen[0]:
                    current = {"title": key[0], "level": 1, "cases": []}
                    sections.append(current)
                if key[1]:
                    current = {"title": key[1], "level": 2, "cases": []}
                    sections.append(current)
                seen = key
            if current is None:
                current = {"title": "I. Test case", "level": 1, "cases": []}
                sections.append(current)
            item = {"id": case["id"], "description": case.get("title", ""),
                    "procedure": split_steps(case.get("steps", "")) or [case.get("steps", "")],
                    "expected": case.get("expected", "")}
            for field, source in (("dependence", "precondition"), ("test_data", "data"), ("note", "note")):
                if case.get(source):
                    item[field] = case[source]
            if case.get("priority", "").lstrip("P") in PRIORITIES:
                item["priority"] = case["priority"].lstrip("P")
            current["cases"].append(item)
        cols = [c["col"] for c in table["run_columns"] if c["kind"] == "result"]
        spec["filled_results"] += sum(1 for case in table["cases"] for c in cols if sheet.raw(case["row"], c))
        platforms |= {p for c in table["run_columns"] for p in c["platforms"]}
        spec["modules"].append({"sheet": sheet.name.strip()[:31], "code": code or slugify(sheet.name).replace("-", "_"),
                                "requirement": requirement,
                                "sections": [s for s in sections if s["cases"] or s["level"] == 1]})
    if not spec["modules"]:
        raise autotest.AutotestError(f"{Path(path).name}: không tìm thấy sheet test case nào")
    spec["platform"] = "mobile" if platforms & {"android", "ios"} else "web"
    max_round = max((c["round"] for s in sheets for t in [autotest.read_cases(s)] if t
                     for c in t["run_columns"] if c["kind"] == "result"), default=1)
    spec["template"] = "round4" if max_round >= 3 else "testreport"
    return spec
