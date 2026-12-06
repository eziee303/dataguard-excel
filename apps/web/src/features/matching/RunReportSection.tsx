import {
  CheckCircle2,
  Columns3,
  Crosshair,
  Download,
  FileDiff,
  FileSpreadsheet,
  ListFilter,
  Percent,
  Search,
  X,
} from 'lucide-react';
import { useId, useState } from 'react';
import { useTranslation } from 'react-i18next';

import type { MatchingRunDto } from '@/api/client';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { NativeSelect } from '@/components/ui/native-select';
import type { OpenCell } from '@/features/quality/common';
import { ProblemMessage } from '@/features/workspaces/ProblemMessage';
import { cn } from '@/lib/utils';

import {
  reportExportUrl,
  useRunReportRecords,
  useRunReportSummary,
  type ReportColumnsDto,
  type ReportSideDto,
} from './useMatching';

const REPORT_CLASS_VARIANT: Record<string, 'default' | 'secondary' | 'destructive' | 'outline'> = {
  exact: 'default',
  high: 'default',
  medium: 'secondary',
  low: 'outline',
  conflicting: 'destructive',
  none: 'outline',
};

const MATCH_CLASSES = ['exact', 'high', 'medium', 'low', 'conflicting'] as const;

export function RunReportSection({
  workspaceId,
  run,
  onOpen,
}: {
  workspaceId: string;
  run: MatchingRunDto;
  onOpen?: OpenCell;
}) {
  const { t } = useTranslation();
  const base = useId();
  const [activeSide, setActiveSide] = useState<ReportSideDto | null>(null);
  const [columnsMode, setColumnsMode] = useState<ReportColumnsDto>('all');
  const [searchText, setSearchText] = useState('');
  const [classFilter, setClassFilter] = useState<(typeof MATCH_CLASSES)[number] | ''>('');

  const summary = useRunReportSummary(workspaceId, run.id);
  const records = useRunReportRecords(workspaceId, run.id, activeSide, {
    columns: columnsMode,
    q: searchText,
    classification: classFilter || undefined,
  });

  const s = summary.data;
  const hasSummary = s !== undefined && typeof s.similarityPct === 'number' && Array.isArray(s.fields);

  const toggleSide = (side: ReportSideDto) => {
    setActiveSide((prev) => (prev === side ? null : side));
    setSearchText('');
    setClassFilter('');
  };

  const pages = records.data?.pages ?? [];
  const firstPage = pages[0];
  const leftHeaders = firstPage?.leftHeaders ?? (hasSummary ? s.leftHeaders : []);
  const rightHeaders = firstPage?.rightHeaders ?? (hasSummary ? s.rightHeaders : []);
  const matchedLeftSet = new Set(firstPage?.matchedLeftIndices ?? []);
  const matchedRightSet = new Set(firstPage?.matchedRightIndices ?? []);
  const totalCount = firstPage?.totalCount ?? null;
  const matchedRows = pages.flatMap((p) => p.matched ?? []);
  const singleRows = pages.flatMap((p) => p.records ?? []);

  if (!hasSummary && !summary.error) return null;

  const clampedPct = hasSummary ? Math.max(0, Math.min(100, s.similarityPct)) : 0;
  const canOpenLeft = Boolean(onOpen && s && s.sourceFileId && s.sourceWorksheetId);
  const canOpenRight = Boolean(
    onOpen && s && (s.targetFileId ?? s.sourceFileId) && (s.targetWorksheetId ?? s.sourceWorksheetId),
  );

  const jumpLeft = (row: number) => {
    if (!onOpen || !s || !s.sourceFileId || !s.sourceWorksheetId) return;
    onOpen({ fileId: s.sourceFileId, worksheetId: s.sourceWorksheetId, ref: `A${String(row)}` });
  };
  const jumpRight = (row: number) => {
    if (!onOpen || !s) return;
    const fileId = s.targetFileId ?? s.sourceFileId;
    const worksheetId = s.targetWorksheetId ?? s.sourceWorksheetId;
    if (!fileId || !worksheetId) return;
    onOpen({ fileId, worksheetId, ref: `A${String(row)}` });
  };

  return (
    <section
      aria-labelledby={`${base}-report-title`}
      className="space-y-4 rounded-xl border border-border bg-muted/20 p-4 sm:p-5"
    >
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="space-y-1">
          <h3 id={`${base}-report-title`} className="text-base font-bold">
            {t('matching.report.title')}
          </h3>
          {hasSummary && (s.sourceFileName || s.sourceSheetName) && (
            <p className="flex flex-wrap items-center gap-1.5 text-xs text-muted-foreground">
              <Badge variant="outline" className="font-normal">
                A: <bdi>{s.sourceFileName || s.sourceSheetName}</bdi>
                {s.sourceFileName && s.sourceSheetName ? ` (${s.sourceSheetName})` : ''}
              </Badge>
              {!s.selfMatch && (s.targetFileName || s.targetSheetName) && (
                <>
                  <span aria-hidden>↔</span>
                  <Badge variant="outline" className="font-normal">
                    B: <bdi>{s.targetFileName || s.targetSheetName}</bdi>
                    {s.targetFileName && s.targetSheetName ? ` (${s.targetSheetName})` : ''}
                  </Badge>
                </>
              )}
            </p>
          )}
        </div>
        {hasSummary && (
          <Button asChild size="sm">
            <a
              href={reportExportUrl(run.id, 'all', 'xlsx', columnsMode)}
              download={`matching-report-${run.id}.xlsx`}
            >
              <FileSpreadsheet aria-hidden />
              {t('matching.report.exportAll')}
            </a>
          </Button>
        )}
      </div>

      <ProblemMessage error={summary.error} />

      {hasSummary && (
        <div className={`grid gap-3.5 ${s.selfMatch ? 'sm:grid-cols-3' : 'sm:grid-cols-2 lg:grid-cols-4'}`}>
          {/* Card 1: Similarity % KPI */}
          <div className="flex flex-col justify-between gap-3 rounded-xl border border-border border-s-4 border-s-primary bg-card p-4 shadow-xs">
            <div className="space-y-2">
              <div className="flex items-center justify-between gap-2 text-xs font-semibold text-muted-foreground">
                <span>
                  {t(s.selfMatch ? 'matching.report.similaritySelfCard' : 'matching.report.similarityCard')}
                </span>
                <span className="flex size-7 items-center justify-center rounded-lg bg-primary/12 text-primary">
                  <Percent className="size-4" aria-hidden />
                </span>
              </div>
              <p dir="ltr" className="text-start text-3xl font-bold tabular-nums text-primary">
                {`${String(s.similarityPct)}%`}
              </p>
              <div
                className="h-2 w-full overflow-hidden rounded-full bg-muted"
                role="progressbar"
                aria-label={t(
                  s.selfMatch ? 'matching.report.similaritySelfCard' : 'matching.report.similarityCard',
                )}
                aria-valuemin={0}
                aria-valuemax={100}
                aria-valuenow={clampedPct}
              >
                <div
                  className="h-full rounded-full bg-primary transition-all duration-300"
                  style={{ width: `${String(clampedPct)}%` }}
                />
              </div>
            </div>
            {s.fields.length > 0 && (
              <ul className="space-y-1 border-t border-border pt-2.5 text-xs text-muted-foreground">
                {s.fields.map((f) => (
                  <li
                    key={`${String(f.sourceCol)}-${String(f.targetCol)}`}
                    className="truncate"
                    title={f.sourceHeader}
                  >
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

          {/* Card 2: Matched records (A <-> B) */}
          <div
            className={cn(
              'flex flex-col justify-between gap-3 rounded-xl border border-border border-s-4 border-s-success bg-card p-4 shadow-xs transition-all',
              activeSide === 'matched' && 'ring-2 ring-primary',
            )}
          >
            <div className="space-y-1.5">
              <div className="flex items-center justify-between gap-2 text-xs font-semibold text-muted-foreground">
                <span>{t('matching.report.matchedCard')}</span>
                <span className="flex size-7 items-center justify-center rounded-lg bg-success/15 text-success">
                  <CheckCircle2 className="size-4" aria-hidden />
                </span>
              </div>
              <p dir="ltr" className="text-start text-3xl font-bold tabular-nums text-foreground">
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

          {/* Card 3: Only in A */}
          <div
            className={cn(
              'flex flex-col justify-between gap-3 rounded-xl border border-border border-s-4 border-s-warning bg-card p-4 shadow-xs transition-all',
              activeSide === 'left_only' && 'ring-2 ring-primary',
            )}
          >
            <div className="space-y-1.5">
              <div className="flex items-center justify-between gap-2 text-xs font-semibold text-muted-foreground">
                <span>
                  {t(s.selfMatch ? 'matching.report.leftOnlySelfCard' : 'matching.report.leftOnlyCard')}
                </span>
                <span className="flex size-7 items-center justify-center rounded-lg bg-warning/15 text-warning">
                  <FileDiff className="size-4" aria-hidden />
                </span>
              </div>
              <p dir="ltr" className="text-start text-3xl font-bold tabular-nums text-foreground">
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

          {/* Card 4: Only in B (cross-file runs) */}
          {!s.selfMatch && (
            <div
              className={cn(
                'flex flex-col justify-between gap-3 rounded-xl border border-border border-s-4 border-s-destructive bg-card p-4 shadow-xs transition-all',
                activeSide === 'right_only' && 'ring-2 ring-primary',
              )}
            >
              <div className="space-y-1.5">
                <div className="flex items-center justify-between gap-2 text-xs font-semibold text-muted-foreground">
                  <span>{t('matching.report.rightOnlyCard')}</span>
                  <span className="flex size-7 items-center justify-center rounded-lg bg-destructive/15 text-destructive">
                    <FileDiff className="size-4" aria-hidden />
                  </span>
                </div>
                <p dir="ltr" className="text-start text-3xl font-bold tabular-nums text-foreground">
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

      {/* Active Excel-Styled Sheet Panel */}
      {activeSide !== null && (
        <div className="space-y-3 rounded-xl border border-border bg-card p-4 shadow-xs">
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border pb-3">
            <div className="flex flex-wrap items-center gap-2">
              <h4 className="text-sm font-bold">
                {t(
                  activeSide === 'matched'
                    ? 'matching.report.matchedCard'
                    : activeSide === 'left_only'
                      ? 'matching.report.leftOnlyCard'
                      : 'matching.report.rightOnlyCard',
                )}
              </h4>
              {totalCount !== null && (
                <Badge variant="secondary" className="tabular-nums">
                  {t('matching.report.countBadge', { count: totalCount })}
                </Badge>
              )}
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <Button
                type="button"
                size="sm"
                variant="outline"
                onClick={() => {
                  setColumnsMode((m) => (m === 'all' ? 'matched' : 'all'));
                }}
              >
                <Columns3 aria-hidden />
                {t(columnsMode === 'all' ? 'matching.report.columnsAll' : 'matching.report.columnsMatched')}
              </Button>
              <Button asChild size="sm" variant="outline">
                <a
                  href={reportExportUrl(run.id, activeSide, 'xlsx', columnsMode)}
                  download={`matching-${activeSide}-${run.id}.xlsx`}
                >
                  <Download aria-hidden />
                  {t('matching.report.exportExcel')}
                </a>
              </Button>
              <Button asChild size="sm" variant="outline">
                <a
                  href={reportExportUrl(run.id, activeSide, 'csv', columnsMode)}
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

          {/* Sheet Filter Bar */}
          <div className="flex flex-wrap items-center gap-2">
            <div className="relative min-w-52 flex-1 sm:max-w-xs">
              <Search
                className="pointer-events-none absolute top-1/2 start-2.5 size-4 -translate-y-1/2 text-muted-foreground"
                aria-hidden
              />
              <Input
                dir="auto"
                className="h-8 ps-8 text-xs"
                aria-label={t('matching.report.searchLabel')}
                placeholder={t('matching.report.searchPlaceholder')}
                value={searchText}
                onChange={(e) => {
                  setSearchText(e.target.value);
                }}
              />
            </div>
            {activeSide === 'matched' && (
              <NativeSelect
                aria-label={t('matching.report.col.class')}
                className="h-8 w-44 text-xs"
                value={classFilter}
                onChange={(e) => {
                  setClassFilter(e.target.value as (typeof MATCH_CLASSES)[number] | '');
                }}
              >
                <option value="">{t('matching.report.allClasses')}</option>
                {MATCH_CLASSES.map((c) => (
                  <option key={c} value={c}>
                    {t(`matching.class.${c}`)}
                  </option>
                ))}
              </NativeSelect>
            )}
          </div>

          <ProblemMessage error={records.error} />
          {records.isPending && <p role="status">{t('workspaces.loading')}</p>}

          {activeSide === 'matched' && !records.isPending && (
            <>
              {matchedRows.length === 0 ? (
                <p className="rounded-lg border border-dashed py-6 text-center text-sm text-muted-foreground">
                  {t('matching.report.emptyList')}
                </p>
              ) : (
                <div className="max-h-[480px] overflow-auto rounded-lg border border-border">
                  <table className="dg-excel-table w-full text-sm">
                    <caption className="sr-only">{t('matching.report.matchedCard')}</caption>
                    <thead>
                      <tr>
                        <th scope="col" className="text-start whitespace-nowrap">
                          {t('matching.report.col.rowA')}
                        </th>
                        <th scope="col" className="text-start whitespace-nowrap">
                          {t('matching.report.col.rowB')}
                        </th>
                        <th scope="col" className="text-start whitespace-nowrap">
                          {t('matching.report.col.score')}
                        </th>
                        <th scope="col" className="text-start whitespace-nowrap">
                          {t('matching.report.col.class')}
                        </th>
                        {leftHeaders.map((h, idx) => (
                          <th
                            key={`la-${String(idx)}`}
                            scope="col"
                            className={cn(
                              'text-start whitespace-nowrap',
                              matchedLeftSet.has(idx) && 'dg-excel-col-highlight',
                            )}
                          >
                            {t('matching.report.col.prefixA', { header: h })}
                          </th>
                        ))}
                        {rightHeaders.map((h, idx) => (
                          <th
                            key={`rb-${String(idx)}`}
                            scope="col"
                            className={cn(
                              'text-start whitespace-nowrap',
                              matchedRightSet.has(idx) && 'dg-excel-col-highlight',
                            )}
                          >
                            {t('matching.report.col.prefixB', { header: h })}
                          </th>
                        ))}
                      </tr>
                    </thead>
                    <tbody>
                      {matchedRows.map((m) => (
                        <tr key={`${m.leftUid}-${m.rightUid}`}>
                          <td dir="ltr" className="dg-excel-row-idx text-start tabular-nums">
                            {canOpenLeft ? (
                              <button
                                type="button"
                                className="inline-flex items-center gap-1 font-medium text-primary hover:underline"
                                title={t('matching.report.openRow', { row: m.leftRow })}
                                onClick={() => {
                                  jumpLeft(m.leftRow);
                                }}
                              >
                                <Crosshair className="size-3" aria-hidden />
                                {m.leftRow}
                              </button>
                            ) : (
                              m.leftRow
                            )}
                          </td>
                          <td dir="ltr" className="dg-excel-row-idx text-start tabular-nums">
                            {canOpenRight ? (
                              <button
                                type="button"
                                className="inline-flex items-center gap-1 font-medium text-primary hover:underline"
                                title={t('matching.report.openRow', { row: m.rightRow })}
                                onClick={() => {
                                  jumpRight(m.rightRow);
                                }}
                              >
                                <Crosshair className="size-3" aria-hidden />
                                {m.rightRow}
                              </button>
                            ) : (
                              m.rightRow
                            )}
                          </td>
                          <td dir="ltr" className="text-start font-semibold tabular-nums">
                            {`${String(m.score)}%`}
                          </td>
                          <td>
                            <Badge variant={REPORT_CLASS_VARIANT[m.classification] ?? 'outline'}>
                              {t(`matching.class.${m.classification}`)}
                            </Badge>
                          </td>
                          {m.leftValues.map((val, idx) => (
                            <td
                              key={`lv-${String(idx)}`}
                              className={cn(matchedLeftSet.has(idx) && 'dg-excel-cell-highlight font-medium')}
                            >
                              <bdi dir="auto">{val || '—'}</bdi>
                            </td>
                          ))}
                          {m.rightValues.map((val, idx) => (
                            <td
                              key={`rv-${String(idx)}`}
                              className={cn(
                                matchedRightSet.has(idx) && 'dg-excel-cell-highlight font-medium',
                              )}
                            >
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
                <p className="rounded-lg border border-dashed py-6 text-center text-sm text-muted-foreground">
                  {t('matching.report.emptyList')}
                </p>
              ) : (
                <div className="max-h-[480px] overflow-auto rounded-lg border border-border">
                  <table className="dg-excel-table w-full text-sm">
                    <caption className="sr-only">
                      {t(
                        activeSide === 'left_only'
                          ? 'matching.report.leftOnlyCard'
                          : 'matching.report.rightOnlyCard',
                      )}
                    </caption>
                    <thead>
                      <tr>
                        <th scope="col" className="text-start whitespace-nowrap">
                          {t('matching.report.col.row')}
                        </th>
                        {(activeSide === 'left_only' ? leftHeaders : rightHeaders).map((h, idx) => {
                          const highlighted =
                            activeSide === 'left_only' ? matchedLeftSet.has(idx) : matchedRightSet.has(idx);
                          return (
                            <th
                              key={`h-${String(idx)}`}
                              scope="col"
                              className={cn(
                                'text-start whitespace-nowrap',
                                highlighted && 'dg-excel-col-highlight',
                              )}
                            >
                              {h}
                            </th>
                          );
                        })}
                      </tr>
                    </thead>
                    <tbody>
                      {singleRows.map((r) => {
                        const canOpen = activeSide === 'left_only' ? canOpenLeft : canOpenRight;
                        return (
                          <tr key={r.uid}>
                            <td dir="ltr" className="dg-excel-row-idx text-start tabular-nums">
                              {canOpen ? (
                                <button
                                  type="button"
                                  className="inline-flex items-center gap-1 font-medium text-primary hover:underline"
                                  title={t('matching.report.openRow', { row: r.row })}
                                  onClick={() => {
                                    if (activeSide === 'left_only') jumpLeft(r.row);
                                    else jumpRight(r.row);
                                  }}
                                >
                                  <Crosshair className="size-3" aria-hidden />
                                  {r.row}
                                </button>
                              ) : (
                                r.row
                              )}
                            </td>
                            {r.values.map((val, idx) => {
                              const highlighted =
                                activeSide === 'left_only'
                                  ? matchedLeftSet.has(idx)
                                  : matchedRightSet.has(idx);
                              return (
                                <td
                                  key={`v-${String(idx)}`}
                                  className={cn(highlighted && 'dg-excel-cell-highlight font-medium')}
                                >
                                  <bdi dir="auto">{val || '—'}</bdi>
                                </td>
                              );
                            })}
                          </tr>
                        );
                      })}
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
