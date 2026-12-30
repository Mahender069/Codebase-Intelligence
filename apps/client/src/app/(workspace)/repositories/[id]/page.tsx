'use client';

import Link from 'next/link';
import { useParams } from 'next/navigation';
import { Suspense, useState } from 'react';

import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { EmptyState } from '@/components/ui/empty-state';
import { Spinner } from '@/components/ui/spinner';
import { ChatPanel } from '@/features/chat/chat-panel';
import { useWorkspace } from '@/features/workspace/workspace-provider';
import { ApiError, repositoriesApi } from '@/lib/api';

function formatDate(value: string | null): string {
  if (!value) return 'Not indexed yet';
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return 'Unknown';
  return new Intl.DateTimeFormat(undefined, {
    dateStyle: 'medium',
    timeStyle: 'short',
  }).format(date);
}

function RepositoryWorkspace() {
  const params = useParams<{ id: string }>();
  const repositoryId = params.id;
  const { repositories, jobs, loading, trackJob } = useWorkspace();
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const repository = repositories.find((item) => item.id === repositoryId);
  const job = repository ? jobs[repository.id] : undefined;
  const pendingJob = job && !['completed', 'failed'].includes(job.status);

  async function reindex() {
    if (!repository) return;
    setPending(true);
    setError(null);
    try {
      const result = await repositoriesApi.reindex(repository.id);
      trackJob(repository.id, result.job_id);
    } catch (caught) {
      setError(caught instanceof ApiError ? caught.detail : 'Reindex could not be queued.');
    } finally {
      setPending(false);
    }
  }

  if (loading) {
    return (
      <div className="grid min-h-[50vh] place-items-center">
        <Spinner label="Loading repository…" />
      </div>
    );
  }

  if (!repository) {
    return (
      <EmptyState
        title="Repository not found"
        description="It may have been deleted, or it belongs to another workspace."
        action={
          <Link href="/dashboard" className="text-sm font-medium text-accent hover:underline">
            Back to dashboard
          </Link>
        }
      />
    );
  }

  const displayName = repository.source_url.replace('https://github.com/', '').replace(/\/$/, '');

  return (
    <div className="space-y-5">
      <header className="flex flex-wrap items-start justify-between gap-4">
        <div className="min-w-0 space-y-1.5">
          <div className="flex flex-wrap items-center gap-2">
            <Link href="/dashboard" className="text-xs font-medium text-muted hover:text-accent">
              ← Workspace
            </Link>
            <Badge tone={repository.source_type === 'github_public' ? 'accent' : 'neutral'}>
              {repository.source_type === 'github_public' ? 'GitHub' : 'ZIP archive'}
            </Badge>
            {repository.history_enabled ? <Badge tone="success">History enabled</Badge> : null}
            {pendingJob ? <Badge tone="warning">{job.status}</Badge> : null}
          </div>
          <h1 className="truncate text-2xl font-semibold tracking-tight">{displayName}</h1>
          <p className="text-xs text-muted">
            <a
              href={repository.source_url.startsWith('https://') ? repository.source_url : undefined}
              target="_blank"
              rel="noreferrer noopener"
              className={repository.source_url.startsWith('https://') ? 'hover:text-accent' : ''}
            >
              {repository.source_url}
            </a>
            <span> · Last indexed {formatDate(repository.last_indexed_at)}</span>
          </p>
        </div>
        <div className="flex items-center gap-2">
          <Button
            variant="secondary"
            size="sm"
            onClick={() => void reindex()}
            disabled={pending || Boolean(pendingJob)}
          >
            {pendingJob ? 'Indexing…' : 'Reindex'}
          </Button>
        </div>
      </header>

      {error ? (
        <div role="alert" className="rounded-lg border border-danger/40 bg-danger/10 p-3 text-sm text-danger">
          {error}
        </div>
      ) : null}

      {pendingJob ? (
        <div className="rounded-xl border border-border bg-surface p-3" aria-live="polite">
          <div className="h-1.5 overflow-hidden rounded-full bg-elevated">
            <div className="h-full w-1/2 animate-soft-pulse rounded-full bg-accent" />
          </div>
          <p className="mt-2 text-xs text-muted">
            {job.status} · {job.crawled} files seen · {job.chunks} chunks stored. Answers use the
            previous index until this job completes.
          </p>
        </div>
      ) : job?.status === 'completed' ? (
        <p className="rounded-xl border border-success/30 bg-success/10 p-3 text-xs text-success">
          Index updated: {job.chunks} chunks from {job.crawled} files.
        </p>
      ) : job?.status === 'failed' ? (
        <p className="rounded-xl border border-danger/30 bg-danger/10 p-3 text-xs text-danger">
          Indexing failed{job.errorCode ? ` (${job.errorCode})` : ''}. You can retry with reindex.
        </p>
      ) : null}

      <ChatPanel repository={repository} />
    </div>
  );
}

export default function RepositoryPage() {
  return (
    <Suspense
      fallback={
        <div className="grid min-h-[50vh] place-items-center">
          <Spinner label="Opening repository…" />
        </div>
      }
    >
      <RepositoryWorkspace />
    </Suspense>
  );
}
