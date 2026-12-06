"""Format-preserving OOXML subset and side-by-side workbook builder.

Produces valid ``.xlsx`` files directly from the uploaded workbook's OOXML parts (``styles.xml``,
``theme1.xml``, ``sheetN.xml``) using hardened ``lxml`` parsing and ``zipfile`` — never through
an openpyxl workbook save, a pandas Excel writer, or xlsxwriter (ADR-007 / ADR-025 / ADR-038).

Every exported sheet keeps the uploaded file's exact fonts, fills, borders, alignments, number
formats, column widths, row heights, RTL sheet view, frozen header pane, and header merged banners.
When sheets come from two different uploaded workbooks (e.g. cross-file matching), their
``styles.xml`` tables are cleanly merged (with theme colors resolved to explicit RGB) so each
sheet keeps its own original visual formatting.
"""

from __future__ import annotations

import colorsys
import contextlib
import copy
import io
import re
import zipfile
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from lxml import etree

from app.domain.interfaces.subset_export import ExtraColumnSpec, SheetExportSpec
from app.domain.rules.excel_dates import iso_to_serial
from app.domain.value_objects.cell import CellValue, column_letter, split_ref
from app.infrastructure.excel.ooxml import WorkbookInfo, read_rels, read_workbook, string_item_text
from app.infrastructure.excel.xmlsafe import local, parse_bytes

_NS_MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
_NS_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_NS_PKG = "http://schemas.openxmlformats.org/package/2006/relationships"
_NS_CT = "http://schemas.openxmlformats.org/package/2006/content-types"
_NS_XML = "http://www.w3.org/XML/1998/namespace"
_Q_MAIN = f"{{{_NS_MAIN}}}"

_NUMBER = re.compile(r"^-?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?$")
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]")

# ECMA-376 Excel theme index order (0..11)
_THEME_ORDER = (
    "lt1",
    "dk1",
    "lt2",
    "dk2",
    "accent1",
    "accent2",
    "accent3",
    "accent4",
    "accent5",
    "accent6",
    "hlink",
    "folHlink",
)

# Canonical child order of <styleSheet> in ECMA-376
_STYLE_ORDER = (
    "numFmts",
    "fonts",
    "fills",
    "borders",
    "cellStyleXfs",
    "cellXfs",
    "cellStyles",
    "dxfs",
    "tableStyles",
    "colors",
    "extLst",
)


def _sanitize_text(text: str) -> str:
    return _CONTROL.sub("", text)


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


def _apply_tint(hex_rgb: str, tint: float) -> str:
    """Apply OOXML luminance tint (-1.0..1.0) to a 6-digit hex RGB color."""
    r = int(hex_rgb[0:2], 16) / 255.0
    g = int(hex_rgb[2:4], 16) / 255.0
    b = int(hex_rgb[4:6], 16) / 255.0
    h, lum, s = colorsys.rgb_to_hls(r, g, b)
    lum = lum * (1.0 + tint) if tint < 0 else lum * (1.0 - tint) + tint
    lum = max(0.0, min(1.0, lum))
    nr, ng, nb = colorsys.hls_to_rgb(h, lum, s)
    return f"{round(nr * 255):02X}{round(ng * 255):02X}{round(nb * 255):02X}"


def _parse_theme_palette(theme_bytes: bytes | None) -> dict[int, str]:
    if not theme_bytes:
        return {}
    try:
        root = parse_bytes(theme_bytes, "xl/theme/theme1.xml")
    except Exception:  # noqa: BLE001
        return {}
    palette: dict[int, str] = {}
    clr_scheme = next((el for el in root.iter() if local(el.tag) == "clrScheme"), None)
    if clr_scheme is None:
        return palette
    by_name: dict[str, str] = {}
    for child in clr_scheme:
        name = local(child.tag)
        for sub in child:
            sub_name = local(sub.tag)
            if sub_name == "srgbClr" and sub.get("val"):
                by_name[name] = str(sub.get("val")).upper()
                break
            if sub_name == "sysClr" and sub.get("lastClr"):
                by_name[name] = str(sub.get("lastClr")).upper()
                break
    for idx, key in enumerate(_THEME_ORDER):
        if key in by_name:
            palette[idx] = by_name[key]
    return palette


def _resolve_theme_colors(el: Any, palette: dict[int, str]) -> None:
    """Convert ``theme`` color attributes on an element tree into explicit ``rgb`` hex values."""
    if not palette:
        return
    for node in el.iter():
        theme_raw = node.get("theme")
        if theme_raw is None or not str(theme_raw).isdigit():
            continue
        base_hex = palette.get(int(theme_raw))
        if not base_hex:
            continue
        tint_raw = node.get("tint")
        if tint_raw is not None:
            with contextlib.suppress(ValueError):
                base_hex = _apply_tint(base_hex, float(tint_raw))
            del node.attrib["tint"]
        del node.attrib["theme"]
        node.set("rgb", f"FF{base_hex}")


def _minimal_styles_bytes() -> bytes:
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<styleSheet xmlns="{_NS_MAIN}">'
        '<fonts count="1"><font><sz val="11"/><name val="Calibri"/></font></fonts>'
        '<fills count="2">'
        '<fill><patternFill patternType="none"/></fill>'
        '<fill><patternFill patternType="gray125"/></fill>'
        "</fills>"
        '<borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>'
        '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
        '<cellXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/></cellXfs>'
        "</styleSheet>"
    ).encode()


@dataclass(slots=True)
class _LoadedWorkbook:
    path: Path
    info: WorkbookInfo
    shared_strings: list[str]
    styles_bytes: bytes
    theme_bytes: bytes | None
    sheet_xml_by_name: dict[str, bytes]
    sheet_order: list[str]


def _load_source_workbook(path: Path) -> _LoadedWorkbook:
    with zipfile.ZipFile(path, "r") as zf:
        names = set(zf.namelist())
        root_rels = read_rels(zf, "", names)
        wb_part = next(
            (r.target for r in root_rels if r.type.endswith("/officeDocument") and not r.external),
            "xl/workbook.xml",
        )
        info = read_workbook(zf, wb_part, names)

        shared: list[str] = []
        if info.shared_strings_part and info.shared_strings_part in names:
            ss_root = parse_bytes(zf.read(info.shared_strings_part), info.shared_strings_part)
            for si in ss_root:
                if local(si.tag) == "si":
                    item = string_item_text(si)
                    shared.append(item[0] if isinstance(item, tuple) else str(item))

        styles_bytes = (
            zf.read(info.styles_part)
            if info.styles_part and info.styles_part in names
            else _minimal_styles_bytes()
        )
        theme_part = next(
            (r.target for r in info.rels if r.type.endswith("/theme") and not r.external),
            None,
        )
        theme_bytes = zf.read(theme_part) if theme_part and theme_part in names else None

        sheets_by_name: dict[str, bytes] = {}
        order: list[str] = []
        for sref in info.sheets:
            if sref.kind == "worksheet" and sref.part and sref.part in names:
                sheets_by_name[sref.name] = zf.read(sref.part)
                order.append(sref.name)

    return _LoadedWorkbook(
        path=path,
        info=info,
        shared_strings=shared,
        styles_bytes=styles_bytes,
        theme_bytes=theme_bytes,
        sheet_xml_by_name=sheets_by_name,
        sheet_order=order,
    )


def _ensure_section(root: Any, name: str) -> Any:
    for child in root:
        if local(child.tag) == name:
            return child
    el = etree.Element(f"{_Q_MAIN}{name}")
    target_idx = _STYLE_ORDER.index(name)
    inserted = False
    for pos, child in enumerate(root):
        cname = local(child.tag)
        if cname in _STYLE_ORDER and _STYLE_ORDER.index(cname) > target_idx:
            root.insert(pos, el)
            inserted = True
            break
    if not inserted:
        root.append(el)
    return el


def _merge_styles(workbooks: Sequence[_LoadedWorkbook]) -> tuple[bytes, bytes | None, dict[Path, int]]:
    """Merge ``styles.xml`` from one or more source workbooks, returning ``(styles, theme, xf_offsets)``."""
    unique: list[_LoadedWorkbook] = []
    seen: set[Path] = set()
    for wb in workbooks:
        if wb.path not in seen:
            seen.add(wb.path)
            unique.append(wb)
    if not unique:
        return _minimal_styles_bytes(), None, {}
    if len(unique) == 1:
        return unique[0].styles_bytes, unique[0].theme_bytes, {unique[0].path: 0}

    base = unique[0]
    base_root = parse_bytes(base.styles_bytes, "xl/styles.xml")
    base_fonts = _ensure_section(base_root, "fonts")
    base_fills = _ensure_section(base_root, "fills")
    base_borders = _ensure_section(base_root, "borders")
    base_xfs = _ensure_section(base_root, "cellXfs")
    base_numfmts = next((c for c in base_root if local(c.tag) == "numFmts"), None)

    max_nf_id = 163
    if base_numfmts is not None:
        for nf in base_numfmts:
            fid = nf.get("numFmtId")
            if fid and str(fid).isdigit():
                max_nf_id = max(max_nf_id, int(fid))

    offsets: dict[Path, int] = {base.path: 0}

    for extra in unique[1:]:
        extra_root = parse_bytes(extra.styles_bytes, "xl/styles.xml")
        palette = _parse_theme_palette(extra.theme_bytes)

        nf_map: dict[int, int] = {}
        extra_nf = next((c for c in extra_root if local(c.tag) == "numFmts"), None)
        if extra_nf is not None:
            if base_numfmts is None:
                base_numfmts = _ensure_section(base_root, "numFmts")
            for nf in extra_nf:
                if local(nf.tag) != "numFmt":
                    continue
                old_id = nf.get("numFmtId")
                if not old_id or not str(old_id).isdigit():
                    continue
                old_num = int(old_id)
                cloned = copy.deepcopy(nf)
                if old_num >= 164:
                    max_nf_id += 1
                    nf_map[old_num] = max_nf_id
                    cloned.set("numFmtId", str(max_nf_id))
                    base_numfmts.append(cloned)
            base_numfmts.set("count", str(len(base_numfmts)))

        font_offset = len(base_fonts)
        extra_fonts = next((c for c in extra_root if local(c.tag) == "fonts"), None)
        if extra_fonts is not None:
            for item in extra_fonts:
                cloned = copy.deepcopy(item)
                _resolve_theme_colors(cloned, palette)
                base_fonts.append(cloned)
            base_fonts.set("count", str(len(base_fonts)))

        fill_offset = len(base_fills)
        extra_fills = next((c for c in extra_root if local(c.tag) == "fills"), None)
        if extra_fills is not None:
            for item in extra_fills:
                cloned = copy.deepcopy(item)
                _resolve_theme_colors(cloned, palette)
                base_fills.append(cloned)
            base_fills.set("count", str(len(base_fills)))

        border_offset = len(base_borders)
        extra_borders = next((c for c in extra_root if local(c.tag) == "borders"), None)
        if extra_borders is not None:
            for item in extra_borders:
                cloned = copy.deepcopy(item)
                _resolve_theme_colors(cloned, palette)
                base_borders.append(cloned)
            base_borders.set("count", str(len(base_borders)))

        xf_offset = len(base_xfs)
        offsets[extra.path] = xf_offset
        extra_xfs = next((c for c in extra_root if local(c.tag) == "cellXfs"), None)
        if extra_xfs is not None:
            for xf in extra_xfs:
                cloned = copy.deepcopy(xf)
                for attr, off in (
                    ("fontId", font_offset),
                    ("fillId", fill_offset),
                    ("borderId", border_offset),
                ):
                    raw = cloned.get(attr)
                    if raw is not None and str(raw).isdigit():
                        cloned.set(attr, str(int(raw) + off))
                nf_raw = cloned.get("numFmtId")
                if nf_raw is not None and str(nf_raw).isdigit():
                    fid = int(nf_raw)
                    if fid in nf_map:
                        cloned.set("numFmtId", str(nf_map[fid]))
                if cloned.get("xfId") is not None:
                    cloned.set("xfId", "0")
                base_xfs.append(cloned)
            base_xfs.set("count", str(len(base_xfs)))

    merged_bytes = etree.tostring(base_root, xml_declaration=True, encoding="UTF-8", standalone=True)
    return merged_bytes, base.theme_bytes, offsets


def _offset_style(raw: str | None, xf_offset: int) -> str | None:
    if raw is None or not str(raw).isdigit():
        return None
    return str(int(raw) + xf_offset)


def _make_inline_cell(ref: str, text: str, style_id: str | None) -> Any:
    c = etree.Element(f"{_Q_MAIN}c", r=ref, t="inlineStr")
    if style_id is not None:
        c.set("s", style_id)
    is_el = etree.SubElement(c, f"{_Q_MAIN}is")
    t_el = etree.SubElement(is_el, f"{_Q_MAIN}t")
    cleaned = _sanitize_text(text)
    if cleaned and (cleaned != cleaned.strip() or "\n" in cleaned):
        t_el.set(f"{{{_NS_XML}}}space", "preserve")
    t_el.text = cleaned
    return c


def _make_value_cell(ref: str, val: CellValue, style_id: str | None, *, date1904: bool) -> Any:
    if val.t == "z":
        if style_id is None:
            return None
        return etree.Element(f"{_Q_MAIN}c", r=ref, s=style_id)
    if val.t == "n" and _NUMBER.match(val.raw):
        c = etree.Element(f"{_Q_MAIN}c", r=ref)
        if style_id is not None:
            c.set("s", style_id)
        v_el = etree.SubElement(c, f"{_Q_MAIN}v")
        v_el.text = val.raw
        return c
    if val.t == "b" and val.raw in ("0", "1"):
        c = etree.Element(f"{_Q_MAIN}c", r=ref, t="b")
        if style_id is not None:
            c.set("s", style_id)
        v_el = etree.SubElement(c, f"{_Q_MAIN}v")
        v_el.text = val.raw
        return c
    if val.t == "d":
        serial: str | None = val.serial if val.serial and _NUMBER.match(val.serial) else None
        if serial is None:
            try:
                serial = iso_to_serial(val.raw, date1904)
            except ValueError:
                serial = None
        if serial is not None:
            c = etree.Element(f"{_Q_MAIN}c", r=ref)
            if style_id is not None:
                c.set("s", style_id)
            v_el = etree.SubElement(c, f"{_Q_MAIN}v")
            v_el.text = serial
            return c
    if val.t == "e":
        c = etree.Element(f"{_Q_MAIN}c", r=ref, t="e")
        if style_id is not None:
            c.set("s", style_id)
        v_el = etree.SubElement(c, f"{_Q_MAIN}v")
        v_el.text = _sanitize_text(val.raw)
        return c
    return _make_inline_cell(ref, val.raw, style_id)


def _clone_cell(
    src_cell: Any,
    out_ref: str,
    xf_offset: int,
    shared_strings: Sequence[str],
    *,
    keep_formulas: bool,
) -> Any:
    style_id = _offset_style(src_cell.get("s"), xf_offset)
    ctype = src_cell.get("t")

    if ctype == "s":
        v_el = next((ch for ch in src_cell if local(ch.tag) == "v"), None)
        idx = int(v_el.text) if v_el is not None and v_el.text and v_el.text.isdigit() else -1
        text = shared_strings[idx] if 0 <= idx < len(shared_strings) else ""
        return _make_inline_cell(out_ref, text, style_id)

    has_formula = any(local(ch.tag) == "f" for ch in src_cell)
    if has_formula and not keep_formulas:
        v_el = next((ch for ch in src_cell if local(ch.tag) == "v"), None)
        v_text = v_el.text if v_el is not None and v_el.text is not None else ""
        if ctype == "str":
            return _make_inline_cell(out_ref, v_text, style_id)
        if ctype == "b" and v_text in ("0", "1"):
            return _make_value_cell(out_ref, CellValue("b", v_text), style_id, date1904=False)
        if ctype == "e" and v_text:
            return _make_value_cell(out_ref, CellValue("e", v_text), style_id, date1904=False)
        if _NUMBER.match(v_text):
            return _make_value_cell(out_ref, CellValue("n", v_text), style_id, date1904=False)
        return _make_inline_cell(out_ref, v_text, style_id)

    cloned = copy.deepcopy(src_cell)
    cloned.set("r", out_ref)
    if style_id is not None:
        cloned.set("s", style_id)
    elif "s" in cloned.attrib:
        del cloned.attrib["s"]
    return cloned


def _parse_range(ref: str) -> tuple[int, int, int, int] | None:
    parts = ref.split(":", 1)
    try:
        r1, c1 = split_ref(parts[0])
        r2, c2 = split_ref(parts[1]) if len(parts) == 2 else (r1, c1)
    except ValueError:
        return None
    return (min(r1, r2), min(c1, c2), max(r1, r2), max(c1, c2))


def _expand_col_defs(src_root: Any, xf_offset: int) -> dict[int, dict[str, str]]:
    out: dict[int, dict[str, str]] = {}
    cols_el = next((ch for ch in src_root if local(ch.tag) == "cols"), None)
    if cols_el is None:
        return out
    for col_el in cols_el:
        if local(col_el.tag) != "col":
            continue
        mn_raw, mx_raw = col_el.get("min"), col_el.get("max")
        if not mn_raw or not mx_raw or not mn_raw.isdigit() or not mx_raw.isdigit():
            continue
        mn, mx = int(mn_raw), min(int(mx_raw), 16384)
        base_attrs = {k: str(v) for k, v in col_el.attrib.items() if k not in ("min", "max")}
        if "style" in base_attrs:
            shifted = _offset_style(base_attrs["style"], xf_offset)
            if shifted is not None:
                base_attrs["style"] = shifted
        # Cap huge trailing sentinel ranges like max="16384"
        cap = min(mx, mn + 200) if mx > 500 else mx
        for idx in range(mn, cap + 1):
            out[idx] = dict(base_attrs)
    return out


def _build_sheet_xml(
    wb: _LoadedWorkbook,
    spec: SheetExportSpec,
    xf_offset: int,
    *,
    sheet_index: int,
) -> bytes:
    sheet_bytes = wb.sheet_xml_by_name.get(spec.source_sheet_name)
    if sheet_bytes is None and wb.sheet_order:
        sheet_bytes = wb.sheet_xml_by_name[wb.sheet_order[0]]
    if sheet_bytes is None:
        raise ValueError(f"worksheet not found: {spec.source_sheet_name}")

    src_root = parse_bytes(sheet_bytes, spec.source_sheet_name)
    src_sd = next((ch for ch in src_root if local(ch.tag) == "sheetData"), None)
    col_defs = _expand_col_defs(src_root, xf_offset)

    # Index original rows and find maximum original column
    orig_rows: dict[int, Any] = {}
    max_orig_col = 0
    if src_sd is not None:
        for row_el in src_sd:
            if local(row_el.tag) != "row":
                continue
            r_raw = row_el.get("r")
            if not r_raw or not r_raw.isdigit():
                continue
            r_num = int(r_raw)
            orig_rows[r_num] = row_el
            col_cursor = 0
            for c_el in row_el:
                if local(c_el.tag) != "c":
                    continue
                ref = c_el.get("r")
                if ref:
                    _, c_num = split_ref(ref)
                    col_cursor = c_num
                else:
                    col_cursor += 1
                if col_cursor > max_orig_col:
                    max_orig_col = col_cursor

    for _r, c in spec.cell_overrides:
        if c > max_orig_col:
            max_orig_col = c

    # Column mapping
    col_map: dict[int, int] | None = None
    if spec.keep_cols is not None:
        col_map = {orig_c: idx for idx, orig_c in enumerate(spec.keep_cols, start=1)}
        base_max_col = len(spec.keep_cols)
    else:
        base_max_col = max(max_orig_col, 1)

    extra_plan: list[tuple[int, ExtraColumnSpec]] = [
        (base_max_col + 1 + i, extra) for i, extra in enumerate(spec.extra_columns)
    ]
    out_max_col = max(base_max_col + len(extra_plan), 1)

    # Row schedule: (src_row_num, out_row_num)
    data_first = max(1, spec.data_first_row)
    prefix_rows = sorted(r for r in orig_rows if r < data_first)
    effective_header_row = (
        spec.header_row
        if spec.header_row is not None
        else (prefix_rows[-1] if prefix_rows else (data_first - 1 if data_first > 1 else None))
    )
    if effective_header_row is not None and effective_header_row not in prefix_rows:
        prefix_rows = sorted({*prefix_rows, effective_header_row})

    row_schedule: list[tuple[int, int]] = [(r, r) for r in prefix_rows]
    keep_formulas = spec.keep_rows is None and spec.keep_cols is None
    if spec.keep_rows is None:
        all_data = {r for r in orig_rows if r >= data_first}
        for r, _c in spec.cell_overrides:
            if r >= data_first:
                all_data.add(r)
        for extra in spec.extra_columns:
            for r in extra.values_by_row:
                if r >= data_first:
                    all_data.add(r)
        for r in sorted(all_data):
            row_schedule.append((r, r))
    else:
        for idx, src_r in enumerate(spec.keep_rows):
            row_schedule.append((src_r, data_first + idx))

    # Group cell overrides by source row
    overrides_by_row: dict[int, dict[int, CellValue]] = {}
    for (r, c), val in spec.cell_overrides.items():
        overrides_by_row.setdefault(r, {})[c] = val

    # Build <sheetData>
    out_sd = etree.Element(f"{_Q_MAIN}sheetData")
    max_out_row = 1
    for src_r, out_r in row_schedule:
        if out_r > max_out_row:
            max_out_row = out_r
        src_row_el = orig_rows.get(src_r)
        out_row = etree.Element(f"{_Q_MAIN}row")
        if src_row_el is not None:
            for k, v in src_row_el.attrib.items():
                if k in ("r", "spans"):
                    continue
                if k == "s":
                    shifted = _offset_style(v, xf_offset)
                    if shifted is not None:
                        out_row.set("s", shifted)
                else:
                    out_row.set(k, v)
        out_row.set("r", str(out_r))

        style_by_orig_col: dict[int, str] = {}
        fallback_row_style: str | None = None
        row_cells: dict[int, Any] = {}
        row_overrides = overrides_by_row.get(src_r, {})

        if src_row_el is not None:
            col_cursor = 0
            for c_el in src_row_el:
                if local(c_el.tag) != "c":
                    continue
                ref = c_el.get("r")
                if ref:
                    _, orig_c = split_ref(ref)
                    col_cursor = orig_c
                else:
                    col_cursor += 1
                    orig_c = col_cursor
                remapped_s = _offset_style(c_el.get("s"), xf_offset)
                if remapped_s is not None:
                    style_by_orig_col[orig_c] = remapped_s
                    fallback_row_style = remapped_s
                if col_map is not None:
                    if orig_c not in col_map:
                        continue
                    out_c = col_map[orig_c]
                else:
                    out_c = orig_c
                out_ref = f"{column_letter(out_c)}{out_r}"
                if orig_c in row_overrides:
                    built = _make_value_cell(
                        out_ref, row_overrides[orig_c], remapped_s, date1904=wb.info.date1904
                    )
                    if built is not None:
                        row_cells[out_c] = built
                else:
                    row_cells[out_c] = _clone_cell(
                        c_el,
                        out_ref,
                        xf_offset,
                        wb.shared_strings,
                        keep_formulas=keep_formulas and src_r == out_r,
                    )

        # Overrides targeting columns that did not have an existing <c> in this row
        for orig_c, val in row_overrides.items():
            if col_map is not None:
                if orig_c not in col_map:
                    continue
                out_c = col_map[orig_c]
            else:
                out_c = orig_c
            if out_c in row_cells:
                continue
            col_s = col_defs.get(orig_c, {}).get("style") or fallback_row_style
            built = _make_value_cell(f"{column_letter(out_c)}{out_r}", val, col_s, date1904=wb.info.date1904)
            if built is not None:
                row_cells[out_c] = built

        # Appended extra columns (cleaned/modified values) cloning source column styles
        if extra_plan:
            if effective_header_row is not None and src_r == effective_header_row:
                for new_c, extra in extra_plan:
                    hdr_style = (
                        style_by_orig_col.get(extra.source_col)
                        or fallback_row_style
                        or col_defs.get(extra.source_col, {}).get("style")
                    )
                    row_cells[new_c] = _make_inline_cell(
                        f"{column_letter(new_c)}{out_r}", extra.header, hdr_style
                    )
            elif src_r >= data_first:
                for new_c, extra in extra_plan:
                    cell_style = (
                        style_by_orig_col.get(extra.source_col)
                        or col_defs.get(extra.source_col, {}).get("style")
                        or fallback_row_style
                    )
                    out_ref = f"{column_letter(new_c)}{out_r}"
                    if src_r in extra.values_by_row:
                        built = _make_value_cell(
                            out_ref,
                            extra.values_by_row[src_r],
                            cell_style,
                            date1904=wb.info.date1904,
                        )
                        if built is not None:
                            row_cells[new_c] = built
                    elif cell_style is not None:
                        row_cells[new_c] = etree.Element(f"{_Q_MAIN}c", r=out_ref, s=cell_style)

        for out_c in sorted(row_cells):
            out_row.append(row_cells[out_c])
        out_sd.append(out_row)

    # Assemble clean <worksheet> in canonical ECMA-376 child order
    ws_root = etree.Element(f"{_Q_MAIN}worksheet", nsmap={None: _NS_MAIN, "r": _NS_REL})

    sheet_pr = next((ch for ch in src_root if local(ch.tag) == "sheetPr"), None)
    if sheet_pr is not None:
        ws_root.append(copy.deepcopy(sheet_pr))

    dim_el = etree.SubElement(ws_root, f"{_Q_MAIN}dimension")
    dim_el.set("ref", f"A1:{column_letter(out_max_col)}{max_out_row}")

    sheet_views = next((ch for ch in src_root if local(ch.tag) == "sheetViews"), None)
    if sheet_views is not None:
        sv_copy = copy.deepcopy(sheet_views)
        for sv in sv_copy:
            if local(sv.tag) == "sheetView":
                if sheet_index == 1:
                    sv.set("tabSelected", "1")
                elif "tabSelected" in sv.attrib:
                    del sv.attrib["tabSelected"]
        ws_root.append(sv_copy)
    else:
        svs = etree.SubElement(ws_root, f"{_Q_MAIN}sheetViews")
        sv = etree.SubElement(svs, f"{_Q_MAIN}sheetView", workbookViewId="0", rightToLeft="1")
        if sheet_index == 1:
            sv.set("tabSelected", "1")

    sheet_fmt = next((ch for ch in src_root if local(ch.tag) == "sheetFormatPr"), None)
    if sheet_fmt is not None:
        ws_root.append(copy.deepcopy(sheet_fmt))

    # Build <cols> preserving original column widths and cloning widths for extra columns
    out_cols = etree.Element(f"{_Q_MAIN}cols")
    if col_map is not None:
        for orig_c, out_c in sorted(col_map.items(), key=lambda kv: kv[1]):
            if orig_c in col_defs:
                attrs = dict(col_defs[orig_c])
                attrs["min"] = str(out_c)
                attrs["max"] = str(out_c)
                etree.SubElement(out_cols, f"{_Q_MAIN}col", **attrs)
    else:
        for orig_c in range(1, base_max_col + 1):
            if orig_c in col_defs:
                attrs = dict(col_defs[orig_c])
                attrs["min"] = str(orig_c)
                attrs["max"] = str(orig_c)
                etree.SubElement(out_cols, f"{_Q_MAIN}col", **attrs)
    for new_c, extra in extra_plan:
        attrs = dict(col_defs.get(extra.source_col, {}))
        try:
            src_w = float(attrs.get("width", "18"))
        except ValueError:
            src_w = 18.0
        attrs["width"] = f"{max(src_w, min(52.0, float(len(extra.header) + 6))):.2f}"
        attrs["customWidth"] = "1"
        attrs["min"] = str(new_c)
        attrs["max"] = str(new_c)
        etree.SubElement(out_cols, f"{_Q_MAIN}col", **attrs)
    if len(out_cols) > 0:
        ws_root.append(out_cols)

    ws_root.append(out_sd)

    # Preserve autoFilter bounds (without stale filter criteria hiding rows)
    src_af = next((ch for ch in src_root if local(ch.tag) == "autoFilter"), None)
    if src_af is not None and effective_header_row is not None and max_out_row > effective_header_row:
        af = etree.SubElement(ws_root, f"{_Q_MAIN}autoFilter")
        af.set("ref", f"A{effective_header_row}:{column_letter(out_max_col)}{max_out_row}")

    # Preserve header/banner merged cells (above data_first_row) when original columns are intact
    src_merges = next((ch for ch in src_root if local(ch.tag) == "mergeCells"), None)
    if src_merges is not None and col_map is None:
        kept_refs: list[str] = []
        for mc in src_merges:
            if local(mc.tag) != "mergeCell":
                continue
            ref = mc.get("ref")
            if not ref:
                continue
            bounds = _parse_range(ref)
            if bounds is None:
                continue
            r1, _c1, r2, _c2 = bounds
            if r2 < data_first or (spec.keep_rows is None and r1 >= data_first):
                kept_refs.append(ref)
        if kept_refs:
            mc_root = etree.SubElement(ws_root, f"{_Q_MAIN}mergeCells", count=str(len(kept_refs)))
            for ref in kept_refs:
                etree.SubElement(mc_root, f"{_Q_MAIN}mergeCell", ref=ref)

    for tag in ("pageMargins", "pageSetup"):
        el = next((ch for ch in src_root if local(ch.tag) == tag), None)
        if el is not None:
            ws_root.append(copy.deepcopy(el))

    xml: bytes = etree.tostring(ws_root, xml_declaration=True, encoding="UTF-8", standalone=True)
    return xml


class OoxmlSubsetWorkbookBuilder:
    """Implements ``SubsetWorkbookBuilder`` via direct OOXML part cloning and style merging."""

    def build_xlsx(self, specs: Sequence[SheetExportSpec]) -> bytes:
        if not specs:
            raise ValueError("at least one sheet export spec is required")

        cache: dict[Path, _LoadedWorkbook] = {}
        ordered_wbs: list[_LoadedWorkbook] = []
        for spec in specs:
            resolved = spec.source_path.resolve()
            if resolved not in cache:
                wb = _load_source_workbook(resolved)
                cache[resolved] = wb
                ordered_wbs.append(wb)

        styles_bytes, theme_bytes, xf_offsets = _merge_styles(ordered_wbs)
        date1904 = any(wb.info.date1904 for wb in ordered_wbs)

        overrides = [
            '<Override PartName="/xl/workbook.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>',
            '<Override PartName="/xl/styles.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>',
        ]
        wb_rels = [
            f'<Relationship Id="rIdStyles" Type="{_NS_REL}/styles" Target="styles.xml"/>',
        ]
        if theme_bytes is not None:
            overrides.append(
                '<Override PartName="/xl/theme/theme1.xml" '
                'ContentType="application/vnd.openxmlformats-officedocument.theme+xml"/>'
            )
            wb_rels.append(f'<Relationship Id="rIdTheme" Type="{_NS_REL}/theme" Target="theme/theme1.xml"/>')

        wb_sheets: list[str] = []
        sheet_payloads: list[tuple[int, bytes]] = []
        seen_titles: set[str] = set()

        for idx, spec in enumerate(specs, start=1):
            resolved = spec.source_path.resolve()
            wb = cache[resolved]
            title = _sanitize_sheet_title(spec.output_title, idx, seen_titles)
            overrides.append(
                f'<Override PartName="/xl/worksheets/sheet{idx}.xml" '
                'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
            )
            wb_sheets.append(f'<sheet name="{_xml_attr(title)}" sheetId="{idx}" r:id="rId{idx}"/>')
            wb_rels.append(
                f'<Relationship Id="rId{idx}" Type="{_NS_REL}/worksheet" Target="worksheets/sheet{idx}.xml"/>'
            )
            sheet_xml = _build_sheet_xml(wb, spec, xf_offsets[resolved], sheet_index=idx)
            sheet_payloads.append((idx, sheet_xml))

        rel_ct = "application/vnd.openxmlformats-package.relationships+xml"
        wb_pr = '<workbookPr date1904="1"/>' if date1904 else ""
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr(
                "[Content_Types].xml",
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                f'<Types xmlns="{_NS_CT}">'
                f'<Default Extension="rels" ContentType="{rel_ct}"/>'
                '<Default Extension="xml" ContentType="application/xml"/>'
                f"{''.join(overrides)}</Types>",
            )
            zf.writestr(
                "_rels/.rels",
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                f'<Relationships xmlns="{_NS_PKG}">'
                f'<Relationship Id="rId1" Type="{_NS_REL}/officeDocument" Target="xl/workbook.xml"/>'
                "</Relationships>",
            )
            zf.writestr(
                "xl/workbook.xml",
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                f'<workbook xmlns="{_NS_MAIN}" xmlns:r="{_NS_REL}">'
                f"{wb_pr}<sheets>{''.join(wb_sheets)}</sheets></workbook>",
            )
            zf.writestr(
                "xl/_rels/workbook.xml.rels",
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                f'<Relationships xmlns="{_NS_PKG}">{"".join(wb_rels)}</Relationships>',
            )
            zf.writestr("xl/styles.xml", styles_bytes)
            if theme_bytes is not None:
                zf.writestr("xl/theme/theme1.xml", theme_bytes)
            for idx, sheet_xml in sheet_payloads:
                zf.writestr(f"xl/worksheets/sheet{idx}.xml", sheet_xml)
        return buf.getvalue()


def _xml_attr(text: str) -> str:
    return (
        _sanitize_text(text)
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )
