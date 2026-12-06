"""Matching over HTTP (FR-06; API_CONTRACTS.md §9; TEST K determinism, TEST L no operations)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from tests.fixtures import factory
from tests.support import API, create_ws, import_file, revision, wait_job, worksheets

# left: A id, B name, C birth, D phone — right: A name, B id, C phone, D birth
ID = {"sourceCol": 1, "targetCol": 2, "comparator": "identifier", "role": "primary", "weight": 3}
NAME = {"sourceCol": 2, "targetCol": 1, "comparator": "token_sort", "role": "primary", "weight": 2}
BIRTH = {"sourceCol": 3, "targetCol": 4, "comparator": "date_equal", "weight": 1}
PHONE = {"sourceCol": 4, "targetCol": 3, "comparator": "identifier", "weight": 1}


@pytest.fixture
def pair(client: TestClient, tmp_path: Path) -> dict[str, Any]:
    ws = create_ws(client)
    f = import_file(client, ws, factory.matching_pair(tmp_path / "match.xlsx"))
    sheets = worksheets(client, f["id"])
    return {"ws": ws, "file": f, "left": sheets[0]["id"], "right": sheets[1]["id"]}


def _ok(r: Any, code: int = 200) -> Any:
    assert r.status_code == code, r.text
    return r.json()


def _profile(client: TestClient, p: dict[str, Any], **over: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "name": "طلاب مقابل السجل",
        "sourceWorksheetId": p["left"],
        "targetWorksheetId": p["right"],
        "rules": [{**ID, "conflictPolicy": "conflict_if_different"}, NAME, BIRTH, PHONE],
        **over,
    }
    data: dict[str, Any] = _ok(client.post(f"{API}/workspaces/{p['ws']}/matching/profiles", json=body), 201)
    return data


def _run(client: TestClient, ws: str, profile_id: str) -> dict[str, Any]:
    acc = _ok(client.post(f"{API}/workspaces/{ws}/matching/runs", json={"profileId": profile_id}), 202)
    job = wait_job(client, acc["jobId"])
    assert job["status"] == "succeeded", job
    run: dict[str, Any] = _ok(client.get(f"{API}/matching/runs/{acc['runId']}"))
    assert run["status"] == "completed"
    return run


def _groups(client: TestClient, run_id: str, **params: Any) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    cursor = None
    while True:
        q = {**params, "limit": 2, **({"cursor": cursor} if cursor else {})}
        page = _ok(client.get(f"{API}/matching/runs/{run_id}/groups", params=q))
        items += page["items"]
        cursor = page["nextCursor"]
        if cursor is None:
            return items


def _candidates(client: TestClient, run_id: str) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for g in _groups(client, run_id):
        out += _ok(client.get(f"{API}/matching/groups/{g['id']}"))["candidates"]
    return out


def _audit(client: TestClient, ws: str) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = _ok(client.get(f"{API}/audit", params={"workspaceId": ws, "limit": 500}))[
        "items"
    ]
    return items


# ------------------------------------------------------------------ main flow
def test_match_two_sheets_finds_the_known_pairs(client: TestClient, pair: dict[str, Any]) -> None:
    prof = _profile(client, pair)
    assert prof["purpose"] == "match" and len(prof["rules"]) == 4 and prof["version"] == 1
    run = _run(client, pair["ws"], prof["id"])
    st = run["stats"]
    assert st["recordsLeft"] == 9 and st["recordsRight"] == 10
    assert st["comparisons"] < st["possiblePairs"] == 90  # blocking reduced the work
    cands = _candidates(client, run["id"])
    by_pair = {(c["left"]["row"], c["right"]["row"]): c for c in cands}
    matched = {k for k, c in by_pair.items() if c["classification"] in ("exact", "high", "medium")}
    assert matched == factory.MATCH_TRUTH
    assert by_pair[(2, 2)]["classification"] == "exact"
    assert by_pair[(4, 4)]["classification"] == "exact"  # alef/hamza normalised away
    # same name, different national ID -> conflicting, never a match
    assert by_pair[(6, 6)]["classification"] == "conflicting"
    assert "CONFLICT:1" in by_pair[(6, 6)]["flags"]
    # every candidate explains every field
    for c in cands:
        assert len(c["reasons"]) == 4
        assert all("reasonKey" in r for r in c["reasons"])
    # missing phone on both sides is skipped, not counted as equal
    phone = by_pair[(7, 7)]["reasons"][3]
    assert phone["present"] is False and by_pair[(7, 7)]["coverage"] < 1
    groups = _groups(client, run["id"])
    types = {g["groupType"] for g in groups}
    assert "one_to_many" in types
    one_many = next(g for g in groups if g["groupType"] == "one_to_many")
    detail = _ok(client.get(f"{API}/matching/groups/{one_many['id']}"))
    assert {c["right"]["row"] for c in detail["candidates"]} == {8, 9}
    assert all("AMBIGUOUS" in c["flags"] for c in detail["candidates"])
    assert len(detail["records"]) == 3 and detail["records"][0]["worksheetId"] == pair["left"]
    assert detail["candidates"][0]["left"]["sheet"] == "الطلاب"
    counts = _ok(client.get(f"{API}/matching/runs/{run['id']}/counts"))
    assert sum(counts["byClassification"].values()) == len(groups)
    # filters
    exact = _groups(client, run["id"], classification="exact")
    assert exact and all(g["classification"] == "exact" for g in exact)


def test_run_is_deterministic_and_changes_nothing(client: TestClient, pair: dict[str, Any]) -> None:
    """TEST K (same input -> same output) and TEST L (no operations, no revision change)."""
    prof = _profile(client, pair)
    rev = revision(client, pair["ws"])
    history = _ok(client.get(f"{API}/workspaces/{pair['ws']}/history"))
    first = _run(client, pair["ws"], prof["id"])
    second = _run(client, pair["ws"], prof["id"])

    def shape(run_id: str) -> list[tuple[Any, ...]]:
        return [
            (
                c["left"]["row"],
                c["right"]["row"],
                c["score"],
                c["coverage"],
                c["classification"],
                tuple(c["flags"]),
                tuple(r["reasonKey"] for r in c["reasons"]),
            )
            for c in _candidates(client, run_id)
        ]

    assert shape(first["id"]) == shape(second["id"])
    assert first["stats"]["comparisons"] == second["stats"]["comparisons"]
    assert _ok(client.get(f"{API}/matching/runs/{first['id']}"))["status"] == "superseded"
    # decisions are labels only
    g = _groups(client, second["id"])[0]
    cand = _ok(client.get(f"{API}/matching/groups/{g['id']}"))["candidates"][0]
    body = {"action": "confirm_pair", "candidateId": cand["id"], "reason": "نفس الشخص"}
    d = _ok(client.post(f"{API}/matching/groups/{g['id']}/decision", json=body))
    assert d["candidates"][0]["status"] == "confirmed"
    d = _ok(client.post(f"{API}/matching/groups/{g['id']}/decision", json={"action": "ignore"}))
    assert d["group"]["status"] == "ignored"
    assert _groups(client, second["id"], status="ignored")[0]["id"] == g["id"]
    d = _ok(client.post(f"{API}/matching/groups/{g['id']}/decision", json={"action": "reopen"}))
    assert d["group"]["status"] == "open"
    assert revision(client, pair["ws"]) == rev
    assert _ok(client.get(f"{API}/workspaces/{pair['ws']}/history")) == history
    events = {e["eventType"] for e in _audit(client, pair["ws"])}
    assert {"matching.run_started", "matching.run_finished", "matching.candidate_decided"} <= events
    assert "matching.group_decided" in events
    # old run is read-only for decisions
    old_g = _groups(client, first["id"])[0]
    r = client.post(f"{API}/matching/groups/{old_g['id']}/decision", json={"action": "ignore"})
    assert r.status_code == 409 and r.json()["code"] == "RUN_NOT_READY"


def test_pair_decision_needs_a_candidate_of_the_group(client: TestClient, pair: dict[str, Any]) -> None:
    prof = _profile(client, pair)
    run = _run(client, pair["ws"], prof["id"])
    g1, g2 = _groups(client, run["id"])[:2]
    r = client.post(f"{API}/matching/groups/{g1['id']}/decision", json={"action": "reject_pair"})
    assert r.status_code == 422
    other = _ok(client.get(f"{API}/matching/groups/{g2['id']}"))["candidates"][0]["id"]
    r = client.post(
        f"{API}/matching/groups/{g1['id']}/decision", json={"action": "reject_pair", "candidateId": other}
    )
    assert r.status_code == 404


def test_without_the_id_a_different_person_looks_exact(client: TestClient, pair: dict[str, Any]) -> None:
    """Why the UI warns that similarity is not identity: L6 and R6 share name, birth date and phone
    but have different national IDs. Without the ID field they score as an exact match; with it
    (conflict_if_different) they are Conflicting. The profile decides, the engine cannot know."""
    prof = _profile(client, pair, rules=[NAME, BIRTH, PHONE])
    run = _run(client, pair["ws"], prof["id"])
    by_pair = {(c["left"]["row"], c["right"]["row"]): c for c in _candidates(client, run["id"])}
    assert by_pair[(6, 6)]["classification"] == "exact"


def test_required_field_missing_downgrades(client: TestClient, pair: dict[str, Any]) -> None:
    prof = _profile(client, pair, rules=[ID, NAME, {**PHONE, "required": True}])
    run = _run(client, pair["ws"], prof["id"])
    by_pair = {(c["left"]["row"], c["right"]["row"]): c for c in _candidates(client, run["id"])}
    c = by_pair[(7, 7)]  # phone missing on both sides
    assert c["classification"] == "low" and "INSUFFICIENT_EVIDENCE" in c["flags"]


def test_self_match_finds_internal_duplicates(client: TestClient, pair: dict[str, Any]) -> None:
    rules = [
        {"sourceCol": 2, "targetCol": 2, "comparator": "token_sort", "role": "primary", "weight": 2},
        {"sourceCol": 4, "targetCol": 4, "comparator": "identifier", "weight": 1},
    ]
    body = {"name": "تكرار السجل", "sourceWorksheetId": pair["right"], "rules": rules}
    prof = _ok(client.post(f"{API}/workspaces/{pair['ws']}/matching/profiles", json=body), 201)
    assert prof["purpose"] == "duplicates" and prof["targetWorksheetId"] is None
    run = _run(client, pair["ws"], prof["id"])
    assert run["stats"]["possiblePairs"] == 45
    groups = _groups(client, run["id"])
    clusters = [g for g in groups if g["groupType"] == "duplicate_cluster"]
    rows = set()
    for g in clusters:
        for c in _ok(client.get(f"{API}/matching/groups/{g['id']}"))["candidates"]:
            assert c["left"]["row"] < c["right"]["row"]  # each unordered pair once, never (r, r)
            rows.add((c["left"]["row"], c["right"]["row"]))
    assert (8, 9) in rows


# ------------------------------------------------------------------ profiles
def test_profile_crud_and_validation(client: TestClient, pair: dict[str, Any]) -> None:
    ws = pair["ws"]
    prof = _profile(client, pair)
    r = client.post(
        f"{API}/workspaces/{ws}/matching/profiles",
        json={
            "name": prof["name"],
            "sourceWorksheetId": pair["left"],
            "targetWorksheetId": pair["right"],
            "rules": [NAME],
        },
    )
    assert r.status_code == 409 and r.json()["code"] == "PROFILE_NAME_TAKEN"
    bad = [
        {"rules": [{**NAME, "role": "excluded"}]},  # nothing compared
        {"rules": [NAME, NAME]},  # same column twice
        {"thresholds": {"high": 50, "medium": 75, "low": 60}},
        {"blocking": {"keys": [{"sourceCol": 3, "method": "exact"}]}, "rules": [NAME]},  # not compared
        {"targetWorksheetId": None, "rules": [ID]},  # self match must compare a column with itself
    ]
    for i, over in enumerate(bad):
        body = {"name": f"x{i}", "sourceWorksheetId": pair["left"], "targetWorksheetId": pair["right"]}
        body.update({"rules": [NAME], **over})
        r = client.post(f"{API}/workspaces/{ws}/matching/profiles", json=body)
        assert r.status_code == 422, (over, r.text)
    put = {**prof, "name": "معدل", "rules": [NAME, BIRTH], "version": prof["version"]}
    upd = _ok(client.put(f"{API}/matching/profiles/{prof['id']}", json=put))
    assert upd["version"] == 2 and len(upd["rules"]) == 2 and upd["name"] == "معدل"
    r = client.put(f"{API}/matching/profiles/{prof['id']}", json=put)  # stale version
    assert r.status_code == 412 and r.headers["ETag"] == '"2"'
    items = _ok(client.get(f"{API}/workspaces/{ws}/matching/profiles"))["items"]
    assert [p["id"] for p in items] == [prof["id"]]
    _run(client, ws, prof["id"])
    d = _ok(client.delete(f"{API}/matching/profiles/{prof['id']}"))
    assert d == {"deleted": False, "archived": True}  # it has runs: archived, name freed
    assert _ok(client.get(f"{API}/workspaces/{ws}/matching/profiles"))["items"] == []
    assert client.get(f"{API}/matching/profiles/{prof['id']}").status_code == 404
    _profile(client, pair, name="معدل")
    runs = _ok(client.get(f"{API}/workspaces/{ws}/matching/runs"))["items"]
    assert len(runs) == 1 and runs[0]["profileName"] == "معدل"


def test_column_suggestions_are_explained(client: TestClient, pair: dict[str, Any]) -> None:
    body = {"sourceWorksheetId": pair["left"], "targetWorksheetId": pair["right"]}
    items = _ok(client.post(f"{API}/workspaces/{pair['ws']}/matching/column-suggestions", json=body))["items"]
    got = {(s["sourceCol"], s["targetCol"]) for s in items}
    assert {(1, 2), (2, 1), (3, 4), (4, 3)} <= got
    for s in items:
        assert s["reasons"], s
    by_src = {s["sourceCol"]: s for s in items}
    assert (by_src[1]["comparator"], by_src[1]["role"], by_src[1]["conflictPolicy"]) == (
        "identifier",
        "primary",
        "conflict_if_different",
    )
    assert (by_src[2]["comparator"], by_src[2]["role"]) == ("token_sort", "primary")
    assert by_src[3]["comparator"] == "date_equal"
    assert (by_src[4]["comparator"], by_src[4]["conflictPolicy"]) == (
        "identifier",
        "none",
    )  # phones are shared
    # nothing was saved
    assert _ok(client.get(f"{API}/workspaces/{pair['ws']}/matching/profiles"))["items"] == []
    # Phase 8.1: one sheet (duplicates) suggests the columns that identify a record
    r = client.post(
        f"{API}/workspaces/{pair['ws']}/matching/column-suggestions",
        json={"sourceWorksheetId": pair["left"], "targetWorksheetId": pair["left"]},
    )
    own = _ok(r)["items"]
    assert own and all(s["sourceCol"] == s["targetCol"] for s in own)
    assert {s["reasons"][0]["key"] for s in own} == {"identifies_record"}


def test_unknown_ids_are_404(client: TestClient, pair: dict[str, Any]) -> None:
    for path in ("matching/profiles/x", "matching/runs/x", "matching/runs/x/groups", "matching/groups/x"):
        assert client.get(f"{API}/{path}").status_code == 404, path
    r = client.post(f"{API}/workspaces/{pair['ws']}/matching/runs", json={"profileId": "nope"})
    assert r.status_code == 404


def test_run_report_summary_records_and_exports(
    client: TestClient, pair: dict[str, Any], tmp_path: Path
) -> None:
    from io import BytesIO

    import openpyxl

    prof = _profile(client, pair)
    run = _run(client, pair["ws"], prof["id"])
    rid = run["id"]

    report = _ok(client.get(f"{API}/matching/runs/{rid}/report"))
    assert report["selfMatch"] is False
    assert report["recordsLeft"] == 9 and report["recordsRight"] == 10
    assert report["matchedPairs"] > 0
    assert report["leftOnly"] == 9 - report["matchedLeft"]
    assert report["rightOnly"] == 10 - report["matchedRight"]
    assert 0 < report["similarityPct"] <= 100
    assert len(report["fields"]) == 4

    m_page = _ok(client.get(f"{API}/matching/runs/{rid}/report/records", params={"side": "matched"}))
    assert len(m_page["matched"]) == report["matchedPairs"]
    assert m_page["totalCount"] == report["matchedPairs"]
    assert len(m_page["matchedLeftIndices"]) == 4
    m_only_page = _ok(
        client.get(
            f"{API}/matching/runs/{rid}/report/records",
            params={"side": "matched", "columns": "matched"},
        )
    )
    assert len(m_only_page["leftHeaders"]) == 4
    a_page = _ok(client.get(f"{API}/matching/runs/{rid}/report/records", params={"side": "left_only"}))
    assert len(a_page["records"]) == report["leftOnly"]
    b_page = _ok(client.get(f"{API}/matching/runs/{rid}/report/records", params={"side": "right_only"}))
    assert len(b_page["records"]) == report["rightOnly"]

    xlsx_res = client.get(
        f"{API}/matching/runs/{rid}/report/export", params={"side": "all", "format": "xlsx"}
    )
    assert xlsx_res.status_code == 200
    src_wb = openpyxl.load_workbook(factory.matching_pair(tmp_path / "src_copy.xlsx"))
    src_left, src_right = src_wb.worksheets[0], src_wb.worksheets[1]
    wb = openpyxl.load_workbook(BytesIO(xlsx_res.content))
    assert wb.sheetnames == ["متطابقة - A", "متطابقة - B", "في A فقط", "في B فقط"]
    # Only the original columns are exported: no row/score/classification metadata columns
    left_headers = [c.value for c in src_left[1]]
    right_headers = [c.value for c in src_right[1]]
    for name, headers in (
        ("متطابقة - A", left_headers),
        ("في A فقط", left_headers),
        ("متطابقة - B", right_headers),
        ("في B فقط", right_headers),
    ):
        got = [c.value for c in wb[name][1]]
        assert got == headers, (name, got)
        for meta in ("صف A", "صف B", "نسبة التطابق %", "التصنيف"):
            assert meta not in got
    assert wb["متطابقة - A"].max_row == report["matchedLeft"] + 1
    assert wb["متطابقة - B"].max_row == report["matchedRight"] + 1
    assert wb["في A فقط"].max_row == report["leftOnly"] + 1
    assert wb["في B فقط"].max_row == report["rightOnly"] + 1
    # Same formatting as the uploaded file: header font/fill and RTL view carried over
    out_hdr, src_hdr = wb["متطابقة - A"]["A1"], src_left["A1"]
    assert bool(out_hdr.font.b) == bool(src_hdr.font.b)
    assert out_hdr.fill.fgColor.rgb == src_hdr.fill.fgColor.rgb
    assert bool(wb["متطابقة - A"].sheet_view.rightToLeft) == bool(src_left.sheet_view.rightToLeft)

    csv_res = client.get(
        f"{API}/matching/runs/{rid}/report/export", params={"side": "left_only", "format": "csv"}
    )
    assert csv_res.status_code == 200
    text = csv_res.content.decode("utf-8")
    assert text.startswith("\ufeff")
    lines = [ln for ln in text.lstrip("\ufeff").splitlines() if ln.strip()]
    assert len(lines) == report["leftOnly"] + 1
    assert "صف A" not in lines[0]


def test_length_comparator_filters_exact_character_count(client: TestClient, tmp_path: Path) -> None:
    ws = create_ws(client)
    f1 = tmp_path / "a.csv"
    f2 = tmp_path / "b.csv"
    f1.write_text("code,name\n1234,أحمد\n12345,سالم\n99,خالد\n", encoding="utf-8")
    f2.write_text("code,name\n5678,أحمد\n54321,نور\n", encoding="utf-8")
    left_id = worksheets(client, import_file(client, ws, f1)["id"])[0]["id"]
    right_id = worksheets(client, import_file(client, ws, f2)["id"])[0]["id"]

    prof4 = _ok(
        client.post(
            f"{API}/workspaces/{ws}/matching/profiles",
            json={
                "name": "طول 4",
                "sourceWorksheetId": left_id,
                "targetWorksheetId": right_id,
                "rules": [
                    {
                        "sourceCol": 1,
                        "targetCol": 1,
                        "comparator": "length",
                        "lengthTarget": 4,
                        "role": "primary",
                        "weight": 1,
                    }
                ],
            },
        ),
        201,
    )
    assert prof4["rules"][0]["lengthTarget"] == 4
    run4 = _run(client, ws, prof4["id"])
    rep4 = _ok(client.get(f"{API}/matching/runs/{run4['id']}/report"))
    assert rep4["matchedPairs"] == 1  # only "1234" <-> "5678" have length == 4

    prof9 = _ok(
        client.post(
            f"{API}/workspaces/{ws}/matching/profiles",
            json={
                "name": "طول 9",
                "sourceWorksheetId": left_id,
                "targetWorksheetId": right_id,
                "rules": [
                    {
                        "sourceCol": 1,
                        "targetCol": 1,
                        "comparator": "length",
                        "lengthTarget": 9,
                        "role": "primary",
                        "weight": 1,
                    }
                ],
            },
        ),
        201,
    )
    run9 = _run(client, ws, prof9["id"])
    rep9 = _ok(client.get(f"{API}/matching/runs/{run9['id']}/report"))
    assert rep9["matchedPairs"] == 0


def test_prefix_comparator_matches_first_n_characters_and_supports_report_search(
    client: TestClient, tmp_path: Path
) -> None:
    ws = create_ws(client)
    f1 = tmp_path / "names_a.csv"
    f2 = tmp_path / "names_b.csv"
    f1.write_text(
        "\n".join(
            [
                "name,dept",
                "أحمد محمد علي,المالية",
                "سالم ناصر,الموارد",
                "فهد سعيد,المشتريات",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    f2.write_text(
        "\n".join(
            [
                "name,city",
                "احمد محمد حسن,الرياض",
                "خالد عمر,جدة",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    left_id = worksheets(client, import_file(client, ws, f1)["id"])[0]["id"]
    right_id = worksheets(client, import_file(client, ws, f2)["id"])[0]["id"]

    # Prefix comparator requires lengthTarget
    bad = client.post(
        f"{API}/workspaces/{ws}/matching/profiles",
        json={
            "name": "بادئة ناقصة",
            "sourceWorksheetId": left_id,
            "targetWorksheetId": right_id,
            "rules": [{"sourceCol": 1, "targetCol": 1, "comparator": "prefix", "role": "primary"}],
        },
    )
    assert bad.status_code == 422

    prof = _ok(
        client.post(
            f"{API}/workspaces/{ws}/matching/profiles",
            json={
                "name": "أول 8 أحرف",
                "sourceWorksheetId": left_id,
                "targetWorksheetId": right_id,
                "rules": [
                    {
                        "sourceCol": 1,
                        "targetCol": 1,
                        "comparator": "prefix",
                        "lengthTarget": 8,
                        "role": "primary",
                        "weight": 1,
                    }
                ],
            },
        ),
        201,
    )
    run = _run(client, ws, prof["id"])
    rep = _ok(client.get(f"{API}/matching/runs/{run['id']}/report"))
    assert rep["matchedPairs"] == 1
    assert rep["leftOnly"] == 2
    assert rep["rightOnly"] == 1
    assert rep["sourceFileName"] == "names_a.csv"
    assert rep["targetFileName"] == "names_b.csv"

    # Full columns returned by default (includes dept & city) and search filters server-side
    matched = _ok(
        client.get(
            f"{API}/matching/runs/{run['id']}/report/records",
            params={"side": "matched", "columns": "all"},
        )
    )
    assert matched["leftHeaders"] == ["name", "dept"]
    assert matched["rightHeaders"] == ["name", "city"]
    assert matched["matchedLeftIndices"] == [0]
    assert matched["matched"][0]["leftValues"] == ["أحمد محمد علي", "المالية"]
    assert matched["matched"][0]["rightValues"] == ["احمد محمد حسن", "الرياض"]

    filtered_left = _ok(
        client.get(
            f"{API}/matching/runs/{run['id']}/report/records",
            params={"side": "left_only", "q": "المشتريات"},
        )
    )
    assert filtered_left["totalCount"] == 1
    assert filtered_left["records"][0]["values"] == ["فهد سعيد", "المشتريات"]

    # Decisions must preserve `fields` so MergeDialog always displays comparable columns afterwards
    groups = _ok(client.get(f"{API}/matching/runs/{run['id']}/groups"))
    gid = groups["items"][0]["id"]
    before = _ok(client.get(f"{API}/matching/groups/{gid}"))
    assert len(before["fields"]) >= 1
    after = _ok(
        client.post(
            f"{API}/matching/groups/{gid}/decision",
            json={"action": "choose_primary", "recordUid": before["records"][0]["recordUid"]},
        )
    )
    assert after["fields"] == before["fields"]
