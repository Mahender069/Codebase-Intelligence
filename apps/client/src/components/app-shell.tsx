'use client';

import { useRouter } from 'next/navigation';
import { useEffect, useState } from 'react';

import { Sidebar } from '@/components/sidebar';
import { ThemeToggle } from '@/components/theme-toggle';
import { Button } from '@/components/ui/button';
import { Spinner } from '@/components/ui/spinner';
import { useAuth } from '@/features/auth/auth-provider';
import { WorkspaceProvider } from '@/features/workspace/workspace-provider';

function AuthGate({ children }: { children: React.ReactNode }) {
  const { status } = useAuth();
  const router = useRouter();

  useEffect(() => {
    if (status === 'unauthenticated') {
      router.replace('/login');
    }
  }, [status, router]);

  if (status !== 'authenticated') {
    return (
      <main className="grid min-h-screen place-items-center p-6">
        <div className="rounded-xl border border-border bg-surface px-6 py-5 shadow-panel">
          <Spinner label={status === 'loading' ? 'Restoring session…' : 'Redirecting to sign in…'} />
        </div>
      </main>
    );
  }
  return <>{children}</>;
}

export function AppShell({ children }: { children: React.ReactNode }) {
  const [sidebarOpen, setSidebarOpen] = useState(false);

  return (
    <AuthGate>
      <WorkspaceProvider>
        <a
          href="#main-content"
          className="absolute left-3 top-3 z-50 -translate-y-20 rounded-lg bg-accent px-3 py-2 text-sm font-medium text-accent-ink transition focus:translate-y-0"
        >
          Skip to content
        </a>
        <div className="min-h-screen lg:pl-72">
          <Sidebar open={sidebarOpen} onClose={() => setSidebarOpen(false)} />
          <header className="sticky top-0 z-20 flex items-center justify-between gap-3 border-b border-border bg-canvas/85 px-4 py-3 backdrop-blur">
            <div className="flex items-center gap-2">
              <Button
                variant="ghost"
                size="sm"
                className="lg:hidden"
                aria-label="Open navigation"
                aria-controls="workspace-sidebar"
                aria-expanded={sidebarOpen}
                onClick={() => setSidebarOpen(true)}
              >
                ☰
              </Button>
              <p className="text-sm font-medium text-muted">Codebase Q&amp;A workspace</p>
            </div>
            <ThemeToggle />
          </header>
          <main id="main-content" className="mx-auto w-full max-w-6xl px-4 py-6 sm:px-6 lg:py-8">
            {children}
          </main>
        </div>
      </WorkspaceProvider>
    </AuthGate>
  );
}
