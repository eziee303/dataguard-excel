import './styles/index.css';
import './i18n';

import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';

import { App } from './app/App';
import '@/api/client';
import { initTheme } from './components/layout/themeStore';

/**
 * Prevent accidental pinch-zoom / Ctrl+wheel / Ctrl+plus-minus browser zoom so the desktop-style
 * fixed shell, grid editor, and tables never distort while panning or scrolling.
 */
function lockViewportZoom(): void {
  window.addEventListener(
    'wheel',
    (e: WheelEvent) => {
      if (e.ctrlKey || e.metaKey) e.preventDefault();
    },
    { passive: false },
  );

  window.addEventListener(
    'keydown',
    (e: KeyboardEvent) => {
      if (!(e.ctrlKey || e.metaKey)) return;
      if (
        e.key === '+' ||
        e.key === '-' ||
        e.key === '=' ||
        e.key === '_' ||
        e.key === '0' ||
        e.code === 'NumpadAdd' ||
        e.code === 'NumpadSubtract' ||
        e.code === 'Numpad0'
      ) {
        e.preventDefault();
      }
    },
    { passive: false },
  );

  for (const ev of ['gesturestart', 'gesturechange', 'gestureend'] as const) {
    window.addEventListener(
      ev,
      (e) => {
        e.preventDefault();
      },
      { passive: false },
    );
  }
}

initTheme();
lockViewportZoom();

const root = document.getElementById('root');
if (!root) throw new Error('Root element #root not found');

createRoot(root).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
