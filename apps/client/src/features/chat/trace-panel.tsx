'use client';

import type { ChatProgressEvent } from '@/types';

export function TracePanel({
  progress,
  traceId,
  status,
}: {
  progress: ChatProgressEvent[];
  traceId: string | null;
  status: string;
}) {
  if (!progress.length && !traceId) return null;

  return (
    <details className="mt-3 rounded-lg border border-border bg-canvas/60">
      <summary className="cursor-pointer px-3 py-2 text-xs font-medium text-muted">
        Work trace · {progress.length} step{progress.length === 1 ? '' : 's'}
      </summary>
      <div className="space-y-2 border-t border-border px-3 py-2 text-xs">
        <ol className="space-y-1.5">
          {progress.map((entry, index) => (
            <li key={`${entry.step}-${entry.node}-${index}`} className="flex items-start gap-2 text-muted">
              <span className="mt-0.5 grid h-4 w-4 shrink-0 place-items-center rounded-full bg-elevated text-[10px] text-ink">
                {entry.step}
              </span>
              <span>
                <span className="font-medium text-ink">{entry.node}</span>
                {entry.tool ? <span> · {entry.tool}</span> : null}
              </span>
            </li>
          ))}
        </ol>
        <div className="flex flex-wrap items-center justify-between gap-2 border-t border-border pt-2 text-[11px] text-muted">
          <span>Final status: {status}</span>
          {traceId ? <span className="font-mono">trace {traceId}</span> : null}
        </div>
      </div>
    </details>
  );
}
