import {
  Check,
  CheckCircle2,
  Copy,
  Crosshair,
  EyeOff,
  Merge,
  RotateCcw,
  Star,
  TriangleAlert,
  X,
} from 'lucide-react';
import { useId, useState } from 'react';
import { useTranslation } from 'react-i18next';

import type { CandidateDto, MatchGroupDto, MatchingProfileDto, MatchingRunDto, SideDto } from '@/api/client';
import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Dialog, DialogContent, DialogDescription, DialogTitle } from '@/components/ui/dialog';
import { useWorksheetDetail } from '@/features/files/useFiles';
import { cellText, columnLetter } from '@/features/inspector/cellText';
import { CountsBar, type OpenCell } from '@/features/quality/common';
import { ProblemMessage } from '@/features/workspaces/ProblemMessage';
import { cn } from '@/lib/utils';

import { MergeDialog } from './MergeDialog';
import { RunReportSection } from './RunReportSection';
import { useDecideGroup, useGroupCounts, useGroupDetail, useGroups, type GroupFilters } from './useMatching';

const CLASSES = ['exact', 'high', 'medium', 'low', 'conflicting'] as const;
const GROUP_TYPES = ['pair', 'one_to_many', 'many_to_one', 'many_to_many', 'duplicate_cluster'] as const;
const STATUSES = ['open', 'kept_both', 'resolved', 'ignored'] as const;
type Variant = 'default' | 'secondary' | 'destructive' | 'outline';
export const CLASS_VARIANT: Record<string, Variant> = {
  exact: 'default',
  high: 'default',
  medium: 'secondary',
  low: 'outline',
  conflicting: 'destructive',
  none: 'outline',
};

const pct = (v: number) => `${String(Math.round(v * 100))}%`;
const num = (v: unknown) => (typeof v === 'number' ? v.toLocaleString() : '—');

/** Similarity is evidence, not identity (FR-06): shown above every result. */
export function SimilarityWarning() {
  const { t } = useTranslation();
  return (
    <Alert>
      <TriangleAlert aria-hidden />
      <AlertTitle>{t('matching.warning.title')}</AlertTitle>
      <AlertDescription>
        <p>{t('matching.warning.body')}</p>
      </AlertDescription>
    </Alert>
  );
}

export function BlockingStats({ run }: { run: MatchingRunDto }) {
  const { t } = useTranslation();
  const s = run.stats;
  const oversized = Array.isArray(s.oversized) ? (s.oversized as Record<string, unknown>[]) : [];
  const labels = Array.isArray(s.keyLabels) ? (s.keyLabels as string[]) : [];
  const rows: [string, string][] = [
    ['records', `${num(s.recordsLeft)}${run.targetWorksheetId ? ` × ${num(s.recordsRight)}` : ''}`],
    ['possible', num(s.possiblePairs)],
    ['comparisons', num(s.comparisons)],
    ['reduction', typeof s.reductionPct === 'number' ? `${String(s.reductionPct)}%` : '—'],
    ['blocks', num(s.blocks)],
    ['largest', num(s.largestBlock)],
    ['withoutKey', num(s.recordsWithoutKey)],
    ['candidates', num(s.candidates)],
    ['groups', num(s.groups)],
  ];
  return (
    <section className="space-y-2" aria-label={t('matching.stats.title')}>
      <h3 className="text-sm font-semibold">{t('matching.stats.title')}</h3>
      <p className="text-sm text-muted-foreground">
        {s.fullComparison === true
          ? t('matching.stats.full')
          : t(s.defaultBlocking === true ? 'matching.stats.keysAuto' : 'matching.stats.keys', {
              keys: labels.join('، '),
            })}
      </p>
      <dl className="grid grid-cols-2 gap-x-6 gap-y-1 text-sm sm:grid-cols-3">
        {rows.map(([k, v]) => (
          <div key={k} className="flex justify-between gap-2 border-b py-1">
            <dt className="text-muted-foreground">{t(`matching.stats.${k}`)}</dt>
            <dd dir="ltr" className="font-medium tabular-nums">
              {v}
            </dd>
          </div>
        ))}
      </dl>
      {typeof s.oversizedBlocks === 'number' && s.oversizedBlocks > 0 && (
        <Alert variant="destructive">
          <TriangleAlert aria-hidden />
          <AlertTitle>{t('matching.stats.oversized', { count: s.oversizedBlocks })}</AlertTitle>
          <AlertDescription>
            <p>{t('matching.stats.oversizedHint')}</p>
            <ul className="mt-1 list-disc ps-5">
              {oversized.map((o) => (
                <li key={`${String(o.key)}:${String(o.value)}`}>
                  {t('matching.stats.oversizedItem', {
                    key: String(o.key),
                    value: String(o.value),
                    size: num(o.size),
                    handled: t(`matching.stats.handled.${String(o.handled)}`),
                  })}
                </li>
              ))}
            </ul>
          </AlertDescription>
        </Alert>
      )}
      {s.truncated === true && (
        <p className="text-sm text-destructive">
          {t('matching.stats.truncated', { stored: num(s.storedCandidates), total: num(s.candidates) })}
        </p>
      )}
    </section>
  );
}

// ------------------------------------------------------------------ group detail
function SideButton({ side, onOpen }: { side: SideDto; onOpen: OpenCell }) {
  const { t } = useTranslation();
  const label = t('matching.rowRef', { sheet: side.sheet, row: String(side.row) });
  return (
    <Button
      size="sm"
      variant="link"
      className="h-auto p-0"
      aria-label={t('quality.goToCell', { location: label })}
      onClick={() => {
        onOpen({ fileId: side.fileId, worksheetId: side.worksheetId, ref: side.ref });
      }}
    >
      <Crosshair aria-hidden />
      <bdi>{label}</bdi>
    </Button>
  );
}

function CandidateCard({
  c,
  profile,
  onOpen,
  onDecide,
  busy,
}: {
  c: CandidateDto;
  profile: MatchingProfileDto | undefined;
  onOpen: OpenCell;
  onDecide: (action: 'confirm_pair' | 'reject_pair' | 'reset_pair', candidateId: string) => void;
  busy: boolean;
}) {
  const { t } = useTranslation();
  const left = useWorksheetDetail(c.left.worksheetId);
  const right = useWorksheetDetail(c.right.worksheetId);
  const header = (cols: typeof left.data, col: number) => {
    const h = cols?.columns.find((x) => x.index === col);
    return h ? (h.header ? `${h.letter} · ${h.header}` : h.letter) : String(col);
  };
  return (
    <article
      className={cn(
        'space-y-3 rounded-xl border bg-card p-4 shadow-2xs transition-colors',
        c.status === 'confirmed'
          ? 'border-success/50 bg-success/[0.03]'
          : c.status === 'rejected'
            ? 'border-destructive/40 bg-destructive/[0.03]'
            : 'border-border',
      )}
      aria-label={t('matching.group.candidate')}
    >
      {/* Candidate Header Bar */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border pb-2.5 text-sm">
        <div className="flex flex-wrap items-center gap-2">
          <SideButton side={c.left} onOpen={onOpen} />
          <span aria-hidden className="text-muted-foreground">
            ↔
          </span>
          <SideButton side={c.right} onOpen={onOpen} />
        </div>
        <div className="flex flex-wrap items-center gap-1.5">
          <Badge variant={CLASS_VARIANT[c.classification]} className="tabular-nums">
            {`${c.score.toFixed(0)}% · ${t(`matching.class.${c.classification}`)}`}
          </Badge>
          <Badge variant="outline" className="text-xs font-normal">
            {t(`matching.duplicateKind.${c.duplicateKind}`)}
          </Badge>
          {c.status !== 'candidate' && (
            <Badge variant={c.status === 'confirmed' ? 'default' : 'destructive'}>
              {t(`matching.candidateStatus.${c.status}`)}
            </Badge>
          )}
        </div>
      </div>

      {c.flags.length > 0 && (
        <ul className="flex flex-wrap gap-1.5">
          {c.flags.map((f) => {
            const [code, col] = f.split(':');
            return (
              <li key={f}>
                <Badge variant={code === 'CONFLICT' ? 'destructive' : 'outline'}>
                  {t(`matching.flag.${code ?? f}`, { col: col ? header(left.data, Number(col)) : '' })}
                </Badge>
              </li>
            );
          })}
        </ul>
      )}

      {/* Clean 4-Column Comparison Table */}
      <div className="overflow-x-auto rounded-lg border border-border">
        <table className="dg-excel-table w-full text-sm">
          <caption className="sr-only">{t('matching.group.reasons')}</caption>
          <thead>
            <tr>
              {(['field', 'left', 'right', 'similarity'] as const).map((h) => (
                <th key={h} scope="col" className="text-start whitespace-nowrap">
                  {t(`matching.reason.col.${h}`)}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {c.reasons.map((r) => {
              const rule = profile?.rules.find((x) => x.sourceCol === r.sourceCol);
              const isConflict = r.reasonKey === 'conflict';
              const isEqual = r.reasonKey === 'equal';
              return (
                <tr key={r.sourceCol}>
                  <th scope="row" className="min-w-[140px] text-start font-medium">
                    <div className="font-semibold text-foreground">
                      <bdi>{header(left.data, r.sourceCol)}</bdi>
                      {profile && profile.targetWorksheetId !== null && r.targetCol !== r.sourceCol && (
                        <span className="font-normal text-muted-foreground">
                          {' ↔ '}
                          <bdi>{header(right.data, r.targetCol)}</bdi>
                        </span>
                      )}
                    </div>
                    <span className="block text-[11px] font-normal text-muted-foreground">
                      {t(`matching.comparator.${r.comparator}`)}
                    </span>
                    {rule?.conflictPolicy === 'conflict_if_different' && (
                      <span className="sr-only">{t('matching.rules.conflict')}</span>
                    )}
                  </th>
                  <td className="min-w-[140px]">
                    {r.left ? (
                      <bdi>{r.left}</bdi>
                    ) : (
                      <span className="text-muted-foreground">{t('quality.empty')}</span>
                    )}
                  </td>
                  <td className="min-w-[140px]">
                    {r.right ? (
                      <bdi>{r.right}</bdi>
                    ) : (
                      <span className="text-muted-foreground">{t('quality.empty')}</span>
                    )}
                  </td>
                  <td className="whitespace-nowrap">
                    <div className="flex items-center gap-1.5">
                      {r.present && r.rawSimilarity != null && (
                        <Badge
                          variant={isConflict ? 'destructive' : isEqual ? 'secondary' : 'outline'}
                          className="tabular-nums"
                        >
                          {pct(r.rawSimilarity)}
                        </Badge>
                      )}
                      <span className="text-xs text-muted-foreground">
                        {t(`matching.reasonKey.${r.reasonKey}`)}
                      </span>
                    </div>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>

      {/* Clear Pair Decision Bar */}
      <div className="flex flex-wrap items-center justify-between gap-2 pt-0.5">
        <span className="text-xs text-muted-foreground">
          {t('matching.group.coverage', { pct: pct(c.coverage) })}
        </span>
        <div className="flex flex-wrap gap-2">
          {c.status === 'candidate' ? (
            <>
              <Button
                type="button"
                size="sm"
                variant="outline"
                className="border-success/50 text-success hover:bg-success/10 hover:text-success"
                disabled={busy}
                onClick={() => {
                  onDecide('confirm_pair', c.id);
                }}
              >
                <Check aria-hidden />
                {t('matching.decision.confirm')}
              </Button>
              <Button
                type="button"
                size="sm"
                variant="outline"
                className="border-destructive/50 text-destructive hover:bg-destructive/10 hover:text-destructive"
                disabled={busy}
                onClick={() => {
                  onDecide('reject_pair', c.id);
                }}
              >
                <X aria-hidden />
                {t('matching.decision.reject')}
              </Button>
            </>
          ) : (
            <Button
              type="button"
              size="sm"
              variant="outline"
              disabled={busy}
              onClick={() => {
                onDecide('reset_pair', c.id);
              }}
            >
              <RotateCcw aria-hidden />
              {t('matching.decision.reset')}
            </Button>
          )}
        </div>
      </div>
    </article>
  );
}

function GroupDialog({
  workspaceId,
  groupId,
  profile,
  readOnly,
  onOpen,
  onClose,
}: {
  workspaceId: string;
  groupId: string | null;
  profile: MatchingProfileDto | undefined;
  readOnly: boolean;
  onOpen: OpenCell;
  onClose: () => void;
}) {
  const { t } = useTranslation();
  const detail = useGroupDetail(workspaceId, groupId);
  const decide = useDecideGroup(workspaceId);
  const g = detail.data?.group;
  const changed = new Set(detail.data?.changedRecords ?? []);
  const blocked = changed.size > 0;
  const [merging, setMerging] = useState(false);
  const [feedback, setFeedback] = useState<string | null>(null);

  const act = (
    action:
      'ignore' | 'reopen' | 'confirm_pair' | 'reject_pair' | 'reset_pair' | 'keep_both' | 'choose_primary',
    candidateId?: string,
    recordUid?: string,
  ) => {
    if (!groupId) return;
    setFeedback(null);
    decide.mutate(
      {
        groupId,
        body: { action, candidateId: candidateId ?? null, recordUid: recordUid ?? null },
      },
      {
        onSuccess: () => {
          setFeedback(t(`matching.decision.saved.${action}`));
        },
      },
    );
  };

  return (
    <Dialog
      open={groupId !== null}
      onOpenChange={(o) => {
        if (!o) {
          setFeedback(null);
          onClose();
        }
      }}
    >
      <DialogContent className="flex max-h-[92vh] flex-col gap-0 overflow-hidden p-0 sm:max-w-5xl">
        {/* Fixed Dialog Header */}
        <div className="shrink-0 space-y-3 border-b border-border bg-muted/25 px-6 py-4">
          <div className="flex flex-wrap items-start justify-between gap-3 pe-8">
            <div className="space-y-1">
              <DialogTitle className="text-lg font-bold">{t('matching.group.title')}</DialogTitle>
              <DialogDescription>{t('matching.group.hint')}</DialogDescription>
            </div>
            {g && (
              <div className="flex flex-wrap items-center gap-1.5">
                <Badge variant={CLASS_VARIANT[g.classification]}>
                  {t(`matching.class.${g.classification}`)}
                </Badge>
                <Badge variant="outline">{t(`matching.groupType.${g.groupType}`)}</Badge>
                <Badge variant={g.status === 'open' ? 'secondary' : 'default'}>
                  {t(`matching.groupStatus.${g.status}`)}
                </Badge>
                {g.cohesion === 'low_cohesion' && (
                  <Badge variant="destructive">
                    {t('matching.cohesion.low', { score: g.minPairScore.toFixed(1) })}
                  </Badge>
                )}
              </div>
            )}
          </div>

          {/* Primary Group Action Toolbar */}
          {g && !readOnly && (
            <div className="flex flex-wrap items-center gap-2">
              {g.status === 'open' && (
                <>
                  <Button
                    type="button"
                    size="sm"
                    disabled={decide.isPending || blocked}
                    onClick={() => {
                      setMerging(true);
                    }}
                  >
                    <Merge aria-hidden />
                    {t('matching.decision.merge')}
                  </Button>
                  <Button
                    type="button"
                    size="sm"
                    variant="outline"
                    disabled={decide.isPending || blocked}
                    onClick={() => {
                      act('keep_both');
                    }}
                  >
                    <Copy aria-hidden />
                    {t('matching.decision.keepBoth')}
                  </Button>
                  <Button
                    type="button"
                    size="sm"
                    variant="outline"
                    disabled={decide.isPending}
                    onClick={() => {
                      act('ignore');
                    }}
                  >
                    <EyeOff aria-hidden />
                    {t('matching.decision.ignore')}
                  </Button>
                </>
              )}
              {(g.status === 'ignored' || g.status === 'kept_both') && (
                <Button
                  type="button"
                  size="sm"
                  variant="outline"
                  disabled={decide.isPending}
                  onClick={() => {
                    act('reopen');
                  }}
                >
                  <RotateCcw aria-hidden />
                  {t('matching.decision.reopen')}
                </Button>
              )}
            </div>
          )}
        </div>

        {/* Scrollable Dialog Body */}
        <div className="dg-scroll-panel min-h-0 flex-1 space-y-4 overflow-y-auto px-6 py-4">
          <ProblemMessage error={detail.error ?? decide.error} />
          {feedback && (
            <div
              role="status"
              aria-live="polite"
              className="flex items-center gap-2 rounded-lg border border-success/40 bg-success/10 px-3.5 py-2 text-sm font-medium text-success"
            >
              <CheckCircle2 className="size-4 shrink-0" aria-hidden />
              <span>{feedback}</span>
            </div>
          )}
          {detail.isPending && <p role="status">{t('workspaces.loading')}</p>}
          {g && detail.data && (
            <div className="space-y-4">
              {blocked && !readOnly && (
                <p
                  role="alert"
                  className="flex items-start gap-2 rounded-lg border border-warning/40 bg-warning/10 p-3 text-sm"
                >
                  <TriangleAlert className="mt-0.5 size-4 shrink-0 text-warning" aria-hidden />
                  {t('matching.stale.changedRecords')}
                </p>
              )}
              {g.status === 'resolved' && (
                <p className="rounded-lg border border-success/40 bg-success/10 p-3 text-sm font-medium text-success">
                  {t('matching.decision.merged')}
                </p>
              )}
              {g.cohesion === 'low_cohesion' && (
                <p className="rounded-lg border border-destructive/40 bg-destructive/10 p-3 text-sm text-destructive">
                  {t('matching.cohesion.lowHint')}
                </p>
              )}
              {g.groupType !== 'pair' && (
                <p className="rounded-lg border border-warning/40 bg-warning/10 p-2.5 text-xs font-medium text-warning">
                  {t('matching.group.ambiguous')}
                </p>
              )}
              {readOnly && <p className="text-sm text-muted-foreground">{t('matching.group.readOnly')}</p>}
              <p className="rounded-lg border border-border bg-muted/35 px-3 py-2 text-xs leading-relaxed text-muted-foreground">
                {t('matching.decision.note')}
              </p>

              {/* Pair Comparison Cards */}
              <div className="space-y-3">
                {detail.data.candidates.map((c) => (
                  <CandidateCard
                    key={c.id}
                    c={c}
                    profile={profile}
                    onOpen={onOpen}
                    busy={decide.isPending || readOnly || blocked}
                    onDecide={(action, id) => {
                      act(action, id);
                    }}
                  />
                ))}
              </div>

              {/* Full Records Comparison Table (Proper Excel Horizontal Scroll — Zero Crushed Text) */}
              <RecordsTable
                records={detail.data.records}
                primaryUid={g.primaryRecordUid}
                changed={changed}
                canChoose={!readOnly && !blocked && g.status !== 'resolved' && !decide.isPending}
                onChoose={(uid) => {
                  act('choose_primary', undefined, uid);
                }}
              />

              {merging && (
                <MergeDialog
                  workspaceId={workspaceId}
                  detail={detail.data}
                  open={merging}
                  onClose={() => {
                    setMerging(false);
                  }}
                />
              )}
            </div>
          )}
        </div>
      </DialogContent>
    </Dialog>
  );
}

function RecordsTable({
  records,
  primaryUid,
  changed,
  canChoose,
  onChoose,
}: {
  records: NonNullable<ReturnType<typeof useGroupDetail>['data']>['records'];
  primaryUid: string | null;
  changed: ReadonlySet<string>;
  canChoose: boolean;
  onChoose: (recordUid: string) => void;
}) {
  const { t } = useTranslation();
  const [onlyDiffCols, setOnlyDiffCols] = useState(false);
  const sheet = useWorksheetDetail(records[0]?.worksheetId ?? '');
  const width = Math.max(0, ...records.map((r) => r.values.length));
  if (records.length === 0) return null;

  const allCols = Array.from({ length: width }, (_, i) => i);
  const diffCols = allCols.filter((i) => {
    const vals = new Set(records.map((r) => cellText(r.values[i], t).trim()));
    return vals.size > 1;
  });
  const shownCols = onlyDiffCols && diffCols.length > 0 ? diffCols : allCols;
  const colLabel = (idx: number) => {
    const meta = sheet.data?.columns.find((c) => c.index === idx + 1);
    if (!meta) return columnLetter(idx + 1);
    return meta.header ? `${meta.letter} · ${meta.header}` : meta.letter;
  };

  return (
    <section className="space-y-2.5 rounded-xl border border-border bg-card p-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <h3 className="text-sm font-bold">{t('matching.group.records')}</h3>
          <Badge variant="outline" className="text-xs tabular-nums">
            {t('matching.group.recordsCount', { rows: records.length, cols: width })}
          </Badge>
        </div>
        {diffCols.length > 0 && diffCols.length < allCols.length && (
          <Button
            type="button"
            size="sm"
            variant={onlyDiffCols ? 'secondary' : 'outline'}
            onClick={() => {
              setOnlyDiffCols((v) => !v);
            }}
          >
            {t(onlyDiffCols ? 'matching.group.showAllCols' : 'matching.group.showDiffCols', {
              count: diffCols.length,
            })}
          </Button>
        )}
      </div>

      <div className="dg-scroll-panel max-h-[360px] overflow-auto rounded-lg border border-border">
        <table className="dg-excel-table w-max min-w-full text-sm">
          <caption className="sr-only">{t('matching.group.records')}</caption>
          <thead>
            <tr>
              <th scope="col" className="min-w-[84px] text-start whitespace-nowrap">
                {t('matching.group.row')}
              </th>
              <th scope="col" className="min-w-[140px] text-start whitespace-nowrap">
                {t('matching.decision.primaryCol')}
              </th>
              {shownCols.map((i) => (
                <th
                  key={i}
                  scope="col"
                  className={cn(
                    'min-w-[130px] max-w-[240px] text-start whitespace-nowrap',
                    diffCols.includes(i) && 'dg-excel-col-highlight',
                  )}
                >
                  {colLabel(i)}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {records.map((r) => (
              <tr key={r.recordUid} className={r.recordUid === primaryUid ? 'bg-primary/[0.05]' : undefined}>
                <th scope="row" className="dg-excel-row-idx text-start font-semibold whitespace-nowrap">
                  <span>{r.row}</span>
                  {changed.has(r.recordUid) && (
                    <Badge variant="outline" className="ms-1.5 border-warning text-warning">
                      {t('matching.stale.changedRow')}
                    </Badge>
                  )}
                </th>
                <td className="whitespace-nowrap">
                  {r.recordUid === primaryUid ? (
                    <Badge className="gap-1">
                      <Star className="size-3" aria-hidden />
                      {t('matching.decision.primary')}
                    </Badge>
                  ) : (
                    canChoose && (
                      <Button
                        type="button"
                        size="sm"
                        variant="outline"
                        aria-label={t('matching.decision.choosePrimaryRow', { row: String(r.row) })}
                        onClick={() => {
                          onChoose(r.recordUid);
                        }}
                      >
                        {t('matching.decision.choosePrimary')}
                      </Button>
                    )
                  )}
                </td>
                {shownCols.map((i) => {
                  const text = cellText(r.values[i], t);
                  return (
                    <td
                      key={i}
                      title={text || undefined}
                      className={cn(
                        'min-w-[130px] max-w-[240px] truncate whitespace-nowrap',
                        diffCols.includes(i) && 'dg-excel-cell-highlight',
                      )}
                    >
                      {text ? (
                        <bdi dir="auto">{text}</bdi>
                      ) : (
                        <span className="text-muted-foreground">{t('quality.empty')}</span>
                      )}
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}

// ------------------------------------------------------------------ groups list
function GroupRow({ g, onShow }: { g: MatchGroupDto; onShow: () => void }) {
  const { t } = useTranslation();
  const b = g.best;
  return (
    <tr className="border-b">
      <td className="py-2 pe-2">
        <Badge variant={CLASS_VARIANT[g.classification]}>{t(`matching.class.${g.classification}`)}</Badge>
      </td>
      <td className="py-2 pe-2 tabular-nums" dir="ltr">
        {g.maxScore.toFixed(1)}
      </td>
      <td className="py-2 pe-2">{t(`matching.groupType.${g.groupType}`)}</td>
      <td className="py-2 pe-2">
        {b && (
          <bdi>
            {t('matching.pairText', {
              left: t('matching.rowRef', { sheet: b.left.sheet, row: String(b.left.row) }),
              right: t('matching.rowRef', { sheet: b.right.sheet, row: String(b.right.row) }),
            })}
          </bdi>
        )}
        {g.candidateCount > 1 && (
          <span className="text-muted-foreground">
            {' '}
            {t('matching.group.more', { count: g.candidateCount - 1 })}
          </span>
        )}
      </td>
      <td className="py-2 pe-2">{t(`matching.groupStatus.${g.status}`)}</td>
      <td className="py-2">
        <Button size="sm" variant="outline" onClick={onShow}>
          {t('matching.group.show')}
        </Button>
      </td>
    </tr>
  );
}

export function ResultsSection({
  workspaceId,
  run,
  profile,
  onOpen,
  onRerun,
  rerunBusy = false,
  reconcileSlot,
}: {
  workspaceId: string;
  run: MatchingRunDto;
  profile: MatchingProfileDto | undefined;
  onOpen: OpenCell;
  /** Results are stale (records changed after the run): start the same profile again. */
  onRerun?: () => void;
  rerunBusy?: boolean;
  reconcileSlot?: React.ReactNode;
}) {
  const { t } = useTranslation();
  const base = useId();
  const [filters, setFilters] = useState<GroupFilters>({});
  const [groupId, setGroupId] = useState<string | null>(null);
  const [activeTab, setActiveTab] = useState<'groups' | 'reconcile'>('groups');
  const counts = useGroupCounts(workspaceId, run.id);
  const groups = useGroups(workspaceId, run.id, filters);
  const items = groups.data?.pages.flatMap((p) => p.items) ?? [];
  const c = counts.data;
  const toggle = <K extends keyof GroupFilters>(k: K, v: GroupFilters[K]) => {
    setFilters({ ...filters, [k]: filters[k] === v ? undefined : v });
  };
  return (
    <section className="space-y-5" aria-labelledby={`${base}-title`}>
      <h2 id={`${base}-title`} className="text-base font-bold">
        {t('matching.results.title')}
      </h2>
      <RunReportSection workspaceId={workspaceId} run={run} onOpen={onOpen} />
      <SimilarityWarning />
      {run.stale && run.status === 'completed' && (
        <div
          role="alert"
          className="flex flex-wrap items-start justify-between gap-3 rounded-lg border border-warning/50 bg-warning/10 p-3.5 text-sm"
        >
          <div className="flex items-start gap-2">
            <TriangleAlert className="mt-0.5 size-4 shrink-0 text-warning" aria-hidden />
            <div className="space-y-1">
              <p className="font-medium">{t('matching.stale.title')}</p>
              {(run.staleReasons ?? []).map((r) => (
                <p key={r}>{t(`matching.stale.${r}`)}</p>
              ))}
              <p className="text-muted-foreground">{t('matching.stale.hint')}</p>
            </div>
          </div>
          {onRerun && (
            <Button size="sm" disabled={rerunBusy} onClick={onRerun}>
              <RotateCcw aria-hidden />
              {t('matching.stale.rerun')}
            </Button>
          )}
        </div>
      )}
      {run.status === 'superseded' && (
        <p className="text-sm text-muted-foreground">{t('matching.results.superseded')}</p>
      )}

      {reconcileSlot && (
        <div
          role="tablist"
          aria-label={t('matching.results.title')}
          className="flex flex-wrap gap-1.5 border-b border-border pb-2"
        >
          <Button
            type="button"
            role="tab"
            size="sm"
            variant={activeTab === 'groups' ? 'default' : 'ghost'}
            aria-selected={activeTab === 'groups'}
            onClick={() => {
              setActiveTab('groups');
            }}
          >
            {t('matching.tabs.groups')}
          </Button>
          <Button
            type="button"
            role="tab"
            size="sm"
            variant={activeTab === 'reconcile' ? 'default' : 'ghost'}
            aria-selected={activeTab === 'reconcile'}
            onClick={() => {
              setActiveTab('reconcile');
            }}
          >
            {t('matching.tabs.reconcile')}
          </Button>
        </div>
      )}

      {activeTab === 'reconcile' && reconcileSlot ? (
        <div>{reconcileSlot}</div>
      ) : (
        <div className="space-y-4">
          {c && (
            <div className="space-y-2 rounded-lg border border-border bg-muted/20 p-3">
              <CountsBar
                label={t('matching.counts.byClass')}
                items={CLASSES.map((k) => ({
                  key: k,
                  label: t(`matching.class.${k}`),
                  count: c.byClassification[k] ?? 0,
                  variant: CLASS_VARIANT[k],
                  selected: filters.classification === k,
                  onSelect: () => {
                    toggle('classification', k);
                  },
                }))}
              />
              <CountsBar
                label={t('matching.counts.byType')}
                items={GROUP_TYPES.filter((k) => (c.byGroupType[k] ?? 0) > 0).map((k) => ({
                  key: k,
                  label: t(`matching.groupType.${k}`),
                  count: c.byGroupType[k] ?? 0,
                  selected: filters.groupType === k,
                  onSelect: () => {
                    toggle('groupType', k);
                  },
                }))}
              />
              <CountsBar
                label={t('matching.counts.byStatus')}
                items={STATUSES.map((k) => ({
                  key: k,
                  label: t(`matching.groupStatus.${k}`),
                  count: c.byStatus[k] ?? 0,
                  selected: filters.status === k,
                  onSelect: () => {
                    toggle('status', k);
                  },
                }))}
              />
            </div>
          )}
          <ProblemMessage error={counts.error ?? groups.error} />
          {groups.isPending && <p role="status">{t('workspaces.loading')}</p>}
          {groups.data && items.length === 0 && (
            <p className="rounded-lg border border-dashed py-6 text-center text-sm text-muted-foreground">
              {t('matching.results.none')}
            </p>
          )}
          {items.length > 0 && (
            <div className="overflow-x-auto rounded-lg border border-border">
              <table className="dg-excel-table w-full text-sm">
                <caption className="sr-only">{t('matching.results.title')}</caption>
                <thead>
                  <tr>
                    {(['class', 'score', 'type', 'pair', 'status'] as const).map((h) => (
                      <th key={h} scope="col" className="text-start">
                        {t(`matching.results.col.${h}`)}
                      </th>
                    ))}
                    <th scope="col">
                      <span className="sr-only">{t('quality.actions')}</span>
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {items.map((g) => (
                    <GroupRow
                      key={g.id}
                      g={g}
                      onShow={() => {
                        setGroupId(g.id);
                      }}
                    />
                  ))}
                </tbody>
              </table>
            </div>
          )}
          {groups.hasNextPage && (
            <Button
              variant="outline"
              disabled={groups.isFetchingNextPage}
              onClick={() => {
                void groups.fetchNextPage();
              }}
            >
              {t('quality.loadMore')}
            </Button>
          )}
        </div>
      )}

      <div className="rounded-xl border border-border bg-muted/15 p-3.5">
        <BlockingStats run={run} />
      </div>

      <GroupDialog
        workspaceId={workspaceId}
        groupId={groupId}
        profile={profile}
        readOnly={run.status !== 'completed'}
        onOpen={(target) => {
          setGroupId(null);
          onOpen(target);
        }}
        onClose={() => {
          setGroupId(null);
        }}
      />
    </section>
  );
}
