"""Configurable matching (FR-06): profiles, column-mapping suggestions, runs, groups, decisions.

A run reads both worksheets, prepares every compared value with the domain normalisation
(temporary copies, ADR-019), lets the ``MatchEngine`` block and score, classifies with the
domain score (ADR-020), groups candidates (one-to-many / many-to-one stay visible, FR-06.07) and
stores them. Nothing here changes cell data or creates operations (test L); decisions only label
candidates and groups.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass, replace
from typing import Any

from app.application.services.tabular_report import (
    CSV_MEDIA_TYPE,
    XLSX_MEDIA_TYPE,
    ReportSection,
    build_csv_bytes,
    build_xlsx_bytes,
)
from app.application.use_cases.quality_common import (
    MAX_STORED_RESULTS,
    READY_STATUSES,
    SheetTarget,
    check_name,
    scan_rows,
)
from app.application.use_cases.reconciliation import sheet_field_pairs
from app.domain.entities.files import FileFormat, SourceFile, Worksheet, WorksheetColumn
from app.domain.entities.job import Job
from app.domain.entities.matching import (
    CandidateStatus,
    FieldSimilarity,
    GroupAction,
    GroupCounts,
    GroupDetail,
    GroupFilter,
    GroupStatus,
    MatchedPairView,
    MatchGroup,
    MatchingProfile,
    MatchingRun,
    MatchingTemplate,
    NewCandidate,
    NewGroup,
    ProfileInput,
    ReportRecord,
    ReportRecordsView,
    ReportSide,
    RunReportSummary,
    TemplateField,
)
from app.domain.entities.quality import RunStatus
from app.domain.errors import (
    BlockingRequiredError,
    JobCancelledError,
    NotFoundError,
    RecordsChangedError,
    RunNotReadyError,
    ValidationFailedError,
)
from app.domain.interfaces.files import FileRepository, WorkspaceFiles
from app.domain.interfaces.matching import MatchEngine, MatchingRepository, MatchSpec, ScoredPair
from app.domain.interfaces.ports import JobContext, JobRunner, Page, PageRequest
from app.domain.interfaces.quality import QualityRepository
from app.domain.interfaces.subset_export import SheetExportSpec, SubsetWorkbookBuilder
from app.domain.rules.header_match import header_group, normalise_header, same_header
from app.domain.rules.matching import (
    CLASS_RANK,
    COHESION_MAX_RECORDS,
    FLAG_AMBIGUOUS,
    Blocking,
    BlockingKey,
    Comparator,
    ConflictPolicy,
    FieldRole,
    GroupType,
    MatchClass,
    MatchConfigError,
    MatchField,
    MissingPolicy,
    Normalization,
    Thresholds,
    block_key,
    check_config,
    cohesion_flag,
    default_blocking,
    default_comparator,
    field_kind,
    group_class,
    group_pairs,
    normalize_text,
    prepare,
    score_pair,
    suggested_conflict,
    suggested_role,
)
from app.domain.rules.validation import cell_text
from app.domain.value_objects.cell import CellValue

KIND = "matching"
FULL_COMPARE_LIMIT = 1_000_000  # all-to-all comparison without blocking up to 1M pairs
MAX_PAIRS = 10_000_000  # candidate pairs scored in one run (after blocking)
SUGGEST_SAMPLE = 300  # data rows per side read for value-overlap suggestions
SUGGEST_MIN = 50.0
SYNONYM_SCORE = 88.0  # two headers of the same synonym group (header_match.SYNONYMS)
SELF_KINDS = frozenset({"name", "identifier", "phone", "email", "date"})
SELF_KIND_SCORE = {"identifier": 95.0, "name": 90.0, "phone": 85.0, "email": 85.0, "date": 70.0}
SELF_SKIP_GROUPS = frozenset({"record_no", "notes", "status", "amount", "gender"})
GROUP_BATCH = 2_000


TEMPLATE_MIN_COVERAGE = 0.5  # share of a template's fields found by header in the chosen sheets


@dataclass(frozen=True, slots=True)
class TemplateMatch:
    template: MatchingTemplate
    fields: tuple[MatchField, ...]
    missing: tuple[str, ...]  # headers of the template not found in these sheets
    coverage: float
    thresholds: Thresholds
    blocking: Blocking
    missing_policy: MissingPolicy


def _find(header: str, headers: dict[int, str]) -> int | None:
    if not header:
        return None
    key = normalise_header(header)
    exact = [c for c, h in headers.items() if normalise_header(h) == key]
    if exact:
        return min(exact)
    similar = [c for c, h in headers.items() if same_header(header, h)]
    return min(similar) if similar else None


def field_from_dict(d: dict[str, Any], source_col: int, target_col: int) -> MatchField:
    return MatchField(
        source_col=source_col,
        target_col=target_col,
        comparator=Comparator(d.get("comparator", Comparator.NORMALIZED_EXACT.value)),
        weight=float(d.get("weight", 1.0)),
        role=FieldRole(d.get("role", FieldRole.SECONDARY.value)),
        required=bool(d.get("required", False)),
        field_threshold=d.get("fieldThreshold"),
        normalization=Normalization.from_dict(d.get("normalization")),
        missing_policy=MissingPolicy(d["missingPolicy"]) if d.get("missingPolicy") else None,
        conflict_policy=ConflictPolicy(d.get("conflictPolicy", ConflictPolicy.NONE.value)),
        tolerance=float(d.get("tolerance", 0.0)),
        length_target=int(d["lengthTarget"]) if d.get("lengthTarget") not in (None, "") else None,
    )


def map_template(t: MatchingTemplate, src: dict[int, str], tgt: dict[int, str]) -> TemplateMatch | None:
    """Re-point a template at two sheets by header name; None when no compared field is found."""
    fields: list[MatchField] = []
    missing: list[str] = []
    used: set[tuple[int, int]] = set()
    for tf in t.fields:
        sc, tc = _find(tf.source_header, src), _find(tf.target_header, tgt)
        if sc is None or tc is None or (sc, tc) in used:
            missing.append(tf.source_header or tf.target_header)
            continue
        used.add((sc, tc))
        try:
            fields.append(field_from_dict(tf.settings, sc, tc))
        except (ValueError, KeyError, TypeError):
            missing.append(tf.source_header)
    if not any(f.compared for f in fields):
        return None
    blocking_data = dict(t.settings.get("blocking") or {})
    keys = []
    for k in blocking_data.get("keys", []):
        col = _find(str(k.get("header", "")), src)
        if col is not None and any(f.source_col == col for f in fields):
            keys.append({**k, "sourceCol": col})
    blocking_data["keys"] = keys
    try:
        blocking = Blocking.from_dict(blocking_data)
        thresholds = Thresholds.from_dict(t.settings.get("thresholds"))
        missing_policy = MissingPolicy(t.settings.get("missingPolicy", MissingPolicy.SKIP.value))
    except (ValueError, KeyError, TypeError):
        blocking, thresholds, missing_policy = Blocking(), Thresholds(), MissingPolicy.SKIP
    total = max(1, len(t.fields))
    return TemplateMatch(
        t, tuple(fields), tuple(missing), round(len(fields) / total, 3), thresholds, blocking, missing_policy
    )


@dataclass(frozen=True, slots=True)
class ColumnSuggestion:
    source_col: int
    target_col: int
    score: float  # 0..100
    comparator: Comparator
    role: FieldRole
    conflict_policy: ConflictPolicy
    reasons: tuple[dict[str, Any], ...]


def field_dict(f: MatchField) -> dict[str, Any]:
    return {
        "id": f.id,
        "sourceCol": f.source_col,
        "targetCol": f.target_col,
        "comparator": f.comparator.value,
        "weight": f.weight,
        "role": f.role.value,
        "required": f.required,
        "fieldThreshold": f.field_threshold,
        "normalization": f.normalization.to_dict(),
        "missingPolicy": f.missing_policy.value if f.missing_policy else None,
        "conflictPolicy": f.conflict_policy.value,
        "tolerance": f.tolerance,
        "lengthTarget": f.length_target,
    }


@dataclass(slots=True)
class _Side:
    target: SheetTarget
    uids: list[str]
    rows: list[int]
    values: list[list[str]]  # per compared field


_MATCH_CLASS_AR: dict[str, str] = {
    "exact": "مطابق تماماً",
    "high": "مرتفع",
    "medium": "متوسط",
    "low": "منخفض",
    "conflicting": "متعارض",
    "none": "لا تطابق",
}


class MatchingService:
    def __init__(
        self,
        files: FileRepository,
        matching: MatchingRepository,
        quality: QualityRepository,
        jobs: JobRunner,
        engine: MatchEngine,
        *,
        ws_files: WorkspaceFiles | None = None,
        subset_builder: SubsetWorkbookBuilder | None = None,
    ) -> None:
        self._files = files
        self._matching = matching
        self._quality = quality
        self._jobs = jobs
        self._engine = engine
        self._ws_files = ws_files
        self._subset_builder = subset_builder

    # ------------------------------------------------------------------ profiles
    def list_profiles(self, workspace_id: str) -> list[MatchingProfile]:
        return self._matching.list_profiles(workspace_id)

    def get_profile(self, workspace_id: str, profile_id: str) -> MatchingProfile:
        return self._matching.get_profile(workspace_id, profile_id)

    def create_profile(self, workspace_id: str, data: ProfileInput) -> MatchingProfile:
        profile = self._matching.create_profile(workspace_id, self._check(workspace_id, data))
        self._keep_template(workspace_id, profile)
        return profile

    def update_profile(
        self, workspace_id: str, profile_id: str, data: ProfileInput, expected_version: int | None
    ) -> MatchingProfile:
        profile = self._matching.update_profile(
            workspace_id, profile_id, self._check(workspace_id, data), expected_version
        )
        self._keep_template(workspace_id, profile)
        return profile

    # ------------------------------------------------------------------ rule templates (Phase 8.1)
    def _headers(self, workspace_id: str, worksheet_id: str) -> dict[int, str]:
        return {
            c.col_index: (c.header or "").strip() for c in self._files.columns(workspace_id, worksheet_id)
        }

    def _keep_template(self, workspace_id: str, profile: MatchingProfile) -> None:
        """Every saved profile also keeps its comparison fields by header name (reusable)."""
        src = self._headers(workspace_id, profile.source_worksheet_id)
        tgt = self._headers(workspace_id, profile.target_worksheet_id) if profile.target_worksheet_id else src
        fields = [
            TemplateField(
                src.get(f.source_col, ""),
                tgt.get(f.target_col, ""),
                {k: v for k, v in field_dict(f).items() if k not in ("id", "sourceCol", "targetCol")},
            )
            for f in profile.fields
        ]
        if not any(f.source_header and f.target_header for f in fields):
            return  # no headers: nothing to recognise on other files
        blocking = profile.blocking.to_dict()
        blocking["keys"] = [{**k, "header": src.get(int(k["sourceCol"]), "")} for k in blocking["keys"]]
        self._matching.save_template(
            workspace_id,
            profile.name,
            profile.purpose,
            fields,
            {
                "thresholds": profile.thresholds.to_dict(),
                "blocking": blocking,
                "missingPolicy": profile.missing_policy.value,
            },
            profile.id,
        )

    def list_templates(self, workspace_id: str) -> list[MatchingTemplate]:
        return self._matching.list_templates(workspace_id)

    def delete_template(self, workspace_id: str, template_id: str) -> bool:
        return self._matching.delete_template(workspace_id, template_id)

    def apply_template(
        self,
        workspace_id: str,
        source_worksheet_id: str,
        target_worksheet_id: str | None,
        template_id: str | None = None,
    ) -> TemplateMatch | None:
        """The saved rules that fit these sheets best, re-pointed at their columns by header name."""
        self._sheet(workspace_id, source_worksheet_id)
        if target_worksheet_id == source_worksheet_id:
            target_worksheet_id = None
        if target_worksheet_id:
            self._sheet(workspace_id, target_worksheet_id)
        src = self._headers(workspace_id, source_worksheet_id)
        tgt = self._headers(workspace_id, target_worksheet_id) if target_worksheet_id else src
        purpose = "match" if target_worksheet_id else "duplicates"
        templates = self._matching.list_templates(workspace_id)
        if template_id is not None:
            templates = [t for t in templates if t.id == template_id]
            if not templates:
                raise NotFoundError("template not found", {"templateId": template_id})
        else:
            templates = [
                t
                for t in templates
                if t.purpose == purpose or (purpose == "match" and t.purpose == "reconcile")
            ]
        best: TemplateMatch | None = None
        for t in templates:
            m = map_template(t, src, tgt)
            if m is None:
                continue
            if template_id is None and m.coverage < TEMPLATE_MIN_COVERAGE:
                continue
            if best is None or (m.coverage, len(m.fields)) > (best.coverage, len(best.fields)):
                best = m
        if best is not None:
            self._matching.touch_template(workspace_id, best.template.id)
        return best

    def delete_profile(self, workspace_id: str, profile_id: str) -> bool:
        return self._matching.delete_profile(workspace_id, profile_id)

    def _sheet(self, workspace_id: str, worksheet_id: str) -> tuple[SourceFile, Worksheet]:
        sheet = self._files.worksheet(workspace_id, worksheet_id)
        file = self._files.get_file(workspace_id, sheet.file_id)
        if file.status not in READY_STATUSES:
            raise NotFoundError("file not found or not analysed", {"fileId": file.id})
        return file, sheet

    def _check(self, workspace_id: str, data: ProfileInput) -> ProfileInput:
        name, description = check_name(data.name, data.description)
        _, source = self._sheet(workspace_id, data.source_worksheet_id)
        target_id = data.target_worksheet_id
        if target_id == data.source_worksheet_id:
            target_id = None
        target = self._sheet(workspace_id, target_id)[1] if target_id else source
        if not any(f.compared for f in data.fields):
            raise ValidationFailedError("at least one compared field is needed", {"field": "rules"})
        for f in data.fields:
            if f.source_col > max(source.max_col, 1) or f.target_col > max(target.max_col, 1):
                raise ValidationFailedError(
                    "column outside the sheet", {"field": "rules", "col": f.source_col}
                )
        try:
            check_config(data.fields, data.thresholds, data.blocking, self_match=target_id is None)
        except MatchConfigError as exc:
            raise ValidationFailedError(str(exc), exc.params) from exc
        return replace(data, name=name, description=description, target_worksheet_id=target_id)

    # ------------------------------------------------------------------ column suggestions
    def suggest_columns(
        self, workspace_id: str, source_worksheet_id: str, target_worksheet_id: str
    ) -> list[ColumnSuggestion]:
        """Suggested column pairs with their evidence (FR-06.08). Never saved automatically.

        Phase 8.1: also for duplicates inside one sheet (the columns that identify a record), and
        headers are compared through Arabic synonym groups ("رقم الهوية" = "الرقم الوطني")."""
        if source_worksheet_id == target_worksheet_id:
            return self._suggest_self(workspace_id, source_worksheet_id)
        left = self._target(workspace_id, source_worksheet_id)
        right = self._target(workspace_id, target_worksheet_id)
        mappings = self._quality.list_mappings(workspace_id)
        field_of = {(m.worksheet_id, m.col): m.field_id for m in mappings}
        fields = {f.id: f for f in self._quality.list_fields(workspace_id)}
        lcols = [c for c in left.columns if c.header or c.non_empty]
        rcols = [c for c in right.columns if c.header or c.non_empty]
        lsample = self._sample(workspace_id, left, lcols)
        rsample = self._sample(workspace_id, right, rcols)
        lkind = {c.col_index: field_kind(c.header, lsample[c.col_index]) for c in lcols}
        rkind = {c.col_index: field_kind(c.header, rsample[c.col_index]) for c in rcols}
        scored: list[tuple[float, int, int, tuple[dict[str, Any], ...]]] = []
        for lc in lcols:
            for rc in rcols:
                reasons: list[dict[str, Any]] = []
                score = 0.0
                fid = field_of.get((left.sheet.id, lc.col_index))
                if fid is not None and fid == field_of.get((right.sheet.id, rc.col_index)):
                    score = 100.0
                    label = fields[fid].label_ar if fid in fields else fid
                    reasons.append({"key": "same_field", "params": {"field": label}})
                if lc.header and rc.header:
                    ha = normalize_text(lc.header, Normalization(punctuation=True))
                    hb = normalize_text(rc.header, Normalization(punctuation=True))
                    sim = 100.0 * self._engine.similarity(Comparator.TOKEN_SET, ha, hb)
                    group = header_group(lc.header)
                    if sim < SYNONYM_SCORE and group is not None and group == header_group(rc.header):
                        sim = SYNONYM_SCORE
                        reasons.append(
                            {"key": "header_synonym", "params": {"left": lc.header, "right": rc.header}}
                        )
                    elif sim >= SUGGEST_MIN:
                        reasons.append({"key": "header_similar", "params": {"score": round(sim)}})
                    score = max(score, sim)
                a, b = lsample.get(lc.col_index, set()), rsample.get(rc.col_index, set())
                if a and b:
                    overlap = 100.0 * len(a & b) / min(len(a), len(b))
                    if overlap >= 20:
                        reasons.append({"key": "values_overlap", "params": {"pct": round(overlap)}})
                    score = max(score, 0.9 * overlap)
                lt, rt = lkind[lc.col_index], rkind[rc.col_index]
                comparable = {lt, rt} in ({"identifier", "phone"}, {"name", "text"})
                if lt != rt and not comparable:
                    score *= 0.5
                    reasons.append({"key": "types_differ", "params": {"left": lt, "right": rt}})
                if score >= SUGGEST_MIN:
                    scored.append((score, lc.col_index, rc.col_index, tuple(reasons)))
        scored.sort(key=lambda x: (-x[0], x[1], x[2]))
        used_l: set[int] = set()
        used_r: set[int] = set()
        out: list[ColumnSuggestion] = []
        for score, lcol, rcol, why in scored:
            if lcol in used_l or rcol in used_r:
                continue
            used_l.add(lcol)
            used_r.add(rcol)
            kind = lkind[lcol]
            out.append(
                ColumnSuggestion(
                    lcol,
                    rcol,
                    round(score, 1),
                    default_comparator(kind),
                    suggested_role(kind),
                    suggested_conflict(kind),
                    why,
                )
            )
        return sorted(out, key=lambda s: s.source_col)

    def _suggest_self(self, workspace_id: str, worksheet_id: str) -> list[ColumnSuggestion]:
        """Duplicates inside one sheet: the columns that identify a person/record."""
        target = self._target(workspace_id, worksheet_id)
        cols = [c for c in target.columns if c.non_empty]
        sample = self._sample(workspace_id, target, cols)
        rows = max(1, min(SUGGEST_SAMPLE, target.sheet.record_count))
        out: list[ColumnSuggestion] = []
        for c in cols:
            values = sample.get(c.col_index, set())
            kind = field_kind(c.header, values)
            group = header_group(c.header)
            if group in SELF_SKIP_GROUPS or kind not in SELF_KINDS or len(values) < 2:
                continue
            distinct = 100.0 * len(values) / rows
            score = min(100.0, SELF_KIND_SCORE[kind] * (0.6 + 0.4 * min(1.0, distinct / 80.0)))
            if score < SUGGEST_MIN:
                continue
            reasons: tuple[dict[str, Any], ...] = (
                {
                    "key": "identifies_record",
                    "params": {"kind": kind, "distinct": round(min(distinct, 100.0))},
                },
            )
            out.append(
                ColumnSuggestion(
                    c.col_index,
                    c.col_index,
                    round(score, 1),
                    default_comparator(kind),
                    suggested_role(kind),
                    suggested_conflict(kind),
                    reasons,
                )
            )
        return out

    def _target(self, workspace_id: str, worksheet_id: str) -> SheetTarget:
        file, sheet = self._sheet(workspace_id, worksheet_id)
        return SheetTarget(file, sheet, tuple(self._files.columns(workspace_id, sheet.id)), {})

    def _sample(
        self, workspace_id: str, target: SheetTarget, cols: Sequence[WorksheetColumn]
    ) -> dict[int, set[str]]:
        out: dict[int, set[str]] = {c.col_index: set() for c in cols}
        rows = self._files.rows(workspace_id, target.sheet.id, target.first_data_row, SUGGEST_SAMPLE)
        probe = MatchField(1, 1, Comparator.NORMALIZED_EXACT)
        for rec in rows:
            for c in cols:
                v = prepare(rec.current_at(c.col_index), probe)
                if v:
                    out[c.col_index].add(v)
        return out

    # ------------------------------------------------------------------ runs
    def start_run(self, workspace_id: str, profile_id: str) -> tuple[MatchingRun, Job]:
        profile = self._matching.get_profile(workspace_id, profile_id)
        left = self._target(workspace_id, profile.source_worksheet_id)
        self_match = profile.target_worksheet_id is None
        right = left if self_match else self._target(workspace_id, profile.target_worksheet_id or "")
        fields = tuple(f for f in profile.fields if f.compared)
        if not fields:
            raise ValidationFailedError("the profile has no compared fields", {"field": "rules"})
        keys = profile.blocking.keys or default_blocking(fields)
        n_left, n_right = left.sheet.record_count, right.sheet.record_count
        possible = n_left * (n_left - 1) // 2 if self_match else n_left * n_right
        if not keys and possible > FULL_COMPARE_LIMIT:
            raise BlockingRequiredError(
                "too many records for an all-to-all comparison: add blocking keys or a primary field",
                {"pairs": possible, "limit": FULL_COMPARE_LIMIT},
            )
        snapshot: dict[str, Any] = {
            "name": profile.name,
            "version": profile.version,
            "sourceWorksheetId": profile.source_worksheet_id,
            "targetWorksheetId": profile.target_worksheet_id,
            "fields": [field_dict(f) for f in profile.fields],
            "thresholds": profile.thresholds.to_dict(),
            "blocking": replace(profile.blocking, keys=keys).to_dict(),
            "defaultBlocking": not profile.blocking.keys and bool(keys),
            "missingPolicy": profile.missing_policy.value,
        }
        run = self._matching.create_run(workspace_id, profile, snapshot)

        def fn(ctx: JobContext) -> dict[str, Any]:
            self._matching.start_run(workspace_id, run.id)
            try:
                stats = self._execute(workspace_id, run.id, profile, fields, keys, left, right, ctx)
            except JobCancelledError:
                self._matching.finish_run(workspace_id, run.id, RunStatus.CANCELLED, {})
                raise
            except BaseException as exc:
                err: dict[str, Any] = {"error": type(exc).__name__}
                code = getattr(exc, "code", None)
                if isinstance(code, str):
                    err["code"] = code
                self._matching.finish_run(workspace_id, run.id, RunStatus.FAILED, err)
                raise
            self._matching.finish_run(workspace_id, run.id, RunStatus.COMPLETED, stats)
            return {"runId": run.id, **{k: v for k, v in stats.items() if isinstance(v, int | bool | str)}}

        job = self._jobs.submit(workspace_id, "matching_run", fn, cancellable=True)
        self._matching.set_run_job(workspace_id, run.id, job.id)
        return self._matching.get_run(workspace_id, run.id), job

    def _read(
        self,
        workspace_id: str,
        target: SheetTarget,
        fields: Sequence[MatchField],
        use_target_col: bool,
        ctx: JobContext,
        progress: tuple[float, float],
    ) -> _Side:
        side = _Side(target, [], [], [[] for _ in fields])
        memo: list[dict[tuple[str, str], str]] = [{} for _ in fields]
        total = max(1, target.sheet.record_count)
        lo, hi = progress
        for batch in scan_rows(self._files, workspace_id, target):
            ctx.raise_if_cancelled()
            for rec in batch:
                side.uids.append(rec.uid)
                side.rows.append(rec.row)
                for k, f in enumerate(fields):
                    cell = rec.current_at(f.target_col if use_target_col else f.source_col)
                    if cell is None or cell.is_empty:
                        side.values[k].append("")
                        continue
                    key = (cell.t, cell.raw if cell.t != "f" else repr(cell.cached))
                    value = memo[k].get(key)
                    if value is None:
                        value = prepare(cell, f)
                        memo[k][key] = value
                    side.values[k].append(value)
            ctx.report(lo + (hi - lo) * min(1.0, len(side.uids) / total), "matching.reading")
        return side

    def _execute(
        self,
        workspace_id: str,
        run_id: str,
        profile: MatchingProfile,
        fields: tuple[MatchField, ...],
        keys: tuple[BlockingKey, ...],
        left_t: SheetTarget,
        right_t: SheetTarget,
        ctx: JobContext,
    ) -> dict[str, Any]:
        self_match = profile.target_worksheet_id is None
        left = self._read(workspace_id, left_t, fields, False, ctx, (0.0, 0.1))
        right = left if self_match else self._read(workspace_id, right_t, fields, True, ctx, (0.1, 0.2))
        pos = {f.source_col: k for k, f in enumerate(fields)}
        letters = {c.col_index: c.letter for c in left_t.columns}
        spec = MatchSpec(
            fields=fields,
            left=left.values,
            right=None if self_match else right.values,
            left_keys=[[block_key(v, key) for v in left.values[pos[key.source_col]]] for key in keys],
            right_keys=None
            if self_match
            else [[block_key(v, key) for v in right.values[pos[key.source_col]]] for key in keys],
            key_labels=[
                f"{letters.get(key.source_col, key.source_col)}:{key.method.value}"
                + (f"({key.length})" if key.method.value == "prefix" else "")
                for key in keys
            ],
            key_fields=[pos[key.source_col] for key in keys],
            max_block_size=profile.blocking.max_block_size,
            window=profile.blocking.window,
            thresholds=profile.thresholds,
            default_missing=profile.missing_policy,
            full_compare_limit=FULL_COMPARE_LIMIT,
            max_pairs=MAX_PAIRS,
        )
        output = self._engine.match(
            spec, ctx.raise_if_cancelled, lambda p: ctx.report(0.2 + 0.6 * p, "matching.comparing")
        )
        by_class: dict[str, int] = {c.value: 0 for c in MatchClass if c is not MatchClass.NONE}
        kept: list[tuple[ScoredPair, float, MatchClass]] = []
        for pair in output.pairs:
            ps = score_pair(fields, pair.sims, profile.thresholds, profile.missing_policy)
            if ps.classification is MatchClass.NONE:
                continue
            by_class[ps.classification.value] += 1
            kept.append((pair, ps.score, ps.classification))
        truncated = len(kept) > MAX_STORED_RESULTS
        if truncated:  # keep the strongest candidates, deterministically
            kept.sort(key=lambda x: (-x[1], x[0].left, x[0].right))
            kept = kept[:MAX_STORED_RESULTS]
            kept.sort(key=lambda x: (x[0].left, x[0].right))
        ctx.raise_if_cancelled()
        stored = [p for p, _, _ in kept]
        groups = group_pairs([(p.left, p.right) for p in stored], self_match)

        # Pass 1 (light): order every group and its candidates from the scores already computed.
        # Pass 2 (per batch): explain the candidates (per-field reasons) and store the batch, so
        # memory holds one batch of explanations, not the whole run (Phase 6 perf: ~4 KB each).
        def member_key(idx: int) -> tuple[float, int, int, int]:
            p, score, cls = kept[idx]
            return (-score, -CLASS_RANK[cls], left.rows[p.left], right.rows[p.right])

        plan: list[tuple[GroupType, list[int]]] = []
        by_type: dict[str, int] = {}
        for g in groups:
            plan.append((g.group_type, sorted(g.members, key=member_key)))
            by_type[g.group_type.value] = by_type.get(g.group_type.value, 0) + 1
        plan.sort(key=lambda gm: member_key(gm[1][0])[0:1] + member_key(gm[1][0])[2:])
        del groups
        internal = self._cohesion(spec, fields, profile.thresholds, profile.missing_policy, stored, plan)

        def explain(group_type: GroupType, members: list[int]) -> NewGroup:
            ambiguous = group_type is not GroupType.PAIR and len(members) > 1
            cands: list[NewCandidate] = []
            for idx in members:
                p = stored[idx]
                values = [(left.values[k][p.left], right.values[k][p.right]) for k in range(len(fields))]
                ps = score_pair(fields, p.sims, profile.thresholds, profile.missing_policy, values)
                cands.append(
                    NewCandidate(
                        left.uids[p.left],
                        right.uids[p.right],
                        left.rows[p.left],
                        right.rows[p.right],
                        ps.score,
                        ps.coverage,
                        ps.classification,
                        [r.to_dict() for r in ps.reasons],
                        ps.flags + ((FLAG_AMBIGUOUS,) if ambiguous else ()),
                    )
                )
            records = {stored[i].left for i in members} | {stored[i].right for i in members}
            low = internal.get(members[0])
            return NewGroup(
                group_type,
                group_class(c.classification for c in cands),
                max(c.score for c in cands),
                min(c.score for c in cands) if low is None else min(low, *(c.score for c in cands)),
                len({c.left_uid for c in cands}),
                len({c.right_uid for c in cands}),
                tuple(cands),
                cohesion_flag(low, len(records), profile.thresholds)
                if group_type is GroupType.DUPLICATE_CLUSTER
                else None,
            )

        for i in range(0, len(plan), GROUP_BATCH):
            ctx.raise_if_cancelled()
            batch = [explain(gt, members) for gt, members in plan[i : i + GROUP_BATCH]]
            self._matching.add_groups(workspace_id, run_id, batch)
            ctx.report(0.8 + 0.2 * min(1.0, (i + GROUP_BATCH) / max(1, len(plan))), "matching.storing")
        return {
            **output.stats,
            "fields": len(fields),
            "blockingKeys": len(keys),
            "keyLabels": list(spec.key_labels),
            "defaultBlocking": not profile.blocking.keys and bool(keys),
            "candidates": sum(by_class.values()),
            "storedCandidates": len(stored),
            "truncated": truncated,
            "byClassification": by_class,
            "groups": len(plan),
            "groupsByType": by_type,
        }

    def _cohesion(
        self,
        spec: MatchSpec,
        fields: tuple[MatchField, ...],
        thresholds: Thresholds,
        missing: MissingPolicy,
        stored: list[ScoredPair],
        plan: list[tuple[GroupType, list[int]]],
    ) -> dict[int, float]:
        """Lowest score between any two records of each duplicate cluster of 3..200 records,
        keyed by the cluster's first member. All internal pairs are scored in one engine call."""
        pairs: list[tuple[int, int]] = []
        owners: list[int] = []
        for group_type, members in plan:
            if group_type is not GroupType.DUPLICATE_CLUSTER:
                continue
            recs = sorted({stored[i].left for i in members} | {stored[i].right for i in members})
            if not 3 <= len(recs) <= COHESION_MAX_RECORDS:
                continue
            for x, a in enumerate(recs):
                for b in recs[x + 1 :]:
                    pairs.append((a, b))
                    owners.append(members[0])
        lowest: dict[int, float] = {}
        if not pairs:
            return lowest
        for owner, sims in zip(owners, self._engine.similarities(spec, pairs), strict=True):
            score = score_pair(fields, sims, thresholds, missing).score
            lowest[owner] = min(score, lowest.get(owner, 100.0))
        return lowest

    def get_run(self, workspace_id: str, run_id: str) -> MatchingRun:
        return self._matching.get_run(workspace_id, run_id)

    def list_runs(self, workspace_id: str, limit: int = 20) -> list[MatchingRun]:
        return self._matching.list_runs(workspace_id, limit)

    # ------------------------------------------------------------------ results
    def list_groups(
        self, workspace_id: str, run_id: str, f: GroupFilter, page: PageRequest
    ) -> Page[MatchGroup]:
        return self._matching.list_groups(workspace_id, run_id, f, page)

    def group_counts(self, workspace_id: str, run_id: str) -> GroupCounts:
        return self._matching.group_counts(workspace_id, run_id)

    # ------------------------------------------------------------------ run report (Features 1-3, 6)
    def _ready_run(self, workspace_id: str, run_id: str) -> MatchingRun:
        run = self._matching.get_run(workspace_id, run_id)
        if run.status not in (RunStatus.COMPLETED, RunStatus.SUPERSEDED):
            raise RunNotReadyError("run is not completed", {"runId": run_id, "status": run.status.value})
        return run

    def _report_fields(self, workspace_id: str, run: MatchingRun) -> tuple[MatchField, ...]:
        if run.profile_id:
            try:
                profile = self.get_profile(workspace_id, run.profile_id)
                fields = tuple(f for f in profile.fields if f.compared)
                if fields:
                    return fields
            except NotFoundError:
                pass
        return tuple(
            MatchField(source_col=c, target_col=t, comparator=Comparator.EXACT)
            for c, t in (run.field_map or ())
        )

    def _sheet_report_columns(
        self,
        workspace_id: str,
        worksheet_id: str,
        fields: Sequence[MatchField],
        use_target: bool,
        include_all: bool,
    ) -> tuple[list[int], tuple[str, ...], tuple[int, ...]]:
        """Return (col_indexes, header_labels, matched_col_positions) for a report side."""
        compared_cols = [f.target_col if use_target else f.source_col for f in fields]
        ws_cols = self._files.columns(workspace_id, worksheet_id)
        col_map = {c.col_index: c for c in ws_cols}
        if include_all and ws_cols:
            all_cols = [c.col_index for c in ws_cols]
            for c in compared_cols:
                if c not in all_cols:
                    all_cols.append(c)
            cols = all_cols
        else:
            cols = compared_cols
        labels: list[str] = []
        for c in cols:
            meta = col_map.get(c)
            if meta and meta.header and meta.header.strip():
                labels.append(meta.header.strip())
            elif meta:
                labels.append(meta.letter)
            else:
                labels.append(f"*{c}")
        compared_set = set(compared_cols)
        matched_positions = tuple(idx for idx, c in enumerate(cols) if c in compared_set)
        return cols, tuple(labels), matched_positions

    def _read_sheet_records(
        self,
        workspace_id: str,
        worksheet_id: str,
        cols: Sequence[int],
    ) -> dict[str, tuple[int, list[str]]]:
        target = self._target(workspace_id, worksheet_id)
        out: dict[str, tuple[int, list[str]]] = {}
        for batch in scan_rows(self._files, workspace_id, target):
            for rec in batch:
                out[rec.uid] = (rec.row, [cell_text(rec.current_at(c)) for c in cols])
        return out

    def _field_similarities(
        self,
        workspace_id: str,
        fields: Sequence[MatchField],
        left_ws: str,
        right_ws: str,
        self_match: bool,
        records_left: int,
        records_right: int,
        candidates: Sequence[tuple[str, str, int, int, float, str, str]],
    ) -> tuple[tuple[str, ...], tuple[str, ...], list[FieldSimilarity]]:
        sums: dict[int, float] = {}
        counts: dict[int, int] = {}
        best_left: dict[int, dict[str, float]] = {}
        best_right: dict[int, dict[str, float]] = {}
        for lu, ru, _lr, _rr, _score, _cls, reasons_json in candidates:
            for r in json.loads(reasons_json or "[]"):
                sc = r.get("sourceCol")
                raw = r.get("rawSimilarity")
                if sc is None or raw is None:
                    continue
                val = float(raw)
                sums[sc] = sums.get(sc, 0.0) + val
                counts[sc] = counts.get(sc, 0) + 1
                bl = best_left.setdefault(sc, {})
                if val > bl.get(lu, 0.0):
                    bl[lu] = val
                if self_match:
                    if val > bl.get(ru, 0.0):
                        bl[ru] = val
                else:
                    br = best_right.setdefault(sc, {})
                    if val > br.get(ru, 0.0):
                        br[ru] = val
        headers_l = self._headers(workspace_id, left_ws)
        headers_r = self._headers(workspace_id, right_ws)
        l_labels = tuple(headers_l.get(f.source_col, f"*{f.source_col}") for f in fields)
        r_labels = tuple(headers_r.get(f.target_col, f"*{f.target_col}") for f in fields)
        denom = records_left if self_match else (records_left + records_right)
        out: list[FieldSimilarity] = []
        for idx, f in enumerate(fields):
            compared = counts.get(f.source_col, 0)
            avg = (sums.get(f.source_col, 0.0) / compared * 100.0) if compared else 0.0
            bl = best_left.get(f.source_col, {})
            br = best_right.get(f.source_col, {})
            num = sum(bl.values()) if self_match else (sum(bl.values()) + sum(br.values()))
            file_sim = (num / denom * 100.0) if denom > 0 else 0.0
            out.append(
                FieldSimilarity(
                    source_col=f.source_col,
                    target_col=f.target_col,
                    source_header=l_labels[idx],
                    target_header=r_labels[idx],
                    avg_similarity=round(avg, 1),
                    file_similarity=round(file_sim, 1),
                    compared=compared,
                )
            )
        return l_labels, r_labels, out

    @staticmethod
    def _overall_similarity(
        self_match: bool,
        records_left: int,
        records_right: int,
        candidates: Sequence[tuple[str, str, int, int, float, str, str]],
    ) -> float:
        denom = records_left if self_match else (records_left + records_right)
        if denom <= 0:
            return 0.0
        best_l: dict[str, float] = {}
        best_r: dict[str, float] = {}
        for lu, ru, _lr, _rr, score, _cls, _reasons in candidates:
            if score > best_l.get(lu, 0.0):
                best_l[lu] = score
            if self_match:
                if score > best_l.get(ru, 0.0):
                    best_l[ru] = score
            elif score > best_r.get(ru, 0.0):
                best_r[ru] = score
        total = sum(best_l.values()) if self_match else (sum(best_l.values()) + sum(best_r.values()))
        return round(total / denom, 1)

    @staticmethod
    def _paginate(items: Sequence[Any], page: PageRequest) -> Page[Any]:
        off = int(page.cursor) if page.cursor and page.cursor.isdigit() else 0
        chunk = items[off : off + page.limit]
        nxt = str(off + page.limit) if off + page.limit < len(items) else None
        return Page(list(chunk), nxt)

    def run_report_summary(self, workspace_id: str, run_id: str) -> RunReportSummary:
        run = self._ready_run(workspace_id, run_id)
        self_match = run.target_worksheet_id is None
        fields = self._report_fields(workspace_id, run)
        left_ws = run.source_worksheet_id
        right_ws = run.target_worksheet_id or left_ws
        left_file, left_sheet = self._sheet(workspace_id, left_ws)
        right_file, right_sheet = (
            (left_file, left_sheet) if self_match else self._sheet(workspace_id, right_ws)
        )
        left_cols = [f.source_col for f in fields]
        right_cols = [f.target_col for f in fields]
        left_recs = self._read_sheet_records(workspace_id, left_ws, left_cols)
        right_recs = left_recs if self_match else self._read_sheet_records(workspace_id, right_ws, right_cols)
        mleft, mright = self._matching.matched_uids(workspace_id, run_id)
        matched_left_set = (mleft | mright) if self_match else mleft
        matched_right_set = set() if self_match else mright
        candidates = self._matching.run_candidates(workspace_id, run_id)
        counts = self._matching.group_counts(workspace_id, run_id)
        n_left = len(left_recs)
        n_right = 0 if self_match else len(right_recs)
        l_labels, r_labels, field_sims = self._field_similarities(
            workspace_id, fields, left_ws, right_ws, self_match, n_left, n_right, candidates
        )
        return RunReportSummary(
            self_match=self_match,
            records_left=n_left,
            records_right=n_right,
            matched_left=len(matched_left_set & set(left_recs)),
            matched_right=0 if self_match else len(matched_right_set & set(right_recs)),
            matched_pairs=len(candidates),
            left_only=max(0, n_left - len(matched_left_set & set(left_recs))),
            right_only=0 if self_match else max(0, n_right - len(matched_right_set & set(right_recs))),
            similarity_pct=self._overall_similarity(self_match, n_left, n_right, candidates),
            by_classification=dict(counts.by_classification),
            left_headers=l_labels,
            right_headers=r_labels,
            fields=tuple(field_sims),
            source_file_id=left_file.id,
            source_file_name=left_file.display_name,
            source_worksheet_id=left_sheet.id,
            source_sheet_name=left_sheet.name,
            target_file_id=None if self_match else right_file.id,
            target_file_name=None if self_match else right_file.display_name,
            target_worksheet_id=None if self_match else right_sheet.id,
            target_sheet_name=None if self_match else right_sheet.name,
        )

    def run_report_records(
        self,
        workspace_id: str,
        run_id: str,
        side: ReportSide,
        page: PageRequest,
        *,
        columns: str = "all",
        query: str | None = None,
        classification: MatchClass | None = None,
    ) -> ReportRecordsView:
        run = self._ready_run(workspace_id, run_id)
        self_match = run.target_worksheet_id is None
        fields = self._report_fields(workspace_id, run)
        left_ws = run.source_worksheet_id
        right_ws = run.target_worksheet_id or left_ws
        include_all = columns != "matched"
        l_cols, l_labels, l_matched_idx = self._sheet_report_columns(
            workspace_id, left_ws, fields, False, include_all
        )
        r_cols, r_labels, r_matched_idx = self._sheet_report_columns(
            workspace_id, right_ws, fields, True, include_all
        )
        left_recs = self._read_sheet_records(workspace_id, left_ws, l_cols)
        right_recs = (
            left_recs
            if self_match and r_cols == l_cols
            else self._read_sheet_records(workspace_id, right_ws, r_cols)
        )
        mleft, mright = self._matching.matched_uids(workspace_id, run_id)
        matched_left_set = (mleft | mright) if self_match else mleft
        candidates = self._matching.run_candidates(workspace_id, run_id)
        empty_l = [""] * len(l_cols)
        empty_r = [""] * len(r_cols)
        needle = (query or "").strip().casefold()
        if side is ReportSide.MATCHED:
            items: list[Any] = []
            for lu, ru, lr, rr, score, cls, _ in candidates:
                mc = MatchClass(cls)
                if classification is not None and mc is not classification:
                    continue
                lv = tuple(left_recs.get(lu, (0, empty_l))[1])
                rv = tuple(right_recs.get(ru, (0, empty_r))[1])
                if needle and not (
                    any(needle in v.casefold() for v in lv)
                    or any(needle in v.casefold() for v in rv)
                    or needle in str(lr)
                    or needle in str(rr)
                ):
                    continue
                items.append(MatchedPairView(lu, ru, lr, rr, score, mc, lv, rv))
        elif side is ReportSide.LEFT_ONLY:
            items = [
                ReportRecord(uid, row, tuple(vals))
                for uid, (row, vals) in left_recs.items()
                if uid not in matched_left_set
                and (not needle or needle in str(row) or any(needle in v.casefold() for v in vals))
            ]
        else:
            items = (
                []
                if self_match
                else [
                    ReportRecord(uid, row, tuple(vals))
                    for uid, (row, vals) in right_recs.items()
                    if uid not in mright
                    and (not needle or needle in str(row) or any(needle in v.casefold() for v in vals))
                ]
            )
        paged = self._paginate(items, page)
        return ReportRecordsView(
            left_headers=l_labels,
            right_headers=r_labels,
            matched_left_indices=l_matched_idx,
            matched_right_indices=r_matched_idx,
            total_count=len(items),
            items=tuple(paged.items),
            next_cursor=paged.next_cursor,
        )

    def _sheet_pending_overrides(
        self, workspace_id: str, file: SourceFile, sheet: Worksheet
    ) -> dict[tuple[int, int], CellValue]:
        """Collect current DB values for sheets with unsaved edits so exports stay up to date."""
        if file.pending_changes <= 0:
            return {}
        overrides: dict[tuple[int, int], CellValue] = {}

        def collect(rec: Any) -> None:
            width = max(len(rec.current), len(rec.original))
            for col_idx in range(1, width + 1):
                cur = rec.current_at(col_idx)
                if cur is None or cur == rec.original_at(col_idx):
                    continue
                overrides[(rec.row, col_idx)] = cur

        hdr = self._files.header_record(workspace_id, sheet.id)
        if hdr is not None:
            collect(hdr)
        target = self._target(workspace_id, sheet.id)
        for batch in scan_rows(self._files, workspace_id, target):
            for rec in batch:
                collect(rec)
        return overrides

    def _sheet_export_spec(
        self,
        workspace_id: str,
        file: SourceFile,
        sheet: Worksheet,
        output_title: str,
        keep_rows: Sequence[int],
        keep_cols: Sequence[int] | None,
        overrides: dict[tuple[int, int], CellValue],
    ) -> SheetExportSpec | None:
        if self._ws_files is None or self._subset_builder is None:
            return None
        if file.format not in (FileFormat.XLSX, FileFormat.XLSM):
            return None
        ctx = self._files.save_context(workspace_id, file.id)
        src_path = self._ws_files.path(workspace_id, ctx.base_relpath)
        if not src_path.is_file():
            return None
        data_first = sheet.data_first_row or ((sheet.header_row + 1) if sheet.header_row else 1)
        return SheetExportSpec(
            source_path=src_path,
            source_sheet_name=sheet.name,
            output_title=output_title,
            header_row=sheet.header_row,
            data_first_row=data_first,
            keep_rows=list(keep_rows),
            keep_cols=list(keep_cols) if keep_cols is not None else None,
            cell_overrides=overrides,
        )

    def run_report_export(
        self,
        workspace_id: str,
        run_id: str,
        side: str = "all",
        fmt: str = "xlsx",
        columns: str = "all",
    ) -> tuple[bytes, str, str]:
        """Export matched / A-only / B-only records using only original columns & formatting."""
        run = self._ready_run(workspace_id, run_id)
        self_match = run.target_worksheet_id is None
        fields = self._report_fields(workspace_id, run)
        left_ws = run.source_worksheet_id
        right_ws = run.target_worksheet_id or left_ws
        left_file, left_sheet = self._sheet(workspace_id, left_ws)
        right_file, right_sheet = (
            (left_file, left_sheet) if self_match else self._sheet(workspace_id, right_ws)
        )
        include_all = columns != "matched"
        l_cols, labels_l_t, _ = self._sheet_report_columns(workspace_id, left_ws, fields, False, include_all)
        r_cols, labels_r_t, _ = self._sheet_report_columns(workspace_id, right_ws, fields, True, include_all)
        labels_l = list(labels_l_t)
        labels_r = list(labels_r_t)
        left_recs = self._read_sheet_records(workspace_id, left_ws, l_cols)
        right_recs = (
            left_recs
            if self_match and r_cols == l_cols
            else self._read_sheet_records(workspace_id, right_ws, r_cols)
        )
        mleft, mright = self._matching.matched_uids(workspace_id, run_id)
        matched_left_set = (mleft | mright) if self_match else mleft
        candidates = self._matching.run_candidates(workspace_id, run_id)
        empty_l = [""] * len(l_cols)
        empty_r = [""] * len(r_cols)

        matched_left_row_nums = [row for uid, (row, _v) in left_recs.items() if uid in matched_left_set]
        matched_left_vals = [vals for uid, (_r, vals) in left_recs.items() if uid in matched_left_set]
        matched_right_row_nums = (
            [] if self_match else [row for uid, (row, _v) in right_recs.items() if uid in mright]
        )
        matched_right_vals = (
            [] if self_match else [vals for uid, (_r, vals) in right_recs.items() if uid in mright]
        )
        a_only_row_nums = [row for uid, (row, _v) in left_recs.items() if uid not in matched_left_set]
        a_only_vals = [vals for uid, (_r, vals) in left_recs.items() if uid not in matched_left_set]
        b_only_row_nums = (
            [] if self_match else [row for uid, (row, _v) in right_recs.items() if uid not in mright]
        )
        b_only_vals = (
            [] if self_match else [vals for uid, (_r, vals) in right_recs.items() if uid not in mright]
        )

        if fmt == "csv":
            chosen_side = "matched" if side == "all" else side
            if chosen_side == "matched":
                if self_match:
                    hdr, rows = labels_l, matched_left_vals
                else:
                    hdr = [*labels_l, *labels_r]
                    rows = [
                        [*left_recs.get(lu, (0, empty_l))[1], *right_recs.get(ru, (0, empty_r))[1]]
                        for lu, ru, _lr, _rr, _score, _cls, _ in candidates
                    ]
            elif chosen_side == "left_only":
                hdr, rows = labels_l, a_only_vals
            else:
                hdr, rows = labels_r, b_only_vals
            payload = build_csv_bytes(hdr, rows)
            return payload, f"matching-{chosen_side}-{run_id}.csv", CSV_MEDIA_TYPE

        # Plan output sheets (original columns only — no descriptive metadata columns)
        plan: list[tuple[str, str, list[int], list[str], list[list[str]]]] = []
        if side in ("all", "matched"):
            if self_match:
                plan.append(("left", "متطابقة", matched_left_row_nums, labels_l, matched_left_vals))
            else:
                plan.append(("left", "متطابقة - A", matched_left_row_nums, labels_l, matched_left_vals))
                plan.append(("right", "متطابقة - B", matched_right_row_nums, labels_r, matched_right_vals))
        if side in ("all", "left_only"):
            plan.append(("left", "في A فقط", a_only_row_nums, labels_l, a_only_vals))
        if side in ("all", "right_only") and not self_match:
            plan.append(("right", "في B فقط", b_only_row_nums, labels_r, b_only_vals))
        if not plan:
            plan.append(("right", "في B فقط", [], labels_r, []))

        suffix = side if side != "all" else "report"
        fname = f"matching-{suffix}-{run_id}.xlsx"

        # Prefer format-preserving OOXML export whenever source files are XLSX/XLSM
        if self._subset_builder is not None and self._ws_files is not None:
            left_ov = self._sheet_pending_overrides(workspace_id, left_file, left_sheet)
            right_ov = left_ov
            if not self_match:
                right_ov = self._sheet_pending_overrides(workspace_id, right_file, right_sheet)
            specs: list[SheetExportSpec] = []
            all_ooxml = True
            for side_key, title, keep_rows, _hdr, _rows in plan:
                is_left = side_key == "left"
                spec = self._sheet_export_spec(
                    workspace_id,
                    left_file if is_left else right_file,
                    left_sheet if is_left else right_sheet,
                    title,
                    keep_rows,
                    None if include_all else (l_cols if is_left else r_cols),
                    left_ov if is_left else right_ov,
                )
                if spec is None:
                    all_ooxml = False
                    break
                specs.append(spec)
            if all_ooxml and specs:
                return self._subset_builder.build_xlsx(specs), fname, XLSX_MEDIA_TYPE

        sections: list[ReportSection] = [(title, hdr, rows) for _side, title, _keep, hdr, rows in plan]
        return build_xlsx_bytes(sections), fname, XLSX_MEDIA_TYPE

    def get_group(self, workspace_id: str, group_id: str) -> GroupDetail:
        detail = self._matching.get_group(workspace_id, group_id)
        run = self._matching.get_run(workspace_id, detail.group.run_id)
        right = run.target_worksheet_id or run.source_worksheet_id
        fields = sheet_field_pairs(self._files, workspace_id, run.source_worksheet_id, right, run.field_map)
        changed = self._matching.changed_records(workspace_id, run.id, [r.uid for r in detail.records])
        return replace(detail, fields=fields, changed_records=tuple(sorted(changed)))

    def decide(
        self,
        workspace_id: str,
        group_id: str,
        action: GroupAction,
        candidate_id: str | None,
        reason: str | None,
        record_uid: str | None = None,
    ) -> GroupDetail:
        """Non-destructive decisions only: no cell changes, no operations (FR-06.07, FR-07.04,
        test L). ``keep_both`` and ``choose_primary`` are decisions stored on the group; merging
        fields is a separate ``merge_fields`` operation (OperationService.merge)."""
        reason = (reason or "").strip()[:500] or None
        current = self._matching.get_group(workspace_id, group_id)
        if current.group.status is GroupStatus.RESOLVED:
            raise ValidationFailedError(
                "fields of this group were merged: undo the merge to change the decision",
                {"field": "action", "reason": "merged"},
            )
        if action not in (GroupAction.IGNORE, GroupAction.REOPEN):
            changed = self._matching.changed_records(
                workspace_id, current.group.run_id, [r.uid for r in current.records]
            )
            if changed:
                raise RecordsChangedError(
                    "records of this group changed after the run: run the matching again",
                    {"records": sorted(changed)[:20], "runId": current.group.run_id},
                )
        if action is GroupAction.CHOOSE_PRIMARY:
            if record_uid is None or all(r.uid != record_uid for r in current.records):
                raise ValidationFailedError(
                    "recordUid must be a record of this group", {"field": "recordUid"}
                )
            self._matching.set_group_primary(workspace_id, group_id, record_uid, reason)
            return self.get_group(workspace_id, group_id)
        if action in (GroupAction.IGNORE, GroupAction.REOPEN, GroupAction.KEEP_BOTH):
            status = {
                GroupAction.IGNORE: GroupStatus.IGNORED,
                GroupAction.REOPEN: GroupStatus.OPEN,
                GroupAction.KEEP_BOTH: GroupStatus.KEPT_BOTH,
            }[action]
            self._matching.set_group_status(workspace_id, group_id, status, reason)
            return self.get_group(workspace_id, group_id)
        if candidate_id is None:
            raise ValidationFailedError(
                "candidateId is required for a pair decision", {"field": "candidateId"}
            )
        detail = self._matching.get_group(workspace_id, group_id)
        if all(c.id != candidate_id for c in detail.candidates):
            raise NotFoundError("candidate not in this group", {"candidateId": candidate_id})
        status_for = {
            GroupAction.CONFIRM_PAIR: CandidateStatus.CONFIRMED,
            GroupAction.REJECT_PAIR: CandidateStatus.REJECTED,
            GroupAction.RESET_PAIR: CandidateStatus.CANDIDATE,
        }
        self._matching.set_candidate_status(workspace_id, candidate_id, status_for[action], reason)
        return self.get_group(workspace_id, group_id)
