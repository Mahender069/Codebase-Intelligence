'use client';

import { useId, useState } from 'react';

import { Button } from '@/components/ui/button';
import { Field, TextInput } from '@/components/ui/field';
import { useWorkspace } from '@/features/workspace/workspace-provider';
import { ApiError, repositoriesApi } from '@/lib/api';
import { fieldErrors, repositorySchema } from '@/lib/validation';

export function RepositoryForm() {
  const { trackJob } = useWorkspace();
  const formId = useId();
  const [pending, setPending] = useState(false);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [status, setStatus] = useState<string | null>(null);
  const [archive, setArchive] = useState<File | null>(null);

  async function onSubmit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    setStatus(null);
    const data = new FormData(form);
    const parsed = repositorySchema.safeParse({
      repoUrl: String(data.get('repoUrl') ?? ''),
      includeHistory: data.get('includeHistory') === 'on',
    });
    if (!parsed.success) {
      setErrors(fieldErrors(parsed.error));
      return;
    }
    setErrors({});
    setPending(true);
    try {
      const result = await repositoriesApi.create({
        repo_url: parsed.data.repoUrl,
        include_history: parsed.data.includeHistory,
      });
      trackJob(result.id, result.job_id);
      setStatus(`Queued ${parsed.data.repoUrl} (${result.status}).`);
      form.reset();
    } catch (error) {
      setStatus(
        error instanceof ApiError
          ? error.detail
          : 'The repository could not be queued. Check the API connection.',
      );
    } finally {
      setPending(false);
    }
  }

  async function onArchiveUpload(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    if (!archive) {
      setStatus('Choose a ZIP archive first.');
      return;
    }
    setPending(true);
    setStatus(null);
    try {
      const result = await repositoriesApi.createArchive(archive);
      trackJob(result.id, result.job_id);
      setStatus(`Queued archive ${archive.name} (${result.status}).`);
      setArchive(null);
      form.reset();
    } catch (error) {
      setStatus(
        error instanceof ApiError
          ? error.detail
          : 'The archive could not be queued. Check the API connection and file limits.',
      );
    } finally {
      setPending(false);
    }
  }

  return (
    <section
      id="add-repository"
      aria-labelledby={`${formId}-heading`}
      className="rounded-2xl border border-border bg-surface p-5 shadow-panel sm:p-6"
    >
      <div className="mb-4">
        <h2 id={`${formId}-heading`} className="text-lg font-semibold">
          Add a repository
        </h2>
        <p className="mt-1 text-sm text-muted">
          Index a canonical public GitHub repository. History is opt-in and bounded to public
          issues, pull requests, comments, and commits.
        </p>
      </div>

      <form onSubmit={onSubmit} noValidate className="space-y-4">
        <Field
          label="Public GitHub repository URL"
          htmlFor={`${formId}-repo`}
          error={errors.repoUrl}
          hint="Example: https://github.com/owner/project"
        >
          <TextInput
            id={`${formId}-repo`}
            name="repoUrl"
            type="url"
            inputMode="url"
            placeholder="https://github.com/owner/project"
            invalid={Boolean(errors.repoUrl)}
            required
          />
        </Field>
        <label className="flex items-start gap-2 text-sm text-ink">
          <input
            type="checkbox"
            name="includeHistory"
            className="mt-0.5 h-4 w-4 rounded border-border text-accent"
          />
          <span>
            Include public development history
            <span className="block text-xs text-muted">
              Issues, pull requests, review comments, commits, and changed-file links.
            </span>
          </span>
        </label>
        <div className="flex flex-wrap items-center gap-3">
          <Button type="submit" disabled={pending}>
            {pending ? 'Queuing…' : 'Index repository'}
          </Button>
          <span className="text-xs text-muted">Only public sources; private credentials are not accepted.</span>
        </div>
      </form>

      <details className="mt-5 border-t border-border pt-4">
        <summary className="cursor-pointer text-sm font-medium text-ink">
          Or upload a ZIP archive
        </summary>
        <form onSubmit={onArchiveUpload} className="mt-3 flex flex-wrap items-center gap-3">
          <label className="sr-only" htmlFor={`${formId}-archive`}>
            ZIP archive
          </label>
          <input
            id={`${formId}-archive`}
            type="file"
            accept=".zip,application/zip"
            onChange={(event) => setArchive(event.target.files?.[0] ?? null)}
            className="block text-sm text-muted file:mr-3 file:rounded-lg file:border-0 file:bg-elevated file:px-3 file:py-2 file:text-sm file:font-medium file:text-ink"
          />
          <Button type="submit" variant="secondary" disabled={pending || !archive}>
            Upload ZIP
          </Button>
        </form>
      </details>

      {status ? (
        <p role="status" className="mt-4 rounded-lg border border-border bg-elevated p-3 text-sm text-ink">
          {status}
        </p>
      ) : null}
    </section>
  );
}
