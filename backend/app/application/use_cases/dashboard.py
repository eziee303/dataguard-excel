"""Dashboard KPIs and exportable report use cases (SRS FR-12/FR-13, Prompt M12/M13)."""

from __future__ import annotations

from typing import Any

from app.application.services.tabular_report import (
    CSV_MEDIA_TYPE,
    XLSX_MEDIA_TYPE,
    ReportSection,
    build_csv_bytes,
    build_xlsx_bytes,
)
from app.domain.entities.audit import AuditEntry, AuditFilter
from app.domain.entities.dashboard import (
    CleaningReportRow,
    DuplicateReportRow,
    ReportFormat,
    ReportKind,
    ValidationReportRow,
    WorkspaceDashboard,
)
from app.domain.entities.quality import IssueFilter, ProposalFilter
from app.domain.interfaces.dashboard import DashboardRepository

_RULE_LABELS_AR: dict[str, str] = {
    "required": "حقل إلزامي",
    "empty_cell": "خلايا فارغة",
    "text_length": "طول النص",
    "word_count": "عدد الكلمات",
    "name_completeness": "اكتمال الاسم العربي",
    "numeric_range": "النطاق الرقمي",
    "date_valid": "صحة التاريخ",
    "email": "البريد الإلكتروني",
    "phone": "رقم الهاتف",
    "unique": "عدم التكرار",
    "allowed_values": "القيم المسموحة",
    "regex": "نمط مخصص",
    "custom_column": "قاعدة عمود",
    "cross_field": "مقارنة حقلين",
    "numeric_precision": "دقة الأرقام الطويلة",
    "invisible_chars": "محارف غير مرئية",
}

_CLEANING_LABELS_AR: dict[str, str] = {
    "trim": "حذف المسافات الطرفية",
    "collapse_spaces": "دمج المسافات المتكررة",
    "remove_invisible": "إزالة المحارف الخفية",
    "remove_bidi": "إزالة علامات الاتجاه",
    "remove_tatweel": "إزالة التطويل",
    "remove_diacritics": "إزالة التشكيل",
    "normalize_alef": "توحيد الألف",
    "normalize_alef_maqsura": "توحيد الألف المقصورة",
    "normalize_taa_marbuta": "توحيد التاء المربوطة",
    "normalize_hamza": "توحيد الهمزات",
    "normalize_persian": "توحيد الحروف الفارسية",
    "normalize_presentation": "توحيد أشكال العرض",
    "arabic_digits": "تحويل الأرقام إلى لاتينية",
    "normalize_punctuation": "توحيد علامات الترقيم",
    "unify_case": "توحيد حالة الأحرف",
    "normalize_date": "توحيد صيغة التاريخ",
    "normalize_phone": "توحيد رقم الهاتف",
    "value_map": "قاموس استبدال القيم",
}

_FILE_STATUS_AR: dict[str, str] = {
    "new": "جديد",
    "analyzing": "قيد التحليل",
    "analyzed": "تم التحليل",
    "has_issues": "به ملاحظات",
    "processed": "تمت المعالجة",
    "failed": "فشل",
    "removed": "أزيل",
}

_SEVERITY_LABELS_AR: dict[str, str] = {
    "critical": "خطأ حرج",
    "warning": "تحذير",
    "info": "معلومة",
}

_STATUS_LABELS_AR: dict[str, str] = {
    "open": "مفتوح",
    "resolved": "تم الحل",
    "ignored": "متجاهل",
    "superseded": "مُستبدل",
    "proposed": "مقترح",
    "approved": "معتمد",
    "rejected": "مرفوض",
    "applied": "مُطبّق",
    "reverted": "تم التراجع",
    "stale": "قديم",
    "merged": "تم الدمج",
    "reconciled": "تمت التسوية",
    "kept_both": "الإبقاء على الاثنين",
    "primary_chosen": "تم اختيار المرجعي",
}

_GROUP_TYPE_AR: dict[str, str] = {
    "pair": "زوج متقابل",
    "one_to_many": "واحد مقابل متعدد",
    "many_to_one": "متعدد مقابل واحد",
    "many_to_many": "متعدد مقابل متعدد",
    "duplicate_cluster": "مجموعة تكرار",
}

_MATCH_CLASS_AR: dict[str, str] = {
    "exact": "تطابق تام",
    "high": "تشابه مرتفع",
    "medium": "تشابه متوسط",
    "low": "تشابه منخفض",
    "conflicting": "متعارض",
    "none": "غير مطابق",
}

_AUDIT_RESULT_AR: dict[str, str] = {
    "success": "نجاح",
    "failure": "فشل",
}

_ROLLBACK_AR: dict[str, str] = {
    "none": "—",
    "reverted": "تم التراجع",
    "rolled_back": "أُعيد للخلف",
}


class DashboardService:
    def __init__(self, repo: DashboardRepository) -> None:
        self._repo = repo

    def get_dashboard(self, workspace_id: str) -> WorkspaceDashboard:
        return self._repo.snapshot(workspace_id)

    def export_validation_run(
        self,
        workspace_id: str,
        run_id: str,
        fmt: ReportFormat,
        filt: IssueFilter | None = None,
    ) -> tuple[bytes, str, str]:
        rows = self._repo.validation_report_rows(workspace_id, run_id=run_id, filt=filt)
        hdr, body = self._validation_table(rows)
        return self._serialize("قضايا التحقق", f"validation-report-{run_id}", hdr, body, fmt)

    def export_cleaning_run(
        self,
        workspace_id: str,
        run_id: str,
        fmt: ReportFormat,
        filt: ProposalFilter | None = None,
    ) -> tuple[bytes, str, str]:
        rows = self._repo.cleaning_report_rows(workspace_id, run_id=run_id, filt=filt)
        hdr, body = self._cleaning_table(rows)
        return self._serialize("اقتراحات التنظيف", f"cleaning-report-{run_id}", hdr, body, fmt)

    def export_audit(
        self,
        workspace_id: str,
        fmt: ReportFormat,
        filt: AuditFilter | None = None,
    ) -> tuple[bytes, str, str]:
        names, entries = self._repo.audit_report_rows(workspace_id, filt=filt)
        hdr, body = self._audit_table(names, entries)
        return self._serialize("سجل التدقيق", f"audit-report-{workspace_id}", hdr, body, fmt)

    def export_workspace_report(
        self,
        workspace_id: str,
        kind: ReportKind,
        fmt: ReportFormat,
        *,
        run_id: str | None = None,
        issue_filter: IssueFilter | None = None,
        proposal_filter: ProposalFilter | None = None,
        audit_filter: AuditFilter | None = None,
    ) -> tuple[bytes, str, str]:
        if kind is ReportKind.VALIDATION:
            v_rows = self._repo.validation_report_rows(workspace_id, run_id=run_id, filt=issue_filter)
            hdr, body = self._validation_table(v_rows)
            return self._serialize("قضايا التحقق", f"validation-report-{workspace_id}", hdr, body, fmt)

        if kind is ReportKind.CLEANING:
            c_rows = self._repo.cleaning_report_rows(workspace_id, run_id=run_id, filt=proposal_filter)
            hdr, body = self._cleaning_table(c_rows)
            return self._serialize("اقتراحات التنظيف", f"cleaning-report-{workspace_id}", hdr, body, fmt)

        if kind is ReportKind.DUPLICATES:
            d_rows = self._repo.duplicate_report_rows(workspace_id, run_id=run_id)
            hdr, body = self._duplicate_table(d_rows)
            return self._serialize("التكرار والمطابقة", f"duplicates-report-{workspace_id}", hdr, body, fmt)

        if kind is ReportKind.AUDIT:
            return self.export_audit(workspace_id, fmt, filt=audit_filter)

        # ReportKind.SUMMARY: Executive multi-sheet workbook (or KPI CSV)
        snap = self._repo.snapshot(workspace_id)
        kpi_hdr, kpi_rows = self._summary_kpi_table(snap)
        if fmt is ReportFormat.CSV:
            return (
                build_csv_bytes(kpi_hdr, kpi_rows),
                f"workspace-summary-{workspace_id}.csv",
                CSV_MEDIA_TYPE,
            )

        files_hdr, files_rows = self._files_table(snap)
        val_hdr, val_rows = self._validation_table(self._repo.validation_report_rows(workspace_id))
        cln_hdr, cln_rows = self._cleaning_table(self._repo.cleaning_report_rows(workspace_id))
        dup_hdr, dup_rows = self._duplicate_table(self._repo.duplicate_report_rows(workspace_id))
        sections: list[ReportSection] = [
            ("ملخص المؤشرات", kpi_hdr, kpi_rows),
            ("الملفات والأوراق", files_hdr, files_rows),
            ("قضايا التحقق", val_hdr, val_rows),
            ("اقتراحات التنظيف", cln_hdr, cln_rows),
            ("التكرار والمطابقة", dup_hdr, dup_rows),
        ]
        return (
            build_xlsx_bytes(sections),
            f"workspace-summary-{workspace_id}.xlsx",
            XLSX_MEDIA_TYPE,
        )

    # ------------------------------------------------------------------ table formatters
    @staticmethod
    def _serialize(
        sheet_title: str,
        stem: str,
        headers: list[str],
        rows: list[list[Any]],
        fmt: ReportFormat,
    ) -> tuple[bytes, str, str]:
        if fmt is ReportFormat.CSV:
            return build_csv_bytes(headers, rows), f"{stem}.csv", CSV_MEDIA_TYPE
        return build_xlsx_bytes([(sheet_title, headers, rows)]), f"{stem}.xlsx", XLSX_MEDIA_TYPE

    @staticmethod
    def _summary_kpi_table(snap: WorkspaceDashboard) -> tuple[list[str], list[list[Any]]]:
        hdr = ["الفئة", "المؤشر", "القيمة"]
        rows: list[list[Any]] = [
            ["مساحة العمل", "اسم المساحة", snap.workspace_name],
            ["مساحة العمل", "نسبة اكتمال المعالجة %", snap.completion_pct],
            ["مساحة العمل", "القضايا المتبقية للمراجعة", snap.remaining_issues],
            ["الحجم والمصنفات", "إجمالي الملفات المستوردة", snap.total_files],
            ["الحجم والمصنفات", "إجمالي أوراق العمل", snap.total_worksheets],
            ["الحجم والمصنفات", "إجمالي السجلات", snap.total_records],
            ["الحجم والمصنفات", "إجمالي الخلايا المفحوصة", snap.total_scanned_cells],
            ["التحقق والجودة", "الأخطاء الحرجة المفتوحة", snap.critical_errors],
            ["التحقق والجودة", "التحذيرات المفتوحة", snap.warnings],
            ["التحقق والجودة", "الخلايا الفارغة / المفقودة", snap.missing_values],
            ["التحقق والجودة", "القيم غير الصالحة", snap.invalid_values],
            ["التحقق والجودة", "الأسماء الناقصة", snap.incomplete_names],
            ["التحقق والجودة", "القضايا المحلولة", snap.resolved_issues],
            ["التنظيف", "إجمالي اقتراحات التنظيف", snap.total_proposals],
            ["التنظيف", "اقتراحات بانتظار المراجعة/التطبيق", snap.pending_proposals],
            ["التنظيف", "اقتراحات مطبّقة", snap.applied_proposals],
            ["المطابقة والتكرار", "التكرارات المحتملة", snap.potential_duplicates],
            ["المطابقة والتكرار", "التطابقات التامة", snap.exact_matches],
            ["المطابقة والتكرار", "السجلات المتشابهة", snap.similarity_matches],
            ["المطابقة والتكرار", "التعارضات غير المحسومة", snap.unresolved_conflicts],
            ["العمليات والمخرجات", "العمليات المنفذة", snap.executed_operations],
            ["العمليات والمخرجات", "التغييرات المعتمدة", snap.approved_changes],
            ["العمليات والمخرجات", "عمليات التصدير المكتملة", snap.completed_exports],
        ]
        return hdr, rows

    @staticmethod
    def _files_table(snap: WorkspaceDashboard) -> tuple[list[str], list[list[Any]]]:
        hdr = [
            "اسم الملف",
            "الصيغة",
            "الحالة",
            "الإصدار المحفوظ",
            "عدد الأوراق",
            "عدد السجلات",
            "الخلايا المفحوصة",
            "قضايا التحقق المفتوحة",
            "اقتراحات التنظيف المعلقة",
        ]
        rows: list[list[Any]] = [
            [
                f.display_name,
                f.format.upper(),
                _FILE_STATUS_AR.get(f.status, f.status),
                f.version_no,
                f.worksheet_count,
                f.record_count,
                f.scanned_cells,
                f.open_issues,
                f.pending_proposals,
            ]
            for f in snap.files
        ]
        return hdr, rows

    @staticmethod
    def _validation_table(items: list[ValidationReportRow]) -> tuple[list[str], list[list[Any]]]:
        hdr = [
            "#",
            "الملف",
            "الورقة",
            "الخلية",
            "الصف",
            "القاعدة",
            "الخطورة",
            "القيمة الحالية/الأصلية",
            "الاقتراح",
            "الحالة",
        ]
        rows: list[list[Any]] = [
            [
                r.seq,
                r.file_name,
                r.sheet_name,
                r.cell_ref,
                r.row_num if r.row_num is not None else "",
                _RULE_LABELS_AR.get(r.rule_type, r.rule_type),
                _SEVERITY_LABELS_AR.get(r.severity, r.severity),
                r.original_value,
                r.suggested_value,
                _STATUS_LABELS_AR.get(r.status, r.status),
            ]
            for r in items
        ]
        return hdr, rows

    @staticmethod
    def _cleaning_table(items: list[CleaningReportRow]) -> tuple[list[str], list[list[Any]]]:
        hdr = [
            "#",
            "الملف",
            "الورقة",
            "الخلية",
            "الصف",
            "القيمة الأصلية",
            "القيمة المقترحة",
            "القواعد المطبقة",
            "الحالة",
        ]
        rows: list[list[Any]] = [
            [
                r.seq,
                r.file_name,
                r.sheet_name,
                r.cell_ref,
                r.row_num,
                r.original_value,
                r.proposed_value,
                "، ".join(_CLEANING_LABELS_AR.get(rule, rule) for rule in r.applied_rules),
                _STATUS_LABELS_AR.get(r.status, r.status),
            ]
            for r in items
        ]
        return hdr, rows

    @staticmethod
    def _duplicate_table(items: list[DuplicateReportRow]) -> tuple[list[str], list[list[Any]]]:
        hdr = [
            "#",
            "ورقة المصدر (A)",
            "ورقة الهدف (B)",
            "نوع المجموعة",
            "التصنيف",
            "أعلى درجة %",
            "أدنى درجة %",
            "سجلات A",
            "سجلات B",
            "عدد المرشحين",
            "أفضل زوج صفوف",
            "الحالة",
            "ملاحظة القرار",
        ]
        rows: list[list[Any]] = [
            [
                r.seq,
                r.source_label,
                r.target_label,
                _GROUP_TYPE_AR.get(r.group_type, r.group_type),
                _MATCH_CLASS_AR.get(r.classification, r.classification),
                r.max_score,
                r.min_pair_score,
                r.left_count,
                r.right_count,
                r.candidate_count,
                r.top_pair_rows,
                _STATUS_LABELS_AR.get(r.status, r.status),
                r.reason,
            ]
            for r in items
        ]
        return hdr, rows

    @staticmethod
    def _audit_table(
        file_names: dict[str, str], entries: list[AuditEntry]
    ) -> tuple[list[str], list[list[Any]]]:
        hdr = [
            "#",
            "التاريخ والوقت",
            "نوع الحدث",
            "الفاعل",
            "الملف",
            "الورقة",
            "الموقع",
            "القيمة القديمة",
            "القيمة الجديدة",
            "السبب",
            "النتيجة",
            "حالة التراجع",
            "معرف العملية",
            "بصمة القيد (SHA-256)",
        ]
        rows: list[list[Any]] = []
        for e in entries:
            ev = e.event
            fname = file_names.get(ev.source_file_id, ev.source_file_id or "") if ev.source_file_id else ""
            rows.append(
                [
                    e.seq,
                    e.at,
                    ev.event_type,
                    ev.actor,
                    fname,
                    ev.worksheet_name or "",
                    ev.location or "",
                    ev.old_value or "",
                    ev.new_value or "",
                    ev.reason or "",
                    _AUDIT_RESULT_AR.get(ev.result.value, ev.result.value),
                    _ROLLBACK_AR.get(ev.rollback_status.value, ev.rollback_status.value),
                    ev.operation_id or "",
                    e.entry_hash,
                ]
            )
        return hdr, rows
