import {
  Activity,
  ChevronLeft,
  ChevronRight,
  Download,
  FileSpreadsheet,
  FolderOpen,
  GitCompareArrows,
  LayoutDashboard,
  Menu,
  ScrollText,
  Sparkles,
  SpellCheck,
  X,
  type LucideIcon,
} from 'lucide-react';
import { useEffect, useState, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';

import { Button } from '@/components/ui/button';
import { cn } from '@/lib/utils';

import { LanguageSwitcher } from './LanguageSwitcher';
import { ThemeSwitcher } from './ThemeSwitcher';

/** Pages in the vertical sidebar menu. */
export const PAGES = [
  'dashboard',
  'workspaces',
  'files',
  'cleaning',
  'validation',
  'matching',
  'exports',
  'audit',
  'system',
] as const;
export type Page = (typeof PAGES)[number];

const ICONS: Record<Page, LucideIcon> = {
  dashboard: LayoutDashboard,
  workspaces: FolderOpen,
  files: FileSpreadsheet,
  cleaning: Sparkles,
  validation: SpellCheck,
  matching: GitCompareArrows,
  exports: Download,
  audit: ScrollText,
  system: Activity,
};

const SECTIONS: readonly { key: 'overview' | 'quality' | 'governance'; pages: readonly Page[] }[] = [
  { key: 'overview', pages: ['dashboard', 'workspaces'] },
  { key: 'quality', pages: ['files', 'cleaning', 'validation', 'matching'] },
  { key: 'governance', pages: ['exports', 'audit', 'system'] },
];

function NavMenuList({
  page,
  collapsed,
  onSelect,
}: {
  page: Page;
  collapsed: boolean;
  onSelect: (p: Page) => void;
}) {
  const { t } = useTranslation();
  return (
    <div className="flex-1 space-y-5 overflow-y-auto px-3 py-4">
      {SECTIONS.map((section) => (
        <div key={section.key} className="space-y-1">
          {!collapsed && (
            <p className="px-3 pb-1 text-[11px] font-semibold tracking-wider text-muted-foreground uppercase">
              {t(`nav.sections.${section.key}`)}
            </p>
          )}
          <ul className="space-y-1">
            {section.pages.map((p) => {
              const Icon = ICONS[p];
              const current = page === p;
              const label = t(`nav.${p}`);
              return (
                <li key={p}>
                  <button
                    type="button"
                    aria-current={current ? 'page' : undefined}
                    title={collapsed ? label : undefined}
                    className={cn(
                      'group flex w-full items-center gap-3 rounded-lg px-3 py-2.5 text-sm transition-all outline-none focus-visible:ring-[3px] focus-visible:ring-ring',
                      collapsed ? 'justify-center px-2' : 'justify-start',
                      current
                        ? 'bg-primary font-semibold text-primary-foreground shadow-xs'
                        : 'font-medium text-sidebar-foreground/85 hover:bg-accent hover:text-accent-foreground',
                    )}
                    onClick={() => {
                      onSelect(p);
                    }}
                  >
                    <Icon
                      className={cn(
                        'size-[18px] shrink-0 transition-transform',
                        current
                          ? 'text-primary-foreground'
                          : 'text-muted-foreground group-hover:text-accent-foreground',
                      )}
                      aria-hidden
                    />
                    <span className={cn('truncate', collapsed && 'sr-only')}>{label}</span>
                  </button>
                </li>
              );
            })}
          </ul>
        </div>
      ))}
    </div>
  );
}

export function AppShell({
  children,
  page,
  onNavigate,
  wide = false,
  workspaceName,
}: {
  children: ReactNode;
  page: Page;
  onNavigate: (page: Page) => void;
  /** Full-width content (the grid editor). */
  wide?: boolean;
  /** The open workspace, shown in the sidebar & top bar so context is always visible. */
  workspaceName?: string | null;
}) {
  const { t, i18n } = useTranslation();
  const [collapsed, setCollapsed] = useState(false);
  const [mobileOpen, setMobileOpen] = useState(false);
  const isRtl = i18n.dir() === 'rtl';
  const ActiveIcon = ICONS[page];
  const width = wide ? 'max-w-[1680px]' : 'max-w-6xl';

  useEffect(() => {
    if (!mobileOpen) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setMobileOpen(false);
    };
    window.addEventListener('keydown', onKey);
    return () => {
      window.removeEventListener('keydown', onKey);
    };
  }, [mobileOpen]);

  const handleNavigate = (target: Page) => {
    setMobileOpen(false);
    onNavigate(target);
  };

  const CollapseChevron = isRtl
    ? collapsed
      ? ChevronLeft
      : ChevronRight
    : collapsed
      ? ChevronRight
      : ChevronLeft;

  return (
    <div className="flex min-h-screen w-full bg-background text-foreground">
      {/* Desktop Vertical Sidebar Menu */}
      <aside
        className={cn(
          'sticky top-0 z-30 hidden h-screen shrink-0 flex-col border-e border-sidebar-border bg-sidebar text-sidebar-foreground shadow-xs transition-[width] duration-200 lg:flex',
          collapsed ? 'w-[4.5rem]' : 'w-64',
        )}
      >
        {/* Brand Header */}
        <div
          className={cn(
            'flex h-16 items-center border-b border-sidebar-border px-3.5',
            collapsed ? 'justify-center' : 'justify-between gap-2',
          )}
        >
          <div className="flex min-w-0 items-center gap-2.5">
            <div className="flex size-10 shrink-0 items-center justify-center rounded-lg bg-[#0b162c] p-1 shadow-xs ring-1 ring-border/60">
              <img
                src="/brand/logo.png"
                alt="DataGuard Excel"
                className="h-7 w-auto select-none object-contain"
                draggable={false}
              />
            </div>
            {!collapsed && (
              <div className="min-w-0">
                <p className="truncate text-sm leading-tight font-bold tracking-tight" dir="ltr">
                  {t('app.name')}
                </p>
                <p className="truncate text-[11px] text-muted-foreground">{t('app.tagline')}</p>
              </div>
            )}
          </div>
          {!collapsed && (
            <Button
              type="button"
              size="icon-xs"
              variant="ghost"
              aria-label={t('nav.collapseSidebar')}
              title={t('nav.collapseSidebar')}
              onClick={() => {
                setCollapsed(true);
              }}
            >
              <CollapseChevron aria-hidden />
            </Button>
          )}
        </div>

        {collapsed && (
          <div className="flex justify-center border-b border-sidebar-border py-2">
            <Button
              type="button"
              size="icon-xs"
              variant="ghost"
              aria-label={t('nav.expandSidebar')}
              title={t('nav.expandSidebar')}
              onClick={() => {
                setCollapsed(false);
              }}
            >
              <CollapseChevron aria-hidden />
            </Button>
          </div>
        )}

        {/* Active Workspace Context Pill */}
        {!collapsed && (
          <div className="border-b border-sidebar-border px-3.5 py-3">
            <button
              type="button"
              onClick={() => {
                handleNavigate('workspaces');
              }}
              className="flex w-full items-center gap-2.5 rounded-lg border border-border bg-muted/60 px-3 py-2 text-start text-xs transition-colors hover:bg-accent focus-visible:outline-none focus-visible:ring-[3px] focus-visible:ring-ring"
            >
              <span
                className={cn(
                  'size-2.5 shrink-0 rounded-full',
                  workspaceName ? 'bg-success' : 'bg-muted-foreground/50',
                )}
                aria-hidden
              />
              <div className="min-w-0 flex-1">
                <p className="text-[11px] text-muted-foreground">{t('nav.workspace')}</p>
                <p className="truncate font-semibold text-foreground">
                  {workspaceName ? <bdi>{workspaceName}</bdi> : t('nav.noWorkspace')}
                </p>
              </div>
            </button>
          </div>
        )}

        {/* Vertical Navigation Menu */}
        <nav aria-label={t('nav.label')} className="flex min-h-0 flex-1 flex-col">
          <NavMenuList page={page} collapsed={collapsed} onSelect={handleNavigate} />
        </nav>

        {/* Sidebar Footer: Offline & Security Guarantee Badge */}
        {!collapsed && (
          <div className="border-t border-sidebar-border px-4 py-3 text-[11px] text-muted-foreground">
            <div className="flex items-center gap-2 font-medium text-foreground">
              <span className="size-2 rounded-full bg-success" aria-hidden />
              <span>{t('nav.offlineBadge')}</span>
            </div>
          </div>
        )}
      </aside>

      {/* Mobile Slide-Over Vertical Sidebar Drawer */}
      {mobileOpen && (
        <div
          className="fixed inset-0 z-50 flex lg:hidden"
          role="dialog"
          aria-modal="true"
          aria-label={t('nav.label')}
        >
          <div
            className="fixed inset-0 bg-black/60 backdrop-blur-[1px]"
            onClick={() => {
              setMobileOpen(false);
            }}
          />
          <aside className="relative z-10 flex h-full w-72 max-w-[85vw] flex-col border-e border-sidebar-border bg-sidebar text-sidebar-foreground shadow-xl">
            <div className="flex h-16 items-center justify-between gap-2 border-b border-sidebar-border px-4">
              <div className="flex min-w-0 items-center gap-2.5">
                <div className="flex size-9 shrink-0 items-center justify-center rounded-lg bg-[#0b162c] p-1">
                  <img src="/brand/logo.png" alt="DataGuard Excel" className="h-6 w-auto object-contain" />
                </div>
                <span className="truncate text-sm font-bold" dir="ltr">
                  {t('app.name')}
                </span>
              </div>
              <Button
                type="button"
                size="icon-sm"
                variant="ghost"
                aria-label={t('nav.closeMenu')}
                onClick={() => {
                  setMobileOpen(false);
                }}
              >
                <X aria-hidden />
              </Button>
            </div>
            <nav aria-label={t('nav.label')} className="flex min-h-0 flex-1 flex-col">
              <NavMenuList page={page} collapsed={false} onSelect={handleNavigate} />
            </nav>
          </aside>
        </div>
      )}

      {/* Main Content Area + Top Utility Bar */}
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-20 border-b border-border bg-card/95 shadow-2xs backdrop-blur supports-[backdrop-filter]:bg-card/85">
          <div
            className={cn(
              'mx-auto flex h-14 items-center justify-between gap-2 px-3 sm:px-6',
              width,
            )}
          >
            <div className="flex min-w-0 items-center gap-2.5">
              <Button
                type="button"
                size="icon-sm"
                variant="outline"
                className="shrink-0 lg:hidden"
                aria-label={t('nav.openMenu')}
                onClick={() => {
                  setMobileOpen(true);
                }}
              >
                <Menu aria-hidden />
              </Button>
              <div className="flex size-8 shrink-0 items-center justify-center rounded-md bg-[#0b162c] p-1 lg:hidden">
                <img src="/brand/logo.png" alt="" className="h-5 w-auto object-contain" />
              </div>
              <div className="flex min-w-0 items-center gap-2">
                <ActiveIcon className="hidden size-4 shrink-0 text-primary sm:block" aria-hidden />
                <span className="truncate text-sm font-semibold">{t(`nav.${page}`)}</span>
                {workspaceName && (
                  <span
                    className="hidden max-w-52 truncate rounded-full border border-border bg-muted px-2.5 py-0.5 text-xs md:inline-block"
                    title={workspaceName}
                  >
                    <span className="text-muted-foreground">{t('nav.workspace')}: </span>
                    <bdi className="font-semibold text-foreground">{workspaceName}</bdi>
                  </span>
                )}
              </div>
            </div>

            <div className="flex shrink-0 items-center gap-2">
              <ThemeSwitcher />
              <LanguageSwitcher />
            </div>
          </div>
        </header>

        <main className={cn('mx-auto w-full flex-1 px-3 py-5 sm:px-6 sm:py-7', width)}>{children}</main>
      </div>
    </div>
  );
}
