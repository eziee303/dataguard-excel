import { Moon, Sun } from 'lucide-react';
import { useTranslation } from 'react-i18next';

import { Button } from '@/components/ui/button';

import { useThemeStore } from './themeStore';

export function ThemeSwitcher({ compact = false }: { compact?: boolean }) {
  const { t } = useTranslation();
  const theme = useThemeStore((s) => s.theme);
  const toggleTheme = useThemeStore((s) => s.toggleTheme);
  const isDark = theme === 'dark';
  const actionLabel = t(isDark ? 'theme.switchToLight' : 'theme.switchToDark');
  const currentLabel = t(isDark ? 'theme.light' : 'theme.dark');

  return (
    <Button
      type="button"
      size={compact ? 'icon-sm' : 'sm'}
      variant="outline"
      aria-label={actionLabel}
      aria-pressed={isDark}
      title={actionLabel}
      className="gap-1.5 font-medium"
      onClick={toggleTheme}
    >
      {isDark ? (
        <Sun className="size-4 text-warning" aria-hidden />
      ) : (
        <Moon className="size-4 text-primary" aria-hidden />
      )}
      {!compact && <span className="hidden sm:inline">{currentLabel}</span>}
    </Button>
  );
}
