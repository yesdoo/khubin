"""Just enough of the office file formats to make test documents and to read back what a program saved.

Spreadsheets: .xlsx and .ods, as {sheet name: {"B14": Cell(value, formula)}}, and of an .xlsx also how its cells look, its
charts and its frozen rows. Letters: .odt and .docx, as plain text, and of an .odt its tables, its page and how a line
looks. Slides: .odp, as the lines of text on each.
"""
from __future__ import annotations

import re
import zipfile
from pathlib import Path
from typing import NamedTuple
from xml.etree import ElementTree as ET
from xml.sax.saxutils import escape

Value = str | float | bool | None
Book = dict[str, dict[str, "Cell"]]

S = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
OFFICE = "urn:oasis:names:tc:opendocument:xmlns:office:1.0"
TABLE = "urn:oasis:names:tc:opendocument:xmlns:table:1.0"
TEXT = "urn:oasis:names:tc:opendocument:xmlns:text:1.0"
DRAW = "urn:oasis:names:tc:opendocument:xmlns:drawing:1.0"
STYLE = "urn:oasis:names:tc:opendocument:xmlns:style:1.0"
FO = "urn:oasis:names:tc:opendocument:xmlns:xsl-fo-compatible:1.0"
SVG = "urn:oasis:names:tc:opendocument:xmlns:svg-compatible:1.0"
SHOW = "urn:oasis:names:tc:opendocument:xmlns:presentation:1.0"
C_ = "{http://schemas.openxmlformats.org/drawingml/2006/chart}"


class Cell(NamedTuple):
    value: Value
    formula: str = ""


class Look(NamedTuple):
    """How a cell looks."""
    format: str = "General"         # its number format, such as #,##0.00
    fill: str = ""                  # its background as six hexadecimal digits, empty without one
    bold: bool = False


class Chart(NamedTuple):
    kind: str                       # bar, line, pie, area, ...
    values: list[str]               # the cells of each of its series, such as Sheet1!$B$2:$B$13


def column(n: int) -> str:
    """0 -> A, 27 -> AB."""
    s = ""
    while n >= 0:
        s, n = chr(65 + n % 26) + s, n // 26 - 1
    return s


def grid(cells: dict[str, Cell]) -> list[list[Value]]:
    """A sheet as rows of values, without the empty edge."""
    at = {}
    for ref, cell in cells.items():
        letters, row = re.fullmatch(r"([A-Z]+)(\d+)", ref).groups()
        col = 0
        for ch in letters:
            col = col * 26 + ord(ch) - 64
        at[int(row) - 1, col - 1] = cell.value
    if not at:
        return []
    return [[at.get((r, c)) for c in range(max(c for _, c in at) + 1)] for r in range(max(r for r, _ in at) + 1)]


def _add(z: zipfile.ZipFile, name: str, text: str, method: int = zipfile.ZIP_DEFLATED) -> None:
    """A part of an office file. It always carries the same date, so that the same document is always the same file."""
    part = zipfile.ZipInfo(name, (2026, 12, 25, 9, 0, 0))
    part.compress_type = method
    z.writestr(part, text)


# ------------------------------------------------------------------ spreadsheets


def write_xlsx(path: Path, rows: list[list[Value | Cell]], sheet: str = "Sheet1", *, looks: dict[str, Look] | None = None, chart: str = "",
               frozen: int = 0) -> None:
    """A Cell among the values is a formula with its result: Cell(120, "B2*C2"). looks: of single cells. chart: the cells that
    a bar chart shows, such as $B$2:$B$13. frozen: so many rows at the top stay when one scrolls."""
    kinds = list(dict.fromkeys((looks or {}).values()))

    def look(ref: str) -> str:
        return f' s="{kinds.index(looks[ref]) + 1}"' if looks and ref in looks else ""
    def cell(ref: str, v: Value | Cell) -> str:
        if v is None or v == "":
            return ""
        if isinstance(v, Cell):
            return f'<c r="{ref}"{look(ref)}><f>{escape(v.formula)}</f><v>{v.value}</v></c>'
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            return f'<c r="{ref}"{look(ref)}><v>{v}</v></c>'
        return f'<c r="{ref}"{look(ref)} t="inlineStr"><is><t xml:space="preserve">{escape(str(v))}</t></is></c>'

    body = "".join(f'<row r="{r}">{"".join(cell(f"{column(c)}{r}", v) for c, v in enumerate(row))}</row>'
                   for r, row in enumerate(rows, 1))
    head = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    types = "application/vnd.openxmlformats-officedocument.spreadsheetml"
    rel = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    pack = "http://schemas.openxmlformats.org/package/2006"
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        _add(z, "[Content_Types].xml", f'{head}<Types xmlns="{pack}/content-types"><Default Extension="rels" '
             f'ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/>'
             f'<Override PartName="/xl/workbook.xml" ContentType="{types}.sheet.main+xml"/>'
             + (f'<Override PartName="/xl/styles.xml" ContentType="{types}.styles+xml"/>' if kinds else "") +
             f'<Override PartName="/xl/worksheets/sheet1.xml" ContentType="{types}.worksheet+xml"/></Types>')
        _add(z, "_rels/.rels", f'{head}<Relationships xmlns="{pack}/relationships"><Relationship Id="rId1" '
             f'Type="{rel}/officeDocument" Target="xl/workbook.xml"/></Relationships>')
        _add(z, "xl/workbook.xml", f'{head}<workbook xmlns="{S[1:-1]}" xmlns:r="{rel}"><sheets>'
             f'<sheet name="{escape(sheet)}" sheetId="1" r:id="rId1"/></sheets></workbook>')
        _add(z, "xl/_rels/workbook.xml.rels", f'{head}<Relationships xmlns="{pack}/relationships"><Relationship Id="rId1" '
             f'Type="{rel}/worksheet" Target="worksheets/sheet1.xml"/>'
             + (f'<Relationship Id="rId2" Type="{rel}/styles" Target="styles.xml"/>' if kinds else "") + "</Relationships>")
        if kinds:
            _add(z, "xl/styles.xml", head + _styles_of(kinds))
        if chart:                               # only for the tests of the checks: no program would find it without its frame in the sheet
            _add(z, "xl/charts/chart1.xml", f'{head}<c:chartSpace xmlns:c="{C_[1:-1]}"><c:chart><c:plotArea><c:barChart><c:ser><c:val><c:numRef>'
                 f"<c:f>'{escape(sheet)}'!{chart}</c:f></c:numRef></c:val></c:ser></c:barChart></c:plotArea></c:chart></c:chartSpace>")
        view = (f'<sheetViews><sheetView workbookViewId="0"><pane ySplit="{frozen}" topLeftCell="A{frozen + 1}" activePane="bottomLeft" state="frozen"/>'
                '</sheetView></sheetViews>') if frozen else ""
        _add(z, "xl/worksheets/sheet1.xml", f'{head}<worksheet xmlns="{S[1:-1]}">{view}<cols><col min="1" max="8" width="18" '
             f'customWidth="1"/></cols><sheetData>{body}</sheetData></worksheet>')


def _styles_of(looks: list[Look]) -> str:
    """The sheet of styles for these looks. The first style is that of all other cells."""
    formats = "".join(f'<numFmt numFmtId="{164 + i}" formatCode="{escape(x.format)}"/>' for i, x in enumerate(looks))
    fills = "".join(f'<fill><patternFill patternType="solid"><fgColor rgb="FF{x.fill}"/></patternFill></fill>' if x.fill else "<fill><patternFill/></fill>" for x in looks)
    fonts = "".join(f"<font>{'<b/>' if x.bold else ''}<sz val=\"10\"/></font>" for x in looks)
    styles = "".join(f'<xf numFmtId="{164 + i}" fontId="{i + 1}" fillId="{i + 2}" applyNumberFormat="1" applyFont="1" applyFill="1"/>' for i in range(len(looks)))
    return (f'<styleSheet xmlns="{S[1:-1]}"><numFmts>{formats}</numFmts><fonts><font><sz val="10"/></font>{fonts}</fonts><fills><fill><patternFill/></fill>'
            f'<fill><patternFill patternType="gray125"/></fill>{fills}</fills><borders><border/></borders><cellStyleXfs><xf/></cellStyleXfs>'
            f"<cellXfs><xf/>{styles}</cellXfs></styleSheet>")


def read_book(path: Path) -> Book:
    """Read a saved .xlsx or .ods. Raises OSError, BadZipFile or KeyError when it is not one."""
    with zipfile.ZipFile(path) as z:
        return _read_ods(z) if "content.xml" in z.namelist() else _read_xlsx(z)


def _read_xlsx(z: zipfile.ZipFile) -> Book:
    shared = []
    if "xl/sharedStrings.xml" in z.namelist():
        shared = ["".join(t.text or "" for t in si.iter(f"{S}t")) for si in ET.fromstring(z.read("xl/sharedStrings.xml"))]
    targets = {r.get("Id"): r.get("Target") for r in ET.fromstring(z.read("xl/_rels/workbook.xml.rels"))}
    book: Book = {}
    for sheet in ET.fromstring(z.read("xl/workbook.xml")).iter(f"{S}sheet"):
        target = targets[sheet.get(f"{R}id")].lstrip("/")
        cells = book[sheet.get("name")] = {}
        for c in ET.fromstring(z.read(target if target.startswith("xl/") else f"xl/{target}")).iter(f"{S}c"):
            raw, kind = c.findtext(f"{S}v"), c.get("t", "n")
            formula = c.findtext(f"{S}f") or ""
            if kind == "inlineStr":
                value: Value = "".join(t.text or "" for t in c.iter(f"{S}t"))
            elif raw is None:
                value = None
            elif kind == "s":
                value = shared[int(raw)]
            elif kind == "n":
                value = float(raw)
            else:
                value = raw == "1" if kind == "b" else raw
            if value is not None or formula:
                cells[c.get("r")] = Cell(value, formula)
    return book


# What the numbers of the formats that need no description stand for.
_KNOWN_FORMATS = {1: "0", 2: "0.00", 3: "#,##0", 4: "#,##0.00", 9: "0%", 10: "0.00%", 37: "#,##0", 38: "#,##0", 39: "#,##0.00", 40: "#,##0.00", 41: "#,##0",
                  42: "#,##0", 43: "#,##0.00", 44: "#,##0.00"}


def read_looks(path: Path) -> dict[str, Look]:
    """How the cells of the first sheet of an .xlsx look."""
    with zipfile.ZipFile(path) as z:
        styles = ET.fromstring(z.read("xl/styles.xml"))
        formats = {int(f.get("numFmtId")): f.get("formatCode") for f in styles.iter(f"{S}numFmt")}
        bold = [f.find(f"{S}b") is not None and f.find(f"{S}b").get("val", "1") not in ("0", "false") for f in styles.find(f"{S}fonts")]
        fills = []
        for f in styles.find(f"{S}fills"):
            colour = f.find(f"{S}patternFill/{S}fgColor")
            solid = colour is not None and f.find(f"{S}patternFill").get("patternType") == "solid"
            fills.append((colour.get("rgb") or "")[-6:].upper() if solid else "")
        looks = []
        for x in styles.find(f"{S}cellXfs"):
            n = int(x.get("numFmtId", 0))
            looks.append(Look(formats.get(n) or _KNOWN_FORMATS.get(n, "General"), fills[int(x.get("fillId", 0))], bold[int(x.get("fontId", 0))]))
        return {c.get("r"): looks[int(c.get("s", 0))] for c in ET.fromstring(z.read("xl/worksheets/sheet1.xml")).iter(f"{S}c")}


def read_charts(path: Path) -> list[Chart]:
    """The charts in an .xlsx."""
    out = []
    with zipfile.ZipFile(path) as z:
        for name in sorted(n for n in z.namelist() if re.fullmatch(r"xl/charts/chart\d+\.xml", n)):
            for plot in ET.fromstring(z.read(name)).find(f"{C_}chart/{C_}plotArea"):
                if plot.tag.endswith("Chart"):
                    values = [f.text or "" for v in plot.iter(f"{C_}val") for f in v.iter(f"{C_}f")]
                    out.append(Chart(plot.tag.removeprefix(C_).removesuffix("Chart").removesuffix("3D"), values))
    return out


def frozen_rows(path: Path) -> int:
    """How many rows at the top of the first sheet of an .xlsx stay where they are when one scrolls."""
    with zipfile.ZipFile(path) as z:
        pane = next(ET.fromstring(z.read("xl/worksheets/sheet1.xml")).iter(f"{S}pane"), None)
    return int(float(pane.get("ySplit", 0))) if pane is not None and pane.get("state", "").startswith("frozen") else 0


def _read_ods(z: zipfile.ZipFile) -> Book:
    book: Book = {}
    for table in ET.fromstring(z.read("content.xml")).iter(f"{{{TABLE}}}table"):
        cells = book[table.get(f"{{{TABLE}}}name")] = {}
        r = 0
        for row in table.iter(f"{{{TABLE}}}table-row"):
            c = 0
            for cell in row:
                times = int(cell.get(f"{{{TABLE}}}number-columns-repeated", 1))
                kind = cell.get(f"{{{OFFICE}}}value-type")
                if kind and times < 1000:           # a repeated empty edge is thousands of cells wide
                    text = "\n".join("".join(p.itertext()) for p in cell.findall(f"{{{TEXT}}}p"))
                    number = cell.get(f"{{{OFFICE}}}value")
                    value = float(number) if number is not None else text
                    for k in range(times):
                        cells[f"{column(c + k)}{r + 1}"] = Cell(value, cell.get(f"{{{TABLE}}}formula", ""))
                c += times
            r += int(row.get(f"{{{TABLE}}}number-rows-repeated", 1))
    return book


# ------------------------------------------------------------------ letters


class Line(NamedTuple):
    """A paragraph of an .odt with its looks. Thai letters have a size and a weight of their own."""
    text: str
    align: str = ""
    size: float = 0.0               # in points, 0 when it has that of the document
    bold: bool = False


def write_odt(path: Path, lines: list[str], *, looks: dict[int, Line] | None = None, table: list[list[str]] | None = None, header: str = "",
              number: str = "", wide: bool = False) -> None:
    """looks: of single lines. table: below the text. number: where the number of the page stands in the footer (start, center,
    end). wide: the page lies on its side."""
    looks = looks or {}
    names = "".join(f' xmlns:{k}="{v}"' for k, v in (("office", OFFICE), ("text", TEXT), ("table", TABLE), ("style", STYLE), ("fo", FO)))

    def style(name: str, align: str, size: float = 0, bold: bool = False) -> str:
        letters = "".join(f' fo:{k}="{v}" style:{k}-complex="{v}"' for k, v in (("font-size", f"{size:g}pt" if size else ""), ("font-weight", "bold" if bold else "")) if v)
        return (f'<style:style style:name="{name}" style:family="paragraph" style:parent-style-name="Standard"><style:paragraph-properties fo:text-align="{align}"/>'
                f"<style:text-properties{letters}/></style:style>")
    styles = "".join(style(f"L{i}", x.align or "start", x.size, x.bold) for i, x in looks.items())
    body = "".join(f'<text:p text:style-name="L{i}">{escape(line)}</text:p>' if i in looks else f"<text:p>{escape(line)}</text:p>" for i, line in enumerate(lines))
    for row in table or ():
        body += ("" if row is not table[0] else f'<table:table table:name="Table1"><table:table-column table:number-columns-repeated="{len(row)}"/>') + "<table:table-row>" \
            + "".join(f'<table:table-cell office:value-type="string"><text:p>{escape(str(c))}</text:p></table:table-cell>' for c in row) + "</table:table-row>"
    body += "</table:table><text:p/>" if table else ""
    kind = "application/vnd.oasis.opendocument.text"
    head = '<?xml version="1.0" encoding="UTF-8"?>'
    page = bool(header or number or wide)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        _add(z, "mimetype", kind, zipfile.ZIP_STORED)
        _add(z, "META-INF/manifest.xml", f'{head}<manifest:manifest '
             'xmlns:manifest="urn:oasis:names:tc:opendocument:xmlns:manifest:1.0" manifest:version="1.3">'
             f'<manifest:file-entry manifest:full-path="/" manifest:media-type="{kind}"/>'
             + ('<manifest:file-entry manifest:full-path="styles.xml" manifest:media-type="text/xml"/>' if page else "") +
             '<manifest:file-entry manifest:full-path="content.xml" manifest:media-type="text/xml"/></manifest:manifest>')
        _add(z, "content.xml", f'{head}<office:document-content{names} office:version="1.3">'
             + (f"<office:automatic-styles>{styles}</office:automatic-styles>" if styles else "") +
             f'<office:body><office:text>{body}</office:text></office:body></office:document-content>')
        if page:
            sides = ("29.7cm", "21cm") if wide else ("21cm", "29.7cm")
            top = f"<style:header><text:p>{escape(header)}</text:p></style:header>" if header else ""
            foot = f'<style:footer><text:p text:style-name="F"><text:page-number/></text:p></style:footer>' if number else ""
            _add(z, "styles.xml", f'{head}<office:document-styles{names} office:version="1.3"><office:styles><style:style style:name="Standard" style:family="paragraph"/>'
                 f'</office:styles><office:automatic-styles>{style("F", number or "start")}<style:page-layout style:name="P1"><style:page-layout-properties '
                 f'fo:page-width="{sides[0]}" fo:page-height="{sides[1]}" fo:margin="2cm" style:print-orientation="{"landscape" if wide else "portrait"}"/><style:header-style/><style:footer-style/>'
                 f'</style:page-layout></office:automatic-styles><office:master-styles><style:master-page style:name="Standard" style:page-layout-name="P1">{top}{foot}'
                 "</style:master-page></office:master-styles></office:document-styles>")


def read_letter(path: Path) -> str:
    """The text of an .odt or .docx, one line per paragraph."""
    with zipfile.ZipFile(path) as z:
        if "content.xml" in z.namelist():
            lines = []
            for p in ET.fromstring(z.read("content.xml")).iter():
                if p.tag in (f"{{{TEXT}}}p", f"{{{TEXT}}}h"):
                    lines.append(_odf_text(p))
            return "\n".join(lines)
        return "\n".join("".join(t.text or "" for t in p.iter(f"{W}t"))
                         for p in ET.fromstring(z.read("word/document.xml")).iter(f"{W}p"))


def _odf_text(e: ET.Element) -> str:
    """Text of a paragraph; ODF writes repeated spaces, tabs and line breaks as elements."""
    special = {f"{{{TEXT}}}s": " " * int(e.get(f"{{{TEXT}}}c", 1)), f"{{{TEXT}}}tab": "\t", f"{{{TEXT}}}line-break": "\n"}
    out = special.get(e.tag, e.text or "")
    for child in e:
        out += _odf_text(child) + (child.tail or "")
    return out


def _styles(root: ET.Element) -> dict[str, ET.Element]:
    return {s.get(f"{{{STYLE}}}name"): s for s in root.iter(f"{{{STYLE}}}style")}


def _line(p: ET.Element, styles: dict[str, ET.Element]) -> Line:
    """Its looks are those of the paragraph's style, or of the letters in it when all of them share one."""
    def looks(name: str | None) -> dict[str, str]:
        s = styles.get(name or "")
        if s is None:
            return {}
        return looks(s.get(f"{{{STYLE}}}parent-style-name")) | {k.split("}")[1]: v for part in s for k, v in part.attrib.items()}
    text, own = _odf_text(p), looks(p.get(f"{{{TEXT}}}style-name"))
    spans = [s for s in p.iter(f"{{{TEXT}}}span") if _odf_text(s).strip()]
    if spans and "".join(map(_odf_text, spans)).split() == text.split():
        parts = [own | looks(s.get(f"{{{TEXT}}}style-name")) for s in spans]
        own = {k: v for k, v in parts[0].items() if all(q.get(k) == v for q in parts)}
    thai = any("ก" <= c <= "๙" for c in text)
    size = own.get("font-size-complex" if thai else "font-size", "")
    return Line(text, own.get("text-align", ""), float(size[:-2]) if size.endswith("pt") else 0.0,
                own.get("font-weight-complex" if thai else "font-weight", "") == "bold")


class Paper(NamedTuple):
    """An .odt as a person sees it."""
    lines: list[Line]
    tables: list[list[list[str]]]
    wide: bool                      # the page lies on its side
    header: str
    footer: list[Line]
    numbered: bool                  # the number of the page stands in the footer


def read_paper(path: Path) -> Paper:
    with zipfile.ZipFile(path) as z:
        content = ET.fromstring(z.read("content.xml"))
        extra = ET.fromstring(z.read("styles.xml")) if "styles.xml" in z.namelist() else ET.Element("none")
    styles = _styles(extra) | _styles(content)
    tables = [[["\n".join(_odf_text(p) for p in c.iter(f"{{{TEXT}}}p")) for c in row.iter(f"{{{TABLE}}}table-cell")]
               for row in t.iter(f"{{{TABLE}}}table-row")] for t in content.iter(f"{{{TABLE}}}table")]
    inside = {id(p) for t in content.iter(f"{{{TABLE}}}table") for p in t.iter()}
    lines = [_line(p, styles) for p in content.iter() if p.tag in (f"{{{TEXT}}}p", f"{{{TEXT}}}h") and id(p) not in inside]
    # The page of the first paragraph: the master page that its style names, else the one called Standard.
    pages = {m.get(f"{{{STYLE}}}name"): m for m in extra.iter(f"{{{STYLE}}}master-page")}
    first = next((p for p in content.iter() if p.tag in (f"{{{TEXT}}}p", f"{{{TEXT}}}h")), None)
    named = styles.get(first.get(f"{{{TEXT}}}style-name") or "") if first is not None else None
    page = pages.get(named.get(f"{{{STYLE}}}master-page-name") or "" if named is not None else "") or pages.get("Standard")
    if page is None:
        return Paper(lines, tables, False, "", [], False)
    layout = next((x.find(f"{{{STYLE}}}page-layout-properties") for x in extra.iter(f"{{{STYLE}}}page-layout")
                   if x.get(f"{{{STYLE}}}name") == page.get(f"{{{STYLE}}}page-layout-name")), None)
    sides = [float(re.match(r"[\d.]+", layout.get(f"{{{FO}}}page-{side}") or "0")[0]) for side in ("width", "height")] if layout is not None else [0, 0]
    head, foot = page.find(f"{{{STYLE}}}header"), page.find(f"{{{STYLE}}}footer")
    return Paper(lines, tables, sides[0] > sides[1], " ".join(_odf_text(p) for p in head.iter(f"{{{TEXT}}}p")) if head is not None else "",
                 [_line(p, styles) for p in foot.iter(f"{{{TEXT}}}p")] if foot is not None else [],
                 foot is not None and next(foot.iter(f"{{{TEXT}}}page-number"), None) is not None)


# ------------------------------------------------------------------ slides


def write_odp(path: Path, slides: list[tuple[str, list[str], str]]) -> None:
    """Slides with a title, a list and a background colour (#rrggbb), in the places where Impress has them."""
    names = "".join(f' xmlns:{k}="{v}"' for k, v in (("office", OFFICE), ("style", STYLE), ("text", TEXT), ("draw", DRAW), ("fo", FO), ("svg", SVG), ("presentation", SHOW)))

    def frame(kind: str, y: float, h: float, inside: str) -> str:
        return (f'<draw:frame presentation:style-name="Default-{"title" if kind == "title" else "outline1"}" draw:layer="layout" svg:width="25.2cm" '
                f'svg:height="{h}cm" svg:x="1.4cm" svg:y="{y}cm" presentation:class="{kind}"><draw:text-box>{inside}</draw:text-box></draw:frame>')
    looks, pages = "", ""
    for i, (title, lines, colour) in enumerate(slides, 1):
        looks += (f'<style:style style:name="dp{i}" style:family="drawing-page"><style:drawing-page-properties presentation:background-visible="true" '
                  f'presentation:background-objects-visible="true" draw:fill="solid" draw:fill-color="{colour}"/></style:style>')
        rows = "".join(f"<text:list-item><text:p>{escape(line)}</text:p></text:list-item>" for line in lines)
        pages += (f'<draw:page draw:name="page{i}" draw:style-name="dp{i}" draw:master-page-name="Default">'
                  + frame("title", 0.63, 2.63, f"<text:p>{escape(title)}</text:p>") + frame("outline", 3.69, 9.13, f"<text:list>{rows}</text:list>") + "</draw:page>")

    def style(name: str, size: int, align: str) -> str:
        return (f'<style:style style:name="Default-{name}" style:family="presentation"><style:graphic-properties draw:stroke="none" draw:fill="none"/>'
                f'<style:paragraph-properties fo:text-align="{align}"/><style:text-properties fo:font-size="{size}pt" style:font-size-complex="{size}pt"/></style:style>')
    kind = "application/vnd.oasis.opendocument.presentation"
    head = '<?xml version="1.0" encoding="UTF-8"?>'
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        _add(z, "mimetype", kind, zipfile.ZIP_STORED)
        _add(z, "META-INF/manifest.xml", f'{head}<manifest:manifest xmlns:manifest="urn:oasis:names:tc:opendocument:xmlns:manifest:1.0" manifest:version="1.3">'
             f'<manifest:file-entry manifest:full-path="/" manifest:media-type="{kind}"/><manifest:file-entry manifest:full-path="content.xml" '
             'manifest:media-type="text/xml"/><manifest:file-entry manifest:full-path="styles.xml" manifest:media-type="text/xml"/></manifest:manifest>')
        _add(z, "styles.xml", f'{head}<office:document-styles{names} office:version="1.3"><office:styles>{style("title", 40, "center")}{style("outline1", 28, "start")}'
             '</office:styles><office:automatic-styles><style:page-layout style:name="PM1"><style:page-layout-properties fo:margin-top="0cm" fo:margin-bottom="0cm" '
             'fo:margin-left="0cm" fo:margin-right="0cm" fo:page-width="28cm" fo:page-height="15.75cm" style:print-orientation="landscape"/></style:page-layout>'
             '<style:style style:name="Mdp1" style:family="drawing-page"><style:drawing-page-properties draw:fill="none"/></style:style></office:automatic-styles>'
             '<office:master-styles><style:master-page style:name="Default" style:page-layout-name="PM1" draw:style-name="Mdp1"/></office:master-styles>'
             '</office:document-styles>')
        _add(z, "content.xml", f'{head}<office:document-content{names} office:version="1.3"><office:automatic-styles>{looks}</office:automatic-styles>'
             f'<office:body><office:presentation>{pages}</office:presentation></office:body></office:document-content>')


def slide_colours(path: Path) -> list[str]:
    """The background colour of each slide of an .odp that `write_odp` has made."""
    with zipfile.ZipFile(path) as z:
        content = ET.fromstring(z.read("content.xml"))
    return [p.get(f"{{{DRAW}}}fill-color") for p in content.iter(f"{{{STYLE}}}drawing-page-properties")]


def read_slides(path: Path) -> list[list[str]]:
    """The lines of text on each slide of an .odp, without its notes."""
    with zipfile.ZipFile(path) as z:
        content = ET.fromstring(z.read("content.xml"))
    out = []
    for page in content.iter(f"{{{DRAW}}}page"):
        notes = {id(p) for n in page.iter(f"{{{SHOW}}}notes") for p in n.iter()}
        out.append([line for p in page.iter(f"{{{TEXT}}}p") if id(p) not in notes and (line := _odf_text(p).strip())])
    return out
