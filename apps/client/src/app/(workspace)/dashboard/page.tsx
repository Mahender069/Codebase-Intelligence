'use client';

import Link from 'next/link';
import { useState } from 'react';

import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { EmptyState } from '@/components/ui/empty-state';
import { Spinner } from '@/components/ui/spinner';
import { RepositoryForm } from '@/features/repositories/repository-form';
import { useWorkspace } from '@/features/workspace/workspace-provider';
import { ApiError, repositoriesApi } from '@/lib/api';
import type { Repository } from '@/types';

function shortName(repository: Repository): string {
  return repository.source_url.replace('https://github.com/', '').replace(/\/$/, '');
}

function formatDate(value: string | null): string {
  if (!value) return 'Not indexed yet';
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return 'Unknown';
  return new Intl.DateTimeFormat(undefined, {
    dateStyle: 'medium',
    timeStyle: 'short',
  }).format(date);
}

function RepositoryCard({ repository }: { repository: Repository }) {
  const { jobs, trackJob, refreshRepositories, dismissJob } = useWorkspace();
  const [confirming, setConfirming] = useState(false);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const job = jobs[repository.id];
  const pendingJob = job && !['completed', 'failed'].includes(job.status);

  async function reindex() {
    setPending(true);
    setError(null);
    try {
      const result = await repositoriesApi.reindex(repository.id);
      trackJob(repository.id, result.job_id);
    } catch (caught) {
      setError(
        caught instanceof ApiError ? caught.detail : 'Reindex could not be queued.',
      );
    } finally {
      setPending(false);
    }
  }

  async function remove() {
    setPending(true);
    setError(null);
    try {
      await repositoriesApi.remove(repository.id);
      dismissJob(repository.id);
      await refreshRepositories();
    } catch (caught) {
      setError(
        caught instanceof ApiError ? caught.detail : 'The repository could not be deleted.',
      );
      setPending(false);
    }
  }

  return (
    <article className="rounded-xl border border-border bg-surface p-4 shadow-sm">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <h3 className="truncate font-semibold text-ink">{shortName(repository)}</h3>
          <p className="truncate text-xs text-muted">{repository.source_url}</p>
        </div>
        <div className="flex items-center gap-2">
          <Badge tone={repository.source_type === 'github_public' ? 'accent' : 'neutral'}>
            {repository.source_type === 'github_public' ? 'GitHub' : 'ZIP'}
          </Badge>
          {repository.history_enabled ? <Badge tone="success">History</Badge> : null}
        </div>
      </div>

      <dl className="mt-3 grid grid-cols-2 gap-2 text-xs text-muted">
        <div>
          <dt className="font-medium text-ink">Last indexed</dt>
          <dd>{formatDate(repository.last_indexed_at)}</dd>
        </div>
        <div>
          <dt className="font-medium text-ink">Workspace state</dt>
          <dd>{pendingJob ? `Indexing (${job.status})` : job?.status === 'failed' ? 'Failed' : 'Ready'}</dd>
        </div>
      </dl>

      {pendingJob ? (
        <div className="mt-3" aria-live="polite">
          <div className="h-1.5 overflow-hidden rounded-full bg-elevated">
            <div className="h-full w-1/2 animate-soft-pulse rounded-full bg-accent" />
          </div>
          <p className="mt-1 text-xs text-muted">
            {job.crawled} files seen · {job.chunks} chunks stored
          </p>
        </div>
      ) : null}

      {job?.status === 'completed' ? (
        <p className="mt-3 rounded-lg border border-success/30 bg-success/10 p-2 text-xs text-success">
          Indexed {job.chunks} chunks from {job.crawled} files.
        </p>
      ) : null}
      {job?.status === 'failed' ? (
        <p className="mt-3 rounded-lg border border-danger/30 bg-danger/10 p-2 text-xs text-danger">
          Indexing failed{job.errorCode ? ` (${job.errorCode})` : ''}.
          {job.error ? ` ${job.error}` : ''}
        </p>
      ) : null}
      {error ? (
        <p role="alert" className="mt-3 text-xs font-medium text-danger">
          {error}
        </p>
      ) : null}

      <div className="mt-4 flex flex-wrap items-center gap-2">
        <Link
          href={`/repositories/${repository.id}`}
          className="inline-flex min-h-8 items-center rounded-lg bg-accent px-3 text-sm font-medium text-accent-ink"
        >
          Open workspace
        </Link>
        <Button variant="secondary" size="sm" onClick={() => void reindex()} disabled={pending || Boolean(pendingJob)}>
          Reindex
        </Button>
        {confirming ? (
          <>
            <Button variant="danger" size="sm" onClick={() => void remove()} disabled={pending}>
              Confirm delete
            </Button>
            <Button variant="ghost" size="sm" onClick={() => setConfirming(false)} disabled={pending}>
              Cancel
            </Button>
          </>
        ) : (
          <Button variant="ghost" size="sm" onClick={() => setConfirming(true)} disabled={pending}>
            Delete
          </Button>
        )}
      </div>
    </article>
  );
}

export default function DashboardPage() {
  const { repositories, conversations, loading, error } = useWorkspace();

  if (loading) {
    return (
      <div className="grid min-h-[50vh] place-items-center">
        <Spinner label="Loading workspace…" />
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <header className="space-y-2">
        <h1 className="text-2xl font-semibold tracking-tight sm:text-3xl">Workspace overview</h1>
        <p className="max-w-2xl text-sm text-muted">
          Index a public repository, follow ingestion progress, then ask grounded questions with
          line-level citations.
        </p>
      </header>

      {error ? (
        <div role="alert" className="rounded-xl border border-danger/40 bg-danger/10 p-4 text-sm text-danger">
          {error}
        </div>
      ) : null}

      <section aria-label="Workspace metrics" className="grid gap-3 sm:grid-cols-3">
        <div className="rounded-xl border border-border bg-surface p-4">
          <p className="text-xs font-medium uppercase tracking-wide text-muted">Repositories</p>
          <p className="mt-1 text-2xl font-semibold">{repositories.length}</p>
        </div>
        <div className="rounded-xl border border-border bg-surface p-4">
          <p className="text-xs font-medium uppercase tracking-wide text-muted">Conversations</p>
          <p className="mt-1 text-2xl font-semibold">{conversations.length}</p>
        </div>
        <div className="rounded-xl border border-border bg-surface p-4">
          <p className="text-xs font-medium uppercase tracking-wide text-muted">Indexed with history</p>
          <p className="mt-1 text-2xl font-semibold">
            {repositories.filter((repository) => repository.history_enabled).length}
          </p>
        </div>
      </section>

      <RepositoryForm />

      <section aria-labelledby="repository-list-heading" className="space-y-3">
        <div className="flex items-center justify-between">
          <h2 id="repository-list-heading" className="text-lg font-semibold">
            Repositories
          </h2>
        </div>
        {repositories.length === 0 ? (
          <EmptyState
            title="No repositories yet"
            description="Add a public GitHub repository or upload a ZIP archive to start indexing."
            action={
              <Link href="#add-repository" className="text-sm font-medium text-accent hover:underline">
                Add your first repository
              </Link>
            }
          />
        ) : (
          <div className="grid gap-3 lg:grid-cols-2">
            {repositories.map((repository) => (
              <RepositoryCard key={repository.id} repository={repository} />
            ))}
          </div>
        )}
      </section>
    </div>
  );
}
