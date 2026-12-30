'use client';

import { Badge } from '@/components/ui/badge';
import type { ChatCitation } from '@/types';

const EXCERPT_LIMIT = 240;

function excerpt(content: string): string {
  const compact = content.replace(/\s+/g, ' ').trim();
  if (compact.length <= EXCERPT_LIMIT) return compact;
  return `${compact.slice(0, EXCERPT_LIMIT)}…`;
}

export function CitationCard({
  citation,
  index,
  onOpen,
}: {
  citation: ChatCitation;
  index: number;
  onOpen: (citation: ChatCitation) => void;
}) {
  const location =
    citation.path && citation.start_line != null && citation.end_line != null
      ? `${citation.path}:${citation.start_line}-${citation.end_line}`
      : citation.path ?? citation.title;
  const inspectable =
    Boolean(citation.path) && citation.start_line != null && citation.end_line != null;

  return (
    <div className="rounded-lg border border-border bg-surface p-3">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0">
          <p className="flex items-center gap-2 text-xs font-medium text-ink">
            <span className="grid h-5 w-5 place-items-center rounded-full bg-accent/15 text-[11px] text-accent">
              {index + 1}
            </span>
            <span className="truncate">{location}</span>
          </p>
          <div className="mt-1 flex flex-wrap items-center gap-1.5">
            <Badge tone="accent">{citation.source_type}</Badge>
            <span className="text-[11px] text-muted">score {citation.score.toFixed(2)}</span>
            {citation.files.slice(0, 3).map((file) => (
              <Badge key={`${file.path}-${file.status}`} tone="neutral">
                {file.path.split('/').pop() ?? file.path} · {file.status}
              </Badge>
            ))}
          </div>
        </div>
        {inspectable ? (
          <button
            type="button"
            onClick={() => onOpen(citation)}
            className="shrink-0 rounded-md border border-border px-2 py-1 text-xs font-medium text-accent hover:bg-elevated"
          >
            View source
          </button>
        ) : citation.source_url ? (
          <a
            href={citation.source_url}
            target="_blank"
            rel="noreferrer noopener"
            className="shrink-0 rounded-md border border-border px-2 py-1 text-xs font-medium text-accent hover:bg-elevated"
          >
            Public link
          </a>
        ) : null}
      </div>
      <p className="mt-2 line-clamp-3 text-xs leading-5 text-muted">{excerpt(citation.content)}</p>
    </div>
  );
}
