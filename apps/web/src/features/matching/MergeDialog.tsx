import { ArrowLeftRight, CheckCircle2, Info, Sparkles } from 'lucide-react';
import { useId, useMemo, useState } from 'react';
import { useTranslation } from 'react-i18next';

import type { GroupDetailDto, MergeFieldSourceDto, OperationDto } from '@/api/client';
import { Alert, AlertDescription } from '@/components/ui/alert';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Dialog, DialogContent, DialogDescription, DialogTitle } from '@/components/ui/dialog';
import { Input } from '@/components/ui/input';
import { NativeSelect } from '@/components/ui/native-select';
import { columnLetter } from '@/features/inspector/cellText';
import { ValueText } from '@/features/quality/common';
import { ProblemMessage } from '@/features/workspaces/ProblemMessage';
import { cn } from '@/lib/utils';

import { cellState, PreviewPanel, ROW_TONE, StateMark, type CellState } from './OperationPreview';
import { useOperationFlow } from './useReconciliation';

type Source = 'primary' | 'secondary' | 'custom';
const NEEDS_CHOICE: ReadonlySet<CellState> = new Set(['different', 'missing_left']);

/** Field-by-field merge into the primary record (FR-07.04, BR-06). Only the primary record's chosen
 *  cells are written; the other record and every other row stay as they are; no row is deleted. */
export function MergeDialog({
  workspaceId,
  detail,
  open,
  onClose,
}: {
  workspaceId: string;
  detail: GroupDetailDto;
  open: boolean;
  onClose: () => void;
}) {
  const { t } = useTranslation();
  const base = useId();
  const records = detail.records;
  const sourceSheet = detail.candidates[0]?.left.worksheetId ?? records[0]?.worksheetId ?? '';
  const sheetNames = useMemo(() => {
    const m = new Map<string, string>();
    for (const c of detail.candidates) {
      m.set(c.left.worksheetId, c.left.sheet);
      m.set(c.right.worksheetId, c.right.sheet);
    }
    return m;
  }, [detail.candidates]);

  const [primaryUid, setPrimaryUid] = useState(detail.group.primaryRecordUid ?? records[0]?.recordUid ?? '');
  const [secondaryUid, setSecondaryUid] = useState(
    records.find((r) => r.recordUid !== (detail.group.primaryRecordUid ?? records[0]?.recordUid ?? ''))
      ?.recordUid ?? '',
  );
  const [choice, setChoice] = useState<Record<number, Source>>({});
  const [custom, setCustom] = useState<Record<number, string>>({});
  const [reason, setReason] = useState('');
  const [onlyDiffs, setOnlyDiffs] = useState(false);
  const [op, setOp] = useState<OperationDto | null>(null);
  const flow = useOperationFlow(workspaceId);

  const primary = records.find((r) => r.recordUid === primaryUid);
  const secondary = records.find((r) => r.recordUid === secondaryUid);

  const label = (uid: string) => {
    const r = records.find((x) => x.recordUid === uid);
    return r ? t('matching.rowRef', { sheet: sheetNames.get(r.worksheetId) ?? '', row: String(r.row) }) : '';
  };

  // Resolve columns independently per record worksheet so same-sheet pairs inside a 1-to-many
  // group map correctly, and fall back to positional columns if fields metadata is ever absent.
  const effectiveFields = useMemo(() => {
    if (detail.fields.length > 0) return detail.fields;
    const width = Math.max(primary?.values.length ?? 0, secondary?.values.length ?? 0);
    return Array.from({ length: width }, (_, i) => ({
      leftCol: i + 1,
      rightCol: i + 1,
      header: columnLetter(i + 1),
    }));
  }, [detail.fields, primary, secondary]);

  const rows = useMemo(() => {
    if (!primary || !secondary) return [];
    const primaryIsSource = primary.worksheetId === sourceSheet;
    const secondaryIsSource = secondary.worksheetId === sourceSheet;
    return effectiveFields.map((f) => {
      const pcol = primaryIsSource ? f.leftCol : f.rightCol;
      const scol = secondaryIsSource ? f.leftCol : f.rightCol;
      const pv = primary.values[pcol - 1];
      const sv = secondary.values[scol - 1];
      return { header: f.header, pcol, scol, pv, sv, state: cellState(pv, sv) };
    });
  }, [effectiveFields, primary, secondary, sourceSheet]);

  const diffRows = rows.filter((r) => r.state !== 'equal' && r.state !== 'both_missing');
  const missingInPrimary = rows.filter((r) => r.state === 'missing_left');
  const equalCount = rows.length - diffRows.length;
  const visibleRows = onlyDiffs ? diffRows : rows;

  const unresolved = rows.filter((r) => NEEDS_CHOICE.has(r.state) && !choice[r.pcol]).length;
  const changes = rows.filter((r) => choice[r.pcol] === 'secondary' || choice[r.pcol] === 'custom').length;

  const reset = () => {
    setChoice({});
    setCustom({});
    setOp(null);
  };
  const close = () => {
    reset();
    onClose();
  };
  const swapRecords = () => {
    if (!primaryUid || !secondaryUid) return;
    setPrimaryUid(secondaryUid);
    setSecondaryUid(primaryUid);
    reset();
  };

  const submit = () => {
    const fieldSources: MergeFieldSourceDto[] = rows
      .filter((r) => choice[r.pcol])
      .map((r) => {
        const source = choice[r.pcol] ?? 'primary';
        return {
          col: r.pcol,
          source,
          secondaryCol: r.scol,
          value: source === 'custom' ? { t: 's', raw: custom[r.pcol] ?? '' } : null,
        };
      });
    flow.preview.mutate(
      {
        type: 'merge_fields',
        workspaceId,
        primaryRecordUid: primaryUid,
        secondaryRecordUid: secondaryUid,
        matchGroupId: detail.group.id,
        fieldSources,
        reason: reason.trim() || null,
      },
      { onSuccess: setOp },
    );
  };

  const busy = flow.preview.isPending || flow.approve.isPending || flow.reject.isPending;

  return (
    <Dialog
      open={open}
      onOpenChange={(o) => {
        if (!o) close();
      }}
    >
      <DialogContent className="max-h-[92vh] overflow-y-auto sm:max-w-5xl">
        <div className="space-y-1 border-b border-border pb-3">
          <DialogTitle className="text-lg font-bold">{t('merge.title')}</DialogTitle>
          <DialogDescription>{t('merge.hint')}</DialogDescription>
        </div>
        <ProblemMessage error={flow.preview.error ?? flow.approve.error ?? flow.reject.error} />
        {op ? (
          <PreviewPanel
            op={op}
            busy={busy}
            onApprove={() => {
              flow.approve.mutate(op, {
                onSuccess: close,
                onError: () => {
                  setOp(null); // stale preview: back to the choices to preview again
                },
              });
            }}
            onCancel={() => {
              flow.reject.mutate(op, {
                onSettled: () => {
                  setOp(null);
                },
              });
            }}
          />
        ) : (
          <div className="space-y-4">
            {/* Step 1: Primary & Secondary Selection */}
            <div className="grid items-end gap-3 rounded-xl border border-border bg-muted/25 p-3.5 sm:grid-cols-[1fr_auto_1fr]">
              <label className="grid gap-1 text-sm">
                <span className="font-semibold text-primary">{t('merge.primary')}</span>
                <NativeSelect
                  value={primaryUid}
                  onChange={(e) => {
                    const uid = e.target.value;
                    setPrimaryUid(uid);
                    if (uid === secondaryUid)
                      setSecondaryUid(records.find((r) => r.recordUid !== uid)?.recordUid ?? '');
                    reset();
                  }}
                >
                  {records.map((r) => (
                    <option key={r.recordUid} value={r.recordUid}>
                      {label(r.recordUid)}
                    </option>
                  ))}
                </NativeSelect>
              </label>
              <Button
                type="button"
                size="icon-sm"
                variant="outline"
                className="mx-auto mb-0.5"
                title={t('merge.swap')}
                aria-label={t('merge.swap')}
                disabled={!primaryUid || !secondaryUid}
                onClick={swapRecords}
              >
                <ArrowLeftRight className="size-4" aria-hidden />
              </Button>
              <label className="grid gap-1 text-sm">
                <span className="font-semibold text-foreground">{t('merge.secondary')}</span>
                <NativeSelect
                  value={secondaryUid}
                  onChange={(e) => {
                    setSecondaryUid(e.target.value);
                    reset();
                  }}
                >
                  {records
                    .filter((r) => r.recordUid !== primaryUid)
                    .map((r) => (
                      <option key={r.recordUid} value={r.recordUid}>
                        {label(r.recordUid)}
                      </option>
                    ))}
                </NativeSelect>
              </label>
            </div>

            {/* Summary & Quick Helpers */}
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex flex-wrap items-center gap-2 text-xs">
                <Badge variant="outline" className="tabular-nums">
                  {t('merge.summary.equal', { count: equalCount })}
                </Badge>
                <Badge variant={diffRows.length > 0 ? 'secondary' : 'outline'} className="tabular-nums">
                  {t('merge.summary.diff', { count: diffRows.length })}
                </Badge>
                {missingInPrimary.length > 0 && (
                  <Badge variant="default" className="tabular-nums">
                    {t('merge.summary.missingPrimary', { count: missingInPrimary.length })}
                  </Badge>
                )}
              </div>
              <div className="flex flex-wrap items-center gap-2">
                {missingInPrimary.length > 0 && (
                  <Button
                    type="button"
                    size="sm"
                    variant="outline"
                    onClick={() => {
                      const next = { ...choice };
                      for (const r of missingInPrimary) next[r.pcol] = 'secondary';
                      setChoice(next);
                    }}
                  >
                    <Sparkles className="size-3.5 text-primary" aria-hidden />
                    {t('merge.fillMissing')}
                  </Button>
                )}
                {diffRows.length > 0 && (
                  <Button
                    type="button"
                    size="sm"
                    variant={onlyDiffs ? 'secondary' : 'ghost'}
                    onClick={() => {
                      setOnlyDiffs((v) => !v);
                    }}
                  >
                    {t(onlyDiffs ? 'merge.showAllFields' : 'merge.showDiffsOnly')}
                  </Button>
                )}
              </div>
            </div>

            {rows.length > 0 && diffRows.length === 0 && (
              <Alert>
                <Info className="size-4" aria-hidden />
                <AlertDescription>
                  <p>{t('merge.allIdenticalHint')}</p>
                </AlertDescription>
              </Alert>
            )}

            {/* Excel-Styled Comparison Table */}
            <div className="dg-scroll-panel max-h-[44vh] overflow-auto rounded-xl border border-border">
              <table className="dg-excel-table w-full text-sm">
                <caption className="sr-only">{t('merge.title')}</caption>
                <thead>
                  <tr>
                    {(['field', 'primary', 'secondary', 'state', 'source'] as const).map((h) => (
                      <th key={h} scope="col" className="text-start whitespace-nowrap">
                        {t(`merge.col.${h}`)}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {visibleRows.map((r) => {
                    const name = r.header ?? columnLetter(r.pcol);
                    const chosen = choice[r.pcol];
                    const needs = NEEDS_CHOICE.has(r.state);
                    const identical = r.state === 'equal' || r.state === 'both_missing';
                    return (
                      <tr key={r.pcol} className={cn('align-top', ROW_TONE[r.state])}>
                        <th scope="row" className="min-w-[130px] text-start font-semibold whitespace-nowrap">
                          <bdi>{name}</bdi>
                        </th>
                        <td className="min-w-[140px]">
                          <ValueText cell={r.pv} />
                        </td>
                        <td className="min-w-[140px]">
                          <ValueText cell={r.sv} />
                        </td>
                        <td className="whitespace-nowrap">
                          <StateMark state={r.state} />
                        </td>
                        <td className="min-w-[210px]">
                          {identical && chosen !== 'custom' ? (
                            <div className="flex items-center justify-between gap-2">
                              <span className="text-xs text-muted-foreground">{t('merge.noChoice')}</span>
                              <Button
                                type="button"
                                size="sm"
                                variant="ghost"
                                className="h-6 px-2 text-xs"
                                onClick={() => {
                                  setChoice({ ...choice, [r.pcol]: 'custom' });
                                  setCustom({ ...custom, [r.pcol]: r.pv?.raw ?? '' });
                                }}
                              >
                                {t('merge.editCustom')}
                              </Button>
                            </div>
                          ) : (
                            <fieldset className="space-y-1.5">
                              <legend className="sr-only">{t('merge.sourceFor', { field: name })}</legend>
                              <div className="flex flex-wrap gap-1.5">
                                {(['primary', 'secondary', 'custom'] as const).map((s) => (
                                  <label
                                    key={s}
                                    className={cn(
                                      'inline-flex cursor-pointer items-center gap-1.5 rounded-md border px-2 py-1 text-xs font-medium transition-colors',
                                      chosen === s
                                        ? 'border-primary bg-primary/12 text-primary'
                                        : 'border-border bg-card hover:bg-accent/50',
                                    )}
                                  >
                                    <input
                                      type="radio"
                                      className="accent-primary"
                                      name={`${base}-src-${String(r.pcol)}`}
                                      checked={chosen === s}
                                      onChange={() => {
                                        setChoice({ ...choice, [r.pcol]: s });
                                      }}
                                    />
                                    {t(`merge.source.${s}`)}
                                  </label>
                                ))}
                              </div>
                              {chosen === 'custom' && (
                                <Input
                                  className="h-8 bg-card text-xs"
                                  aria-label={t('merge.customLabel', { field: name })}
                                  value={custom[r.pcol] ?? ''}
                                  onChange={(e) => {
                                    setCustom({ ...custom, [r.pcol]: e.target.value });
                                  }}
                                />
                              )}
                              {needs && !chosen && (
                                <p className="text-xs font-medium text-destructive">{t('merge.choose')}</p>
                              )}
                            </fieldset>
                          )}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>

            <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-border bg-muted/20 px-3.5 py-2.5 text-sm">
              <p
                role="status"
                className={unresolved > 0 ? 'font-medium text-destructive' : 'text-foreground'}
              >
                {t('merge.unresolved', { count: unresolved })}
                {unresolved === 0 && changes === 0 && ` ${t('merge.nothing')}`}
              </p>
              {changes > 0 && (
                <Badge variant="default" className="gap-1">
                  <CheckCircle2 className="size-3.5" aria-hidden />
                  {t('merge.selectedChanges', { count: changes })}
                </Badge>
              )}
            </div>

            <label className="block space-y-1 text-sm">
              <span className="font-medium">{t('merge.reason')}</span>
              <Input
                value={reason}
                maxLength={1000}
                onChange={(e) => {
                  setReason(e.target.value);
                }}
              />
            </label>

            <div className="flex flex-wrap items-center justify-between gap-2 border-t border-border pt-3">
              <Button
                type="button"
                variant="outline"
                disabled={unresolved === 0}
                onClick={() => {
                  const next = { ...choice };
                  for (const r of rows)
                    if (NEEDS_CHOICE.has(r.state) && !next[r.pcol]) next[r.pcol] = 'primary';
                  setChoice(next);
                }}
              >
                {t('merge.keepAll')}
              </Button>
              <div className="flex flex-wrap items-center gap-2">
                <Button type="button" variant="ghost" onClick={close}>
                  {t('merge.cancel')}
                </Button>
                <Button
                  type="button"
                  disabled={busy || unresolved > 0 || changes === 0 || !primary || !secondary}
                  onClick={submit}
                >
                  {t('merge.preview')}
                </Button>
              </div>
            </div>
          </div>
        )}
      </DialogContent>
    </Dialog>
  );
}
