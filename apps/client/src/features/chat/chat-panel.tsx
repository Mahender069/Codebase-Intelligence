'use client';

import { useRouter, useSearchParams } from 'next/navigation';
import { useCallback, useEffect, useRef, useState } from 'react';

import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { EmptyState } from '@/components/ui/empty-state';
import { Spinner } from '@/components/ui/spinner';
import { CitationCard } from '@/features/chat/citation-card';
import { FeedbackControls } from '@/features/chat/feedback-controls';
import { Markdown } from '@/features/chat/markdown';
import { SourceViewer } from '@/features/chat/source-viewer';
import { TracePanel } from '@/features/chat/trace-panel';
import { useWorkspace } from '@/features/workspace/workspace-provider';
import { ApiError, conversationsApi, streamChat } from '@/lib/api';
import type { ChatCitation, ChatProgressEvent, Repository } from '@/types';

type AssistantStatus = 'queued' | 'streaming' | 'done' | 'error' | 'cancelled';

type UserMessage = {
  kind: 'user';
  id: string;
  content: string;
};

type AssistantMessage = {
  kind: 'assistant';
  id: string;
  content: string;
  citations: ChatCitation[];
  messageId: string | null;
  progress: ChatProgressEvent[];
  traceId: string | null;
  status: AssistantStatus;
  insufficient: boolean;
  error?: string;
  usage?: {
    provider: string | null;
    model: string | null;
    input_tokens: number | null;
    output_tokens: number | null;
    cost_usd: number | null;
  };
};

type ChatMessage = UserMessage | AssistantMessage;

const SUGGESTIONS = [
  'Where is authentication enforced, and how does a request flow through it?',
  'Which modules handle repository ingestion and background jobs?',
  'Summarize the recent pull requests that changed data models.',
];

function friendlyError(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.status === 503) {
      return `${error.detail}. Configure an LLM provider (for example GEMINI_API_KEY) and restart the API to enable chat generation.`;
    }
    if (error.status === 429) {
      return 'Too many requests. Wait a moment and try again.';
    }
    return error.detail;
  }
  return 'The chat stream was interrupted. Check the API connection and try again.';
}

function assistantFromHistory(id: string, content: string): AssistantMessage {
  return {
    kind: 'assistant',
    id,
    content,
    citations: [],
    messageId: id,
    progress: [],
    traceId: null,
    status: 'done',
    insufficient: false,
  };
}

export function ChatPanel({ repository }: { repository: Repository }) {
  const router = useRouter();
  const searchParams = useSearchParams();
  const conversationParam = searchParams.get('conversation');
  const { refreshConversations } = useWorkspace();

  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [conversationId, setConversationId] = useState<string | null>(conversationParam);
  const [question, setQuestion] = useState('');
  const [streaming, setStreaming] = useState(false);
  const [historyLoading, setHistoryLoading] = useState(false);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [chatError, setChatError] = useState<string | null>(null);
  const [activeCitation, setActiveCitation] = useState<ChatCitation | null>(null);
  const [copiedId, setCopiedId] = useState<string | null>(null);

  const abortRef = useRef<AbortController | null>(null);
  const selfNavigated = useRef<string | null>(null);
  const bottomRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLTextAreaElement>(null);

  useEffect(() => {
    if (!conversationParam) {
      if (!streaming) {
        setConversationId(null);
        setMessages([]);
        setLoadError(null);
      }
      return;
    }
    if (selfNavigated.current === conversationParam) {
      selfNavigated.current = null;
      return;
    }

    let cancelled = false;
    setHistoryLoading(true);
    setLoadError(null);
    setChatError(null);
    conversationsApi
      .get(conversationParam)
      .then((conversation) => {
        if (cancelled) return;
        if (conversation.repository_id !== repository.id) {
          setLoadError('This conversation belongs to another repository.');
          setMessages([]);
          return;
        }
        setConversationId(conversation.id);
        setMessages(
          conversation.messages.map((message) =>
            message.role === 'user'
              ? { kind: 'user', id: message.id, content: message.content }
              : assistantFromHistory(message.id, message.content),
          ),
        );
      })
      .catch((error: unknown) => {
        if (cancelled) return;
        setLoadError(
          error instanceof ApiError ? error.detail : 'The conversation could not be loaded.',
        );
        setMessages([]);
      })
      .finally(() => {
        if (!cancelled) setHistoryLoading(false);
      });

    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [conversationParam, repository.id]);

  useEffect(() => {
    return () => abortRef.current?.abort();
  }, []);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ block: 'end' });
  }, [messages]);

  const updateAssistant = useCallback(
    (id: string, updater: (message: AssistantMessage) => AssistantMessage) => {
      setMessages((current) =>
        current.map((message) =>
          message.id === id && message.kind === 'assistant' ? updater(message) : message,
        ),
      );
    },
    [],
  );

  async function send(event?: React.FormEvent<HTMLFormElement>) {
    event?.preventDefault();
    const query = question.trim();
    if (!query || streaming || historyLoading) return;

    const timestamp = Date.now();
    const userMessage: UserMessage = {
      kind: 'user',
      id: `user-${timestamp}`,
      content: query,
    };
    const assistantMessage: AssistantMessage = {
      kind: 'assistant',
      id: `assistant-${timestamp}`,
      content: '',
      citations: [],
      messageId: null,
      progress: [],
      traceId: null,
      status: 'queued',
      insufficient: false,
    };

    setMessages((current) => [...current, userMessage, assistantMessage]);
    setQuestion('');
    setChatError(null);
    setStreaming(true);
    const controller = new AbortController();
    abortRef.current = controller;
    let metaSeen = false;
    let activeConversation = conversationId;

    try {
      await streamChat(
        {
          repository_id: repository.id,
          conversation_id: conversationId,
          query,
        },
        {
          signal: controller.signal,
          onEvent: (streamEvent) => {
            if (streamEvent.event === 'meta') {
              metaSeen = true;
              activeConversation = streamEvent.data.conversation_id;
              selfNavigated.current = streamEvent.data.conversation_id;
              setConversationId(streamEvent.data.conversation_id);
              updateAssistant(assistantMessage.id, (message) => ({
                ...message,
                status: 'streaming',
                traceId: streamEvent.data.trace_id,
              }));
              router.replace(
                `/repositories/${repository.id}?conversation=${streamEvent.data.conversation_id}`,
                { scroll: false },
              );
              void refreshConversations();
              return;
            }
            if (streamEvent.event === 'progress') {
              updateAssistant(assistantMessage.id, (message) => ({
                ...message,
                status: 'streaming',
                progress: [...message.progress, streamEvent.data],
              }));
              return;
            }
            if (streamEvent.event === 'answer') {
              updateAssistant(assistantMessage.id, (message) => ({
                ...message,
                content: streamEvent.data.answer,
                citations: streamEvent.data.citations,
                messageId: streamEvent.data.message_id,
                insufficient: streamEvent.data.insufficient,
                usage: streamEvent.data.usage,
                status: 'done',
              }));
              return;
            }
            if (streamEvent.event === 'complete') {
              activeConversation = streamEvent.data.conversation_id;
              setConversationId(streamEvent.data.conversation_id);
              updateAssistant(assistantMessage.id, (message) => ({
                ...message,
                status: message.status === 'done' ? 'done' : 'streaming',
              }));
              void refreshConversations();
              return;
            }
            if (streamEvent.event === 'error') {
              updateAssistant(assistantMessage.id, (message) => ({
                ...message,
                status: 'error',
                error: streamEvent.data.message,
                traceId: streamEvent.data.trace_id ?? message.traceId,
              }));
            }
          },
        },
      );
      if (activeConversation) setConversationId(activeConversation);
    } catch (caught) {
      if (caught instanceof DOMException && caught.name === 'AbortError') {
        updateAssistant(assistantMessage.id, (message) => ({
          ...message,
          status: 'cancelled',
          error: message.content ? undefined : 'Generation stopped.',
        }));
      } else if (!metaSeen) {
        setMessages((current) =>
          current.filter(
            (message) => message.id !== userMessage.id && message.id !== assistantMessage.id,
          ),
        );
        setChatError(friendlyError(caught));
      } else {
        updateAssistant(assistantMessage.id, (message) => ({
          ...message,
          status: 'error',
          error: friendlyError(caught),
        }));
      }
    } finally {
      setStreaming(false);
      abortRef.current = null;
      inputRef.current?.focus();
    }
  }

  function stop() {
    abortRef.current?.abort();
  }

  function startNewConversation() {
    abortRef.current?.abort();
    setMessages([]);
    setConversationId(null);
    setChatError(null);
    setLoadError(null);
    router.replace(`/repositories/${repository.id}`, { scroll: false });
    inputRef.current?.focus();
  }

  async function copy(message: AssistantMessage) {
    try {
      await navigator.clipboard.writeText(message.content);
      setCopiedId(message.id);
      setTimeout(() => setCopiedId(null), 1_500);
    } catch {
      setCopiedId(null);
    }
  }

  const busy = streaming || historyLoading;

  return (
    <section
      aria-labelledby="chat-heading"
      className="flex min-h-[70vh] flex-col rounded-2xl border border-border bg-surface shadow-panel"
    >
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-border px-4 py-3">
        <div>
          <h2 id="chat-heading" className="text-base font-semibold">
            Ask the codebase
          </h2>
          <p className="text-xs text-muted">
            Grounded answers with line-level citations from indexed evidence.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <Badge tone="neutral">RAG + trace</Badge>
          <Button variant="secondary" size="sm" onClick={startNewConversation}>
            New conversation
          </Button>
        </div>
      </div>

      <div className="flex-1 space-y-4 overflow-y-auto px-4 py-4">
        {historyLoading ? (
          <div className="grid min-h-48 place-items-center">
            <Spinner label="Loading conversation…" />
          </div>
        ) : loadError ? (
          <div role="alert" className="rounded-xl border border-danger/40 bg-danger/10 p-4 text-sm text-danger">
            {loadError}
            <Button variant="secondary" size="sm" className="ml-3" onClick={startNewConversation}>
              Start a new conversation
            </Button>
          </div>
        ) : messages.length === 0 ? (
          <div className="mx-auto max-w-2xl space-y-4 py-6">
            <EmptyState
              title="Start with a grounded question"
              description="Ask about architecture, authentication, ingestion, background jobs, or recent development history. Answers cite the exact files, lines, issues, or pull requests used."
            />
            <div className="flex flex-wrap justify-center gap-2">
              {SUGGESTIONS.map((suggestion) => (
                <button
                  key={suggestion}
                  type="button"
                  onClick={() => {
                    setQuestion(suggestion);
                    inputRef.current?.focus();
                  }}
                  className="rounded-full border border-border bg-elevated px-3 py-1.5 text-xs text-ink transition hover:border-accent"
                >
                  {suggestion}
                </button>
              ))}
            </div>
          </div>
        ) : (
          messages.map((message) =>
            message.kind === 'user' ? (
              <div key={message.id} className="flex justify-end">
                <div className="max-w-[85%] rounded-2xl rounded-br-md bg-accent px-4 py-2.5 text-sm text-accent-ink">
                  <p className="whitespace-pre-wrap">{message.content}</p>
                </div>
              </div>
            ) : (
              <article
                key={message.id}
                aria-label="Assistant answer"
                className="rounded-2xl rounded-bl-md border border-border bg-canvas/60 p-4"
              >
                <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
                  <p className="text-xs font-semibold uppercase tracking-wide text-muted">Assistant</p>
                  {message.status === 'streaming' || message.status === 'queued' ? (
                    <span className="flex items-center gap-2 text-xs text-muted" role="status">
                      <span className="h-2 w-2 animate-soft-pulse rounded-full bg-accent" />
                      {message.progress.at(-1)?.node
                        ? `Working · ${message.progress.at(-1)?.node}`
                        : 'Retrieving evidence'}
                    </span>
                  ) : null}
                </div>

                {message.content ? <Markdown>{message.content}</Markdown> : null}

                {!message.content && (message.status === 'queued' || message.status === 'streaming') ? (
                  <div className="flex items-center gap-2 py-2 text-sm text-muted">
                    <span className="h-2 w-2 animate-soft-pulse rounded-full bg-accent" />
                    Retrieving evidence and drafting an answer…
                  </div>
                ) : null}

                {message.insufficient ? (
                  <p className="mt-3 rounded-lg border border-warning/40 bg-warning/10 p-2 text-xs text-warning">
                    The indexed evidence was insufficient for a confident answer. Try a narrower
                    question or reindex with history enabled.
                  </p>
                ) : null}

                {message.error ? (
                  <p role="alert" className="mt-3 rounded-lg border border-danger/40 bg-danger/10 p-2 text-xs text-danger">
                    {message.error}
                  </p>
                ) : null}

                <TracePanel
                  progress={message.progress}
                  traceId={message.traceId}
                  status={message.status}
                />

                {message.citations.length ? (
                  <div className="mt-4">
                    <p className="mb-2 text-xs font-semibold uppercase tracking-wide text-muted">
                      Citations · {message.citations.length}
                    </p>
                    <div className="grid gap-2 sm:grid-cols-2">
                      {message.citations.map((citation, index) => (
                        <CitationCard
                          key={`${citation.evidence_id}-${index}`}
                          citation={citation}
                          index={index}
                          onOpen={setActiveCitation}
                        />
                      ))}
                    </div>
                  </div>
                ) : null}

                {message.content && message.status === 'done' ? (
                  <div className="mt-3 flex flex-wrap items-center gap-2 border-t border-border pt-2">
                    <Button variant="ghost" size="sm" onClick={() => void copy(message)}>
                      {copiedId === message.id ? 'Copied' : 'Copy answer'}
                    </Button>
                    {message.usage?.provider ? (
                      <span className="text-[11px] text-muted">
                        {message.usage.provider}
                        {message.usage.model ? ` · ${message.usage.model}` : ''}
                        {message.usage.output_tokens != null
                          ? ` · ${message.usage.output_tokens} output tokens`
                          : ''}
                      </span>
                    ) : null}
                  </div>
                ) : null}

                {message.status === 'done' || message.status === 'error' ? (
                  <FeedbackControls messageId={message.messageId} />
                ) : null}
              </article>
            ),
          )
        )}
        <div ref={bottomRef} />
      </div>

      <div className="border-t border-border p-3 sm:p-4">
        {chatError ? (
          <div role="alert" className="mb-3 rounded-lg border border-danger/40 bg-danger/10 p-3 text-sm text-danger">
            {chatError}
          </div>
        ) : null}
        <form onSubmit={send} className="flex items-end gap-2">
          <label htmlFor="chat-question" className="sr-only">
            Ask a question about this repository
          </label>
          <textarea
            id="chat-question"
            ref={inputRef}
            value={question}
            onChange={(event) => setQuestion(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) {
                event.preventDefault();
                void send();
              }
            }}
            rows={2}
            maxLength={2000}
            placeholder="Ask about architecture, authentication, ingestion, or history…"
            className="min-h-11 flex-1 resize-y rounded-xl border border-border bg-canvas px-3 py-2 text-sm text-ink outline-none placeholder:text-muted focus:border-accent"
            disabled={busy}
          />
          {streaming ? (
            <Button type="button" variant="danger" onClick={stop}>
              Stop
            </Button>
          ) : (
            <Button type="submit" disabled={busy || !question.trim()}>
              {historyLoading ? 'Loading…' : 'Send'}
            </Button>
          )}
        </form>
        <p className="mt-2 text-[11px] text-muted">
          Enter to send · Shift+Enter for a new line. Answers require a configured model provider;
          citations always point to indexed evidence.
        </p>
      </div>

      <SourceViewer
        citation={activeCitation}
        repositoryId={repository.id}
        onClose={() => setActiveCitation(null)}
      />
    </section>
  );
}
