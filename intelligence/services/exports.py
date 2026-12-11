"""Dependency-free CSV, XLSX and PDF writers.

The platform deliberately keeps its export stack small: CSV is streamed with
the standard library, XLSX is a minimal OOXML package built with ``zipfile``,
and PDF is a small text/table writer built with the PDF syntax directly.  The
exports therefore work in the same minimal runtime as the site.
"""

from __future__ import annotations

import csv
import io
import re
import textwrap
import zipfile
from datetime import date, datetime
from xml.sax.saxutils import escape as xml_escape


def _stringify(value):
    if value is None:
        return ""
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, float):
        return f"{value:.6g}"
    return str(value)


def csv_bytes(headers, rows):
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(headers)
    for row in rows:
        writer.writerow([_stringify(value) for value in row])
    return buffer.getvalue().encode("utf-8-sig")


def json_rows(headers, rows):
    return [
        {header: (None if value is None else value if not isinstance(value, float) else round(value, 8))
         for header, value in zip(headers, row)}
        for row in rows
    ]


# ---------------------------------------------------------------------------
# XLSX
# ---------------------------------------------------------------------------
def _column_name(index):
    name = ""
    index += 1
    while index:
        index, remainder = divmod(index - 1, 26)
        name = chr(65 + remainder) + name
    return name


def _cell(value, row_index, column_index, style=0):
    reference = f"{_column_name(column_index)}{row_index + 1}"
    style_attr = f' s="{style}"' if style else ""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return f'<c r="{reference}"{style_attr}><v>{value}</v></c>'
    text = xml_escape(_stringify(value))
    return f'<c r="{reference}" t="inlineStr"{style_attr}><is><t>{text}</t></is></c>'


def xlsx_bytes(headers, rows, sheet_name="Data"):
    sheet_rows = []
    header_cells = "".join(_cell(header, 0, index, style=1) for index, header in enumerate(headers))
    sheet_rows.append(f'<row r="1">{header_cells}</row>')
    for row_index, row in enumerate(rows, start=1):
        cells = "".join(_cell(value, row_index, index) for index, value in enumerate(row))
        sheet_rows.append(f'<row r="{row_index + 1}">{cells}</row>')
    sheet_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        '<sheetData>' + "".join(sheet_rows) + '</sheetData></worksheet>'
    )
    workbook_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        f'<sheets><sheet name="{xml_escape(sheet_name[:31])}" sheetId="1" r:id="rId1"/></sheets>'
        '</workbook>'
    )
    styles_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        '<fonts count="2"><font><sz val="10"/><name val="Calibri"/></font>'
        '<font><b/><sz val="10"/><name val="Calibri"/></font></fonts>'
        '<fills count="2"><fill><patternFill patternType="none"/></fill>'
        '<fill><patternFill patternType="gray125"/></fill></fills>'
        '<borders count="1"><border/></borders>'
        '<cellStyleXfs count="1"><xf/></cellStyleXfs>'
        '<cellXfs count="2"><xf xfId="0"/><xf xfId="0" fontId="1" applyFont="1"/></cellXfs>'
        '</styleSheet>'
    )
    content_types = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
        '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
        '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
        '</Types>'
    )
    root_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
        '</Relationships>'
    )
    workbook_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>'
        '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>'
        '</Relationships>'
    )
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", content_types)
        archive.writestr("_rels/.rels", root_rels)
        archive.writestr("xl/workbook.xml", workbook_xml)
        archive.writestr("xl/_rels/workbook.xml.rels", workbook_rels)
        archive.writestr("xl/styles.xml", styles_xml)
        archive.writestr("xl/worksheets/sheet1.xml", sheet_xml)
    return buffer.getvalue()


# ---------------------------------------------------------------------------
# PDF
# ---------------------------------------------------------------------------
def _ascii(text):
    replacements = {
        "₂": "2", "₃": "3", "µ": "u", "μ": "u", "–": "-", "—": "-",
        "’": "'", "‘": "'", "“": '"', "”": '"', "≥": ">=", "≤": "<=",
        "×": "x", "→": "->", "←": "<-", "•": "-", "…": "...",
    }
    text = _stringify(text)
    for source, target in replacements.items():
        text = text.replace(source, target)
    return text.encode("latin-1", "replace").decode("latin-1")


def _pdf_escape(text):
    return _ascii(text).replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def _wrap(text, width=92):
    return textwrap.wrap(_ascii(text), width=width, break_long_words=True) or [""]


class _PdfPage:
    def __init__(self):
        self.lines = []
        self._y = 800

    def text(self, text, size=10, font="F1", indent=0, leading=None):
        for line in _wrap(text, width=int((560 - indent) / (size * 0.52))):
            if self._y < 60:
                return False
            self.lines.append((indent + 40, self._y, font, size, line))
            self._y -= leading or (size + 4)
        return True

    def gap(self, amount=8):
        self._y -= amount

    def stream(self):
        parts = []
        for x, y, font, size, line in self.lines:
            parts.append(f"BT /{font} {size} Tf {x:.1f} {y:.1f} Td ({_pdf_escape(line)}) Tj ET")
        return "\n".join(parts).encode("latin-1", "replace")


def pdf_bytes(title, subtitle="", sections=None):
    """Build a small, valid PDF with headings, paragraphs and tables."""
    pages = [_PdfPage()]
    page = pages[-1]

    def new_page():
        pages.append(_PdfPage())
        return pages[-1]

    page.text(title, size=18, font="F2")
    if subtitle:
        page.text(subtitle, size=10, font="F1")
    page.gap(10)
    for section in sections or []:
        heading = section.get("heading", "")
        if page.text(heading, size=13, font="F2"):
            pass
        else:
            page = new_page()
            page.text(heading, size=13, font="F2")
        page.gap(4)
        for paragraph in section.get("paragraphs", []):
            if not page.text(paragraph, size=9):
                page = new_page()
                page.text(paragraph, size=9)
        stats = section.get("stats", [])
        for stat in stats:
            line = f"{stat.get('label', '')}: {stat.get('value', '')}"
            if not page.text(line, size=9, indent=8):
                page = new_page()
                page.text(line, size=9, indent=8)
        bars = section.get("bars", [])
        for bar in bars[:18]:
            width = int(max(0, min(100, float(bar.get("width") or 0))) / 100 * 36)
            line = f"{bar.get('label', '')}  [{'#' * width}{'.' * (36 - width)}]  {bar.get('value', '')}"
            if not page.text(line, size=8, indent=8):
                page = new_page()
                page.text(line, size=8, indent=8)
        table = section.get("table")
        if table:
            headers = table.get("headers", [])
            rows = table.get("rows", [])
            if headers:
                page.gap(4)
                if not page.text(" | ".join(_stringify(item) for item in headers), size=8, font="F2"):
                    page = new_page()
                    page.text(" | ".join(_stringify(item) for item in headers), size=8, font="F2")
            for row in rows[:200]:
                line = " | ".join(_stringify(item) for item in row)
                if not page.text(line, size=8, indent=4):
                    page = new_page()
                    page.text(line, size=8, indent=4)
        page.gap(10)
        if page._y < 100:
            page = new_page()

    # Add page numbers and build objects.
    objects = []
    objects.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    page_object_start = 3
    page_objects = []
    content_objects = []
    next_object = page_object_start
    for index, pdf_page in enumerate(pages, start=1):
        content = pdf_page.stream()
        content += (f"\nBT /F1 8 Tf 500 30 Td (Page {index} of {len(pages)}) Tj ET").encode("latin-1")
        page_objects.append(next_object)
        content_objects.append(next_object + 1)
        next_object += 2
    kids = " ".join(f"{number} 0 R" for number in page_objects)
    objects.append(f"<< /Type /Pages /Kids [{kids}] /Count {len(pages)} >>".encode("latin-1"))
    for index, pdf_page in enumerate(pages):
        page_number = page_objects[index]
        content_number = content_objects[index]
        objects.append(
            (f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] "
             f"/Resources << /Font << /F1 {next_object} 0 R /F2 {next_object + 1} 0 R >> >> "
             f"/Contents {content_number} 0 R >>").encode("latin-1")
        )
        content = pdf_page.stream()
        content += (f"\nBT /F1 8 Tf 500 30 Td (Page {index + 1} of {len(pages)}) Tj ET").encode("latin-1")
        objects.append(b"<< /Length " + str(len(content)).encode() + b" >>\nstream\n" + content + b"\nendstream")
    font_regular = next_object
    font_bold = next_object + 1
    objects.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>")
    objects.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>")

    output = io.BytesIO()
    output.write(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = [0]
    for number, obj in enumerate(objects, start=1):
        offsets.append(output.tell())
        output.write(f"{number} 0 obj\n".encode("ascii"))
        output.write(obj)
        output.write(b"\nendobj\n")
    xref = output.tell()
    output.write(f"xref\n0 {len(objects) + 1}\n".encode("ascii"))
    output.write(b"0000000000 65535 f \n")
    for offset in offsets[1:]:
        output.write(f"{offset:010d} 00000 n \n".encode("ascii"))
    output.write(
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode("ascii")
    )
    return output.getvalue()