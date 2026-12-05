"""Dashboard KPIs and exportable report entities (SRS FR-12/FR-13, Prompt M12/M13)."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


class ReportKind(StrEnum):
    SUMMARY = "summary"
    VALIDATION = "validation"
    CLEANING = "cleaning"
    DUPLICATES = "duplicates"
    AUDIT = "audit"


class ReportFormat(StrEnum):
    XLSX = "xlsx"
    CSV = "csv"


@dataclass(frozen=True, slots=True)
class DashboardFileSummary:
    id: str
    display_name: str
    format: str
    status: str
    compatibility: str | None
    version_no: int
    worksheet_count: int
    record_count: int
    scanned_cells: int
    open_issues: int
    pending_proposals: int


@dataclass(frozen=True, slots=True)
class WorkspaceDashboard:
    workspace_id: str
    workspace_name: str
    generated_at: str
    # Inventory & volume
    total_files: int
    files_by_status: dict[str, int]
    total_worksheets: int
    total_records: int
    total_columns: int
    total_scanned_cells: int
    # Validation & quality breakdown
    latest_validation_run_id: str | None
    latest_validation_at: str | None
    critical_errors: int
    warnings: int
    infos: int
    open_issues: int
    resolved_issues: int
    ignored_issues: int
    missing_values: int
    invalid_values: int
    incomplete_names: int
    # Cleaning breakdown
    latest_cleaning_run_id: str | None
    latest_cleaning_at: str | None
    total_proposals: int
    pending_proposals: int
    approved_proposals: int
    applied_proposals: int
    rejected_proposals: int
    # Matching & duplicates breakdown
    latest_matching_run_id: str | None
    latest_matching_at: str | None
    potential_duplicates: int
    exact_matches: int
    similarity_matches: int
    unresolved_conflicts: int
    open_match_groups: int
    decided_match_groups: int
    # Operations, exports & overall completion
    executed_operations: int
    approved_changes: int
    completed_exports: int
    remaining_issues: int
    total_actionable_items: int
    completion_pct: float
    files: tuple[DashboardFileSummary, ...]


@dataclass(frozen=True, slots=True)
class ValidationReportRow:
    seq: int
    file_name: str
    sheet_name: str
    cell_ref: str
    row_num: int | None
    rule_type: str
    severity: str
    original_value: str
    explanation_key: str
    suggested_value: str
    status: str


@dataclass(frozen=True, slots=True)
class CleaningReportRow:
    seq: int
    file_name: str
    sheet_name: str
    cell_ref: str
    row_num: int
    original_value: str
    proposed_value: str
    applied_rules: tuple[str, ...]
    status: str


@dataclass(frozen=True, slots=True)
class DuplicateReportRow:
    seq: int
    run_id: str
    source_label: str
    target_label: str
    group_type: str
    classification: str
    max_score: float
    min_pair_score: float
    left_count: int
    right_count: int
    candidate_count: int
    top_pair_rows: str
    status: str
    reason: str
