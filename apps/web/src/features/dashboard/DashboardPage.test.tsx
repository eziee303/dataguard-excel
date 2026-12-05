import { screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import '@/api/client';
import type { WorkspaceDashboardDto } from '@/api/client';
import { useActiveWorkspace } from '@/features/files/activeWorkspace';
import i18n from '@/i18n';
import { renderWithQuery } from '@/test/render';

import { DashboardPage } from './DashboardPage';

const sampleDashboard: WorkspaceDashboardDto = {
  workspaceId: 'ws-1',
  workspaceName: 'مساحة الرواتب',
  totalFiles: 2,
  totalWorksheets: 3,
  totalRecords: 120,
  totalColumns: 14,
  totalScannedCells: 640,
  criticalErrors: 4,
  warnings: 7,
  infos: 1,
  resolvedIssues: 5,
  ignoredIssues: 1,
  missingValues: 3,
  invalidValues: 2,
  incompleteNames: 2,
  pendingProposals: 6,
  approvedProposals: 2,
  rejectedProposals: 1,
  appliedProposals: 8,
  potentialDuplicates: 5,
  exactMatches: 3,
  similarityMatches: 2,
  unresolvedConflicts: 1,
  decidedMatchGroups: 4,
  executedOperations: 9,
  completedExports: 2,
  approvedChanges: 19,
  remainingIssues: 18,
  completionPct: 51.4,
  filesByStatus: { has_issues: 1, analyzed: 1 },
  generatedAt: '2026-12-01T10:00:00Z',
  latestValidationRunId: 'v-1',
  latestValidationAt: '2026-12-01T09:50:00Z',
  latestCleaningRunId: 'c-1',
  latestCleaningAt: '2026-12-01T09:52:00Z',
  latestMatchingRunId: 'm-1',
  latestMatchingAt: '2026-12-01T09:55:00Z',
  openIssues: 12,
  openMatchGroups: 1,
  totalActionableItems: 37,
  totalProposals: 17,
  files: [
    {
      id: 'file-1',
      displayName: 'employees.xlsx',
      format: 'xlsx',
      status: 'has_issues',
      compatibility: 'editable',
      versionNo: 2,
      worksheetCount: 2,
      recordCount: 80,
      scannedCells: 320,
      openIssues: 11,
      pendingProposals: 6,
    },
  ],
};

describe('DashboardPage', () => {
  beforeEach(async () => {
    await i18n.changeLanguage('ar');
    useActiveWorkspace.getState().setWorkspace(null);
  });

  it('prompts to open a workspace when none is active', async () => {
    const user = userEvent.setup();
    const navigated: string[] = [];
    renderWithQuery(
      <DashboardPage
        onNavigate={(p) => {
          navigated.push(p);
        }}
        onOpenEditor={() => undefined}
      />,
    );

    expect(screen.getByText('لوحة التحكم ومؤشرات الجودة')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'الانتقال إلى مساحات العمل' }));
    expect(navigated).toEqual(['workspaces']);
  });

  it('renders workspace KPIs, export links, and workbook table and navigates on card click', async () => {
    const user = userEvent.setup();
    useActiveWorkspace.getState().setWorkspace({
      id: 'ws-1',
      name: 'مساحة الرواتب',
    });

    vi.stubGlobal(
      'fetch',
      vi.fn(() =>
        Promise.resolve(
          new Response(JSON.stringify(sampleDashboard), {
            status: 200,
            headers: { 'Content-Type': 'application/json' },
          }),
        ),
      ),
    );

    const navigated: string[] = [];
    const openedFiles: string[] = [];
    renderWithQuery(
      <DashboardPage
        onNavigate={(p) => {
          navigated.push(p);
        }}
        onOpenEditor={(id) => {
          openedFiles.push(id);
        }}
      />,
    );

    expect(
      await screen.findByRole('progressbar', { name: 'نسبة اكتمال المعالجة وحسم الملاحظات' }),
    ).toHaveAttribute('aria-valuenow', '51.4');
    expect(screen.getByText('employees.xlsx')).toBeInTheDocument();
    expect(screen.getByText('مركز التقارير القابلة للتصدير')).toBeInTheDocument();

    // Verify executive summary export link
    const execLink = screen.getByRole('link', { name: 'التقرير التنفيذي (Excel)' });
    expect(execLink.getAttribute('href')).toContain('/api/v1/workspaces/ws-1/reports/export');

    // Click KPI card to jump to Validation
    await user.click(screen.getByRole('button', { name: /الأخطاء الحرجة المفتوحة/ }));
    expect(navigated).toContain('validation');

    // Click Open Editor button on workbook row
    await user.click(screen.getByRole('button', { name: 'فتح المحرر' }));
    expect(openedFiles).toEqual(['file-1']);
  });
});
