import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it } from 'vitest';

import i18n from '@/i18n';

import { AppShell } from './AppShell';
import { ThemeSwitcher } from './ThemeSwitcher';
import { useThemeStore } from './themeStore';

describe('ThemeSwitcher & AppShell vertical sidebar menu', () => {
  beforeEach(async () => {
    window.localStorage.clear();
    useThemeStore.getState().setTheme('light');
    await i18n.changeLanguage('ar');
  });

  it('toggles between light mode and dark mode and persists to localStorage', async () => {
    const user = userEvent.setup();
    render(<ThemeSwitcher />);

    expect(document.documentElement.classList.contains('dark')).toBe(false);
    const btn = screen.getByRole('button', { name: 'تفعيل الوضع الداكن' });
    expect(btn).toHaveAttribute('aria-pressed', 'false');

    await user.click(btn);
    expect(document.documentElement.classList.contains('dark')).toBe(true);
    expect(window.localStorage.getItem('dataguard.theme')).toBe('dark');
    expect(screen.getByRole('button', { name: 'تفعيل الوضع الفاتح' })).toHaveAttribute(
      'aria-pressed',
      'true',
    );

    await user.click(screen.getByRole('button', { name: 'تفعيل الوضع الفاتح' }));
    expect(document.documentElement.classList.contains('dark')).toBe(false);
    expect(window.localStorage.getItem('dataguard.theme')).toBe('light');
  });

  it('renders vertical sidebar menu items, supports collapsing, and opens mobile drawer', async () => {
    const user = userEvent.setup();
    const visited: string[] = [];

    render(
      <AppShell
        page="dashboard"
        workspaceName="مساحة الاختبار"
        onNavigate={(p) => {
          visited.push(p);
        }}
      >
        <div>محتوى الشاشة</div>
      </AppShell>,
    );

    const nav = screen.getByRole('navigation', { name: 'التنقل الرئيسي' });
    expect(nav).toBeInTheDocument();

    // Inner content panel handles scrolling independently while sidebar & header stay fixed
    const scrollPanel = screen.getByTestId('main-scroll-panel');
    expect(scrollPanel).toHaveClass('overflow-y-auto');
    expect(scrollPanel).toContainElement(screen.getByText('محتوى الشاشة'));

    const dashboardBtn = screen.getByRole('button', { name: 'لوحة التحكم' });
    expect(dashboardBtn).toHaveAttribute('aria-current', 'page');

    await user.click(screen.getByRole('button', { name: 'التحقق' }));
    expect(visited).toContain('validation');

    // Collapse and expand desktop sidebar
    await user.click(screen.getByRole('button', { name: 'طي القائمة الجانبية' }));
    expect(screen.getByRole('button', { name: 'توسيع القائمة الجانبية' })).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'توسيع القائمة الجانبية' }));

    // Open and close mobile drawer
    await user.click(screen.getByRole('button', { name: 'فتح القائمة الجانبية' }));
    expect(screen.getByRole('dialog')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'إغلاق القائمة الجانبية' }));
  });
});
