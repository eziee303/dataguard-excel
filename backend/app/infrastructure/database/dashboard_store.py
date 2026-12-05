"""SQLite implementation of ``DashboardRepository`` (SRS FR-12/FR-13, Prompt M12/M13)."""

from __future__ import annotations

import json
from collections.abc import Callable

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.domain.entities.audit import AuditEntry, AuditFilter
from app.domain.entities.dashboard import (
    CleaningReportRow,
    DashboardFileSummary,
    DuplicateReportRow,
    ValidationReportRow,
    WorkspaceDashboard,
)
from app.domain.entities.quality import IssueFilter, ProposalFilter, RunStatus
from app.domain.errors import NotFoundError, RunNotReadyError
from app.domain.rules.matching import GroupType, MatchClass
from app.domain.rules.validation import ValidationRuleType, cell_text
from app.domain.value_objects.cell import cell_from_dict
from app.infrastructure.clock_ids import utc_now_iso
from app.infrastructure.database.audit_store import _to_entry
from app.infrastructure.database.engine import SqliteDatabase
from app.infrastructure.database.models.exports import ExportJobRow
from app.infrastructure.database.models.files import (
    OperationItemRow,
    OperationRow,
    SourceFileRow,
    WorkbookVersionRow,
    WorkingCopyRow,
    WorksheetColumnRow,
    WorksheetRow,
)
from app.infrastructure.database.models.matching import (
    MatchCandidateRow,
    MatchGroupRow,
    MatchingRunRow,
)
from app.infrastructure.database.models.quality import (
    CleaningProposalRow,
    CleaningRunRow,
    ValidationIssueRow,
    ValidationRunRow,
)
from app.infrastructure.database.models.workspace import AuditLogRow, WorkspaceRow

_MISSING_RULE_TYPES = frozenset({ValidationRuleType.REQUIRED.value, ValidationRuleType.EMPTY_CELL.value})
_NAME_RULE_TYPES = frozenset(
    {ValidationRuleType.NAME_COMPLETENESS.value, ValidationRuleType.WORD_COUNT.value}
)


def _decode_cell_str(raw_json: str | None) -> str:
    if raw_json is None:
        return ""
    try:
        parsed = json.loads(raw_json)
    except (ValueError, TypeError):
        return raw_json
    if isinstance(parsed, dict) and "t" in parsed:
        return cell_text(cell_from_dict(parsed))
    return str(parsed)


def _latest_completed_validation_run(session: Session) -> ValidationRunRow | None:
    return session.execute(
        select(ValidationRunRow)
        .where(ValidationRunRow.status == RunStatus.COMPLETED.value)
        .order_by(ValidationRunRow.started_at.desc(), ValidationRunRow.id.desc())
        .limit(1)
    ).scalar_one_or_none()


def _latest_completed_cleaning_run(session: Session) -> CleaningRunRow | None:
    return session.execute(
        select(CleaningRunRow)
        .where(CleaningRunRow.status == RunStatus.COMPLETED.value)
        .order_by(CleaningRunRow.started_at.desc(), CleaningRunRow.id.desc())
        .limit(1)
    ).scalar_one_or_none()


def _latest_completed_matching_run(session: Session) -> MatchingRunRow | None:
    return session.execute(
        select(MatchingRunRow)
        .where(MatchingRunRow.status == RunStatus.COMPLETED.value)
        .order_by(MatchingRunRow.started_at.desc(), MatchingRunRow.id.desc())
        .limit(1)
    ).scalar_one_or_none()


class SqliteDashboardRepository:
    def __init__(self, db_for: Callable[[str], SqliteDatabase]) -> None:
        self._db = db_for

    def snapshot(self, workspace_id: str) -> WorkspaceDashboard:
        with self._db(workspace_id).read() as s:
            ws = s.execute(select(WorkspaceRow)).scalar_one()

            # 1. Active files + versions + worksheets + columns
            active_files = list(
                s.execute(
                    select(SourceFileRow)
                    .where(SourceFileRow.removed_at.is_(None))
                    .order_by(SourceFileRow.created_at.desc(), SourceFileRow.id.desc())
                ).scalars()
            )
            active_file_ids = [f.id for f in active_files]
            files_by_status: dict[str, int] = {}
            for f in active_files:
                files_by_status[f.status] = files_by_status.get(f.status, 0) + 1

            version_map: dict[str, int] = {}
            if active_file_ids:
                for fid, vno in s.execute(
                    select(WorkingCopyRow.source_file_id, WorkbookVersionRow.version_no)
                    .join(WorkbookVersionRow, WorkingCopyRow.current_version_id == WorkbookVersionRow.id)
                    .where(WorkingCopyRow.source_file_id.in_(active_file_ids))
                ):
                    version_map[str(fid)] = int(vno)

            sheets = (
                list(
                    s.execute(
                        select(WorksheetRow).where(WorksheetRow.source_file_id.in_(active_file_ids))
                    ).scalars()
                )
                if active_file_ids
                else []
            )
            sheet_ids = [sh.id for sh in sheets]
            cols_per_sheet: dict[str, int] = {}
            if sheet_ids:
                for sid, cnt in s.execute(
                    select(WorksheetColumnRow.worksheet_id, func.count(WorksheetColumnRow.id))
                    .where(WorksheetColumnRow.worksheet_id.in_(sheet_ids))
                    .group_by(WorksheetColumnRow.worksheet_id)
                ):
                    cols_per_sheet[str(sid)] = int(cnt)

            total_worksheets = len(sheets)
            total_records = sum(int(sh.record_count) for sh in sheets)
            total_columns = sum(cols_per_sheet.values())
            sheet_cells = sum(
                int(sh.record_count) * cols_per_sheet.get(sh.id, int(sh.max_col)) for sh in sheets
            )

            # 2. Validation metrics (latest completed run)
            v_run = _latest_completed_validation_run(s)
            critical_errors = warnings = infos = 0
            open_issues = resolved_issues = ignored_issues = 0
            missing_values = invalid_values = incomplete_names = 0
            file_open_issues: dict[str, int] = {}
            scanned_from_runs = 0
            if v_run is not None:
                v_stats = json.loads(v_run.stats_json)
                if isinstance(v_stats, dict) and isinstance(v_stats.get("cells"), int):
                    scanned_from_runs = max(scanned_from_runs, int(v_stats["cells"]))
                for sev, st, rtype, fid, cnt in s.execute(
                    select(
                        ValidationIssueRow.severity,
                        ValidationIssueRow.status,
                        ValidationIssueRow.rule_type,
                        ValidationIssueRow.source_file_id,
                        func.count(ValidationIssueRow.id),
                    )
                    .where(ValidationIssueRow.run_id == v_run.id)
                    .group_by(
                        ValidationIssueRow.severity,
                        ValidationIssueRow.status,
                        ValidationIssueRow.rule_type,
                        ValidationIssueRow.source_file_id,
                    )
                ):
                    n = int(cnt)
                    if st == "superseded":
                        continue
                    if st == "open":
                        open_issues += n
                        file_open_issues[str(fid)] = file_open_issues.get(str(fid), 0) + n
                        if sev == "critical":
                            critical_errors += n
                        elif sev == "warning":
                            warnings += n
                        else:
                            infos += n
                        if rtype in _MISSING_RULE_TYPES:
                            missing_values += n
                        elif rtype in _NAME_RULE_TYPES:
                            incomplete_names += n
                        else:
                            invalid_values += n
                    elif st == "resolved":
                        resolved_issues += n
                    elif st == "ignored":
                        ignored_issues += n

            # Also include column-level empty cell stats when no empty_cell validation rule has run yet
            if missing_values == 0 and sheet_ids:
                col_empty = 0
                for raw_stats in s.execute(
                    select(WorksheetColumnRow.stats_json).where(
                        WorksheetColumnRow.worksheet_id.in_(sheet_ids),
                        WorksheetColumnRow.stats_json.is_not(None),
                    )
                ).scalars():
                    if raw_stats:
                        st_obj = json.loads(raw_stats)
                        if isinstance(st_obj, dict) and isinstance(st_obj.get("emptyCount"), int):
                            col_empty += int(st_obj["emptyCount"])
                missing_values = col_empty

            # 3. Cleaning metrics (latest completed run)
            c_run = _latest_completed_cleaning_run(s)
            total_proposals = pending_proposals = approved_proposals = applied_proposals = (
                rejected_proposals
            ) = 0
            file_pending_proposals: dict[str, int] = {}
            if c_run is not None:
                c_stats = json.loads(c_run.stats_json)
                if isinstance(c_stats, dict) and isinstance(c_stats.get("cells"), int):
                    scanned_from_runs = max(scanned_from_runs, int(c_stats["cells"]))
                for st, fid, cnt in s.execute(
                    select(
                        CleaningProposalRow.status,
                        CleaningProposalRow.source_file_id,
                        func.count(CleaningProposalRow.id),
                    )
                    .where(CleaningProposalRow.run_id == c_run.id)
                    .group_by(CleaningProposalRow.status, CleaningProposalRow.source_file_id)
                ):
                    n = int(cnt)
                    if st == "stale":
                        continue
                    total_proposals += n
                    if st == "proposed":
                        pending_proposals += n
                        file_pending_proposals[str(fid)] = file_pending_proposals.get(str(fid), 0) + n
                    elif st == "approved":
                        approved_proposals += n
                        file_pending_proposals[str(fid)] = file_pending_proposals.get(str(fid), 0) + n
                    elif st == "applied":
                        applied_proposals += n
                    elif st == "rejected":
                        rejected_proposals += n

            total_scanned_cells = max(sheet_cells, scanned_from_runs)

            # 4. Matching & duplicates metrics (across latest completed self-match + cross-match runs)
            completed_m_runs = list(
                s.execute(
                    select(MatchingRunRow)
                    .where(MatchingRunRow.status == RunStatus.COMPLETED.value)
                    .order_by(MatchingRunRow.started_at.desc(), MatchingRunRow.id.desc())
                ).scalars()
            )
            m_run = completed_m_runs[0] if completed_m_runs else None
            # Keep the latest self-match run AND latest cross-sheet run so neither hides the other
            selected_m_ids: list[str] = []
            seen_self = False
            seen_cross = False
            self_run_ids: set[str] = set()
            for mr in completed_m_runs:
                snap = json.loads(mr.profile_snapshot_json)
                is_self = isinstance(snap, dict) and snap.get("targetWorksheetId") is None
                if is_self and not seen_self:
                    seen_self = True
                    selected_m_ids.append(mr.id)
                    self_run_ids.add(mr.id)
                elif not is_self and not seen_cross:
                    seen_cross = True
                    selected_m_ids.append(mr.id)
                if seen_self and seen_cross:
                    break

            potential_duplicates = exact_matches = similarity_matches = unresolved_conflicts = 0
            open_match_groups = decided_match_groups = 0
            if selected_m_ids:
                for rid, gtype, cls, gst, cnt in s.execute(
                    select(
                        MatchGroupRow.run_id,
                        MatchGroupRow.group_type,
                        MatchGroupRow.classification,
                        MatchGroupRow.status,
                        func.count(MatchGroupRow.id),
                    )
                    .where(MatchGroupRow.run_id.in_(selected_m_ids))
                    .group_by(
                        MatchGroupRow.run_id,
                        MatchGroupRow.group_type,
                        MatchGroupRow.classification,
                        MatchGroupRow.status,
                    )
                ):
                    n = int(cnt)
                    if gst == "open":
                        open_match_groups += n
                    else:
                        decided_match_groups += n
                    if str(rid) in self_run_ids or gtype == GroupType.DUPLICATE_CLUSTER.value:
                        potential_duplicates += n
                    if cls == MatchClass.EXACT.value:
                        exact_matches += n
                    elif cls in (MatchClass.HIGH.value, MatchClass.MEDIUM.value, MatchClass.LOW.value):
                        similarity_matches += n
                    elif cls == MatchClass.CONFLICTING.value and gst == "open":
                        unresolved_conflicts += n

            # 5. Executed operations, approved changes & completed exports
            mutation_ops = int(
                s.execute(
                    select(func.count(OperationRow.id)).where(
                        OperationRow.status.in_(("applied", "committed")),
                        OperationRow.history_state == "done",
                    )
                ).scalar_one()
            )
            v_runs_cnt = int(
                s.execute(
                    select(func.count(ValidationRunRow.id)).where(ValidationRunRow.status == "completed")
                ).scalar_one()
            )
            c_runs_cnt = int(
                s.execute(
                    select(func.count(CleaningRunRow.id)).where(CleaningRunRow.status == "completed")
                ).scalar_one()
            )
            m_runs_cnt = int(
                s.execute(
                    select(func.count(MatchingRunRow.id)).where(MatchingRunRow.status == "completed")
                ).scalar_one()
            )
            executed_operations = mutation_ops + v_runs_cnt + c_runs_cnt + m_runs_cnt
            changed_cells = int(
                s.execute(
                    select(func.count(OperationItemRow.id))
                    .join(OperationRow, OperationItemRow.operation_id == OperationRow.id)
                    .where(
                        OperationItemRow.status.in_(("applied", "committed")),
                        OperationRow.history_state == "done",
                    )
                ).scalar_one()
            )
            approved_changes = (
                max(changed_cells, applied_proposals + resolved_issues)
                + approved_proposals
                + decided_match_groups
            )
            completed_exports = int(
                s.execute(
                    select(func.count(ExportJobRow.id)).where(ExportJobRow.status == "completed")
                ).scalar_one()
            )

            # 6. Progress & per-file summary
            remaining_issues = open_issues + pending_proposals + approved_proposals + open_match_groups
            resolved_total = (
                resolved_issues
                + ignored_issues
                + applied_proposals
                + rejected_proposals
                + decided_match_groups
            )
            total_actionable = remaining_issues + resolved_total
            if not active_files:
                completion_pct = 0.0
            elif total_actionable == 0:
                analyzed_cnt = sum(
                    1 for f in active_files if f.status in ("analyzed", "has_issues", "processed")
                )
                completion_pct = round(100.0 * analyzed_cnt / len(active_files), 1)
            else:
                completion_pct = round(100.0 * resolved_total / total_actionable, 1)

            sheets_by_file: dict[str, list[WorksheetRow]] = {}
            for sh in sheets:
                sheets_by_file.setdefault(sh.source_file_id, []).append(sh)

            file_summaries = tuple(
                DashboardFileSummary(
                    id=f.id,
                    display_name=f.display_name,
                    format=f.format,
                    status=f.status,
                    compatibility=f.compatibility,
                    version_no=version_map.get(f.id, 1),
                    worksheet_count=len(sheets_by_file.get(f.id, [])),
                    record_count=sum(int(sh.record_count) for sh in sheets_by_file.get(f.id, [])),
                    scanned_cells=sum(
                        int(sh.record_count) * cols_per_sheet.get(sh.id, int(sh.max_col))
                        for sh in sheets_by_file.get(f.id, [])
                    ),
                    open_issues=file_open_issues.get(f.id, 0),
                    pending_proposals=file_pending_proposals.get(f.id, 0),
                )
                for f in active_files
            )

            return WorkspaceDashboard(
                workspace_id=ws.id,
                workspace_name=ws.name,
                generated_at=utc_now_iso(),
                total_files=len(active_files),
                files_by_status=files_by_status,
                total_worksheets=total_worksheets,
                total_records=total_records,
                total_columns=total_columns,
                total_scanned_cells=total_scanned_cells,
                latest_validation_run_id=v_run.id if v_run else None,
                latest_validation_at=v_run.finished_at or v_run.started_at if v_run else None,
                critical_errors=critical_errors,
                warnings=warnings,
                infos=infos,
                open_issues=open_issues,
                resolved_issues=resolved_issues,
                ignored_issues=ignored_issues,
                missing_values=missing_values,
                invalid_values=invalid_values,
                incomplete_names=incomplete_names,
                latest_cleaning_run_id=c_run.id if c_run else None,
                latest_cleaning_at=c_run.finished_at or c_run.started_at if c_run else None,
                total_proposals=total_proposals,
                pending_proposals=pending_proposals + approved_proposals,
                approved_proposals=approved_proposals,
                applied_proposals=applied_proposals,
                rejected_proposals=rejected_proposals,
                latest_matching_run_id=m_run.id if m_run else None,
                latest_matching_at=m_run.finished_at or m_run.started_at if m_run else None,
                potential_duplicates=potential_duplicates,
                exact_matches=exact_matches,
                similarity_matches=similarity_matches,
                unresolved_conflicts=unresolved_conflicts,
                open_match_groups=open_match_groups,
                decided_match_groups=decided_match_groups,
                executed_operations=executed_operations,
                approved_changes=approved_changes,
                completed_exports=completed_exports,
                remaining_issues=remaining_issues,
                total_actionable_items=total_actionable,
                completion_pct=completion_pct,
                files=file_summaries,
            )

    # ------------------------------------------------------------------ report rows
    def validation_report_rows(
        self,
        workspace_id: str,
        run_id: str | None = None,
        filt: IssueFilter | None = None,
        limit: int = 50_000,
    ) -> list[ValidationReportRow]:
        with self._db(workspace_id).read() as s:
            if run_id is not None:
                run = s.get(ValidationRunRow, run_id)
                if run is None:
                    raise NotFoundError("validation run not found", {"runId": run_id})
                if run.status != RunStatus.COMPLETED.value:
                    raise RunNotReadyError("validation run is not ready", {"runId": run_id})
                target_run_id = run.id
            else:
                latest = _latest_completed_validation_run(s)
                if latest is None:
                    return []
                target_run_id = latest.id

            q = (
                select(ValidationIssueRow, SourceFileRow.display_name, WorksheetRow.original_name)
                .join(SourceFileRow, ValidationIssueRow.source_file_id == SourceFileRow.id)
                .join(WorksheetRow, ValidationIssueRow.worksheet_id == WorksheetRow.id)
                .where(ValidationIssueRow.run_id == target_run_id)
                .order_by(ValidationIssueRow.seq.asc())
                .limit(limit)
            )
            if filt is not None:
                if filt.severity is not None:
                    q = q.where(ValidationIssueRow.severity == filt.severity)
                if filt.rule_id is not None:
                    q = q.where(ValidationIssueRow.rule_id == filt.rule_id)
                if filt.worksheet_id is not None:
                    q = q.where(ValidationIssueRow.worksheet_id == filt.worksheet_id)
                if filt.status is not None:
                    q = q.where(ValidationIssueRow.status == filt.status)
            out: list[ValidationReportRow] = []
            for issue, fname, sname in s.execute(q):
                out.append(
                    ValidationReportRow(
                        seq=issue.seq,
                        file_name=str(fname),
                        sheet_name=str(sname),
                        cell_ref=issue.cell_ref or "",
                        row_num=issue.row_num,
                        rule_type=issue.rule_type,
                        severity=issue.severity,
                        original_value=_decode_cell_str(issue.original_value),
                        explanation_key=issue.explanation_key,
                        suggested_value=_decode_cell_str(issue.suggested_value),
                        status=issue.status,
                    )
                )
            return out

    def cleaning_report_rows(
        self,
        workspace_id: str,
        run_id: str | None = None,
        filt: ProposalFilter | None = None,
        limit: int = 50_000,
    ) -> list[CleaningReportRow]:
        with self._db(workspace_id).read() as s:
            if run_id is not None:
                run = s.get(CleaningRunRow, run_id)
                if run is None:
                    raise NotFoundError("cleaning run not found", {"runId": run_id})
                if run.status != RunStatus.COMPLETED.value:
                    raise RunNotReadyError("cleaning run is not ready", {"runId": run_id})
                target_run_id = run.id
            else:
                latest = _latest_completed_cleaning_run(s)
                if latest is None:
                    return []
                target_run_id = latest.id

            q = (
                select(CleaningProposalRow, SourceFileRow.display_name, WorksheetRow.original_name)
                .join(SourceFileRow, CleaningProposalRow.source_file_id == SourceFileRow.id)
                .join(WorksheetRow, CleaningProposalRow.worksheet_id == WorksheetRow.id)
                .where(CleaningProposalRow.run_id == target_run_id)
                .order_by(CleaningProposalRow.seq.asc())
                .limit(limit)
            )
            if filt is not None:
                if filt.status is not None:
                    q = q.where(CleaningProposalRow.status == filt.status)
                if filt.file_id is not None:
                    q = q.where(CleaningProposalRow.source_file_id == filt.file_id)
                if filt.worksheet_id is not None:
                    q = q.where(CleaningProposalRow.worksheet_id == filt.worksheet_id)
                if filt.rule_type is not None:
                    q = q.where(CleaningProposalRow.applied_rules_json.contains(f'"{filt.rule_type}"'))
            out: list[CleaningReportRow] = []
            for prop, fname, sname in s.execute(q):
                rules_raw = json.loads(prop.applied_rules_json)
                rules = tuple(str(r) for r in rules_raw) if isinstance(rules_raw, list) else ()
                out.append(
                    CleaningReportRow(
                        seq=prop.seq,
                        file_name=str(fname),
                        sheet_name=str(sname),
                        cell_ref=prop.cell_ref,
                        row_num=prop.row_num,
                        original_value=_decode_cell_str(prop.original_value),
                        proposed_value=_decode_cell_str(prop.proposed_value),
                        applied_rules=rules,
                        status=prop.status,
                    )
                )
            return out

    def duplicate_report_rows(
        self,
        workspace_id: str,
        run_id: str | None = None,
        limit: int = 50_000,
    ) -> list[DuplicateReportRow]:
        with self._db(workspace_id).read() as s:
            if run_id is not None:
                run = s.get(MatchingRunRow, run_id)
                if run is None:
                    raise NotFoundError("matching run not found", {"runId": run_id})
                if run.status != RunStatus.COMPLETED.value:
                    raise RunNotReadyError("matching run is not ready", {"runId": run_id})
                runs = [run]
            else:
                latest = _latest_completed_matching_run(s)
                runs = [latest] if latest is not None else []
            if not runs:
                return []

            sheet_labels: dict[str, str] = {}
            for sid, fname, sname in s.execute(
                select(WorksheetRow.id, SourceFileRow.display_name, WorksheetRow.original_name).join(
                    SourceFileRow, WorksheetRow.source_file_id == SourceFileRow.id
                )
            ):
                sheet_labels[str(sid)] = f"{fname} / {sname}"

            target_run = runs[0]
            snap = json.loads(target_run.profile_snapshot_json)
            src_id = str(snap.get("sourceWorksheetId", "")) if isinstance(snap, dict) else ""
            tgt_id_raw = snap.get("targetWorksheetId") if isinstance(snap, dict) else None
            tgt_id = str(tgt_id_raw) if tgt_id_raw else src_id
            src_label = sheet_labels.get(src_id, src_id)
            tgt_label = sheet_labels.get(tgt_id, tgt_id)

            groups = list(
                s.execute(
                    select(MatchGroupRow)
                    .where(MatchGroupRow.run_id == target_run.id)
                    .order_by(MatchGroupRow.seq.asc())
                    .limit(limit)
                ).scalars()
            )
            top_pair: dict[str, str] = {}
            if groups:
                for gid, lrow, rrow in s.execute(
                    select(
                        MatchCandidateRow.group_id,
                        MatchCandidateRow.left_row,
                        MatchCandidateRow.right_row,
                    ).where(MatchCandidateRow.run_id == target_run.id, MatchCandidateRow.seq == 1)
                ):
                    top_pair[str(gid)] = f"{lrow} ↔ {rrow}"

            return [
                DuplicateReportRow(
                    seq=g.seq,
                    run_id=g.run_id,
                    source_label=src_label,
                    target_label=tgt_label,
                    group_type=g.group_type,
                    classification=g.classification,
                    max_score=round(float(g.max_score), 1),
                    min_pair_score=round(float(g.min_pair_score), 1),
                    left_count=g.left_count,
                    right_count=g.right_count,
                    candidate_count=g.candidate_count,
                    top_pair_rows=top_pair.get(g.id, ""),
                    status=g.status,
                    reason=g.status_reason or "",
                )
                for g in groups
            ]

    def audit_report_rows(
        self,
        workspace_id: str,
        filt: AuditFilter | None = None,
        limit: int = 50_000,
    ) -> tuple[dict[str, str], list[AuditEntry]]:
        with self._db(workspace_id).read() as s:
            file_names = {
                str(fid): str(name)
                for fid, name in s.execute(select(SourceFileRow.id, SourceFileRow.display_name))
            }
            q = select(AuditLogRow).order_by(AuditLogRow.seq.desc()).limit(limit)
            if filt is not None and not filt.empty:
                if filt.at_from:
                    q = q.where(AuditLogRow.at >= filt.at_from)
                if filt.at_before:
                    q = q.where(AuditLogRow.at < filt.at_before)
                if filt.file_id:
                    q = q.where(AuditLogRow.source_file_id == filt.file_id)
                if filt.operation_id:
                    q = q.where(AuditLogRow.operation_id == filt.operation_id)
                if filt.event_type:
                    if filt.event_type.endswith("*"):
                        q = q.where(AuditLogRow.event_type.startswith(filt.event_type[:-1], autoescape=True))
                    else:
                        q = q.where(AuditLogRow.event_type == filt.event_type)
            entries = [_to_entry(r) for r in s.execute(q).scalars()]
            return file_names, entries
