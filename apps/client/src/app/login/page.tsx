'use client';

import { useRouter } from 'next/navigation';
import { useEffect } from 'react';

import { ThemeToggle } from '@/components/theme-toggle';
import { Spinner } from '@/components/ui/spinner';
import { AuthForm } from '@/features/auth/auth-forms';
import { useAuth } from '@/features/auth/auth-provider';

export default function LoginPage() {
  const { status } = useAuth();
  const router = useRouter();

  useEffect(() => {
    if (status === 'authenticated') {
      router.replace('/dashboard');
    }
  }, [status, router]);

  if (status === 'loading' || status === 'authenticated') {
    return (
      <main className="grid min-h-screen place-items-center p-6">
        <Spinner label="Checking your session…" />
      </main>
    );
  }

  return (
    <main className="grid min-h-screen place-items-center px-4 py-10">
      <div className="absolute right-4 top-4">
        <ThemeToggle />
      </div>
      <div className="w-full max-w-md rounded-2xl border border-border bg-surface p-6 shadow-panel sm:p-8">
        <div className="mb-6 space-y-2">
          <span
            aria-hidden="true"
            className="grid h-10 w-10 place-items-center rounded-xl bg-accent text-sm font-bold text-accent-ink"
          >
            CI
          </span>
          <h1 className="text-2xl font-semibold tracking-tight">Sign in to Codebase Intelligence</h1>
          <p className="text-sm text-muted">
            Ask evidence-grounded questions about your indexed public repositories.
          </p>
        </div>
        <AuthForm mode="login" />
        <p className="mt-6 border-t border-border pt-4 text-xs text-muted">
          Chat generation requires a configured model provider. Repository indexing, citations,
          history search, and conversation management remain available without one.
        </p>
      </div>
    </main>
  );
}
