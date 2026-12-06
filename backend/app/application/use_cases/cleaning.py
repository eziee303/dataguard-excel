"""Cleaning service (SRS FR-04, API_CONTRACTS.md §8, ADR-019).

The engine never changes data: a run stores *proposals* (original vs proposed value + the rules
that produced the change). The user approves or rejects them; only approved proposals are written,
as one ``cleaning_apply`` operation per file (undoable like any edit). A proposal whose cell
changed after the run is ``stale`` and is never applied (FR-04.09, TEST M).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from app.application.services.tabular_report import XLSX_MEDIA_TYPE, build_xlsx_bytes
from app.application.use_cases.operations import CellSetItem, CellSetRequest, OperationService
from app.application.use_cases.quality_common import (
    MAX_STORED_RESULTS,
    RESULT_BATCH,
    ScopeResolver,
    SheetTarget,
    check_name,
    run_job,
    scan_rows,
)
from app.domain.entities.files import FileFormat
from app.domain.entities.job import Job
from app.domain.entities.operations import Operation
from app.domain.entities.quality import (
    CleaningProfile,
    DecisionResult,
    Decisions,
    NewCleaningRule,
    NewProposal,
    Proposal,
    ProposalFilter,
    QualityRun,
    RuleTarget,
    RunScope,
)
from app.domain.errors import StaleProposalError, ValidationFailedError
from app.domain.interfaces.files import FileRepository, WorkspaceFiles
from app.domain.interfaces.ports import JobContext, JobRunner, Page, PageRequest
from app.domain.interfaces.quality import QualityRepository
from app.domain.interfaces.subset_export import ExtraColumnSpec, SheetExportSpec, SubsetWorkbookBuilder
from app.domain.rules.cell_edit import MAX_COL
from app.domain.rules.cleaning import (
    CLEANING_DEFAULT_ENABLED,
    CLEANING_DEFAULT_ORDER,
    CleaningConfigError,
    CleaningContext,
    CleaningResult,
    CleaningRuleType,
    CleaningStep,
    check_params,
    clean_value,
    describe_invisible,
    order_steps,
    value_hash,
)
from app.domain.rules.validation import cell_text
from app.domain.value_objects.cell import CellValue

KIND = "cleaning"
MAX_RULES = 100
MAX_TARGETS = 200
MAX_PREVIEW = 10_000
APPLY_LIMIT = 10_000  # cells per cleaning_apply operation (same limit as cell_set)
MAX_DECISION_IDS = 10_000
_NEEDS_PARAMS = frozenset({CleaningRuleType.CUSTOM_REGEX_REPLACE})


@dataclass(frozen=True, slots=True)
class CleaningRuleInput:
    rule_type: str
    targets: tuple[RuleTarget, ...] = ()
    params: dict[str, Any] | None = None
    enabled: bool = True


@dataclass(frozen=True, slots=True)
class PreviewResult:
    proposed: CellValue | None  # None = nothing would change
    applied: tuple[str, ...]
    invisible: list[dict[str, Any]]


@dataclass(frozen=True, slots=True)
class AddedColumn:
    worksheet_id: str
    col_index: int
    letter: str
    header: str


@dataclass(frozen=True, slots=True)
class ApplyResult:
    operation: Operation
    applied: int
    remaining: int
    added_columns: tuple[AddedColumn, ...] = ()


def default_rules() -> list[NewCleaningRule]:
    """Every rule type in the safe order; only the FR-04.04 "on by default" ones are enabled."""
    return [
        NewCleaningRule(rt.value, (), check_params(rt, {}), rt in CLEANING_DEFAULT_ENABLED)
        for rt in CLEANING_DEFAULT_ORDER
        if rt not in _NEEDS_PARAMS
    ]


def _check_rule(rule: CleaningRuleInput) -> NewCleaningRule:
    try:
        rule_type = CleaningRuleType(rule.rule_type)
    except ValueError as exc:
        raise ValidationFailedError("unknown rule type", {"field": "ruleType"}) from exc
    if len(rule.targets) > MAX_TARGETS:
        raise ValidationFailedError("too many targets", {"field": "targets"})
    for t in rule.targets:
        if (t.field_id is None) == (t.column is None):
            raise ValidationFailedError("a target is a field or a column", {"field": "targets"})
        if t.column is not None and not 1 <= t.column.col <= 16_384:
            raise ValidationFailedError("column out of range", {"field": "targets.col"})
    try:
        params = check_params(rule_type, dict(rule.params or {}))
    except CleaningConfigError as exc:
        raise ValidationFailedError("invalid rule parameters", {"field": f"params.{exc.reason}"}) from exc
    return NewCleaningRule(rule_type.value, rule.targets, params, rule.enabled)


def _steps(rules: Sequence[tuple[str, dict[str, Any]]]) -> list[CleaningStep]:
    return order_steps([CleaningStep(CleaningRuleType(rt), params) for rt, params in rules])


class CleaningService:
    def __init__(
        self,
        files: FileRepository,
        quality: QualityRepository,
        jobs: JobRunner,
        operations: OperationService,
        *,
        ws_files: WorkspaceFiles | None = None,
        subset_builder: SubsetWorkbookBuilder | None = None,
    ) -> None:
        self._files = files
        self._quality = quality
        self._jobs = jobs
        self._ops = operations
        self._scope = ScopeResolver(files, quality)
        self._ws_files = ws_files
        self._subset_builder = subset_builder

    # ------------------------------------------------------------------ preview (no data)
    @staticmethod
    def preview(value: CellValue, rules: Sequence[CleaningRuleInput]) -> PreviewResult:
        if value.t == "s" and len(value.raw) > MAX_PREVIEW:
            raise ValidationFailedError("value too long", {"field": "value"})
        checked = [_check_rule(r) for r in rules]
        steps = _steps([(r.rule_type, r.params) for r in checked if r.enabled])
        result: CleaningResult | None = clean_value(value, steps, CleaningContext())
        invisible = describe_invisible(value.raw) if value.t == "s" else []
        if result is None:
            return PreviewResult(None, (), invisible)
        return PreviewResult(result.proposed, tuple(r.value for r in result.applied), invisible)

    # ------------------------------------------------------------------ profiles
    def list_profiles(self, workspace_id: str) -> list[CleaningProfile]:
        profiles = self._quality.list_cleaning_profiles(workspace_id)
        if not profiles:
            self._quality.create_cleaning_profile(workspace_id, "default", None, True, default_rules())
            profiles = self._quality.list_cleaning_profiles(workspace_id)
        return profiles

    def get_profile(self, workspace_id: str, profile_id: str) -> CleaningProfile:
        return self._quality.get_cleaning_profile(workspace_id, profile_id)

    def create_profile(
        self,
        workspace_id: str,
        name: str,
        description: str | None,
        is_default: bool,
        rules: Sequence[CleaningRuleInput] | None,
    ) -> CleaningProfile:
        name, description = check_name(name, description)
        checked = default_rules() if rules is None else self._rules(rules)
        return self._quality.create_cleaning_profile(workspace_id, name, description, is_default, checked)

    def update_profile(
        self,
        workspace_id: str,
        profile_id: str,
        name: str,
        description: str | None,
        is_default: bool,
        rules: Sequence[CleaningRuleInput] | None,
    ) -> CleaningProfile:
        name, description = check_name(name, description)
        checked = None if rules is None else self._rules(rules)
        return self._quality.update_cleaning_profile(
            workspace_id, profile_id, name, description, is_default, checked
        )

    def delete_profile(self, workspace_id: str, profile_id: str) -> bool:
        return self._quality.delete_cleaning_profile(workspace_id, profile_id)

    @staticmethod
    def _rules(rules: Sequence[CleaningRuleInput]) -> list[NewCleaningRule]:
        if len(rules) > MAX_RULES:
            raise ValidationFailedError("too many rules", {"field": "rules"})
        checked = [_check_rule(r) for r in rules]
        types = [r.rule_type for r in checked]
        if len(set(types)) != len(types):
            raise ValidationFailedError("a rule type appears twice", {"field": "rules"})
        return checked

    # ------------------------------------------------------------------ runs
    def start_run(self, workspace_id: str, profile_id: str, scope: RunScope) -> tuple[QualityRun, Job]:
        profile = self._quality.get_cleaning_profile(workspace_id, profile_id)
        rules = [r for r in profile.rules if r.enabled]
        if not rules:
            raise ValidationFailedError("the profile has no enabled rules", {"field": "profileId"})
        targets = self._scope.resolve(workspace_id, scope)
        rule_snapshot: list[dict[str, Any]] = [
            {
                "id": r.id,
                "ruleType": r.rule_type,
                "params": r.params,
                "targets": [d for d in (t.to_dict() for t in r.targets) if d is not None],
            }
            for r in rules
        ]
        snapshot = {"name": profile.name, "version": profile.version, "rules": rule_snapshot}
        resolved = RunScope(
            tuple(dict.fromkeys(t.file.id for t in targets)), tuple(t.sheet.id for t in targets)
        )
        run = self._quality.create_run(workspace_id, KIND, profile.id, snapshot, resolved)

        def body(ctx: JobContext) -> dict[str, Any]:
            return self._execute(workspace_id, run.id, rule_snapshot, targets, ctx)

        job = run_job(self._jobs, self._quality, workspace_id, KIND, run, body)
        return self._quality.get_run(workspace_id, KIND, run.id), job

    @staticmethod
    def _column_steps(rules: list[dict[str, Any]], target: SheetTarget) -> dict[int, list[CleaningStep]]:
        """Steps per column: a rule without targets applies to every column of the sheet."""
        per_col: dict[int, list[tuple[str, dict[str, Any]]]] = {}
        all_cols = target.data_columns()
        for r in rules:
            cols: list[int] = []
            if not r["targets"]:
                cols = all_cols
            for t in r["targets"]:
                cols.extend(target.resolve(RuleTarget.from_dict(t), sheet_wide=False))
            for col in dict.fromkeys(cols):
                per_col.setdefault(col, []).append((r["ruleType"], r["params"]))
        return {col: _steps(rs) for col, rs in per_col.items()}

    def _execute(
        self,
        workspace_id: str,
        run_id: str,
        rules: list[dict[str, Any]],
        targets: list[SheetTarget],
        ctx: JobContext,
    ) -> dict[str, Any]:
        total_rows = max(1, sum(t.sheet.record_count for t in targets))
        done_rows = 0
        by_rule: dict[str, int] = {}
        proposals = 0
        stored = 0
        truncated = False
        skipped: list[str] = []
        buffer: list[NewProposal] = []
        for target in targets:
            if target.file.format is FileFormat.XLS or not target.sheet.editable:
                skipped.append(target.sheet.id)  # read-only: proposals could never be applied
                done_rows += target.sheet.record_count
                continue
            steps = self._column_steps(rules, target)
            types = {c.col_index: c.inferred_type for c in target.columns}
            contexts = {col: CleaningContext(target.file.format.value, types.get(col)) for col in steps}
            for batch in scan_rows(self._files, workspace_id, target):
                ctx.raise_if_cancelled()
                for rec in batch:
                    for col, col_steps in steps.items():
                        cell = rec.current_at(col)
                        if cell is None or cell.t != "s":
                            continue
                        result = clean_value(cell, col_steps, contexts[col])
                        if result is None:
                            continue
                        proposals += 1
                        for rt in result.applied:
                            by_rule[rt.value] = by_rule.get(rt.value, 0) + 1
                        if stored >= MAX_STORED_RESULTS:
                            truncated = True
                            continue
                        buffer.append(
                            NewProposal(
                                target.file.id,
                                target.sheet.id,
                                rec.uid,
                                rec.row,
                                col,
                                cell,
                                result.proposed,
                                tuple(r.value for r in result.applied),
                            )
                        )
                        stored += 1
                        if len(buffer) >= RESULT_BATCH:
                            self._quality.add_proposals(workspace_id, run_id, buffer)
                            buffer.clear()
                done_rows += len(batch)
                ctx.report(min(0.99, done_rows / total_rows), "cleaning.scanning")
        if buffer:
            self._quality.add_proposals(workspace_id, run_id, buffer)
        return {
            "rows": done_rows,
            "proposals": proposals,
            "storedProposals": stored,
            "truncated": truncated,
            "byRule": by_rule,
            "skippedWorksheets": skipped,
        }

    def get_run(self, workspace_id: str, run_id: str) -> QualityRun:
        return self._quality.get_run(workspace_id, KIND, run_id)

    def list_runs(self, workspace_id: str, limit: int = 20) -> list[QualityRun]:
        return self._quality.list_runs(workspace_id, KIND, limit)

    # ------------------------------------------------------------------ proposals + decisions
    def proposals(
        self, workspace_id: str, run_id: str, f: ProposalFilter, page: PageRequest
    ) -> Page[Proposal]:
        return self._quality.list_proposals(workspace_id, run_id, f, page)

    def counts(self, workspace_id: str, run_id: str) -> dict[str, Any]:
        self._quality.get_run(workspace_id, KIND, run_id)
        return self._quality.proposal_counts(workspace_id, run_id)

    def decide(self, workspace_id: str, run_id: str, decisions: Decisions) -> DecisionResult:
        explicit = len(decisions.approve) + len(decisions.reject) + len(decisions.reset)
        if explicit > MAX_DECISION_IDS:
            raise ValidationFailedError("too many proposals in one request", {"field": "approve"})
        if not explicit and decisions.approve_all is None and decisions.reject_all is None:
            raise ValidationFailedError("no decision in the request", {"field": "approve"})
        both = set(decisions.approve) & (set(decisions.reject) | set(decisions.reset))
        if both:
            raise ValidationFailedError("a proposal has two decisions", {"field": "approve"})
        return self._quality.decide(workspace_id, run_id, decisions)

    def apply(
        self,
        workspace_id: str,
        run_id: str,
        proposal_ids: Sequence[str] | None,
        file_id: str | None,
        acknowledged: tuple[str, ...],
        expected_revision: int | None,
        output_mode: str = "in_place",
        column_name: str | None = None,
    ) -> ApplyResult:
        """Write approved proposals (of one file, at most ``APPLY_LIMIT``) as one operation.

        When ``output_mode == "new_column"``, appends a new column per cleaned source column
        populated with the cleaned/filtered values (plus unchanged rows copied intact), leaving
        the original column untouched (Feature 4).
        """
        if output_mode not in ("in_place", "new_column"):
            raise ValidationFailedError("unknown outputMode", {"field": "outputMode"})
        if proposal_ids is not None and not 1 <= len(proposal_ids) <= APPLY_LIMIT:
            raise ValidationFailedError("1..10000 proposals per apply", {"field": "proposalIds"})
        chosen, remaining = self._quality.approved_proposals(
            workspace_id, run_id, proposal_ids, file_id, APPLY_LIMIT
        )
        if not chosen:
            raise ValidationFailedError(
                "no approved proposals to apply", {"field": "proposalIds", "reason": "none"}
            )
        stale = [p.id for p in chosen if p.status.value == "stale"]
        if stale:  # the user must look at these again; nothing is written
            self._quality.mark_stale(workspace_id, stale)
            raise StaleProposalError(
                "cells changed after the proposals were made",
                {"proposalIds": stale[:50], "count": len(stale)},
            )
        if output_mode == "new_column":
            return self._apply_new_column(
                workspace_id, run_id, chosen, remaining, acknowledged, expected_revision, column_name
            )
        req = CellSetRequest(
            items=tuple(
                CellSetItem(p.record_uid, p.location.col or 0, p.proposed, value_hash(p.original))
                for p in chosen
            ),
            reason=f"cleaning:{run_id}",
            acknowledged=acknowledged,
            op_type="cleaning_apply",
            proposal_ids=tuple(p.id for p in chosen),
        )
        try:
            op = self._ops.cell_set(workspace_id, req, expected_revision)
        except StaleProposalError:
            # changed between the read above and the preflight: persist the stale marks
            fresh, _ = self._quality.approved_proposals(
                workspace_id, run_id, [p.id for p in chosen], None, APPLY_LIMIT
            )
            self._quality.mark_stale(workspace_id, [p.id for p in fresh if p.status.value == "stale"])
            raise
        return ApplyResult(operation=op, applied=len(chosen), remaining=remaining)

    def _apply_new_column(
        self,
        workspace_id: str,
        run_id: str,
        chosen: Sequence[Proposal],
        remaining: int,
        acknowledged: tuple[str, ...],
        expected_revision: int | None,
        column_name: str | None,
    ) -> ApplyResult:
        file_ids = {p.location.file_id for p in chosen}
        if len(file_ids) != 1:
            raise ValidationFailedError("an operation edits exactly one file", {"field": "fileId"})
        target_file = self._files.get_file(workspace_id, next(iter(file_ids)))
        by_sheet_col: dict[tuple[str, int], dict[str, Proposal]] = {}
        for p in chosen:
            col = p.location.col or 0
            by_sheet_col.setdefault((p.location.worksheet_id, col), {})[p.record_uid] = p

        sheet_ids = sorted({wid for wid, _ in by_sheet_col})
        custom_label = " ".join(column_name.split()) if column_name and column_name.strip() else None
        multi_cols = len(by_sheet_col) > 1

        primary_items: list[CellSetItem] = []
        copy_items: list[CellSetItem] = []
        planned_cols: list[tuple[str, int, str, int]] = []  # (wid, new_col, header_label, non_empty)
        stale_ids: list[str] = []

        for wid in sheet_ids:
            ws = self._files.worksheet(workspace_id, wid)
            cols = self._files.columns(workspace_id, wid)
            col_map = {c.col_index: c for c in cols}
            next_col = max([ws.max_col, *(c.col_index for c in cols), 0])
            header_rec = self._files.header_record(workspace_id, wid)
            target = SheetTarget(file=target_file, sheet=ws, columns=tuple(cols), mappings={})
            all_recs = [rec for batch in scan_rows(self._files, workspace_id, target) for rec in batch]

            src_cols = sorted(sc for w, sc in by_sheet_col if w == wid)
            for sc in src_cols:
                next_col += 1
                if next_col > MAX_COL:
                    raise ValidationFailedError("column out of range", {"field": "col"})
                orig_col = col_map.get(sc)
                orig_hdr = (orig_col.header if orig_col and orig_col.header else None) or (
                    orig_col.letter if orig_col else str(sc)
                )
                if custom_label:
                    hdr_label = f"{custom_label} ({orig_hdr})" if multi_cols else custom_label
                else:
                    hdr_label = f"{orig_hdr} (معدّل)"

                if header_rec is not None:
                    primary_items.append(CellSetItem(header_rec.uid, next_col, CellValue("s", hdr_label)))

                props_by_uid = by_sheet_col[(wid, sc)]
                non_empty = 0
                for rec in all_recs:
                    cur = rec.current_at(sc)
                    prop = props_by_uid.get(rec.uid)
                    if prop is not None:
                        if value_hash(cur) != value_hash(prop.original):
                            stale_ids.append(prop.id)
                            continue
                        primary_items.append(CellSetItem(rec.uid, next_col, prop.proposed))
                        if not prop.proposed.is_empty:
                            non_empty += 1
                    elif cur is not None and not cur.is_empty:
                        copied = (
                            CellValue("s", cell_text(cur))
                            if target_file.format is FileFormat.CSV or cur.t == "f"
                            else CellValue(cur.t, cur.raw)
                        )
                        copy_items.append(CellSetItem(rec.uid, next_col, copied))
                        non_empty += 1
                planned_cols.append((wid, next_col, hdr_label, non_empty))

        if stale_ids:
            self._quality.mark_stale(workspace_id, stale_ids)
            raise StaleProposalError(
                "cells changed after the proposals were made",
                {"proposalIds": stale_ids[:50], "count": len(stale_ids)},
            )

        budget = max(0, APPLY_LIMIT - len(primary_items))
        first_batch = [*primary_items[:APPLY_LIMIT], *copy_items[:budget]]
        req = CellSetRequest(
            items=tuple(first_batch),
            reason=f"cleaning_column:{run_id}",
            acknowledged=acknowledged,
            op_type="cleaning_apply",
            proposal_ids=tuple(p.id for p in chosen),
        )
        op = self._ops.cell_set(workspace_id, req, expected_revision)
        overflow = [*primary_items[APPLY_LIMIT:], *copy_items[budget:]]
        for start in range(0, len(overflow), APPLY_LIMIT):
            chunk = overflow[start : start + APPLY_LIMIT]
            self._ops.cell_set(
                workspace_id,
                CellSetRequest(
                    items=tuple(chunk),
                    reason=f"cleaning_column:{run_id}",
                    acknowledged=acknowledged,
                    op_type="cleaning_apply",
                    proposal_ids=(),
                ),
                None,
            )
        added: list[AddedColumn] = []
        for wid, new_col, hdr_label, non_empty in planned_cols:
            wc = self._files.append_column(
                workspace_id, wid, new_col, hdr_label, inferred_type="text", non_empty=non_empty
            )
            added.append(AddedColumn(wid, wc.col_index, wc.letter, wc.header or hdr_label))
        return ApplyResult(operation=op, applied=len(chosen), remaining=remaining, added_columns=tuple(added))

    # ------------------------------------------------------------------ cleaned-data export
    def export_cleaned_data(
        self, workspace_id: str, run_id: str, file_id: str | None = None
    ) -> tuple[bytes, str, str]:
        """The sheets as uploaded (same columns, rows and formatting) plus one column per cleaned
        column that holds only the modified values (empty where nothing changed)."""
        self._quality.get_run(workspace_id, KIND, run_id)
        by_sheet: dict[str, dict[int, dict[int, Proposal]]] = {}
        cursor: str | None = None
        while True:
            page = self._quality.list_proposals(
                workspace_id, run_id, ProposalFilter(file_id=file_id), PageRequest(500, cursor)
            )
            for p in page.items:
                if p.status.value in ("rejected", "stale", "reverted") or p.location.row is None:
                    continue
                col = p.location.col or 0
                by_sheet.setdefault(p.location.worksheet_id, {}).setdefault(col, {})[p.location.row] = p
            cursor = page.next_cursor
            if cursor is None:
                break
        if not by_sheet:
            raise ValidationFailedError(
                "no cleaned values to export", {"field": "runId", "reason": "no_changes"}
            )

        planned: list[tuple[Any, Any, str, dict[tuple[int, int], CellValue], list[ExtraColumnSpec]]] = []
        seen_files: set[str] = set()
        for wid in sorted(by_sheet):
            ws = self._files.worksheet(workspace_id, wid)
            file = self._files.get_file(workspace_id, ws.file_id)
            seen_files.add(file.display_name)
            col_map = {c.col_index: c for c in self._files.columns(workspace_id, wid)}
            per_col = by_sheet[wid]
            extras: list[ExtraColumnSpec] = []
            overrides: dict[tuple[int, int], CellValue] = {}
            for sc in sorted(per_col):
                meta = col_map.get(sc)
                fallback_hdr = meta.letter if meta else str(sc)
                base_hdr = (meta.header if meta and meta.header else None) or fallback_hdr
                values: dict[int, CellValue] = {}
                for row, p in per_col[sc].items():
                    values[row] = p.proposed
                    if p.status.value == "applied":
                        overrides[(row, sc)] = p.original  # show the value as it was uploaded
                extras.append(ExtraColumnSpec(f"{base_hdr} (بعد التنظيف)", sc, values))
            title = ws.name if len(by_sheet) == 1 else f"{file.display_name.rsplit('.', 1)[0]} - {ws.name}"
            planned.append((file, ws, title, overrides, extras))

        stem = f"cleaned-{run_id}"
        if len(seen_files) == 1:
            stem = f"{next(iter(seen_files)).rsplit('.', 1)[0]}-cleaned"
        specs = [self._cleaned_spec(workspace_id, f, w, t, o, e) for f, w, t, o, e in planned]
        if self._subset_builder is not None and specs and all(s is not None for s in specs):
            ready = [s for s in specs if s is not None]
            return self._subset_builder.build_xlsx(ready), f"{stem}.xlsx", XLSX_MEDIA_TYPE
        tables = [self._cleaned_table(workspace_id, w, f, t, o, e) for f, w, t, o, e in planned]
        return build_xlsx_bytes(tables), f"{stem}.xlsx", XLSX_MEDIA_TYPE

    def _cleaned_spec(
        self,
        workspace_id: str,
        file: Any,
        ws: Any,
        title: str,
        overrides: dict[tuple[int, int], CellValue],
        extras: list[ExtraColumnSpec],
    ) -> SheetExportSpec | None:
        if self._ws_files is None or self._subset_builder is None:
            return None
        if file.format not in (FileFormat.XLSX, FileFormat.XLSM):
            return None
        ctx = self._files.save_context(workspace_id, file.id)
        path = self._ws_files.path(workspace_id, ctx.base_relpath)
        if not path.is_file():
            return None
        # unsaved in-place edits: the export shows the current values of the workspace
        merged = dict(overrides)
        if file.pending_changes > 0:
            cols = tuple(self._files.columns(workspace_id, ws.id))
            target = SheetTarget(file=file, sheet=ws, columns=cols, mappings={})
            for batch in scan_rows(self._files, workspace_id, target):
                for rec in batch:
                    for c in range(1, len(rec.current) + 1):
                        cur = rec.current_at(c)
                        if cur is not None and cur != rec.original_at(c) and (rec.row, c) not in merged:
                            merged[(rec.row, c)] = cur
        data_first = ws.data_first_row or ((ws.header_row + 1) if ws.header_row else 1)
        return SheetExportSpec(
            source_path=path,
            source_sheet_name=ws.name,
            output_title=title,
            header_row=ws.header_row,
            data_first_row=data_first,
            keep_rows=None,
            cell_overrides=merged,
            extra_columns=tuple(extras),
        )

    def _cleaned_table(
        self,
        workspace_id: str,
        ws: Any,
        file: Any,
        title: str,
        overrides: dict[tuple[int, int], CellValue],
        extras: list[ExtraColumnSpec],
    ) -> tuple[str, list[str], list[list[Any]]]:
        """Plain table fallback (CSV/XLS sources): original columns + cleaned columns."""
        cols = self._files.columns(workspace_id, ws.id)
        headers = [(c.header or c.letter) for c in cols] + [e.header for e in extras]
        target = SheetTarget(file=file, sheet=ws, columns=tuple(cols), mappings={})
        rows: list[list[Any]] = []
        for batch in scan_rows(self._files, workspace_id, target):
            for rec in batch:
                line: list[Any] = []
                for c in cols:
                    val = overrides.get((rec.row, c.col_index)) or rec.current_at(c.col_index)
                    line.append(cell_text(val))
                for e in extras:
                    v = e.values_by_row.get(rec.row)
                    line.append(cell_text(v) if v is not None else "")
                rows.append(line)
        return title, headers, rows
