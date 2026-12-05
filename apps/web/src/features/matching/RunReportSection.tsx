import { CheckCircle2, Download, FileSpreadsheet, ListFilter, Percent, X } from 'lucide-react';
import { useId, useState } from 'react';
import { useTranslation } from 'react-i18next';

import type { MatchingRunDto } from '@/api/client';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { ProblemMessage } from '@/features/workspaces/ProblemMessage';

import { reportExportUrl, useRunReportRecords, useRunReportSummary, type ReportSideDto } from './useMatching';

const REPORT_CLASS_VARIANT: Record<string, 'default' | 'secondary' | 'destructive' | 'outline'> = {
  exact: 'default',
  high: 'default',
  medium: 'secondary',
  low: 'outline',
  conflicting: 'destructive',
  none: 'outline',
};

export function RunReportSection({ workspaceId, run }: { workspaceId: string; run: MatchingRunDto }) {
  const { t } = useTranslation();
  const base = useId();
  const [activeSide, setActiveSide] = useState<ReportSideDto | null>(null);
  const summary = useRunReportSummary(workspaceId, run.id);
  const records = useRunReportRecords(workspaceId, run.id, activeSide);

  const s = summary.data;
  const hasSummary = s !== undefined && typeof s.similarityPct === 'number' && Array.isArray(s.fields);

  const toggleSide = (side: ReportSideDto) => {
    setActiveSide((prev) => (prev === side ? null : side));
  };

  const pages = records.data?.pages ?? [];
  const firstPage = pages[0];
  const leftHeaders = firstPage?.leftHeaders ?? (hasSummary ? s.leftHeaders : []);
  const rightHeaders = firstPage?.rightHeaders ?? (hasSummary ? s.rightHeaders : []);
  const matchedRows = pages.flatMap((p) => p.matched ?? []);
  const singleRows = pages.flatMap((p) => p.records ?? []);

  if (!hasSummary && !summary.error) return null;

  return (
    <section aria-labelledby={`${base}-report-title`} className="space-y-4 rounded-lg border bg-muted/20 p-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h3 id={`${base}-report-title`} className="text-sm font-semibold">
          {t('matching.report.title')}
        </h3>
        {hasSummary && (
          <Button asChild size="sm" variant="outline">
            <a href={reportExportUrl(run.id, 'all', 'xlsx')} download={`matching-report-${run.id}.xlsx`}>
              <FileSpreadsheet aria-hidden />
              {t('matching.report.exportAll')}
            </a>
          </Button>
        )}
      </div>

      <ProblemMessage error={summary.error} />

      {hasSummary && (
        <div className={`grid gap-3 ${s.selfMatch ? 'sm:grid-cols-3' : 'sm:grid-cols-2 lg:grid-cols-4'}`}>
          {/* Card 1: Similarity % (Feature 6) */}
          <div className="flex flex-col justify-between gap-2 rounded-md border bg-background p-3.5 shadow-xs">
            <div className="space-y-1">
              <div className="flex items-center justify-between gap-2 text-xs text-muted-foreground">
                <span>
                  {t(s.selfMatch ? 'matching.report.similaritySelfCard' : 'matching.report.similarityCard')}
                </span>
                <Percent className="size-4 text-primary" aria-hidden />
              </div>
              <p dir="ltr" className="text-start text-2xl font-bold tabular-nums text-primary">
                {`${String(s.similarityPct)}%`}
              </p>
            </div>
            {s.fields.length > 0 && (
              <ul className="space-y-1 border-t pt-2 text-xs text-muted-foreground">
                {s.fields.map((f) => (
                  <li key={`${String(f.sourceCol)}-${String(f.targetCol)}`} className="truncate">
                    {t('matching.report.fieldSimilarity', {
                      header: f.sourceHeader,
                      filePct: String(f.fileSimilarity),
                      avgPct: String(f.avgSimilarity),
                    })}
                  </li>
                ))}
              </ul>
            )}
          </div>

          {/* Card 2: Matched records (Feature 1) */}
          <div
            className={`flex flex-col justify-between gap-3 rounded-md border bg-background p-3.5 shadow-xs ${
              activeSide === 'matched' ? 'ring-2 ring-primary' : ''
            }`}
          >
            <div className="space-y-1">
              <div className="flex items-center justify-between gap-2 text-xs text-muted-foreground">
                <span>{t('matching.report.matchedCard')}</span>
                <CheckCircle2 className="size-4 text-primary" aria-hidden />
              </div>
              <p dir="ltr" className="text-start text-2xl font-bold tabular-nums">
                {s.matchedPairs.toLocaleString()}
              </p>
              <p className="text-xs text-muted-foreground">
                {s.selfMatch
                  ? t('matching.report.matchedSelfSub', {
                      left: s.matchedLeft.toLocaleString(),
                      total: s.recordsLeft.toLocaleString(),
                    })
                  : t('matching.report.matchedSub', {
                      left: s.matchedLeft.toLocaleString(),
                      right: s.matchedRight.toLocaleString(),
                    })}
              </p>
            </div>
            <Button
              type="button"
              size="sm"
              variant={activeSide === 'matched' ? 'default' : 'secondary'}
              className="w-full"
              aria-pressed={activeSide === 'matched'}
              onClick={() => {
                toggleSide('matched');
              }}
            >
              <ListFilter aria-hidden />
              {t('matching.report.showMatched')}
            </Button>
          </div>

          {/* Card 3: Only in A (Feature 2) */}
          <div
            className={`flex flex-col justify-between gap-3 rounded-md border bg-background p-3.5 shadow-xs ${
              activeSide === 'left_only' ? 'ring-2 ring-primary' : ''
            }`}
          >
            <div className="space-y-1">
              <span className="text-xs text-muted-foreground">
                {t(s.selfMatch ? 'matching.report.leftOnlySelfCard' : 'matching.report.leftOnlyCard')}
              </span>
              <p dir="ltr" className="text-start text-2xl font-bold tabular-nums">
                {s.leftOnly.toLocaleString()}
              </p>
              <p className="text-xs text-muted-foreground">
                {t('matching.report.leftOnlySub', { total: s.recordsLeft.toLocaleString() })}
              </p>
            </div>
            <Button
              type="button"
              size="sm"
              variant={activeSide === 'left_only' ? 'default' : 'secondary'}
              className="w-full"
              aria-pressed={activeSide === 'left_only'}
              onClick={() => {
                toggleSide('left_only');
              }}
            >
              <ListFilter aria-hidden />
              {t('matching.report.showLeftOnly')}
            </Button>
          </div>

          {/* Card 4: Only in B (Feature 3 — cross-file runs) */}
          {!s.selfMatch && (
            <div
              className={`flex flex-col justify-between gap-3 rounded-md border bg-background p-3.5 shadow-xs ${
                activeSide === 'right_only' ? 'ring-2 ring-primary' : ''
              }`}
            >
              <div className="space-y-1">
                <span className="text-xs text-muted-foreground">{t('matching.report.rightOnlyCard')}</span>
                <p dir="ltr" className="text-start text-2xl font-bold tabular-nums">
                  {s.rightOnly.toLocaleString()}
                </p>
                <p className="text-xs text-muted-foreground">
                  {t('matching.report.rightOnlySub', { total: s.recordsRight.toLocaleString() })}
                </p>
              </div>
              <Button
                type="button"
                size="sm"
                variant={activeSide === 'right_only' ? 'default' : 'secondary'}
                className="w-full"
                aria-pressed={activeSide === 'right_only'}
                onClick={() => {
                  toggleSide('right_only');
                }}
              >
                <ListFilter aria-hidden />
                {t('matching.report.showRightOnly')}
              </Button>
            </div>
          )}
        </div>
      )}

      {/* Active report list table + Excel/CSV export */}
      {activeSide !== null && (
        <div className="space-y-3 rounded-md border bg-background p-3.5">
          <div className="flex flex-wrap items-center justify-between gap-2 border-b pb-2.5">
            <h4 className="text-sm font-semibold">
              {t(
                activeSide === 'matched'
                  ? 'matching.report.matchedCard'
                  : activeSide === 'left_only'
                    ? 'matching.report.leftOnlyCard'
                    : 'matching.report.rightOnlyCard',
              )}
            </h4>
            <div className="flex flex-wrap items-center gap-2">
              <Button asChild size="sm" variant="outline">
                <a
                  href={reportExportUrl(run.id, activeSide, 'xlsx')}
                  download={`matching-${activeSide}-${run.id}.xlsx`}
                >
                  <Download aria-hidden />
                  {t('matching.report.exportExcel')}
                </a>
              </Button>
              <Button asChild size="sm" variant="outline">
                <a
                  href={reportExportUrl(run.id, activeSide, 'csv')}
                  download={`matching-${activeSide}-${run.id}.csv`}
                >
                  <Download aria-hidden />
                  {t('matching.report.exportCsv')}
                </a>
              </Button>
              <Button
                type="button"
                size="sm"
                variant="ghost"
                onClick={() => {
                  setActiveSide(null);
                }}
              >
                <X aria-hidden />
                {t('matching.report.hideList')}
              </Button>
            </div>
          </div>

          <ProblemMessage error={records.error} />
          {records.isPending && <p role="status">{t('workspaces.loading')}</p>}

          {activeSide === 'matched' && !records.isPending && (
            <>
              {matchedRows.length === 0 ? (
                <p className="text-sm text-muted-foreground">{t('matching.report.emptyList')}</p>
              ) : (
                <div className="overflow-x-auto">
                  <table className="w-full text-sm">
                    <caption className="sr-only">{t('matching.report.matchedCard')}</caption>
                    <thead>
                      <tr className="border-b">
                        <th scope="col" className="py-2 pe-3 text-start font-medium">
                          {t('matching.report.col.rowA')}
                        </th>
                        <th scope="col" className="py-2 pe-3 text-start font-medium">
                          {t('matching.report.col.rowB')}
                        </th>
                        <th scope="col" className="py-2 pe-3 text-start font-medium">
                          {t('matching.report.col.score')}
                        </th>
                        <th scope="col" className="py-2 pe-3 text-start font-medium">
                          {t('matching.report.col.class')}
                        </th>
                        {leftHeaders.map((h, idx) => (
                          <th
                            key={`la-${String(idx)}`}
                            scope="col"
                            className="py-2 pe-3 text-start font-medium"
                          >
                            {t('matching.report.col.prefixA', { header: h })}
                          </th>
                        ))}
                        {rightHeaders.map((h, idx) => (
                          <th
                            key={`rb-${String(idx)}`}
                            scope="col"
                            className="py-2 pe-3 text-start font-medium"
                          >
                            {t('matching.report.col.prefixB', { header: h })}
                          </th>
                        ))}
                      </tr>
                    </thead>
                    <tbody>
                      {matchedRows.map((m) => (
                        <tr key={`${m.leftUid}-${m.rightUid}`} className="border-b">
                          <td dir="ltr" className="py-2 pe-3 text-start tabular-nums">
                            {m.leftRow}
                          </td>
                          <td dir="ltr" className="py-2 pe-3 text-start tabular-nums">
                            {m.rightRow}
                          </td>
                          <td dir="ltr" className="py-2 pe-3 text-start font-medium tabular-nums">
                            {`${String(m.score)}%`}
                          </td>
                          <td className="py-2 pe-3">
                            <Badge variant={REPORT_CLASS_VARIANT[m.classification] ?? 'outline'}>
                              {t(`matching.class.${m.classification}`)}
                            </Badge>
                          </td>
                          {m.leftValues.map((val, idx) => (
                            <td key={`lv-${String(idx)}`} className="py-2 pe-3">
                              <bdi dir="auto">{val || '—'}</bdi>
                            </td>
                          ))}
                          {m.rightValues.map((val, idx) => (
                            <td key={`rv-${String(idx)}`} className="py-2 pe-3">
                              <bdi dir="auto">{val || '—'}</bdi>
                            </td>
                          ))}
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </>
          )}

          {activeSide !== 'matched' && !records.isPending && (
            <>
              {singleRows.length === 0 ? (
                <p className="text-sm text-muted-foreground">{t('matching.report.emptyList')}</p>
              ) : (
                <div className="overflow-x-auto">
                  <table className="w-full text-sm">
                    <caption className="sr-only">
                      {t(
                        activeSide === 'left_only'
                          ? 'matching.report.leftOnlyCard'
                          : 'matching.report.rightOnlyCard',
                      )}
                    </caption>
                    <thead>
                      <tr className="border-b">
                        <th scope="col" className="py-2 pe-3 text-start font-medium">
                          {t('matching.report.col.row')}
                        </th>
                        {(activeSide === 'left_only' ? leftHeaders : rightHeaders).map((h, idx) => (
                          <th
                            key={`h-${String(idx)}`}
                            scope="col"
                            className="py-2 pe-3 text-start font-medium"
                          >
                            {h}
                          </th>
                        ))}
                      </tr>
                    </thead>
                    <tbody>
                      {singleRows.map((r) => (
                        <tr key={r.uid} className="border-b">
                          <td dir="ltr" className="py-2 pe-3 text-start tabular-nums">
                            {r.row}
                          </td>
                          {r.values.map((val, idx) => (
                            <td key={`v-${String(idx)}`} className="py-2 pe-3">
                              <bdi dir="auto">{val || '—'}</bdi>
                            </td>
                          ))}
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </>
          )}

          {records.hasNextPage && (
            <Button
              type="button"
              size="sm"
              variant="outline"
              disabled={records.isFetchingNextPage}
              onClick={() => {
                void records.fetchNextPage();
              }}
            >
              {t('quality.loadMore')}
            </Button>
          )}
        </div>
      )}
    </section>
  );
}
