"""Dashboard KPIs and exportable reports tests (Phase 11 — SRS FR-12/FR-13, Prompt M12/M13)."""

from __future__ import annotations

import csv
import io
from pathlib import Path
from typing import Any

import openpyxl
from fastapi.testclient import TestClient

from app.application.services.tabular_report import build_csv_bytes, build_xlsx_bytes, sanitize_csv_cell
from tests.fixtures import factory
from tests.support import API, create_ws, import_file, revision, wait_job, worksheets


def _ok(r: Any, code: int = 200) -> Any:
    assert r.status_code == code, r.text
    return r.json()


def test_tabular_report_neutralises_formula_injection_and_builds_valid_ooxml() -> None:
    assert sanitize_csv_cell("=CMD|' /C calc'!A0") == "'=CMD|' /C calc'!A0"
    assert sanitize_csv_cell("+1+2") == "'+1+2"
    assert sanitize_csv_cell("-SUM(A1:A5)") == "'-SUM(A1:A5)"
    assert sanitize_csv_cell("@SUM(1,2)") == "'@SUM(1,2)"
    assert sanitize_csv_cell(-42.5) == -42.5
    assert sanitize_csv_cell(100) == 100
    assert sanitize_csv_cell(True) == "true"
    assert sanitize_csv_cell(None) == ""

    csv_bytes = build_csv_bytes(["الاسم", "معادلة"], [["أحمد", '=HYPERLINK("http://evil")']])
    assert csv_bytes.startswith(b"\xef\xbb\xbf")
    parsed_csv = list(csv.reader(io.StringIO(csv_bytes.decode("utf-8-sig"))))
    assert parsed_csv == [["الاسم", "معادلة"], ["أحمد", '\'=HYPERLINK("http://evil")']]

    xlsx_bytes = build_xlsx_bytes(
        [
            (
                "ملخص [1]",
                ["البند", "القيمة"],
                [["ملفات", 3], ["خطير", "=SUM(1,2)"], ["غير محدود", float("nan")]],
            ),
            ("ملخص [1]", ["عمود"], [["صف"]]),  # duplicate + invalid sheet characters sanitised
        ]
    )
    wb = openpyxl.load_workbook(io.BytesIO(xlsx_bytes), data_only=False)
    try:
        assert wb.sheetnames == ["ملخص _1_", "ملخص _1_ (2)"]
        ws = wb["ملخص _1_"]
        assert ws.sheet_view.rightToLeft is True
        assert ws.freeze_panes == "A2"
        assert ws.auto_filter.ref == "A1:B4"
        assert (ws.column_dimensions["A"].width or 0) >= 12
        assert ws["A1"].value == "البند"
        assert ws["B2"].value == 3
        assert ws["B3"].value == "'=SUM(1,2)"
        assert ws["B4"].value == "nan"
    finally:
        wb.close()


def test_empty_workspace_dashboard_returns_zero_metrics(client: TestClient) -> None:
    ws = create_ws(client, "مساحة فارغة")
    dash = _ok(client.get(f"{API}/workspaces/{ws}/dashboard"))
    assert dash["workspaceId"] == ws
    assert dash["workspaceName"] == "مساحة فارغة"
    assert dash["totalFiles"] == 0
    assert dash["totalWorksheets"] == 0
    assert dash["totalRecords"] == 0
    assert dash["remainingIssues"] == 0
    assert dash["completionPct"] == 0.0
    assert dash["files"] == []


def test_dashboard_kpis_and_all_report_exports_end_to_end(client: TestClient, tmp_path: Path) -> None:
    ws = create_ws(client, "مساحة لوحة التحكم")
    dirty_file = import_file(client, ws, factory.dirty_quality(tmp_path / "dirty.xlsx"))
    pair_file = import_file(client, ws, factory.matching_pair(tmp_path / "pair.xlsx"))
    dirty_sheet = worksheets(client, dirty_file["id"])[0]
    pair_sheets = worksheets(client, pair_file["id"])

    # 1. Validation profile with empty_cell + name_completeness + numeric_range
    v_prof = _ok(
        client.post(
            f"{API}/workspaces/{ws}/validation/profiles",
            json={
                "name": "فحص شامل",
                "rules": [
                    {
                        "ruleType": "empty_cell",
                        "scope": "sheet",
                        "target": {},
                        "params": {},
                        "severity": "warning",
                    },
                    {
                        "ruleType": "name_completeness",
                        "scope": "column",
                        "target": {"worksheetId": dirty_sheet["id"], "col": 2},
                        "params": {"minWords": 3},
                        "severity": "warning",
                    },
                    {
                        "ruleType": "numeric_range",
                        "scope": "column",
                        "target": {"worksheetId": dirty_sheet["id"], "col": 5},
                        "params": {"min": 0, "max": 100},
                        "severity": "critical",
                    },
                ],
            },
        ),
        201,
    )
    v_acc = _ok(
        client.post(
            f"{API}/workspaces/{ws}/validation/runs",
            json={"profileId": v_prof["id"], "scope": {"fileIds": [dirty_file["id"]], "worksheetIds": []}},
        ),
        202,
    )
    assert wait_job(client, v_acc["jobId"])["status"] == "succeeded"
    v_run_id = v_acc["runId"]

    # 2. Cleaning run + approve & apply 1 proposal
    c_profs = _ok(client.get(f"{API}/workspaces/{ws}/cleaning/profiles"))["items"]
    c_acc = _ok(
        client.post(
            f"{API}/workspaces/{ws}/cleaning/runs",
            json={
                "profileId": c_profs[0]["id"],
                "scope": {"fileIds": [dirty_file["id"]], "worksheetIds": []},
            },
        ),
        202,
    )
    assert wait_job(client, c_acc["jobId"])["status"] == "succeeded"
    c_run_id = c_acc["runId"]
    props = _ok(client.get(f"{API}/cleaning/runs/{c_run_id}/proposals", params={"limit": 10}))["items"]
    assert len(props) >= 1
    _ok(
        client.post(
            f"{API}/cleaning/runs/{c_run_id}/decisions",
            json={"approve": [props[0]["id"]], "reject": [], "reset": []},
        )
    )
    _ok(
        client.post(
            f"{API}/cleaning/runs/{c_run_id}/apply",
            json={"fileId": dirty_file["id"], "outputMode": "in_place"},
            headers={"If-Match": revision(client, ws)},
        )
    )

    # 3. Cross-sheet matching run on matching_pair.xlsx
    sugg = _ok(
        client.post(
            f"{API}/workspaces/{ws}/matching/column-suggestions",
            json={"sourceWorksheetId": pair_sheets[0]["id"], "targetWorksheetId": pair_sheets[1]["id"]},
        )
    )["items"]
    m_prof = _ok(
        client.post(
            f"{API}/workspaces/{ws}/matching/profiles",
            json={
                "name": "مطابقة الكشفين",
                "purpose": "reconciliation",
                "sourceWorksheetId": pair_sheets[0]["id"],
                "targetWorksheetId": pair_sheets[1]["id"],
                "rules": [
                    {
                        "sourceCol": s["sourceCol"],
                        "targetCol": s["targetCol"],
                        "role": s["role"],
                        "comparator": s["comparator"],
                        "weight": 2 if s["role"] == "primary" else 1,
                        "required": False,
                        "conflictPolicy": s["conflictPolicy"],
                        "params": {},
                    }
                    for s in sugg
                ],
                "thresholds": {"high": 90, "medium": 75, "low": 60, "minCoverage": 0.5},
                "blocking": {"keys": [], "maxBlockSize": 2000},
                "missingValuePolicy": "skip",
            },
        ),
        201,
    )
    m_acc = _ok(client.post(f"{API}/workspaces/{ws}/matching/runs", json={"profileId": m_prof["id"]}), 202)
    assert wait_job(client, m_acc["jobId"])["status"] == "succeeded"

    # 4. Verify Dashboard KPIs reflect real workspace state
    dash = _ok(client.get(f"{API}/workspaces/{ws}/dashboard"))
    assert dash["totalFiles"] == 2
    assert dash["totalWorksheets"] >= 3
    assert dash["totalRecords"] > 0
    assert dash["totalScannedCells"] > 0
    assert dash["openIssues"] > 0
    assert dash["missingValues"] >= 1
    assert dash["incompleteNames"] >= 1
    assert dash["appliedProposals"] == 1
    assert dash["executedOperations"] >= 1
    assert dash["approvedChanges"] >= 1
    assert (dash["exactMatches"] + dash["similarityMatches"]) >= 1
    assert 0.0 < dash["completionPct"] < 100.0
    assert len(dash["files"]) == 2

    # 5. Executive 5-sheet XLSX report + CSV summary
    r_sum_xlsx = client.get(
        f"{API}/workspaces/{ws}/reports/export", params={"kind": "summary", "format": "xlsx"}
    )
    assert r_sum_xlsx.status_code == 200
    wb = openpyxl.load_workbook(io.BytesIO(r_sum_xlsx.content), read_only=True)
    try:
        assert wb.sheetnames == [
            "ملخص المؤشرات",
            "الملفات والأوراق",
            "قضايا التحقق",
            "اقتراحات التنظيف",
            "التكرار والمطابقة",
        ]
    finally:
        wb.close()

    r_sum_csv = client.get(
        f"{API}/workspaces/{ws}/reports/export", params={"kind": "summary", "format": "csv"}
    )
    assert r_sum_csv.status_code == 200
    assert r_sum_csv.content.startswith(b"\xef\xbb\xbf")

    # 6. Dedicated Validation, Cleaning, Duplicates, and Audit exports (XLSX + CSV)
    for url in (
        f"{API}/validation/runs/{v_run_id}/export?format=xlsx",
        f"{API}/validation/runs/{v_run_id}/export?format=csv&severity=warning",
        f"{API}/cleaning/runs/{c_run_id}/export?format=xlsx",
        f"{API}/cleaning/runs/{c_run_id}/export?format=csv&status=applied",
        f"{API}/workspaces/{ws}/reports/export?kind=validation&format=csv",
        f"{API}/workspaces/{ws}/reports/export?kind=cleaning&format=csv",
        f"{API}/workspaces/{ws}/reports/export?kind=duplicates&format=xlsx",
        f"{API}/workspaces/{ws}/reports/export?kind=audit&format=xlsx&eventType=file.*",
        f"{API}/audit/export?workspaceId={ws}&format=xlsx&fileId={dirty_file['id']}",
        f"{API}/audit/export?workspaceId={ws}&format=csv",
    ):
        resp = client.get(url)
        assert resp.status_code == 200, url
        if "format=xlsx" in url:
            assert resp.content[:2] == b"PK"
        else:
            assert resp.content.startswith(b"\xef\xbb\xbf")


def test_dashboard_before_runs_and_missing_run_errors(client: TestClient, tmp_path: Path) -> None:
    ws = create_ws(client, "مساحة قبل الفحص")
    import_file(client, ws, factory.dirty_quality(tmp_path / "only_import.xlsx"))

    dash = _ok(client.get(f"{API}/workspaces/{ws}/dashboard"))
    assert dash["totalFiles"] == 1
    assert dash["latestValidationRunId"] is None
    assert dash["latestCleaningRunId"] is None
    assert dash["latestMatchingRunId"] is None
    assert dash["completionPct"] == 100.0

    # Exporting workspace reports when no runs exist yet still returns valid empty tables
    for kind in ("summary", "validation", "cleaning", "duplicates", "audit"):
        resp = client.get(f"{API}/workspaces/{ws}/reports/export", params={"kind": kind, "format": "xlsx"})
        assert resp.status_code == 200
        assert resp.content[:2] == b"PK"

    assert client.get(f"{API}/validation/runs/NOPE/export").status_code == 404
    assert client.get(f"{API}/cleaning/runs/NOPE/export").status_code == 404


def test_disjoint_per_file_runs_coexist_and_removed_files_are_excluded(
    client: TestClient, tmp_path: Path
) -> None:
    ws = create_ws(client, "مساحة متعددة الملفات")
    f1 = import_file(client, ws, factory.dirty_quality(tmp_path / "f1.xlsx"))
    f2 = import_file(client, ws, factory.matching_pair(tmp_path / "f2.xlsx"))

    v_prof = _ok(
        client.post(
            f"{API}/workspaces/{ws}/validation/profiles",
            json={
                "name": "خلايا فارغة",
                "rules": [
                    {
                        "ruleType": "empty_cell",
                        "scope": "sheet",
                        "target": {},
                        "params": {},
                        "severity": "warning",
                    }
                ],
            },
        ),
        201,
    )

    # Run 1 scoped ONLY to f1
    r1 = _ok(
        client.post(
            f"{API}/workspaces/{ws}/validation/runs",
            json={"profileId": v_prof["id"], "scope": {"fileIds": [f1["id"]], "worksheetIds": []}},
        ),
        202,
    )
    assert wait_job(client, r1["jobId"])["status"] == "succeeded"
    d1 = _ok(client.get(f"{API}/workspaces/{ws}/dashboard"))
    f1_issues = d1["openIssues"]
    assert f1_issues >= 1

    # Run 2 scoped ONLY to f2 -> f1's issues MUST still remain in dashboard!
    r2 = _ok(
        client.post(
            f"{API}/workspaces/{ws}/validation/runs",
            json={"profileId": v_prof["id"], "scope": {"fileIds": [f2["id"]], "worksheetIds": []}},
        ),
        202,
    )
    assert wait_job(client, r2["jobId"])["status"] == "succeeded"
    d2 = _ok(client.get(f"{API}/workspaces/{ws}/dashboard"))
    assert d2["openIssues"] > f1_issues
    by_file = {f["id"]: f["openIssues"] for f in d2["files"]}
    assert by_file[f1["id"]] == f1_issues
    assert by_file[f2["id"]] > 0

    # Removing f2 excludes f2's issues immediately without affecting f1
    _ok(
        client.request(
            "DELETE",
            f"{API}/files/{f2['id']}",
            json={"confirm": True},
            headers={"If-Match": revision(client, ws)},
        )
    )
    d3 = _ok(client.get(f"{API}/workspaces/{ws}/dashboard"))
    assert d3["totalFiles"] == 1
    assert d3["openIssues"] == f1_issues
