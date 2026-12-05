import {
  AlertOctagon,
  CheckCircle2,
  Copy,
  Download,
  FileSpreadsheet,
  FolderOpen,
  GitCompareArrows,
  Grid2x2Check,
  Layers,
  LoaderCircle,
  RefreshCw,
  ScrollText,
  Sparkles,
  SpellCheck,
  Table2,
  TriangleAlert,
  UserCheck,
  type LucideIcon,
} from 'lucide-react';
import { useTranslation } from 'react-i18next';

import type { WorkspaceDashboardDto } from '@/api/client';
import type { Page } from '@/components/layout/AppShell';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { useActiveWorkspace } from '@/features/files/activeWorkspace';
import { ProblemMessage } from '@/features/workspaces/ProblemMessage';
import { cn } from '@/lib/utils';

import { useWorkspaceDashboard, workspaceReportUrl, type ReportKind } from './useDashboard';

interface KpiCardProps {
  title: string;
  value: string;
  subtitle: string;
  icon: LucideIcon;
  tone?: 'primary' | 'danger' | 'warning' | 'success';
  actionLabel: string;
  onClick: () => void;
}

const TONE_CLASSES: Record<NonNullable<KpiCardProps['tone']>, { bar: string; icon: string }> = {
  primary: { bar: 'border-s-4 border-s-primary', icon: 'bg-primary/12 text-primary' },
  danger: { bar: 'border-s-4 border-s-destructive', icon: 'bg-destructive/15 text-destructive' },
  warning: { bar: 'border-s-4 border-s-warning', icon: 'bg-warning/15 text-warning' },
  success: { bar: 'border-s-4 border-s-success', icon: 'bg-success/15 text-success' },
};

function KpiCard({
  title,
  value,
  subtitle,
  icon: Icon,
  tone = 'primary',
  onClick,
}: Omit<KpiCardProps, 'actionLabel'> & { actionLabel?: string }) {
  const style = TONE_CLASSES[tone];
  return (
    <button
      type="button"
      onClick={onClick}
      className={cn(
        'group flex flex-col justify-between gap-3 rounded-xl border border-border bg-card p-4 text-start shadow-xs transition-all hover:border-primary/60 hover:bg-accent/30 focus-visible:outline-none focus-visible:ring-[3px] focus-visible:ring-ring',
        style.bar,
      )}
    >
      <div className="flex w-full items-start justify-between gap-2">
        <span className="text-xs font-semibold text-muted-foreground">{title}</span>
        <span className={cn('flex size-8 shrink-0 items-center justify-center rounded-lg', style.icon)}>
          <Icon className="size-4" aria-hidden />
        </span>
      </div>
      <div className="space-y-1">
        <p dir="ltr" className="text-start text-2xl font-bold tabular-nums text-foreground">
          {value}
        </p>
        <p className="text-xs text-muted-foreground">{subtitle}</p>
      </div>
    </button>
  );
}

const REPORT_CARDS: readonly {
  kind: ReportKind;
  icon: LucideIcon;
}[] = [
  { kind: 'summary', icon: Layers },
  { kind: 'validation', icon: SpellCheck },
  { kind: 'cleaning', icon: Sparkles },
  { kind: 'duplicates', icon: GitCompareArrows },
  { kind: 'audit', icon: ScrollText },
];

function fileStatusVariant(status: string): 'default' | 'secondary' | 'destructive' | 'outline' {
  if (status === 'failed') return 'destructive';
  if (status === 'has_issues') return 'secondary';
  if (status === 'new' || status === 'analyzing') return 'outline';
  return 'default';
}

function DashboardBody({
  data,
  isFetching,
  onRefresh,
  onNavigate,
  onOpenEditor,
}: {
  data: WorkspaceDashboardDto;
  isFetching: boolean;
  onRefresh: () => void;
  onNavigate: (page: Page) => void;
  onOpenEditor: (fileId: string) => void;
}) {
  const { t, i18n } = useTranslation();
  const fmt = (n: number) => new Intl.NumberFormat(i18n.language).format(n);
  const pct = Math.max(0, Math.min(100, data.completionPct));

  return (
    <div className="space-y-6">
      {/* Executive Progress Banner */}
      <Card>
        <CardHeader className="border-b border-border pb-5">
          <div className="flex flex-wrap items-start justify-between gap-4">
            <div className="space-y-1">
              <CardTitle>
                <h1 className="text-xl font-bold">{t('dashboard.title')}</h1>
              </CardTitle>
              <CardDescription>
                {t('dashboard.subtitle', { workspace: data.workspaceName })}
              </CardDescription>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <Button
                type="button"
                size="sm"
                variant="outline"
                disabled={isFetching}
                onClick={onRefresh}
              >
                <RefreshCw className={cn('size-4', isFetching && 'animate-spin')} aria-hidden />
                {t('dashboard.refresh')}
              </Button>
              <Button asChild size="sm">
                <a
                  href={workspaceReportUrl(data.workspaceId, 'summary', 'xlsx')}
                  download={`workspace-summary-${data.workspaceId}.xlsx`}
                >
                  <FileSpreadsheet aria-hidden />
                  {t('dashboard.exportExecutive')}
                </a>
              </Button>
            </div>
          </div>
        </CardHeader>
        <CardContent className="space-y-4 pt-1">
          <div className="space-y-2">
            <div className="flex flex-wrap items-center justify-between gap-2 text-sm">
              <span className="font-semibold">{t('dashboard.completion')}</span>
              <span dir="ltr" className="text-lg font-bold tabular-nums text-primary">
                {`${String(pct)}%`}
              </span>
            </div>
            <div
              role="progressbar"
              aria-label={t('dashboard.completion')}
              aria-valuemin={0}
              aria-valuemax={100}
              aria-valuenow={pct}
              className="h-3 w-full overflow-hidden rounded-full border border-border bg-muted"
            >
              <div
                className="h-full rounded-full bg-primary transition-all duration-300"
                style={{ width: `${String(pct)}%` }}
              />
            </div>
          </div>

          <div className="grid gap-3 pt-1 sm:grid-cols-2 lg:grid-cols-4">
            <div className="rounded-lg border border-border bg-muted/50 px-3.5 py-2.5">
              <p className="text-xs text-muted-foreground">{t('dashboard.summary.remainingIssues')}</p>
              <p dir="ltr" className="text-start text-lg font-bold tabular-nums">
                {fmt(data.remainingIssues)}
              </p>
            </div>
            <div className="rounded-lg border border-border bg-muted/50 px-3.5 py-2.5">
              <p className="text-xs text-muted-foreground">{t('dashboard.summary.approvedChanges')}</p>
              <p dir="ltr" className="text-start text-lg font-bold tabular-nums text-success">
                {fmt(data.approvedChanges)}
              </p>
            </div>
            <div className="rounded-lg border border-border bg-muted/50 px-3.5 py-2.5">
              <p className="text-xs text-muted-foreground">{t('dashboard.summary.executedOps')}</p>
              <p dir="ltr" className="text-start text-lg font-bold tabular-nums">
                {fmt(data.executedOperations)}
              </p>
            </div>
            <div className="rounded-lg border border-border bg-muted/50 px-3.5 py-2.5">
              <p className="text-xs text-muted-foreground">{t('dashboard.summary.completedExports')}</p>
              <p dir="ltr" className="text-start text-lg font-bold tabular-nums">
                {fmt(data.completedExports)}
              </p>
            </div>
          </div>
        </CardContent>
      </Card>

      {/* 12 Core KPI Cards (SRS FR-13 / Prompt M13) */}
      <section aria-label={t('dashboard.kpisLabel')} className="grid gap-3.5 sm:grid-cols-2 lg:grid-cols-4">
        <KpiCard
          title={t('dashboard.kpi.files')}
          value={fmt(data.totalFiles)}
          subtitle={t('dashboard.kpi.filesSub', { sheets: fmt(data.totalWorksheets) })}
          icon={FileSpreadsheet}
          tone="primary"
          actionLabel={t('nav.files')}
          onClick={() => {
            onNavigate('files');
          }}
        />
        <KpiCard
          title={t('dashboard.kpi.worksheets')}
          value={fmt(data.totalWorksheets)}
          subtitle={t('dashboard.kpi.worksheetsSub', { cols: fmt(data.totalColumns) })}
          icon={Layers}
          tone="primary"
          actionLabel={t('nav.files')}
          onClick={() => {
            onNavigate('files');
          }}
        />
        <KpiCard
          title={t('dashboard.kpi.records')}
          value={fmt(data.totalRecords)}
          subtitle={t('dashboard.kpi.recordsSub')}
          icon={Table2}
          tone="primary"
          actionLabel={t('nav.files')}
          onClick={() => {
            onNavigate('files');
          }}
        />
        <KpiCard
          title={t('dashboard.kpi.scannedCells')}
          value={fmt(data.totalScannedCells)}
          subtitle={t('dashboard.kpi.scannedCellsSub')}
          icon={Grid2x2Check}
          tone="success"
          actionLabel={t('nav.validation')}
          onClick={() => {
            onNavigate('validation');
          }}
        />

        <KpiCard
          title={t('dashboard.kpi.criticalErrors')}
          value={fmt(data.criticalErrors)}
          subtitle={t('dashboard.kpi.criticalErrorsSub', { resolved: fmt(data.resolvedIssues) })}
          icon={AlertOctagon}
          tone={data.criticalErrors > 0 ? 'danger' : 'success'}
          actionLabel={t('nav.validation')}
          onClick={() => {
            onNavigate('validation');
          }}
        />
        <KpiCard
          title={t('dashboard.kpi.warnings')}
          value={fmt(data.warnings)}
          subtitle={t('dashboard.kpi.warningsSub', { info: fmt(data.infos) })}
          icon={TriangleAlert}
          tone={data.warnings > 0 ? 'warning' : 'success'}
          actionLabel={t('nav.validation')}
          onClick={() => {
            onNavigate('validation');
          }}
        />
        <KpiCard
          title={t('dashboard.kpi.missingValues')}
          value={fmt(data.missingValues)}
          subtitle={t('dashboard.kpi.missingValuesSub', { invalid: fmt(data.invalidValues) })}
          icon={SpellCheck}
          tone={data.missingValues > 0 ? 'warning' : 'primary'}
          actionLabel={t('nav.validation')}
          onClick={() => {
            onNavigate('validation');
          }}
        />
        <KpiCard
          title={t('dashboard.kpi.incompleteNames')}
          value={fmt(data.incompleteNames)}
          subtitle={t('dashboard.kpi.incompleteNamesSub')}
          icon={UserCheck}
          tone={data.incompleteNames > 0 ? 'warning' : 'success'}
          actionLabel={t('nav.validation')}
          onClick={() => {
            onNavigate('validation');
          }}
        />

        <KpiCard
          title={t('dashboard.kpi.cleaningPending')}
          value={fmt(data.pendingProposals)}
          subtitle={t('dashboard.kpi.cleaningPendingSub', { applied: fmt(data.appliedProposals) })}
          icon={Sparkles}
          tone={data.pendingProposals > 0 ? 'warning' : 'success'}
          actionLabel={t('nav.cleaning')}
          onClick={() => {
            onNavigate('cleaning');
          }}
        />
        <KpiCard
          title={t('dashboard.kpi.duplicates')}
          value={fmt(data.potentialDuplicates)}
          subtitle={t('dashboard.kpi.duplicatesSub')}
          icon={Copy}
          tone={data.potentialDuplicates > 0 ? 'warning' : 'primary'}
          actionLabel={t('nav.matching')}
          onClick={() => {
            onNavigate('matching');
          }}
        />
        <KpiCard
          title={t('dashboard.kpi.matches')}
          value={fmt(data.exactMatches + data.similarityMatches)}
          subtitle={t('dashboard.kpi.matchesSub', {
            exact: fmt(data.exactMatches),
            similar: fmt(data.similarityMatches),
          })}
          icon={CheckCircle2}
          tone="success"
          actionLabel={t('nav.matching')}
          onClick={() => {
            onNavigate('matching');
          }}
        />
        <KpiCard
          title={t('dashboard.kpi.conflicts')}
          value={fmt(data.unresolvedConflicts)}
          subtitle={t('dashboard.kpi.conflictsSub', { decided: fmt(data.decidedMatchGroups) })}
          icon={GitCompareArrows}
          tone={data.unresolvedConflicts > 0 ? 'danger' : 'success'}
          actionLabel={t('nav.matching')}
          onClick={() => {
            onNavigate('matching');
          }}
        />
      </section>

      {/* Exportable Reports Center */}
      <Card>
        <CardHeader>
          <CardTitle>
            <h2 className="text-base font-bold">{t('dashboard.reports.title')}</h2>
          </CardTitle>
          <CardDescription>{t('dashboard.reports.description')}</CardDescription>
        </CardHeader>
        <CardContent>
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
            {REPORT_CARDS.map(({ kind, icon: ReportIcon }) => (
              <div
                key={kind}
                className="flex flex-col justify-between gap-3 rounded-xl border border-border bg-muted/35 p-4"
              >
                <div className="space-y-1.5">
                  <div className="flex items-center gap-2">
                    <ReportIcon className="size-4 text-primary" aria-hidden />
                    <h3 className="text-sm font-semibold">{t(`dashboard.reports.kinds.${kind}.title`)}</h3>
                  </div>
                  <p className="text-xs leading-relaxed text-muted-foreground">
                    {t(`dashboard.reports.kinds.${kind}.hint`)}
                  </p>
                </div>
                <div className="flex flex-wrap gap-2 pt-1">
                  <Button asChild size="sm" variant="outline">
                    <a
                      href={workspaceReportUrl(data.workspaceId, kind, 'xlsx')}
                      download={`${kind}-report-${data.workspaceId}.xlsx`}
                    >
                      <FileSpreadsheet aria-hidden />
                      {t('dashboard.reports.excel')}
                    </a>
                  </Button>
                  <Button asChild size="sm" variant="ghost">
                    <a
                      href={workspaceReportUrl(data.workspaceId, kind, 'csv')}
                      download={`${kind}-report-${data.workspaceId}.csv`}
                    >
                      <Download aria-hidden />
                      {t('dashboard.reports.csv')}
                    </a>
                  </Button>
                </div>
              </div>
            ))}
          </div>
        </CardContent>
      </Card>

      {/* Imported Workbooks Health Table */}
      <Card>
        <CardHeader>
          <div className="flex flex-wrap items-center justify-between gap-2">
            <CardTitle>
              <h2 className="text-base font-bold">{t('dashboard.filesTable.title')}</h2>
            </CardTitle>
            <Button
              type="button"
              size="sm"
              variant="outline"
              onClick={() => {
                onNavigate('files');
              }}
            >
              <FolderOpen aria-hidden />
              {t('dashboard.filesTable.manage')}
            </Button>
          </div>
        </CardHeader>
        <CardContent>
          {data.files.length === 0 ? (
            <p className="text-sm text-muted-foreground">{t('dashboard.filesTable.empty')}</p>
          ) : (
            <div className="overflow-x-auto rounded-lg border border-border">
              <table className="w-full text-sm">
                <caption className="sr-only">{t('dashboard.filesTable.title')}</caption>
                <thead>
                  <tr className="border-b border-border">
                    <th className="p-2.5 text-start font-semibold">{t('dashboard.filesTable.col.name')}</th>
                    <th className="p-2.5 text-start font-semibold">{t('dashboard.filesTable.col.status')}</th>
                    <th className="p-2.5 text-start font-semibold">{t('dashboard.filesTable.col.sheets')}</th>
                    <th className="p-2.5 text-start font-semibold">{t('dashboard.filesTable.col.records')}</th>
                    <th className="p-2.5 text-start font-semibold">{t('dashboard.filesTable.col.issues')}</th>
                    <th className="p-2.5 text-start font-semibold">
                      {t('dashboard.filesTable.col.proposals')}
                    </th>
                    <th className="p-2.5 text-end font-semibold">{t('dashboard.filesTable.col.actions')}</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border">
                  {data.files.map((f) => (
                    <tr key={f.id}>
                      <td className="p-2.5 font-medium">
                        <bdi>{f.displayName}</bdi>{' '}
                        <span className="ms-1 text-xs text-muted-foreground uppercase">
                          ({f.format} · v{f.versionNo})
                        </span>
                      </td>
                      <td className="p-2.5">
                        <Badge variant={fileStatusVariant(f.status)}>{t(`files.status.${f.status}`)}</Badge>
                      </td>
                      <td className="p-2.5 tabular-nums">{fmt(f.worksheetCount)}</td>
                      <td className="p-2.5 tabular-nums">{fmt(f.recordCount)}</td>
                      <td className="p-2.5 tabular-nums">
                        {f.openIssues > 0 ? (
                          <Badge variant="destructive">{fmt(f.openIssues)}</Badge>
                        ) : (
                          <span className="text-muted-foreground">0</span>
                        )}
                      </td>
                      <td className="p-2.5 tabular-nums">
                        {f.pendingProposals > 0 ? (
                          <Badge variant="secondary">{fmt(f.pendingProposals)}</Badge>
                        ) : (
                          <span className="text-muted-foreground">0</span>
                        )}
                      </td>
                      <td className="p-2.5 text-end">
                        <Button
                          type="button"
                          size="sm"
                          variant="outline"
                          disabled={
                            !['analyzed', 'has_issues', 'processed'].includes(f.status) ||
                            f.compatibility === 'blocked'
                          }
                          onClick={() => {
                            onOpenEditor(f.id);
                          }}
                        >
                          <Table2 aria-hidden />
                          {f.format === 'xls' ? t('files.list.view') : t('files.list.edit')}
                        </Button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </CardContent>
      </Card>
    </div>
  );
}

export function DashboardPage({
  onNavigate,
  onOpenEditor,
}: {
  onNavigate: (page: Page) => void;
  onOpenEditor: (fileId: string) => void;
}) {
  const { t } = useTranslation();
  const workspace = useActiveWorkspace((s) => s.workspace);
  const query = useWorkspaceDashboard(workspace?.id ?? null);

  if (!workspace) {
    return (
      <Card>
        <CardHeader>
          <CardTitle>
            <h1 className="text-lg font-bold">{t('dashboard.title')}</h1>
          </CardTitle>
          <CardDescription>{t('dashboard.noWorkspaceHint')}</CardDescription>
        </CardHeader>
        <CardContent>
          <Button
            type="button"
            onClick={() => {
              onNavigate('workspaces');
            }}
          >
            <FolderOpen aria-hidden />
            {t('dashboard.goToWorkspaces')}
          </Button>
        </CardContent>
      </Card>
    );
  }

  if (query.isPending) {
    return (
      <Card>
        <CardContent className="flex items-center gap-2.5 py-8 text-muted-foreground">
          <LoaderCircle className="size-5 animate-spin" aria-hidden />
          <span role="status">{t('workspaces.loading')}</span>
        </CardContent>
      </Card>
    );
  }

  if (query.isError) {
    return (
      <Card>
        <CardHeader>
          <CardTitle>
            <h1>{t('dashboard.title')}</h1>
          </CardTitle>
        </CardHeader>
        <CardContent className="space-y-3">
          <ProblemMessage error={query.error} />
          <Button
            type="button"
            variant="outline"
            onClick={() => {
              void query.refetch();
            }}
          >
            {t('system.retry')}
          </Button>
        </CardContent>
      </Card>
    );
  }

  return (
    <DashboardBody
      data={query.data}
      isFetching={query.isFetching}
      onRefresh={() => {
        void query.refetch();
      }}
      onNavigate={onNavigate}
      onOpenEditor={onOpenEditor}
    />
  );
}
