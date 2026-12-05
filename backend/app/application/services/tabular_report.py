"""Pure-Python RTL OOXML (.xlsx) and UTF-8-BOM CSV report serializer (SRS FR-12/FR-13).

Uses only the Python standard library (``csv``, ``io``, ``zipfile``, ``xml.sax.saxutils``) and
domain cell references, keeping ``app.application`` 100% independent of infrastructure and avoiding
``xlsxwriter`` / ``pandas.to_excel`` / ``openpyxl.save`` (ADR-025, ADR-038).
Strings starting with formula metacharacters (``= + - @ \\t \\r``) are neutralised in CSV and
written as ``inlineStr`` in XLSX so exported reports never execute formulas in Excel (Test L).
"""

from __future__ import annotations

import csv
import io
import zipfile
from collections.abc import Sequence
from typing import Any
from xml.sax.saxutils import escape as xml_escape

from app.domain.value_objects.cell import column_letter

XLSX_MEDIA_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
CSV_MEDIA_TYPE = "text/csv; charset=utf-8"

_DANGEROUS_PREFIXES = ("=", "+", "-", "@", "\t", "\r")

ReportSection = tuple[str, Sequence[str], Sequence[Sequence[Any]]]


def sanitize_csv_cell(val: Any) -> Any:
    """Neutralise CSV formula-injection characters while keeping genuine numbers intact."""
    if val is None:
        return ""
    if isinstance(val, bool):
        return "true" if val else "false"
    if isinstance(val, int | float):
        return val
    text = str(val)
    if text and text[0] in _DANGEROUS_PREFIXES:
        return f"'{text}"
    return text


def build_csv_bytes(headers: Sequence[str], rows: Sequence[Sequence[Any]]) -> bytes:
    """Serialize tabular data as UTF-8 with BOM so Arabic Excel opens it with proper encoding."""
    sbuf = io.StringIO()
    writer = csv.writer(sbuf)
    writer.writerow([sanitize_csv_cell(h) for h in headers])
    for row in rows:
        writer.writerow([sanitize_csv_cell(v) for v in row])
    return ("\ufeff" + sbuf.getvalue()).encode("utf-8")


def _clean_xml(text: str) -> str:
    safe = "".join(ch for ch in text if ch in ("\t", "\n", "\r") or ord(ch) >= 0x20)
    return xml_escape(safe, {'"': "&quot;"})


def _sanitize_sheet_title(title: str, idx: int, seen: set[str]) -> str:
    cleaned = "".join("_" if ch in r"[]:*?/\\" else ch for ch in title).strip().strip("'")
    base = (cleaned or f"Sheet{idx}")[:31]
    candidate = base
    suffix = 2
    while candidate.lower() in seen:
        tag = f" ({suffix})"
        candidate = f"{base[: 31 - len(tag)]}{tag}"
        suffix += 1
    seen.add(candidate.lower())
    return candidate


def _styles_xml() -> bytes:
    """Minimal OOXML stylesheet: style 0 = body cell, style 1 = bold white-on-sapphire header."""
    ns = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<styleSheet xmlns="{ns}">'
        '<fonts count="2">'
        '<font><sz val="11"/><name val="Calibri"/></font>'
        '<font><b/><sz val="11"/><color rgb="FFFFFFFF"/><name val="Calibri"/></font>'
        "</fonts>"
        '<fills count="3">'
        '<fill><patternFill patternType="none"/></fill>'
        '<fill><patternFill patternType="gray125"/></fill>'
        '<fill><patternFill patternType="solid"><fgColor rgb="FF0F3D8A"/>'
        '<bgColor indexed="64"/></patternFill></fill>'
        "</fills>"
        '<borders count="2">'
        "<border><left/><right/><top/><bottom/><diagonal/></border>"
        '<border><bottom style="thin"><color rgb="FFD0D8E8"/></bottom>'
        "<left/><right/><top/><diagonal/></border>"
        "</borders>"
        '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
        '<cellXfs count="2">'
        '<xf numFmtId="0" fontId="0" fillId="0" borderId="1" xfId="0" applyBorder="1"/>'
        '<xf numFmtId="0" fontId="1" fillId="2" borderId="1" xfId="0" '
        'applyFont="1" applyFill="1" applyBorder="1"/>'
        "</cellXfs>"
        "</styleSheet>"
    ).encode()


def _sheet_xml(headers: Sequence[str], rows: Sequence[Sequence[Any]]) -> bytes:
    all_rows: list[Sequence[Any]] = [headers, *rows]
    row_parts: list[str] = []
    for r_idx, row_vals in enumerate(all_rows, start=1):
        style_attr = ' s="1"' if r_idx == 1 else ' s="0"'
        cells: list[str] = []
        for c_idx, val in enumerate(row_vals, start=1):
            ref = f"{column_letter(c_idx)}{r_idx}"
            if isinstance(val, int | float) and not isinstance(val, bool):
                cells.append(f'<c r="{ref}"{style_attr}><v>{val}</v></c>')
            else:
                sval = (
                    "" if val is None else ("true" if val is True else "false" if val is False else str(val))
                )
                if sval:
                    if sval[0] in _DANGEROUS_PREFIXES:
                        sval = f"'{sval}"
                    cells.append(
                        f'<c r="{ref}"{style_attr} t="inlineStr"><is>'
                        f'<t xml:space="preserve">{_clean_xml(sval)}</t></is></c>'
                    )
        row_parts.append(f'<row r="{r_idx}">{"".join(cells)}</row>')
    body = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        '<sheetViews><sheetView rightToLeft="1" workbookViewId="0"/></sheetViews>'
        f"<sheetData>{''.join(row_parts)}</sheetData>"
        "</worksheet>"
    )
    return body.encode("utf-8")


def build_xlsx_bytes(sections: Sequence[ReportSection]) -> bytes:
    """Build a valid multi-sheet RTL OOXML workbook from ``(title, headers, rows)`` sections."""
    effective = list(sections) if sections else [("Report", ["—"], [])]
    ns_main = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    ns_rel = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    ns_pkg = "http://schemas.openxmlformats.org/package/2006/relationships"
    ns_ct = "http://schemas.openxmlformats.org/content-types"
    ns_ct = "http://schemas.openxmlformats.org/package/2006/content-types"

    overrides = [
        '<Override PartName="/xl/workbook.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>',
        '<Override PartName="/xl/styles.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>',
    ]
    wb_sheets: list[str] = []
    wb_rels: list[str] = [
        f'<Relationship Id="rIdStyles" Type="{ns_rel}/styles" Target="styles.xml"/>',
    ]
    seen_titles: set[str] = set()
    for idx, (title, _hdr, _rows) in enumerate(effective, start=1):
        safe_title = _sanitize_sheet_title(title, idx, seen_titles)
        overrides.append(
            f'<Override PartName="/xl/worksheets/sheet{idx}.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
        )
        wb_sheets.append(f'<sheet name="{_clean_xml(safe_title)}" sheetId="{idx}" r:id="rId{idx}"/>')
        wb_rels.append(
            f'<Relationship Id="rId{idx}" Type="{ns_rel}/worksheet" Target="worksheets/sheet{idx}.xml"/>'
        )

    rel_ct = "application/vnd.openxmlformats-package.relationships+xml"
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(
            "[Content_Types].xml",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f'<Types xmlns="{ns_ct}">'
            f'<Default Extension="rels" ContentType="{rel_ct}"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            f"{''.join(overrides)}</Types>",
        )
        zf.writestr(
            "_rels/.rels",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f'<Relationships xmlns="{ns_pkg}">'
            f'<Relationship Id="rId1" Type="{ns_rel}/officeDocument" Target="xl/workbook.xml"/>'
            "</Relationships>",
        )
        zf.writestr(
            "xl/workbook.xml",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f'<workbook xmlns="{ns_main}" xmlns:r="{ns_rel}">'
            f"<sheets>{''.join(wb_sheets)}</sheets></workbook>",
        )
        zf.writestr(
            "xl/_rels/workbook.xml.rels",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f'<Relationships xmlns="{ns_pkg}">{"".join(wb_rels)}</Relationships>',
        )
        zf.writestr("xl/styles.xml", _styles_xml())
        for idx, (_title, hdr, rows) in enumerate(effective, start=1):
            zf.writestr(f"xl/worksheets/sheet{idx}.xml", _sheet_xml(hdr, rows))
    return buf.getvalue()
