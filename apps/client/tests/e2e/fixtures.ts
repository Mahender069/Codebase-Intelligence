import { expect, type Page, type Route } from '@playwright/test';

import type {
  ChatCitation,
  Conversation,
  ConversationSummary,
  Repository,
} from '../../src/types';

const API_ORIGIN = 'http://localhost:8000';
const REPOSITORY_ID = 'repo-1';
const CONVERSATION_ID = 'conv-1';
const ASSISTANT_MESSAGE_ID = 'assistant-msg-1';

const USER = {
  id: 'user-1',
  email: 'dev@example.com',
  tenant_id: 'tenant-1',
};

const SOURCE_CITATION: ChatCitation = {
  evidence_id: 'evidence-1',
  source_type: 'code',
  title: 'app/main.py',
  content: 'The FastAPI application configures middleware and routers in app/main.py.',
  source_url: 'https://github.com/example/project/blob/main/app/main.py',
  path: 'app/main.py',
  start_line: 1,
  end_line: 8,
  score: 0.91,
  files: [],
};

export type MockState = {
  repositories: Repository[];
  conversations: ConversationSummary[];
  conversationMessages: Conversation['messages'];
  chatMode: 'answer' | 'unavailable';
  refreshAllowed: boolean;
  feedback: { message_id: string; rating: number; comment: string | null } | null;
  sourceRequests: string[];
};

type MockOptions = {
  repositories?: Repository[];
  conversations?: ConversationSummary[];
  conversationMessages?: Conversation['messages'];
  chatMode?: 'answer' | 'unavailable';
  refreshAllowed?: boolean;
  citation?: ChatCitation;
};

function corsHeaders(route: Route): Record<string, string> {
  const origin = route.request().headers().origin ?? 'http://localhost:3000';
  return {
    'Access-Control-Allow-Origin': origin,
    'Access-Control-Allow-Credentials': 'true',
    'Access-Control-Allow-Methods': 'GET,POST,DELETE,OPTIONS',
    'Access-Control-Allow-Headers':
      'authorization, content-type, x-csrf-token, accept, x-request-id',
    'Access-Control-Max-Age': '600',
    Vary: 'Origin',
  };
}

function json(route: Route, status: number, body: unknown, extra: Record<string, string> = {}) {
  return route.fulfill({
    status,
    headers: {
      ...corsHeaders(route),
      'Content-Type': 'application/json',
      ...extra,
    },
    body: body === undefined ? '' : JSON.stringify(body),
  });
}

function empty(route: Route, status = 204) {
  return route.fulfill({ status, headers: corsHeaders(route), body: '' });
}

function authPayload() {
  return {
    access_token: 'test-access-token',
    token_type: 'bearer',
    expires_in: 900,
    csrf_token: 'test-csrf-token',
    user: USER,
  };
}

function sseBody(citation: ChatCitation): string {
  const events = [
    { event: 'meta', data: { conversation_id: CONVERSATION_ID, trace_id: 'trace-1' } },
    {
      event: 'progress',
      data: { node: 'retrieve', step: 1, tool: 'search_code' },
    },
    {
      event: 'progress',
      data: { node: 'grade_evidence', step: 2, tool: null },
    },
    {
      event: 'answer',
      data: {
        message_id: ASSISTANT_MESSAGE_ID,
        answer:
          'Authentication is enforced in `AuthMiddleware` before request handlers run. ' +
          'The middleware validates the bearer token and resolves the tenant [1].',
        citations: [citation],
        insufficient: false,
        usage: {
          provider: 'test-provider',
          model: 'test-model',
          input_tokens: 120,
          output_tokens: 42,
          cost_usd: 0,
        },
      },
    },
    {
      event: 'complete',
      data: {
        conversation_id: CONVERSATION_ID,
        trace_id: 'trace-1',
        status: 'completed',
      },
    },
  ];
  return events
    .map(
      (item, index) =>
        `id: ${index + 1}\nevent: ${item.event}\ndata: ${JSON.stringify(item.data)}\n\n`,
    )
    .join('');
}

export async function installApiMocks(
  page: Page,
  options: MockOptions = {},
): Promise<MockState> {
  const citation = options.citation ?? SOURCE_CITATION;
  const state: MockState = {
    repositories: options.repositories ?? [],
    conversations: options.conversations ?? [],
    conversationMessages: options.conversationMessages ?? [],
    chatMode: options.chatMode ?? 'answer',
    refreshAllowed: options.refreshAllowed ?? false,
    feedback: null,
    sourceRequests: [],
  };

  await page.route(`${API_ORIGIN}/**`, async (route) => {
    const request = route.request();
    if (request.method() === 'OPTIONS') {
      await route.fulfill({ status: 204, headers: corsHeaders(route), body: '' });
      return;
    }

    const url = new URL(request.url());
    const path = url.pathname;
    const method = request.method();

    if (path === '/api/v1/auth/csrf' && method === 'GET') {
      await json(route, 200, { csrf_token: 'test-csrf-token' });
      return;
    }
    if (path === '/api/v1/auth/refresh' && method === 'POST') {
      if (state.refreshAllowed) {
        await json(route, 200, authPayload());
      } else {
        await json(route, 401, { detail: 'Refresh session required' });
      }
      return;
    }
    if (path === '/api/v1/auth/login' && method === 'POST') {
      await json(route, 200, authPayload());
      return;
    }
    if (path === '/api/v1/auth/register' && method === 'POST') {
      await json(route, 200, authPayload());
      return;
    }
    if ((path === '/api/v1/auth/logout' || path === '/api/v1/auth/logout-all') && method === 'POST') {
      await empty(route);
      return;
    }

    if (path === '/api/v1/repositories' && method === 'GET') {
      await json(route, 200, state.repositories);
      return;
    }
    if (path === '/api/v1/repositories' && method === 'POST') {
      const payload = request.postDataJSON() as {
        repo_url: string;
        include_history: boolean;
      };
      const repository: Repository = {
        id: REPOSITORY_ID,
        source_url: payload.repo_url,
        source_type: 'github_public',
        history_enabled: payload.include_history,
        last_indexed_at: new Date().toISOString(),
      };
      state.repositories = [
        repository,
        ...state.repositories.filter((item) => item.id !== REPOSITORY_ID),
      ];
      await json(route, 202, {
        id: repository.id,
        source_url: repository.source_url,
        source_type: repository.source_type,
        history_enabled: repository.history_enabled,
        job_id: 'job-1',
        status: 'queued',
        queued: 1,
      });
      return;
    }

    const ingestion = /^\/api\/v1\/repositories\/([^/]+)\/ingestion\/([^/]+)$/.exec(path);
    if (ingestion && method === 'GET') {
      await json(route, 200, {
        job_id: ingestion[2],
        repository_id: ingestion[1],
        status: 'completed',
        chunks: 120,
        stored: 120,
        crawled: 14,
        stage: 'complete',
        error_code: null,
        counts: { files_seen: 14, chunks_stored: 120 },
      });
      return;
    }

    const reindex = /^\/api\/v1\/repositories\/([^/]+)\/reindex$/.exec(path);
    if (reindex && method === 'POST') {
      await json(route, 202, {
        id: reindex[1],
        source_url: state.repositories[0]?.source_url ?? 'https://github.com/example/project',
        source_type: 'github_public',
        history_enabled: false,
        job_id: 'job-2',
        status: 'queued',
        queued: 1,
      });
      return;
    }

    const source = /^\/api\/v1\/repositories\/([^/]+)\/source$/.exec(path);
    if (source && method === 'GET') {
      state.sourceRequests.push(url.search);
      const requestedPath = url.searchParams.get('path') ?? 'app/main.py';
      const start = Number(url.searchParams.get('start_line') ?? 1);
      const end = Number(url.searchParams.get('end_line') ?? 8);
      await json(route, 200, {
        repository_id: source[1],
        path: requestedPath,
        start_line: start,
        end_line: end,
        fragments: [
          {
            path: requestedPath,
            start_line: start,
            end_line: end,
            content: 'from fastapi import FastAPI\n\napp = FastAPI()\n',
            symbol: null,
            language: 'python',
          },
        ],
      });
      return;
    }

    const repository = /^\/api\/v1\/repositories\/([^/]+)$/.exec(path);
    if (repository && method === 'DELETE') {
      state.repositories = state.repositories.filter((item) => item.id !== repository[1]);
      await empty(route);
      return;
    }

    if (path === '/api/v1/conversations' && method === 'GET') {
      await json(route, 200, state.conversations);
      return;
    }
    const conversation = /^\/api\/v1\/conversations\/([^/]+)$/.exec(path);
    if (conversation && method === 'GET') {
      await json(route, 200, {
        id: conversation[1],
        repository_id: REPOSITORY_ID,
        updated_at: new Date().toISOString(),
        messages: state.conversationMessages,
      });
      return;
    }
    if (conversation && method === 'DELETE') {
      state.conversations = state.conversations.filter((item) => item.id !== conversation[1]);
      await empty(route);
      return;
    }

    if (path === '/api/v1/feedback' && method === 'POST') {
      state.feedback = request.postDataJSON() as MockState['feedback'];
      await empty(route);
      return;
    }

    if (path === '/api/v1/chat/stream' && method === 'POST') {
      if (state.chatMode === 'unavailable') {
        await json(route, 503, { detail: 'No agent model provider has been selected' });
        return;
      }
      const payload = request.postDataJSON() as { query: string; conversation_id?: string };
      state.conversations = [
        {
          id: CONVERSATION_ID,
          repository_id: REPOSITORY_ID,
          updated_at: new Date().toISOString(),
        },
        ...state.conversations.filter((item) => item.id !== CONVERSATION_ID),
      ];
      state.conversationMessages = [
        { id: 'user-msg-1', role: 'user', content: payload.query, created_at: new Date().toISOString() },
        {
          id: ASSISTANT_MESSAGE_ID,
          role: 'assistant',
          content:
            'Authentication is enforced in `AuthMiddleware` before request handlers run. ' +
            'The middleware validates the bearer token and resolves the tenant [1].',
          created_at: new Date().toISOString(),
        },
      ];
      await route.fulfill({
        status: 200,
        headers: {
          ...corsHeaders(route),
          'Content-Type': 'text/event-stream',
          'Cache-Control': 'no-cache',
        },
        body: sseBody(citation),
      });
      return;
    }

    await json(route, 404, { detail: `Unhandled test route: ${method} ${path}` });
  });

  return state;
}

export async function login(page: Page): Promise<void> {
  await page.goto('/login');
  await expect(page.getByRole('heading', { name: /sign in/i })).toBeVisible();
  await page.getByLabel('Email').fill(USER.email);
  await page.getByLabel('Password').fill('correct-horse-battery');
  await page.getByRole('button', { name: 'Sign in' }).click();
  await expect(page).toHaveURL(/\/dashboard$/);
  await expect(page.getByRole('heading', { name: /workspace overview/i })).toBeVisible();
}

export const ids = {
  repository: REPOSITORY_ID,
  conversation: CONVERSATION_ID,
  assistantMessage: ASSISTANT_MESSAGE_ID,
  user: USER,
};
