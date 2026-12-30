'use client';

import { useId, useState } from 'react';

import { Button } from '@/components/ui/button';
import { ApiError, feedbackApi } from '@/lib/api';

export function FeedbackControls({ messageId }: { messageId: string | null }) {
  const commentId = useId();
  const [rating, setRating] = useState<-1 | 1 | null>(null);
  const [showComment, setShowComment] = useState(false);
  const [comment, setComment] = useState('');
  const [saved, setSaved] = useState(false);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function submit(value: -1 | 1) {
    if (!messageId) return;
    setPending(true);
    setError(null);
    try {
      await feedbackApi.submit({
        message_id: messageId,
        rating: value,
        comment: comment.trim() || null,
      });
      setRating(value);
      setSaved(true);
      setShowComment(false);
    } catch (caught) {
      setError(
        caught instanceof ApiError ? caught.detail : 'Feedback could not be saved.',
      );
    } finally {
      setPending(false);
    }
  }

  if (!messageId) {
    return (
      <p className="mt-2 text-[11px] text-muted">
        Feedback is unavailable until this response is stored.
      </p>
    );
  }

  return (
    <div className="mt-3 border-t border-border pt-2">
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-[11px] text-muted">Was this answer useful?</span>
        <Button
          variant={rating === 1 ? 'primary' : 'ghost'}
          size="sm"
          aria-pressed={rating === 1}
          disabled={pending}
          onClick={() => void submit(1)}
        >
          Helpful
        </Button>
        <Button
          variant={rating === -1 ? 'danger' : 'ghost'}
          size="sm"
          aria-pressed={rating === -1}
          disabled={pending}
          onClick={() => {
            setShowComment((current) => !current);
            setError(null);
          }}
        >
          Not helpful
        </Button>
        {saved ? (
          <span role="status" className="text-[11px] font-medium text-success">
            Feedback saved
          </span>
        ) : null}
      </div>

      {showComment ? (
        <div className="mt-2 space-y-2">
          <label htmlFor={commentId} className="text-[11px] text-muted">
            What was wrong? (optional)
          </label>
          <textarea
            id={commentId}
            value={comment}
            onChange={(event) => setComment(event.target.value)}
            maxLength={2000}
            rows={2}
            className="w-full rounded-lg border border-border bg-canvas px-2 py-1.5 text-xs text-ink outline-none focus:border-accent"
          />
          <Button
            variant="secondary"
            size="sm"
            disabled={pending}
            onClick={() => void submit(-1)}
          >
            {pending ? 'Saving…' : 'Submit feedback'}
          </Button>
        </div>
      ) : null}

      {error ? <p role="alert" className="mt-1 text-[11px] font-medium text-danger">{error}</p> : null}
    </div>
  );
}
