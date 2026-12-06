import {
  ArrowRight,
  Download,
  FileSpreadsheet,
  GitCompareArrows,
  History,
  Redo2,
  RotateCcw,
  Save,
  Sparkles,
  SpellCheck,
  Undo2,
} from 'lucide-react';
import { useQueryClient } from '@tanstack/react-query';
import { useCallback, useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';

import type { JobDto } from '@/api/client';
import type { Page } from '@/components/layout/AppShell';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogTitle } from '@/components/ui/dialog';
import { Input } from '@/components/ui/input';
import { useWorksheets } from '@/features/files/useFiles';
import { problemText, ProblemMessage } from '@/features/workspaces/ProblemMessage';
import { isTerminal, useJob } from '@/features/workspaces/useWorkspaces';
import { cn } from '@/lib/utils';

import { columnLetter } from '@/features/inspector/cellText';

import { SheetEditor } from './SheetEditor';
import { StructureDeleteDialog, type StructureTarget } from './StructureDeleteDialog';
import {
  useFile,
  useHistory,
  useHistoryStep,
  useInvalidateAfterChange,
  useRestoreOriginal,
  useRestorePreview,
  useSave,
} from './useEditor';
import { structureKey, useLastStructure, useUndoStructure } from './useStructure';

function jobError(job: JobDto | undefined, t: ReturnType<typeof useTranslation>['t']): string | null {
  if (!job || job.status === 'succeeded' || !isTerminal(job)) return null;
  const err = job.error as { messageKey?: string; params?: Record<string, unknown> } | null;
  return err?.messageKey
    ? t(err.messageKey, { ...err.params, defaultValue: t('errors.unknown') })
    : t('errors.unknown');
}

/** Follows a save/restore job; calls onDone once when it reaches a terminal state. */
function useJobDone(jobId: string | null, onDone: (job: JobDto) => void) {
  const job = useJob(jobId);
  const handled = useRef<string | null>(null);
  useEffect(() => {
    if (job.data && isTerminal(job.data) && handled.current !== job.data.id) {
      handled.current = job.data.id;
      onDone(job.data);
    }
  }, [job.data, onDone]);
  return job.data;
}

function RestoreDialog({
  open,
  fileId,
  workspaceId,
  onClose,
  onStarted,
}: {
  open: boolean;
  fileId: string;
  workspaceId: string;
  onClose: () => void;
  onStarted: (jobId: string) => void;
}) {
  const { t } = useTranslation();
  const [reason, setReason] = useState('');
  const preview = useRestorePreview(fileId, open);
  const restore = useRestoreOriginal(workspaceId, fileId);
  const nothing = preview.data && preview.data.editedCells === 0 && preview.data.pendingChanges === 0;
  return (
    <Dialog
      open={open}
      onOpenChange={(o) => {
        if (!o) {
          restore.reset();
          onClose();
        }
      }}
    >
      <DialogContent>
        <DialogTitle>{t('editor.restore.title')}</DialogTitle>
        <DialogDescription>{t('editor.restore.description')}</DialogDescription>
        <ProblemMessage error={preview.error} />
        {preview.data && (
          <ul className="list-inside list-disc text-sm">
            <li>{t('editor.restore.editedCells', { count: preview.data.editedCells })}</li>
            <li>{t('editor.restore.pending', { count: preview.data.pendingChanges })}</li>
            <li>{t('editor.restore.version', { no: preview.data.versionNo })}</li>
          </ul>
        )}
        {nothing && <p className="text-sm">{t('editor.restore.nothing')}</p>}
        <label className="grid gap-1 text-sm">
          <span>{t('editor.restore.reason')}</span>
          <Input
            dir="auto"
            value={reason}
            maxLength={1000}
            onChange={(e) => {
              setReason(e.target.value);
            }}
          />
        </label>
        <ProblemMessage error={restore.error} />
        <DialogFooter>
          <Button variant="ghost" onClick={onClose}>
            {t('editor.restore.cancel')}
          </Button>
          <Button
            variant="destructive"
            disabled={!preview.data || Boolean(nothing) || restore.isPending}
            onClick={() => {
              restore.mutate(reason, {
                onSuccess: (r) => {
                  onStarted(r.jobId);
                  setReason('');
                  onClose();
                },
              });
            }}
          >
            {t('editor.restore.confirm')}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

export function WorkbookEditor({
  fileId,
  workspaceId,
  target,
  onClose,
  onNavigate,
}: {
  fileId: string;
  workspaceId: string;
  /** Open on this cell (issue / proposal navigation). */
  target?: { worksheetId: string; ref: string };
  onClose: () => void;
  /** Quick workflow navigation from the Excel ribbon (cleaning, validation, matching, exports). */
  onNavigate?: (page: Page) => void;
}) {
  const { t } = useTranslation();
  const file = useFile(fileId);
  const sheets = useWorksheets(fileId);
  const history = useHistory(workspaceId);
  const step = useHistoryStep(workspaceId, fileId);
  const save = useSave(fileId);
  const invalidate = useInvalidateAfterChange(workspaceId, fileId);
  const [chosen, setActive] = useState<number | null>(null);
  const [revision, setRevision] = useState(0);
  const [status, setStatus] = useState('');
  const [saveJob, setSaveJob] = useState<string | null>(null);
  const [restoreJob, setRestoreJob] = useState<string | null>(null);
  const [restoreOpen, setRestoreOpen] = useState(false);
  const [structureTarget, setStructureTarget] = useState<StructureTarget | null>(null);
  const [structureJob, setStructureJob] = useState<string | null>(null);
  const [undoJob, setUndoJob] = useState<string | null>(null);
  const [layout, setLayout] = useState(0); // remount the grid after rows/columns moved
  const qc = useQueryClient();
  const last = useLastStructure(fileId);
  const undoStructure = useUndoStructure(workspaceId, fileId);

  const changed = useCallback(() => {
    setRevision((r) => r + 1);
  }, []);

  const onJobDone = useCallback(
    (kind: 'save' | 'restore' | 'structure' | 'undo') => (job: JobDto) => {
      void invalidate();
      // Shape and headers may change (restore, row/column deletion): reload sheets and results.
      void qc.invalidateQueries({ queryKey: ['worksheets', fileId] });
      void qc.invalidateQueries({ queryKey: ['worksheet'] });
      void qc.invalidateQueries({ queryKey: structureKey(fileId) });
      void qc.invalidateQueries({ queryKey: ['matching'] });
      if (kind !== 'save') setLayout((n) => n + 1);
      changed();
      const done = {
        save: 'editor.save.done',
        restore: 'editor.restore.done',
        structure: 'editor.structure.done',
        undo: 'editor.structure.undoDone',
      };
      setStatus(job.status === 'succeeded' ? t(done[kind]) : (jobError(job, t) ?? ''));
    },
    [invalidate, changed, t, qc, fileId],
  );
  const saveState = useJobDone(saveJob, onJobDone('save'));
  const restoreState = useJobDone(restoreJob, onJobDone('restore'));
  const structureState = useJobDone(structureJob, onJobDone('structure'));
  const undoState = useJobDone(undoJob, onJobDone('undo'));
  const busyJob = [saveState, restoreState, structureState, undoState].find((j) => j && !isTerminal(j));
  const saving = save.isPending || (saveJob !== null && saveState !== undefined && !isTerminal(saveState));

  const historyStep = useCallback(
    (direction: 'undo' | 'redo') => {
      if (step.isPending) return;
      step.mutate(direction, {
        onSuccess: (r) => {
          changed();
          setStatus(
            t(`editor.history.${r.direction}.${r.mode}`, {
              count: r.cells,
            }),
          );
        },
        onError: (error) => {
          setStatus(problemText(error, t));
        },
      });
    },
    [step, changed, t],
  );

  const list = sheets.data ?? [];
  const active =
    chosen ??
    Math.max(
      0,
      list.findIndex((s) => s.id === target?.worksheetId),
    );
  const sheet = list[Math.min(active, Math.max(list.length - 1, 0))];
  const f = file.data;
  const h = history.data;
  const pendingChanges = f?.pendingChanges ?? 0;
  const nextUndo = h?.undo[0];
  const nextRedo = h?.redo[0];
  const canSave = pendingChanges > 0 && !saving && !busyJob && f?.format !== 'xls';

  const triggerSave = useCallback(() => {
    if (!canSave) return;
    setStatus('');
    save.mutate(undefined, {
      onSuccess: (r) => {
        setSaveJob(r.jobId);
      },
    });
  }, [canSave, save]);

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 's') {
        e.preventDefault();
        triggerSave();
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => {
      window.removeEventListener('keydown', onKeyDown);
    };
  }, [triggerSave]);

  return (
    <Card className="overflow-hidden">
      <CardHeader className="space-y-3 border-b border-border bg-muted/25 pb-3.5">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <CardTitle className="flex min-w-0 items-center gap-2">
            <Button size="icon-sm" variant="ghost" onClick={onClose} aria-label={t('editor.back')}>
              <ArrowRight className="ltr:rotate-180" aria-hidden />
            </Button>
            <span className="flex size-8 shrink-0 items-center justify-center rounded-lg bg-success/15 text-success">
              <FileSpreadsheet className="size-4" aria-hidden />
            </span>
            <h1 className="truncate text-base font-bold" dir="auto">
              {f?.displayName ?? t('editor.title')}
            </h1>
            {f?.currentVersion && (
              <Badge variant="outline">{t('files.list.version', { no: f.currentVersion.versionNo })}</Badge>
            )}
            {pendingChanges > 0 && (
              <Badge variant="secondary" className="border-warning/40 bg-warning/15 text-warning">
                {t('editor.pending', { count: pendingChanges })}
              </Badge>
            )}
          </CardTitle>
          <div
            className="flex flex-wrap items-center gap-1.5"
            role="toolbar"
            aria-label={t('editor.toolbar')}
          >
            <Button
              size="sm"
              variant="outline"
              disabled={!h?.canUndo || step.isPending || Boolean(busyJob)}
              title={nextUndo ? t('editor.history.next', { name: nextUndo.fileName ?? '' }) : undefined}
              onClick={() => {
                historyStep('undo');
              }}
            >
              <Undo2 aria-hidden />
              {t('editor.undo')}
            </Button>
            <Button
              size="sm"
              variant="outline"
              disabled={!h?.canRedo || step.isPending || Boolean(busyJob)}
              title={nextRedo ? t('editor.history.next', { name: nextRedo.fileName ?? '' }) : undefined}
              onClick={() => {
                historyStep('redo');
              }}
            >
              <Redo2 aria-hidden />
              {t('editor.redo')}
            </Button>
            <Button size="sm" disabled={!canSave} title="Ctrl+S" onClick={triggerSave}>
              <Save aria-hidden />
              {t('editor.save.button')}
            </Button>
            {last.data?.undoable && (
              <Button
                size="sm"
                variant="outline"
                disabled={Boolean(busyJob) || undoStructure.isPending}
                title={t('editor.structure.undoTitle', {
                  what:
                    last.data.axis === 'row'
                      ? t('editor.structure.rowLabel', { row: last.data.indexes.join('، ') })
                      : t('editor.structure.colLabel', {
                          col: last.data.indexes.map(columnLetter).join('، '),
                        }),
                })}
                onClick={() => {
                  const id = last.data?.id;
                  if (!id) return;
                  setStatus('');
                  undoStructure.mutate(id, {
                    onSuccess: (r) => {
                      setUndoJob(r.jobId);
                    },
                    onError: (error) => {
                      setStatus(problemText(error, t));
                    },
                  });
                }}
              >
                <RotateCcw aria-hidden />
                {t('editor.structure.undoButton')}
              </Button>
            )}
            <Button
              size="sm"
              variant="ghost"
              disabled={Boolean(busyJob) || f?.format === 'xls'}
              onClick={() => {
                setRestoreOpen(true);
              }}
            >
              <History aria-hidden />
              {t('editor.restore.button')}
            </Button>
            {onNavigate && (
              <>
                <span className="mx-1 hidden h-6 w-px bg-border sm:inline-block" aria-hidden />
                <div className="flex flex-wrap items-center gap-1">
                  <Button
                    type="button"
                    size="sm"
                    variant="ghost"
                    className="text-xs"
                    onClick={() => {
                      onNavigate('cleaning');
                    }}
                  >
                    <Sparkles className="size-3.5 text-primary" aria-hidden />
                    {t('nav.cleaning')}
                  </Button>
                  <Button
                    type="button"
                    size="sm"
                    variant="ghost"
                    className="text-xs"
                    onClick={() => {
                      onNavigate('validation');
                    }}
                  >
                    <SpellCheck className="size-3.5 text-primary" aria-hidden />
                    {t('nav.validation')}
                  </Button>
                  <Button
                    type="button"
                    size="sm"
                    variant="ghost"
                    className="text-xs"
                    onClick={() => {
                      onNavigate('matching');
                    }}
                  >
                    <GitCompareArrows className="size-3.5 text-primary" aria-hidden />
                    {t('nav.matching')}
                  </Button>
                  <Button
                    type="button"
                    size="sm"
                    variant="ghost"
                    className="text-xs"
                    onClick={() => {
                      onNavigate('exports');
                    }}
                  >
                    <Download className="size-3.5 text-primary" aria-hidden />
                    {t('nav.exports')}
                  </Button>
                </div>
              </>
            )}
          </div>
        </div>
        {(busyJob || status) && (
          <p role="status" aria-live="polite" className="text-xs font-medium text-primary">
            {busyJob
              ? busyJob === structureState || busyJob === undoState
                ? t('editor.structure.running')
                : t(busyJob.stageKey ?? 'editor.save.running', { defaultValue: t('editor.save.running') })
              : status}
          </p>
        )}
        <ProblemMessage error={save.error ?? file.error ?? sheets.error} />
      </CardHeader>
      <CardContent className="space-y-3 pt-4">
        {sheet && f && sheet.kind !== 'chartsheet' && (
          <div role="tabpanel" aria-label={sheet.name}>
            <SheetEditor
              key={`${sheet.id}-${String(layout)}`}
              sheet={sheet}
              file={f}
              workspaceId={workspaceId}
              revision={revision}
              onChanged={changed}
              onHistoryStep={historyStep}
              onDeleteStructure={
                busyJob
                  ? undefined
                  : (target) => {
                      setStatus('');
                      setStructureTarget(target);
                    }
              }
              initialRef={target && target.worksheetId === sheet.id ? target.ref : undefined}
            />
          </div>
        )}
        {sheet?.kind === 'chartsheet' && (
          <p className="text-sm text-muted-foreground">{t('editor.chartsheet')}</p>
        )}
      </CardContent>

      {/* Excel-style Bottom Worksheet Tabs */}
      {list.length > 0 && (
        <div
          role="tablist"
          aria-label={t('inspector.sheets.title')}
          className="flex flex-wrap items-center gap-1 border-t border-border bg-muted/45 px-3 py-1.5"
        >
          {list.map((s, i) => {
            const isSelected = sheet?.id === s.id;
            return (
              <button
                key={s.id}
                type="button"
                role="tab"
                aria-selected={isSelected}
                className={cn(
                  'rounded-md border px-3 py-1 text-xs font-medium transition-all outline-none focus-visible:ring-2 focus-visible:ring-ring',
                  isSelected
                    ? 'border-primary/40 border-b-2 border-b-primary bg-card font-semibold text-primary shadow-2xs'
                    : 'border-transparent text-muted-foreground hover:bg-card/70 hover:text-foreground',
                )}
                onClick={() => {
                  setActive(i);
                }}
              >
                <bdi>{s.name}</bdi>
              </button>
            );
          })}
        </div>
      )}
      <StructureDeleteDialog
        fileId={fileId}
        workspaceId={workspaceId}
        target={structureTarget}
        onClose={() => {
          setStructureTarget(null);
        }}
        onStarted={setStructureJob}
      />
      <RestoreDialog
        open={restoreOpen}
        fileId={fileId}
        workspaceId={workspaceId}
        onClose={() => {
          setRestoreOpen(false);
        }}
        onStarted={setRestoreJob}
      />
    </Card>
  );
}
