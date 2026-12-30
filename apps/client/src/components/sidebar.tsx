'use client';

import Link from 'next/link';
import { usePathname, useRouter } from 'next/navigation';
import { useEffect, useState } from 'react';

import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { useAuth } from '@/features/auth/auth-provider';
import { useWorkspace } from '@/features/workspace/workspace-provider';

function formatDate(value: string): string {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return 'Unknown';
  return new Intl.DateTimeFormat(undefined, {
    month: 'short',
    day: 'numeric',
    hour: 'numeric',
    minute: '2-digit',
  }).format(date);
}

export function Sidebar({
  open,
  onClose,
}: {
  open: boolean;
  onClose: () => void;
}) {
  const pathname = usePathname();
  const router = useRouter();
  const { user, logout } = useAuth();
  const { repositories, conversations, jobs, loading } = useWorkspace();
  const [pendingLogout, setPendingLogout] = useState(false);

  useEffect(() => {
    onClose();
    // Close the mobile drawer after navigation.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [pathname]);

  async function handleLogout(allDevices: boolean) {
    setPendingLogout(true);
    try {
      await logout({ allDevices });
      router.push('/login');
    } finally {
      setPendingLogout(false);
    }
  }

  return (
    <>
      <div
        aria-hidden="true"
        onClick={onClose}
        className={`fixed inset-0 z-30 bg-black/50 transition-opacity lg:hidden ${
          open ? 'opacity-100' : 'pointer-events-none opacity-0'
        }`}
      />
      <aside
        id="workspace-sidebar"
        aria-label="Workspace navigation"
        className={`fixed inset-y-0 left-0 z-40 flex w-72 flex-col border-r border-border bg-surface/95 backdrop-blur transition-transform lg:translate-x-0 ${
          open ? 'translate-x-0' : '-translate-x-full'
        }`}
      >
        <div className="flex items-center justify-between gap-3 border-b border-border px-4 py-4">
          <Link href="/dashboard" className="flex items-center gap-2 font-semibold text-ink">
            <span
              aria-hidden="true"
              className="grid h-8 w-8 place-items-center rounded-lg bg-accent text-sm font-bold text-accent-ink"
            >
              CI
            </span>
            <span>Codebase Intelligence</span>
          </Link>
          <Button
            variant="ghost"
            size="sm"
            className="lg:hidden"
            onClick={onClose}
            aria-label="Close navigation"
          >
            ✕
          </Button>
        </div>

        <nav className="flex-1 space-y-6 overflow-y-auto px-3 py-4" aria-label="Repositories and conversations">
          <section aria-labelledby="repositories-heading">
            <div className="mb-2 flex items-center justify-between px-1">
              <h2 id="repositories-heading" className="text-xs font-semibold uppercase tracking-wide text-muted">
                Repositories
              </h2>
              <Link
                href="/dashboard#add-repository"
                className="rounded px-1 text-xs font-medium text-accent hover:underline"
              >
                Add
              </Link>
            </div>
            {loading ? (
              <div className="space-y-2 px-1" aria-hidden="true">
                <div className="skeleton h-8 w-full" />
                <div className="skeleton h-8 w-5/6" />
              </div>
            ) : repositories.length === 0 ? (
              <p className="px-1 text-sm text-muted">No repositories indexed yet.</p>
            ) : (
              <ul className="space-y-1">
                {repositories.map((repository) => {
                  const active = pathname === `/repositories/${repository.id}`;
                  const job = jobs[repository.id];
                  const pending = job && !['completed', 'failed'].includes(job.status);
                  return (
                    <li key={repository.id}>
                      <Link
                        href={`/repositories/${repository.id}`}
                        aria-current={active ? 'page' : undefined}
                        className={`block rounded-lg px-2 py-2 text-sm transition ${
                          active
                            ? 'bg-accent/10 font-medium text-accent'
                            : 'text-ink hover:bg-elevated'
                        }`}
                      >
                        <span className="block truncate">
                          {repository.source_url.replace('https://github.com/', '')}
                        </span>
                        <span className="mt-0.5 flex items-center gap-1.5 text-xs text-muted">
                          {repository.history_enabled ? <Badge tone="accent">history</Badge> : null}
                          {pending ? (
                            <span className="animate-soft-pulse text-warning">
                              {job?.status ?? 'indexing'}
                            </span>
                          ) : job?.status === 'failed' ? (
                            <span className="text-danger">failed</span>
                          ) : repository.last_indexed_at ? (
                            <span>Ready</span>
                          ) : (
                            <span>Waiting for index</span>
                          )}
                        </span>
                      </Link>
                    </li>
                  );
                })}
              </ul>
            )}
          </section>

          <section aria-labelledby="conversations-heading">
            <h2 id="conversations-heading" className="mb-2 px-1 text-xs font-semibold uppercase tracking-wide text-muted">
              Recent conversations
            </h2>
            {conversations.length === 0 ? (
              <p className="px-1 text-sm text-muted">No conversations yet.</p>
            ) : (
              <ul className="space-y-1">
                {conversations.slice(0, 12).map((conversation) => (
                  <li key={conversation.id}>
                    <Link
                      href={`/repositories/${conversation.repository_id}?conversation=${conversation.id}`}
                      className="block rounded-lg px-2 py-2 text-sm text-ink hover:bg-elevated"
                    >
                      <span className="block truncate">Conversation {conversation.id.slice(0, 8)}</span>
                      <span className="text-xs text-muted">{formatDate(conversation.updated_at)}</span>
                    </Link>
                  </li>
                ))}
              </ul>
            )}
          </section>
        </nav>

        <div className="space-y-3 border-t border-border px-4 py-4">
          <div className="text-xs text-muted">
            <p className="truncate font-medium text-ink">{user?.email}</p>
            <p className="truncate">Workspace {user?.tenant_id.slice(0, 8)}</p>
          </div>
          <div className="flex gap-2">
            <Button
              variant="secondary"
              size="sm"
              className="flex-1"
              disabled={pendingLogout}
              onClick={() => void handleLogout(false)}
            >
              Sign out
            </Button>
            <Button
              variant="ghost"
              size="sm"
              disabled={pendingLogout}
              onClick={() => void handleLogout(true)}
              title="Sign out of every device"
            >
              All devices
            </Button>
          </div>
        </div>
      </aside>
    </>
  );
}
