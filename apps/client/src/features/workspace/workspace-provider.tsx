'use client';

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useRef,
  useState,
} from 'react';

import { useAuth } from '@/features/auth/auth-provider';
import { ApiError, conversationsApi, repositoriesApi } from '@/lib/api';
import type { ConversationSummary, Repository } from '@/types';

export type JobState = {
  jobId: string;
  repositoryId: string;
  status: string;
  chunks: number;
  crawled: number;
  errorCode: string | null;
  error?: string;
};

type WorkspaceContextValue = {
  repositories: Repository[];
  conversations: ConversationSummary[];
  jobs: Record<string, JobState>;
  loading: boolean;
  error: string | null;
  refreshRepositories: () => Promise<void>;
  refreshConversations: () => Promise<void>;
  trackJob: (repositoryId: string, jobId: string) => void;
  dismissJob: (repositoryId: string) => void;
};

const WorkspaceContext = createContext<WorkspaceContextValue | null>(null);
const TERMINAL_STATUSES = new Set(['completed', 'failed']);

function messageFor(error: unknown): string {
  if (error instanceof ApiError) return error.detail;
  return 'The workspace could not be loaded. Check the API connection.';
}

export function WorkspaceProvider({ children }: { children: React.ReactNode }) {
  const { status } = useAuth();
  const [repositories, setRepositories] = useState<Repository[]>([]);
  const [conversations, setConversations] = useState<ConversationSummary[]>([]);
  const [jobs, setJobs] = useState<Record<string, JobState>>({});
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const timers = useRef<Map<string, ReturnType<typeof setTimeout>>>(new Map());

  const refreshRepositories = useCallback(async () => {
    try {
      const result = await repositoriesApi.list();
      setRepositories(result);
      setError(null);
    } catch (caught) {
      if (caught instanceof ApiError && caught.status === 401) return;
      setError(messageFor(caught));
    }
  }, []);

  const refreshConversations = useCallback(async () => {
    try {
      const result = await conversationsApi.list();
      setConversations(result);
    } catch (caught) {
      if (caught instanceof ApiError && caught.status === 401) return;
      setError(messageFor(caught));
    }
  }, []);

  useEffect(() => {
    if (status !== 'authenticated') {
      if (status === 'unauthenticated') {
        setLoading(false);
        setRepositories([]);
        setConversations([]);
      }
      return;
    }
    setLoading(true);
    void Promise.all([refreshRepositories(), refreshConversations()]).finally(() =>
      setLoading(false),
    );
  }, [status, refreshRepositories, refreshConversations]);

  useEffect(() => {
    const activeTimers = timers.current;
    return () => {
      activeTimers.forEach((timer) => clearTimeout(timer));
      activeTimers.clear();
    };
  }, []);

  const trackJob = useCallback(
    (repositoryId: string, jobId: string) => {
      setJobs((current) => ({
        ...current,
        [repositoryId]: {
          jobId,
          repositoryId,
          status: 'queued',
          chunks: 0,
          crawled: 0,
          errorCode: null,
        },
      }));

      const existing = timers.current.get(repositoryId);
      if (existing) clearTimeout(existing);

      const tick = async () => {
        try {
          const status = await repositoriesApi.ingestionStatus(repositoryId, jobId);
          setJobs((current) => ({
            ...current,
            [repositoryId]: {
              jobId,
              repositoryId,
              status: status.status,
              chunks: status.chunks,
              crawled: status.crawled,
              errorCode: status.error_code,
            },
          }));
          if (!TERMINAL_STATUSES.has(status.status)) {
            timers.current.set(repositoryId, setTimeout(tick, 2_000));
            return;
          }
          timers.current.delete(repositoryId);
          await Promise.all([refreshRepositories(), refreshConversations()]);
        } catch (caught) {
          timers.current.delete(repositoryId);
          setJobs((current) => ({
            ...current,
            [repositoryId]: {
              ...(current[repositoryId] ?? {
                jobId,
                repositoryId,
                status: 'failed',
                chunks: 0,
                crawled: 0,
                errorCode: null,
              }),
              status: 'failed',
              error: messageFor(caught),
            },
          }));
        }
      };

      timers.current.set(repositoryId, setTimeout(tick, 1_200));
    },
    [refreshRepositories, refreshConversations],
  );

  const dismissJob = useCallback((repositoryId: string) => {
    setJobs((current) => {
      const next = { ...current };
      delete next[repositoryId];
      return next;
    });
  }, []);

  return (
    <WorkspaceContext.Provider
      value={{
        repositories,
        conversations,
        jobs,
        loading,
        error,
        refreshRepositories,
        refreshConversations,
        trackJob,
        dismissJob,
      }}
    >
      {children}
    </WorkspaceContext.Provider>
  );
}

export function useWorkspace(): WorkspaceContextValue {
  const context = useContext(WorkspaceContext);
  if (!context) {
    throw new Error('useWorkspace must be used within WorkspaceProvider');
  }
  return context;
}
