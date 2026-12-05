import { useQuery } from '@tanstack/react-query';

import { getWorkspaceDashboard, type WorkspaceDashboardDto } from '@/api/client';
import { auditQuery, type AuditFilters } from '@/features/audit/useAudit';

export type ReportKind = 'summary' | 'validation' | 'cleaning' | 'duplicates' | 'audit';
export type ReportFormat = 'xlsx' | 'csv';

export function useWorkspaceDashboard(workspaceId: string | null) {
  return useQuery({
    queryKey: ['dashboard', workspaceId],
    enabled: Boolean(workspaceId),
    // Dashboard KPIs must reflect edits/runs immediately when returning to the page;
    // the global 10s staleTime would otherwise serve stale numbers.
    staleTime: 0,
    refetchOnMount: 'always',
    queryFn: async ({ signal }): Promise<WorkspaceDashboardDto> =>
      (
        await getWorkspaceDashboard({
          path: { workspace_id: workspaceId ?? '' },
          signal,
          throwOnError: true,
        })
      ).data,
  });
}

function buildQuery(params: Record<string, string | undefined | null>): string {
  const sp = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) {
    if (v !== undefined && v !== null && v !== '') sp.set(k, v);
  }
  const qs = sp.toString();
  return qs ? `?${qs}` : '';
}

export function workspaceReportUrl(
  workspaceId: string,
  kind: ReportKind,
  format: ReportFormat,
): string {
  return `/api/v1/workspaces/${encodeURIComponent(workspaceId)}/reports/export${buildQuery({ kind, format })}`;
}

export function validationRunExportUrl(
  runId: string,
  format: ReportFormat,
  filters?: {
    severity?: string;
    status?: string;
    ruleId?: string;
    worksheetId?: string;
  },
): string {
  return `/api/v1/validation/runs/${encodeURIComponent(runId)}/export${buildQuery({
    format,
    severity: filters?.severity,
    status: filters?.status,
    ruleId: filters?.ruleId,
    worksheetId: filters?.worksheetId,
  })}`;
}

export function cleaningRunExportUrl(
  runId: string,
  format: ReportFormat,
  filters?: {
    status?: string;
    ruleType?: string;
    fileId?: string;
    worksheetId?: string;
  },
): string {
  return `/api/v1/cleaning/runs/${encodeURIComponent(runId)}/export${buildQuery({
    format,
    status: filters?.status,
    ruleType: filters?.ruleType,
    fileId: filters?.fileId,
    worksheetId: filters?.worksheetId,
  })}`;
}

export function auditReportExportUrl(
  workspaceId: string,
  format: ReportFormat,
  filters?: AuditFilters,
): string {
  const q = filters ? auditQuery(filters) : {};
  return `/api/v1/audit/export${buildQuery({
    workspaceId,
    format,
    ...q,
  })}`;
}
