"""Dashboard KPIs and exportable reports endpoints (SRS FR-12/FR-13, Prompt M12/M13)."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response

from app.api.deps import ContainerDep
from app.api.routes.files import FilesDep
from app.api.schemas.dashboard import ReportFormatDto, ReportKindDto, WorkspaceDashboardDto
from app.api.schemas.quality import IssueStatusDto, ProposalStatusDto, Severity
from app.application.use_cases.dashboard import DashboardService
from app.domain.entities.dashboard import ReportFormat, ReportKind
from app.domain.entities.quality import IssueFilter, ProposalFilter
from app.domain.rules.audit_filter import build_filter

router = APIRouter()


def get_dashboard_service(container: ContainerDep) -> DashboardService:
    return container.dashboard


DashboardDep = Annotated[DashboardService, Depends(get_dashboard_service)]


def _attachment_response(payload: bytes, filename: str, media_type: str) -> Response:
    return Response(
        content=payload,
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get(
    "/workspaces/{workspace_id}/dashboard",
    response_model=WorkspaceDashboardDto,
    operation_id="getWorkspaceDashboard",
    tags=["dashboard"],
)
def get_workspace_dashboard(
    workspace_id: str,
    dash: DashboardDep,
    svc: FilesDep,
) -> WorkspaceDashboardDto:
    svc.open_workspace(workspace_id)
    return WorkspaceDashboardDto.of(dash.get_dashboard(workspace_id))


@router.get(
    "/workspaces/{workspace_id}/reports/export",
    response_class=Response,
    operation_id="exportWorkspaceReport",
    tags=["reports"],
    responses={200: {"content": {"application/octet-stream": {}}}},
)
def export_workspace_report(
    workspace_id: str,
    dash: DashboardDep,
    svc: FilesDep,
    kind: ReportKindDto = "summary",
    export_format: Annotated[ReportFormatDto, Query(alias="format")] = "xlsx",
    run_id: Annotated[str | None, Query(alias="runId", max_length=64)] = None,
    severity: Severity | None = None,
    issue_status: Annotated[IssueStatusDto | None, Query(alias="issueStatus")] = None,
    proposal_status: Annotated[ProposalStatusDto | None, Query(alias="proposalStatus")] = None,
    rule_id: Annotated[str | None, Query(alias="ruleId", max_length=64)] = None,
    rule_type: Annotated[str | None, Query(alias="ruleType", max_length=64)] = None,
    worksheet_id: Annotated[str | None, Query(alias="worksheetId", max_length=64)] = None,
    at_from: Annotated[str | None, Query(alias="from", max_length=40)] = None,
    at_to: Annotated[str | None, Query(alias="to", max_length=40)] = None,
    file_id: Annotated[str | None, Query(alias="fileId", max_length=64)] = None,
    operation_id: Annotated[str | None, Query(alias="operationId", max_length=64)] = None,
    event_type: Annotated[str | None, Query(alias="eventType", max_length=80)] = None,
) -> Response:
    svc.open_workspace(workspace_id)
    issue_filt = IssueFilter(
        severity=severity,
        status=issue_status,
        worksheet_id=worksheet_id,
        rule_id=rule_id,
    )
    prop_filt = ProposalFilter(
        status=proposal_status,
        rule_type=rule_type,
        worksheet_id=worksheet_id,
        file_id=file_id,
    )
    audit_filt = build_filter(at_from, at_to, file_id, operation_id, event_type)
    payload, fname, media_type = dash.export_workspace_report(
        workspace_id,
        ReportKind(kind),
        ReportFormat(export_format),
        run_id=run_id,
        issue_filter=issue_filt,
        proposal_filter=prop_filt,
        audit_filter=audit_filt,
    )
    return _attachment_response(payload, fname, media_type)


@router.get(
    "/validation/runs/{run_id}/export",
    response_class=Response,
    operation_id="exportValidationRunReport",
    tags=["validation", "reports"],
    responses={200: {"content": {"application/octet-stream": {}}}},
)
def export_validation_run_report(
    run_id: str,
    dash: DashboardDep,
    svc: FilesDep,
    export_format: Annotated[ReportFormatDto, Query(alias="format")] = "xlsx",
    severity: Severity | None = None,
    status_filter: Annotated[IssueStatusDto | None, Query(alias="status")] = None,
    rule_id: Annotated[str | None, Query(alias="ruleId", max_length=64)] = None,
    worksheet_id: Annotated[str | None, Query(alias="worksheetId", max_length=64)] = None,
) -> Response:
    ws = svc.locate("validation_run", run_id)
    filt = IssueFilter(
        severity=severity,
        status=status_filter,
        worksheet_id=worksheet_id,
        rule_id=rule_id,
    )
    payload, fname, media_type = dash.export_validation_run(ws, run_id, ReportFormat(export_format), filt)
    return _attachment_response(payload, fname, media_type)


@router.get(
    "/cleaning/runs/{run_id}/export",
    response_class=Response,
    operation_id="exportCleaningRunReport",
    tags=["cleaning", "reports"],
    responses={200: {"content": {"application/octet-stream": {}}}},
)
def export_cleaning_run_report(
    run_id: str,
    dash: DashboardDep,
    svc: FilesDep,
    export_format: Annotated[ReportFormatDto, Query(alias="format")] = "xlsx",
    status_filter: Annotated[ProposalStatusDto | None, Query(alias="status")] = None,
    rule_type: Annotated[str | None, Query(alias="ruleType", max_length=64)] = None,
    file_id: Annotated[str | None, Query(alias="fileId", max_length=64)] = None,
    worksheet_id: Annotated[str | None, Query(alias="worksheetId", max_length=64)] = None,
) -> Response:
    ws = svc.locate("cleaning_run", run_id)
    filt = ProposalFilter(
        status=status_filter,
        rule_type=rule_type,
        worksheet_id=worksheet_id,
        file_id=file_id,
    )
    payload, fname, media_type = dash.export_cleaning_run(ws, run_id, ReportFormat(export_format), filt)
    return _attachment_response(payload, fname, media_type)


@router.get(
    "/audit/export",
    response_class=Response,
    operation_id="exportAuditReport",
    tags=["audit", "reports"],
    responses={200: {"content": {"application/octet-stream": {}}}},
)
def export_audit_report(
    dash: DashboardDep,
    svc: FilesDep,
    workspace_id: Annotated[str, Query(alias="workspaceId", max_length=64)],
    export_format: Annotated[ReportFormatDto, Query(alias="format")] = "xlsx",
    at_from: Annotated[str | None, Query(alias="from", max_length=40)] = None,
    at_to: Annotated[str | None, Query(alias="to", max_length=40)] = None,
    file_id: Annotated[str | None, Query(alias="fileId", max_length=64)] = None,
    operation_id: Annotated[str | None, Query(alias="operationId", max_length=64)] = None,
    event_type: Annotated[str | None, Query(alias="eventType", max_length=80)] = None,
) -> Response:
    svc.open_workspace(workspace_id)
    filt = build_filter(at_from, at_to, file_id, operation_id, event_type)
    payload, fname, media_type = dash.export_audit(workspace_id, ReportFormat(export_format), filt)
    return _attachment_response(payload, fname, media_type)
