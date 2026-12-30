'use client';

import { useEffect, useState } from 'react';

import { Button } from '@/components/ui/button';

type Theme = 'light' | 'dark';

function currentTheme(): Theme {
  if (typeof document === 'undefined') return 'dark';
  return document.documentElement.dataset.theme === 'light' ? 'light' : 'dark';
}

export function ThemeToggle() {
  const [theme, setTheme] = useState<Theme>('dark');
  const [mounted, setMounted] = useState(false);

  useEffect(() => {
    setTheme(currentTheme());
    setMounted(true);
  }, []);

  function toggle() {
    const next: Theme = theme === 'dark' ? 'light' : 'dark';
    document.documentElement.dataset.theme = next;
    try {
      localStorage.setItem('theme', next);
    } catch {
      // Storage is optional; the current page still updates.
    }
    setTheme(next);
  }

  const currentLabel = mounted && theme === 'light' ? 'Light' : 'Dark';
  const nextLabel = currentLabel === 'Light' ? 'dark' : 'light';

  return (
    <Button
      variant="ghost"
      size="sm"
      onClick={toggle}
      aria-label={`${currentLabel}. Switch to ${nextLabel} theme`}
      title={`Switch to ${nextLabel} theme`}
    >
      <span aria-hidden="true">{currentLabel === 'Light' ? '◐' : '◑'}</span>
      <span className="hidden sm:inline">{currentLabel}</span>
    </Button>
  );
}
