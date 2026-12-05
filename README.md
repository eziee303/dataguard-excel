# DataGuard Excel

Offline-first platform for Excel data quality, Arabic cleaning & normalization, cross-sheet matching,
duplicate detection, cell-by-cell reconciliation, and surgical format-preserving export.
Arabic-first (RTL) UI with full English (LTR) support. Original workbooks are never modified; all edits
go to audited working copies with full Undo/Redo and tamper-evident audit logging.

**V1 Desktop & Offline runtime**: runs **100% offline** on Windows as a standalone desktop program.
Shipped as a Windows Installer (`DataGuardExcel-Setup-0.1.0-win-x64.exe` — creates a Desktop icon and
Start Menu shortcut without needing Admin rights) as well as a portable folder zip. Clicking the Desktop
icon starts `DataGuardExcel.exe` silently (`console=False`, loopback `127.0.0.1` only) and opens a
dedicated, chromeless desktop application window immediately; closing the window stops the local server.

> **Status: V1 Release Candidate (`0.1.0` — Phases 0–10 complete).**
> All CI gates, architecture boundaries, 595 backend tests (`89.78%` coverage), 69 frontend Vitest tests
> (`79.43%` coverage), offline bundle smoke checks, and Playwright + `axe-core` E2E checks pass.
> Remaining manual release-host verification: Windows + Microsoft Excel 365 visual check (`EV-01..05`
> and 15 real Excel workbooks; see `docs/reports/EXCEL_PRESERVATION_VERIFICATION.md §6`).
>
> **Release docs:**
> - Arabic User Guide: [`docs/USER_GUIDE_AR.md`](docs/USER_GUIDE_AR.md)
> - Operations & Runbook: [`docs/RUNBOOK.md`](docs/RUNBOOK.md)
> - Known Limitations: [`docs/KNOWN_LIMITATIONS.md`](docs/KNOWN_LIMITATIONS.md)
> - Third-Party Notices: [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md)
> - Full QA & Release Report: [`docs/reports/PHASE10_REPORT.md`](docs/reports/PHASE10_REPORT.md)

## Layout

| Path | Contents |
|---|---|
| `backend/` | FastAPI (Python 3.13), layered: `api → application → domain`, `infrastructure` behind interfaces |
| `apps/web/` | React 19 + Vite 8 + TypeScript 6 + Tailwind 4 + shadcn/ui (RTL) + i18next (`ar` default, `en`) |
| `shared/contracts/openapi.json` | API contract exported from the backend; the TS client is generated from it |
| `packaging/` | PyInstaller `onedir` spec, launcher entry, brand icons, `README.txt`, license notice header |
| `scripts/` | dev runners, OpenAPI export, offline dist check, license gate, perf, E2E (`windows/` for PowerShell) |
| `docs/` | SRS, architecture, database, API contracts, Excel preservation, testing, user guide, runbook, reports |
| `data/` | runtime data in dev mode (git-ignored except `.gitkeep`) |

## Requirements

Python 3.13 · Node 24 LTS (`.nvmrc`) · uv 0.13.x. Reference target machine: Windows 10/11 (x64) with Excel 365.

## Setup

```bash
# backend (hash-verified lock)
cd backend && uv venv --python 3.13 .venv
VIRTUAL_ENV=.venv uv pip install --require-hashes -r requirements-dev.lock
VIRTUAL_ENV=.venv uv pip install --no-deps -e . && cd ..
# frontend
npm ci
```

Windows: `scripts\windows\setup.ps1`, then `scripts\windows\dev.ps1`.

## Run

| Mode | Command | URL |
|---|---|---|
| Development | `scripts/dev.sh` (backend + Vite with `/api` proxy) | `http://127.0.0.1:5173` |
| Local web (built UI served by the backend) | `npm run build && backend/.venv/bin/python -m app` (`--no-browser` prints the one-time link; `--port N` fixes the port) | printed link |
| Packaged Windows Desktop App | `DataGuardExcel-Setup-0.1.0-win-x64.exe` → Desktop shortcut `DataGuard Excel` | opens standalone desktop window immediately |

The backend only ever binds `127.0.0.1`. Interactive API docs (Swagger/ReDoc) are disabled because
they load assets from a CDN; the contract is at `/api/v1/openapi.json`.

## Quality gates (same as CI, `.github/workflows/ci.yml`)

```bash
cd backend && .venv/bin/ruff check app tests ../scripts \
  && .venv/bin/ruff format --check app tests ../scripts \
  && .venv/bin/mypy --config-file pyproject.toml \
  && .venv/bin/lint-imports --no-cache \
  && .venv/bin/python -m pytest --cov=app && cd ..
backend/.venv/bin/python scripts/export_openapi.py --check
npm run contracts:gen && git diff --exit-code apps/web/src/api/generated
npm run format:check -w apps/web
npm run lint && npm run typecheck && npm run test && npm run build
backend/.venv/bin/python scripts/check_offline_dist.py apps/web/dist
backend/.venv/bin/python scripts/check_licenses.py
```

## Package (`.github/workflows/package.yml`)

```powershell
# Windows (PowerShell 5.1 or 7): release\DataGuardExcel\ + release\DataGuardExcel-<ver>-win-x64.zip
scripts\windows\setup.ps1                 # once: backend\.venv + npm ci
scripts\windows\build_package.ps1         # npm build, PyInstaller onedir, docs/notices, Defender scan, zip
scripts\windows\smoke_package.ps1         # elevated: offline (firewall), Arabic path, single instance, stop
```

```bash
# Linux (validates the same spec in CI; Windows zip is the user deliverable)
scripts/build_package.sh /tmp/release
unshare -rn sh -c 'ip link set lo up; backend/.venv/bin/python scripts/package_smoke.py \
  --package /tmp/release/DataGuardExcel --fixtures ~/.cache/e2e-fx --work /tmp/smoke'
DG_BIN=/tmp/release/DataGuardExcel/DataGuardExcel scripts/e2e/run.sh phase10
```

User data lives in `%LOCALAPPDATA%\DataGuardExcel\data` (never in the program folder).

Changing an API schema: edit the backend → `backend/.venv/bin/python scripts/export_openapi.py` → `npm run contracts:gen`.
