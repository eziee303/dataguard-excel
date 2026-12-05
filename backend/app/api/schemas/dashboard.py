"""API schemas for workspace dashboard KPIs and report exports (SRS FR-12/FR-13)."""

from __future__ import annotations

from typing import Literal

from app.api.schemas.base import ApiModel
from app.domain.entities.dashboard import DashboardFileSummary, WorkspaceDashboard

ReportKindDto = Literal["summary", "validation", "cleaning", "duplicates", "audit"]
ReportFormatDto = Literal["xlsx", "csv"]


class DashboardFileSummaryDto(ApiModel):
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

    @classmethod
    def of(cls, item: DashboardFileSummary) -> DashboardFileSummaryDto:
        return cls(
            id=item.id,
            display_name=item.display_name,
            format=item.format,
            status=item.status,
            compatibility=item.compatibility,
            version_no=item.version_no,
            worksheet_count=item.worksheet_count,
            record_count=item.record_count,
            scanned_cells=item.scanned_cells,
            open_issues=item.open_issues,
            pending_proposals=item.pending_proposals,
        )


class WorkspaceDashboardDto(ApiModel):
    workspace_id: str
    workspace_name: str
    generated_at: str
    total_files: int
    files_by_status: dict[str, int]
    total_worksheets: int
    total_records: int
    total_columns: int
    total_scanned_cells: int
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
    latest_cleaning_run_id: str | None
    latest_cleaning_at: str | None
    total_proposals: int
    pending_proposals: int
    approved_proposals: int
    applied_proposals: int
    rejected_proposals: int
    latest_matching_run_id: str | None
    latest_matching_at: str | None
    potential_duplicates: int
    exact_matches: int
    similarity_matches: int
    unresolved_conflicts: int
    open_match_groups: int
    decided_match_groups: int
    executed_operations: int
    approved_changes: int
    completed_exports: int
    remaining_issues: int
    total_actionable_items: int
    completion_pct: float
    files: list[DashboardFileSummaryDto]

    @classmethod
    def of(cls, d: WorkspaceDashboard) -> WorkspaceDashboardDto:
        return cls(
            workspace_id=d.workspace_id,
            workspace_name=d.workspace_name,
            generated_at=d.generated_at,
            total_files=d.total_files,
            files_by_status=dict(d.files_by_status),
            total_worksheets=d.total_worksheets,
            total_records=d.total_records,
            total_columns=d.total_columns,
            total_scanned_cells=d.total_scanned_cells,
            latest_validation_run_id=d.latest_validation_run_id,
            latest_validation_at=d.latest_validation_at,
            critical_errors=d.critical_errors,
            warnings=d.warnings,
            infos=d.infos,
            open_issues=d.open_issues,
            resolved_issues=d.resolved_issues,
            ignored_issues=d.ignored_issues,
            missing_values=d.missing_values,
            invalid_values=d.invalid_values,
            incomplete_names=d.incomplete_names,
            latest_cleaning_run_id=d.latest_cleaning_run_id,
            latest_cleaning_at=d.latest_cleaning_at,
            total_proposals=d.total_proposals,
            pending_proposals=d.pending_proposals,
            approved_proposals=d.approved_proposals,
            applied_proposals=d.applied_proposals,
            rejected_proposals=d.rejected_proposals,
            latest_matching_run_id=d.latest_matching_run_id,
            latest_matching_at=d.latest_matching_at,
            potential_duplicates=d.potential_duplicates,
            exact_matches=d.exact_matches,
            similarity_matches=d.similarity_matches,
            unresolved_conflicts=d.unresolved_conflicts,
            open_match_groups=d.open_match_groups,
            decided_match_groups=d.decided_match_groups,
            executed_operations=d.executed_operations,
            approved_changes=d.approved_changes,
            completed_exports=d.completed_exports,
            remaining_issues=d.remaining_issues,
            total_actionable_items=d.total_actionable_items,
            completion_pct=d.completion_pct,
            files=[DashboardFileSummaryDto.of(f) for f in d.files],
        )
