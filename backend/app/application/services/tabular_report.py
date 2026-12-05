"""Pure-Python RTL OOXML (.xlsx) and UTF-8-BOM CSV report serializer (SRS FR-12/FR-13).

Uses only the Python standard library (``csv``, ``io``, ``math``, ``zipfile``, ``xml.sax.saxutils``)
and domain cell references, keeping ``app.application`` 100% independent of infrastructure and
avoiding ``xlsxwriter`` / ``pandas.to_excel`` / ``openpyxl.save`` (ADR-025, ADR-038).
Strings starting with formula metacharacters (``= + - @ \\t \\r``) are neutralised in CSV and
written as ``inlineStr`` in XLSX so exported reports never execute formulas in Excel (Test L).
"""

from __future__ import annotations

import csv
import io
import math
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
    if isinstance(val, int):
        return val
    if isinstance(val, float):
        return val if math.isfinite(val) else str(val)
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
    """OOXML stylesheet: style 0 = odd row, style 1 = sapphire header, style 2 = zebra even row."""
    ns = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    align = '<alignment horizontal="right" vertical="center" readingOrder="2"/>'
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<styleSheet xmlns="{ns}">'
        '<fonts count="2">'
        '<font><sz val="11"/><color rgb="FF0B1324"/><name val="Segoe UI"/></font>'
        '<font><b/><sz val="11"/><color rgb="FFFFFFFF"/><name val="Segoe UI"/></font>'
        "</fonts>"
        '<fills count="4">'
        '<fill><patternFill patternType="none"/></fill>'
        '<fill><patternFill patternType="gray125"/></fill>'
        '<fill><patternFill patternType="solid"><fgColor rgb="FF0F4FB8"/>'
        '<bgColor indexed="64"/></patternFill></fill>'
        '<fill><patternFill patternType="solid"><fgColor rgb="FFF4F7FC"/>'
        '<bgColor indexed="64"/></patternFill></fill>'
        "</fills>"
        '<borders count="2">'
        "<border><left/><right/><top/><bottom/><diagonal/></border>"
        "<border>"
        '<left style="thin"><color rgb="FFD8E1EE"/></left>'
        '<right style="thin"><color rgb="FFD8E1EE"/></right>'
        '<top style="thin"><color rgb="FFD8E1EE"/></top>'
        '<bottom style="thin"><color rgb="FFD8E1EE"/></bottom>'
        "<diagonal/></border>"
        "</borders>"
        '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
        '<cellXfs count="3">'
        + "".join(
            f'<xf numFmtId="0" fontId="{font}" fillId="{fill}" borderId="1" xfId="0" '
            f'applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1">{align}</xf>'
            for font, fill in ((0, 0), (1, 2), (0, 3))
        )
        + "</cellXfs>"
        "</styleSheet>"
    ).encode()


def _cols_xml(headers: Sequence[str], rows: Sequence[Sequence[Any]]) -> str:
    col_count = max(
        len(headers),
        max((len(r) for r in rows[:200]), default=0),
    )
    if col_count == 0:
        return ""
    widths = [max(12, len(str(headers[i])) + 6) if i < len(headers) else 14 for i in range(col_count)]
    for row in rows[:500]:
        for c_idx, val in enumerate(row):
            if c_idx >= col_count or val is None:
                continue
            first_line = str(val).split("\n", 1)[0]
            widths[c_idx] = max(widths[c_idx], len(first_line) + 5)
    parts = [
        f'<col min="{idx}" max="{idx}" width="{min(54, max(12, w))}" customWidth="1"/>'
        for idx, w in enumerate(widths, start=1)
    ]
    return f"<cols>{''.join(parts)}</cols>"


def _sheet_xml(headers: Sequence[str], rows: Sequence[Sequence[Any]]) -> bytes:
    all_rows: list[Sequence[Any]] = [headers, *rows]
    row_parts: list[str] = []
    max_col = max(len(headers), max((len(r) for r in rows[:50]), default=0), 1)

    for r_idx, row_vals in enumerate(all_rows, start=1):
        if r_idx == 1:
            style_attr = ' s="1"'
            ht_attr = ' ht="25" customHeight="1"'
        elif r_idx % 2 == 1:
            style_attr = ' s="2"'
            ht_attr = ' ht="20" customHeight="1"'
        else:
            style_attr = ' s="0"'
            ht_attr = ' ht="20" customHeight="1"'

        cells: list[str] = []
        for c_idx, val in enumerate(row_vals, start=1):
            ref = f"{column_letter(c_idx)}{r_idx}"
            is_num = (
                isinstance(val, int | float)
                and not isinstance(val, bool)
                and (isinstance(val, int) or math.isfinite(val))
            )
            if is_num:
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
                elif r_idx == 1:
                    cells.append(f'<c r="{ref}"{style_attr} t="inlineStr"><is><t/></is></c>')
        row_parts.append(f'<row r="{r_idx}"{ht_attr}>{"".join(cells)}</row>')

    cols_block = _cols_xml(headers, rows)
    pane = (
        '<pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/>'
        if len(all_rows) > 1
        else ""
    )
    autofilter = (
        f'<autoFilter ref="A1:{column_letter(max_col)}{len(all_rows)}"/>'
        if headers and len(all_rows) > 1
        else ""
    )
    body = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        f'<sheetViews><sheetView rightToLeft="1" workbookViewId="0">{pane}</sheetView></sheetViews>'
        f"{cols_block}"
        f"<sheetData>{''.join(row_parts)}</sheetData>"
        f"{autofilter}"
        "</worksheet>"
    )
    return body.encode("utf-8")


def build_xlsx_bytes(sections: Sequence[ReportSection]) -> bytes:
    """Build a valid multi-sheet RTL OOXML workbook from ``(title, headers, rows)`` sections."""
    effective = list(sections) if sections else [("Report", ["—"], [])]
    ns_main = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    ns_rel = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    ns_pkg = "http://schemas.openxmlformats.org/package/2006/relationships"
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
