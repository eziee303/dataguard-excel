"""Repository port for workspace dashboard KPIs and report rows (SRS FR-12/FR-13)."""

from __future__ import annotations

from typing import Protocol

from app.domain.entities.audit import AuditEntry, AuditFilter
from app.domain.entities.dashboard import (
    CleaningReportRow,
    DuplicateReportRow,
    ValidationReportRow,
    WorkspaceDashboard,
)
from app.domain.entities.quality import IssueFilter, ProposalFilter


class DashboardRepository(Protocol):
    def snapshot(self, workspace_id: str) -> WorkspaceDashboard: ...

    def validation_report_rows(
        self,
        workspace_id: str,
        run_id: str | None = None,
        filt: IssueFilter | None = None,
        limit: int = 50_000,
    ) -> list[ValidationReportRow]: ...

    def cleaning_report_rows(
        self,
        workspace_id: str,
        run_id: str | None = None,
        filt: ProposalFilter | None = None,
        limit: int = 50_000,
    ) -> list[CleaningReportRow]: ...

    def duplicate_report_rows(
        self,
        workspace_id: str,
        run_id: str | None = None,
        limit: int = 50_000,
    ) -> list[DuplicateReportRow]: ...

    def audit_report_rows(
        self,
        workspace_id: str,
        filt: AuditFilter | None = None,
        limit: int = 50_000,
    ) -> tuple[dict[str, str], list[AuditEntry]]: ...
