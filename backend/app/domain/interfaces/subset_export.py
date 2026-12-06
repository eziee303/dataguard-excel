"""Ports for format-preserving OOXML subset and side-by-side workbook exports."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

from app.domain.value_objects.cell import CellValue


@dataclass(frozen=True, slots=True)
class ExtraColumnSpec:
    """An appended column (e.g. cleaned/modified values) whose formatting clones ``source_col``."""

    header: str
    source_col: int
    values_by_row: Mapping[int, CellValue]


@dataclass(frozen=True, slots=True)
class SheetExportSpec:
    """One output sheet derived from an uploaded workbook sheet while preserving its formatting."""

    source_path: Path
    source_sheet_name: str
    output_title: str
    header_row: int | None
    data_first_row: int
    keep_rows: Sequence[int] | None  # None = keep all data rows; [] = header rows only
    keep_cols: Sequence[int] | None = None  # None = all original columns
    cell_overrides: Mapping[tuple[int, int], CellValue] = field(default_factory=dict)
    extra_columns: Sequence[ExtraColumnSpec] = ()


class SubsetWorkbookBuilder(Protocol):
    """Builds a format-preserving ``.xlsx`` workbook from one or more uploaded workbook sheets."""

    def build_xlsx(self, specs: Sequence[SheetExportSpec]) -> bytes: ...
