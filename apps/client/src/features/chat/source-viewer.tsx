'use client';

import { useCallback, useEffect, useRef, useState } from 'react';

import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Spinner } from '@/components/ui/spinner';
import { ApiError, repositoriesApi } from '@/lib/api';
import type { ChatCitation, RepositorySourceResponse } from '@/types';

type SourceViewerProps = {
  citation: ChatCitation | null;
  repositoryId: string;
  onClose: () => void;
};

function CodeFragment({
  content,
  startLine,
}: {
  content: string;
  startLine: number;
}) {
  const lines = content.replace(/\r\n/g, '\n').split('\n');
  return (
    <div className="overflow-x-auto rounded-lg border border-border bg-canvas">
      <pre className="min-w-full py-2 text-xs leading-5">
        <code>
          {lines.map((line, index) => (
            <span key={index} className="grid grid-cols-[3.5rem_1fr]">
              <span
                aria-hidden="true"
                className="select-none border-r border-border px-2 text-right text-muted"
              >
                {startLine + index}
              </span>
              <span className="whitespace-pre px-3">{line || ' '}</span>
            </span>
          ))}
        </code>
      </pre>
    </div>
  );
}

export function SourceViewer({ citation, repositoryId, onClose }: SourceViewerProps) {
  const [data, setData] = useState<RepositorySourceResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const closeRef = useRef<HTMLButtonElement>(null);
  const returnFocus = useRef<Element | null>(null);

  const load = useCallback(async () => {
    if (!citation || !citation.path || citation.start_line == null || citation.end_line == null) {
      return;
    }
    setLoading(true);
    setError(null);
    try {
      const result = await repositoriesApi.source(
        repositoryId,
        citation.path,
        citation.start_line,
        citation.end_line,
      );
      setData(result);
    } catch (caught) {
      setError(
        caught instanceof ApiError ? caught.detail : 'The source fragment could not be loaded.',
      );
    } finally {
      setLoading(false);
    }
  }, [citation, repositoryId]);

  useEffect(() => {
    if (!citation) return;
    returnFocus.current = document.activeElement;
    closeRef.current?.focus();
    setData(null);
    void load();
    const previousOverflow = document.body.style.overflow;
    document.body.style.overflow = 'hidden';
    return () => {
      document.body.style.overflow = previousOverflow;
      if (returnFocus.current instanceof HTMLElement) {
        returnFocus.current.focus();
      }
    };
  }, [citation, load]);

  useEffect(() => {
    if (!citation) return;
    function onKeyDown(event: KeyboardEvent) {
      if (event.key === 'Escape') onClose();
    }
    document.addEventListener('keydown', onKeyDown);
    return () => document.removeEventListener('keydown', onKeyDown);
  }, [citation, onClose]);

  if (!citation) return null;

  const range =
    citation.start_line != null && citation.end_line != null
      ? `${citation.path}:${citation.start_line}-${citation.end_line}`
      : citation.path;

  return (
    <div
      className="fixed inset-0 z-50 grid place-items-center bg-black/60 p-3 sm:p-6"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) onClose();
      }}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby="source-viewer-title"
        className="flex max-h-[88vh] w-full max-w-4xl flex-col overflow-hidden rounded-2xl border border-border bg-surface shadow-panel"
      >
        <div className="flex items-start justify-between gap-3 border-b border-border p-4">
          <div className="min-w-0">
            <h2 id="source-viewer-title" className="text-base font-semibold">
              Source fragment
            </h2>
            <p className="truncate text-xs text-muted">{range ?? citation.title}</p>
          </div>
          <div className="flex items-center gap-2">
            {citation.source_url ? (
              <a
                href={citation.source_url}
                target="_blank"
                rel="noreferrer noopener"
                className="text-xs font-medium text-accent hover:underline"
              >
                Public link
              </a>
            ) : null}
            <Button ref={closeRef} variant="ghost" size="sm" onClick={onClose} aria-label="Close source viewer">
              ✕
            </Button>
          </div>
        </div>

        <div className="flex-1 overflow-y-auto p-4">
          {loading ? (
            <div className="grid min-h-40 place-items-center">
              <Spinner label="Loading source…" />
            </div>
          ) : error ? (
            <div role="alert" className="rounded-lg border border-danger/40 bg-danger/10 p-3 text-sm text-danger">
              {error}
              <Button variant="secondary" size="sm" className="ml-3" onClick={() => void load()}>
                Retry
              </Button>
            </div>
          ) : data ? (
            <div className="space-y-3">
              <div className="flex flex-wrap items-center gap-2">
                <Badge tone="accent">{citation.source_type}</Badge>
                <span className="text-xs text-muted">Relevance {citation.score.toFixed(2)}</span>
              </div>
              {data.fragments.map((fragment, index) => (
                <section key={`${fragment.path}-${fragment.start_line}-${index}`} className="space-y-2">
                  <div className="flex flex-wrap items-center gap-2 text-xs text-muted">
                    <span className="font-medium text-ink">
                      {fragment.path}:{fragment.start_line}-{fragment.end_line}
                    </span>
                    {fragment.symbol ? <Badge>{fragment.symbol}</Badge> : null}
                    {fragment.language ? <Badge>{fragment.language}</Badge> : null}
                  </div>
                  <CodeFragment content={fragment.content} startLine={fragment.start_line} />
                </section>
              ))}
            </div>
          ) : (
            <p className="text-sm text-muted">No source content was returned.</p>
          )}
        </div>
      </div>
    </div>
  );
}
