# -*- coding: utf-8 -*-
"""
极简 XLSX 读写（纯标准库，无需 openpyxl / pandas / 任何 pip 安装）

只覆盖生词本需要的功能：
  - 读取第一张工作表的全部单元格文本
  - 写出带表头样式、列宽、冻结首行、筛选的表格

xlsx 本质是一个 zip 包，里面是几份 XML，这里手写这几分 XML 即可。

    from xlsx_lite import read_rows, write_rows
    rows = read_rows("词汇本.xlsx")        # [[...], ...]
    write_rows("词汇本.xlsx", rows, headers=[...], widths=[...])
"""
from __future__ import annotations

import re
import zipfile
from xml.etree import ElementTree as ET
from xml.sax.saxutils import escape

NS_MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
CELL_REF = re.compile(r"^([A-Z]+)(\d+)$")


def col_to_index(col: str) -> int:
    """A -> 0, B -> 1, AA -> 26"""
    n = 0
    for ch in col:
        n = n * 26 + (ord(ch) - 64)
    return n - 1


def index_to_col(i: int) -> str:
    """0 -> A, 25 -> Z, 26 -> AA"""
    s = ""
    i += 1
    while i > 0:
        i, r = divmod(i - 1, 26)
        s = chr(65 + r) + s
    return s


def _localname(tag: str) -> str:
    return tag.split("}")[-1]


# --------------------------------------------------------------------------
# 读
# --------------------------------------------------------------------------
def read_rows(path: str) -> list[list[str]]:
    """读出第一张工作表的可见内容，返回二维字符串列表（已裁掉尾部空单元格）。"""
    with zipfile.ZipFile(path) as z:
        names = set(z.namelist())

        # 1) 共享字符串表
        shared: list[str] = []
        if "xl/sharedStrings.xml" in names:
            root = ET.fromstring(z.read("xl/sharedStrings.xml"))
            for si in root:
                if _localname(si.tag) != "si":
                    continue
                parts = []
                for node in si.iter():
                    if _localname(node.tag) == "t" and node.text:
                        parts.append(node.text)
                shared.append("".join(parts))

        # 2) 第一张工作表
        sheet_path = None
        for cand in sorted(n for n in names if n.startswith("xl/worksheets/sheet") and n.endswith(".xml")):
            sheet_path = cand
            break
        if sheet_path is None:
            return []

        root = ET.fromstring(z.read(sheet_path))
        grid: dict[int, dict[int, str]] = {}
        max_row = 0
        for row in root.iter():
            if _localname(row.tag) != "row":
                continue
            r_attr = row.get("r")
            if r_attr and r_attr.isdigit():
                r_idx = int(r_attr) - 1
            else:
                r_idx = max_row
            for c in row:
                if _localname(c.tag) != "c":
                    continue
                ref = c.get("r") or ""
                m = CELL_REF.match(ref)
                if not m:
                    continue
                c_idx = col_to_index(m.group(1))
                ctype = c.get("t")
                val = ""
                if ctype == "inlineStr":
                    texts = [n.text for n in c.iter() if _localname(n.tag) == "t" and n.text]
                    val = "".join(texts)
                else:
                    v = None
                    for n in c:
                        if _localname(n.tag) == "v":
                            v = n.text
                            break
                    if v is None:
                        texts = [n.text for n in c.iter() if _localname(n.tag) == "t" and n.text]
                        val = "".join(texts)
                    elif ctype == "s":
                        try:
                            val = shared[int(v)]
                        except (ValueError, IndexError):
                            val = v
                    else:
                        val = v
                grid.setdefault(r_idx, {})[c_idx] = val
            max_row = max(max_row, r_idx + 1)

        rows: list[list[str]] = []
        for r in range(max_row):
            cells = grid.get(r, {})
            if not cells:
                rows.append([])
                continue
            width = max(cells) + 1
            rows.append([str(cells.get(i, "")) for i in range(width)])
        # 去掉末尾整行空行
        while rows and not any((c or "").strip() for c in rows[-1]):
            rows.pop()
        return rows


# --------------------------------------------------------------------------
# 写
# --------------------------------------------------------------------------
STYLES_XML = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<styleSheet xmlns="%s">
<fonts count="3">
<font><sz val="11"/><color rgb="FF000000"/><name val="微软雅黑"/><charset val="134"/></font>
<font><b/><sz val="11"/><color rgb="FFFFFFFF"/><name val="微软雅黑"/><charset val="134"/></font>
<font><b/><sz val="11"/><color rgb="FF000000"/><name val="微软雅黑"/><charset val="134"/></font>
</fonts>
<fills count="3">
<fill><patternFill patternType="none"/></fill>
<fill><patternFill patternType="gray125"/></fill>
<fill><patternFill patternType="solid"><fgColor rgb="FF2F5597"/><bgColor indexed="64"/></patternFill></fill>
</fills>
<borders count="2">
<border><left/><right/><top/><bottom/><diagonal/></border>
<border>
<left style="thin"><color rgb="FFBFBFBF"/></left>
<right style="thin"><color rgb="FFBFBFBF"/></right>
<top style="thin"><color rgb="FFBFBFBF"/></top>
<bottom style="thin"><color rgb="FFBFBFBF"/></bottom>
<diagonal/>
</border>
</borders>
<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>
<cellXfs count="5">
<xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>
<xf numFmtId="0" fontId="1" fillId="2" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1">
<alignment horizontal="center" vertical="center"/></xf>
<xf numFmtId="0" fontId="0" fillId="0" borderId="1" xfId="0" applyBorder="1" applyAlignment="1">
<alignment vertical="top" wrapText="1"/></xf>
<xf numFmtId="0" fontId="2" fillId="0" borderId="1" xfId="0" applyFont="1" applyBorder="1" applyAlignment="1">
<alignment vertical="top"/></xf>
<xf numFmtId="0" fontId="0" fillId="0" borderId="1" xfId="0" applyBorder="1" applyAlignment="1">
<alignment horizontal="center" vertical="top"/></xf>
</cellXfs>
<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles>
</styleSheet>""" % NS_MAIN

CONTENT_TYPES = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
<Default Extension="xml" ContentType="application/xml"/>
<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>
<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>
<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>
</Types>"""

ROOT_RELS = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>
</Relationships>"""

WORKBOOK_TPL = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<workbook xmlns="{ns}" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">
<fileVersion appName="xl" lastEdited="7" lowestEdited="7" rupBuild="26429"/>
<bookViews><workbookView xWindow="0" yWindow="0" windowWidth="20490" windowHeight="12000"/></bookViews>
<sheets><sheet name="{sheet}" sheetId="1" r:id="rId1"/></sheets>
</workbook>"""


def workbook_xml(sheet_name: str) -> str:
    return WORKBOOK_TPL.format(ns=NS_MAIN, sheet=escape(sheet_name, {'"': "&quot;"}))

WORKBOOK_RELS = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>
<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>
</Relationships>"""


def _cell_xml(ref: str, value, style: int) -> str:
    s_attr = f' s="{style}"' if style else ""
    if value is None or value == "":
        return f'<c r="{ref}"{s_attr}/>'
    text = str(value)
    if re.fullmatch(r"-?\d{1,12}", text):
        return f'<c r="{ref}"{s_attr}><v>{text}</v></c>'
    return f'<c r="{ref}"{s_attr} t="inlineStr"><is><t xml:space="preserve">{escape(text)}</t></is></c>'


def write_rows(
    path: str,
    rows: list[list],
    headers: list[str] | None = None,
    widths: list[int] | None = None,
    wrap_cols: tuple[int, ...] = (),
    bold_cols: tuple[int, ...] = (),
    center_cols: tuple[int, ...] = (),
    sheet_name: str = "生词本",
) -> None:
    """把 rows 写成 xlsx。headers 非空时作为第 1 行并加表头样式。"""
    all_rows: list[list] = []
    if headers:
        all_rows.append(list(headers))
    all_rows.extend(rows)

    ncols = max([len(r) for r in all_rows] + [1])

    parts = []
    parts.append('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>')
    parts.append(f'<worksheet xmlns="{NS_MAIN}">')
    parts.append(
        '<sheetViews><sheetView workbookViewId="0" tabSelected="1">'
        + ('<pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/>' if headers else "")
        + '</sheetView></sheetViews>'
    )
    parts.append('<sheetFormatPr defaultRowHeight="17"/>')

    if widths:
        parts.append("<cols>")
        for i, w in enumerate(widths, start=1):
            parts.append(f'<col min="{i}" max="{i}" width="{w}" customWidth="1"/>')
        parts.append("</cols>")

    parts.append("<sheetData>")
    for r_i, row in enumerate(all_rows, start=1):
        is_header = bool(headers) and r_i == 1
        cells = []
        for c_i in range(ncols):
            ref = f"{index_to_col(c_i)}{r_i}"
            value = row[c_i] if c_i < len(row) else ""
            if is_header:
                style = 1
            elif c_i in bold_cols:
                style = 3
            elif c_i in center_cols:
                style = 4
            elif c_i in wrap_cols:
                style = 2
            else:
                style = 0
            cells.append(_cell_xml(ref, value, style))
        ht = ' ht="24" customHeight="1"' if is_header else ""
        parts.append(f'<row r="{r_i}"{ht}>{"".join(cells)}</row>')
    parts.append("</sheetData>")

    if headers:
        last = index_to_col(ncols - 1)
        parts.append(f'<autoFilter ref="A1:{last}1"/>')
    parts.append('<pageMargins left="0.7" right="0.7" top="0.75" bottom="0.75" header="0.3" footer="0.3"/>')
    parts.append("</worksheet>")

    sheet_xml = "".join(parts)

    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", CONTENT_TYPES)
        z.writestr("_rels/.rels", ROOT_RELS)
        z.writestr("xl/workbook.xml", workbook_xml(sheet_name))
        z.writestr("xl/_rels/workbook.xml.rels", WORKBOOK_RELS)
        z.writestr("xl/styles.xml", STYLES_XML)
        z.writestr("xl/worksheets/sheet1.xml", sheet_xml)
