import { clearSession, getSession, setSession } from '@/lib/session';
import type {
  ApiErrorBody,
  AuthResponse,
  Conversation,
  ConversationSummary,
  FeedbackRequest,
  IngestionStatus,
  LoginRequest,
  RegisterRequest,
  Repository,
  RepositoryCreateRequest,
  RepositoryCreateResponse,
  RepositorySourceResponse,
  ChatStreamEvent,
} from '@/types';

const API_URL = (process.env.NEXT_PUBLIC_API_URL ?? 'http://localhost:8000').replace(/\/$/, '');

export class ApiError extends Error {
  readonly status: number;
  readonly detail: string;

  constructor(status: number, detail: string) {
    super(detail);
    this.name = 'ApiError';
    this.status = status;
    this.detail = detail;
  }
}

let refreshHandler: (() => Promise<boolean>) | null = null;

export function configureRefresh(handler: (() => Promise<boolean>) | null): void {
  refreshHandler = handler;
}

function errorDetail(payload: unknown, fallback: string): string {
  if (payload && typeof payload === 'object') {
    const body = payload as ApiErrorBody;
    if (typeof body.detail === 'string') return body.detail;
    if (Array.isArray(body.detail)) {
      const messages = body.detail
        .map((item) => (item && typeof item.msg === 'string' ? item.msg : null))
        .filter((item): item is string => Boolean(item));
      if (messages.length) return messages.join('; ');
    }
  }
  return fallback;
}

async function parseError(response: Response): Promise<ApiError> {
  let body: unknown = null;
  try {
    body = await response.json();
  } catch {
    body = null;
  }
  return new ApiError(
    response.status,
    errorDetail(body, response.statusText || 'The request failed.'),
  );
}

type RequestOptions = Omit<RequestInit, 'body'> & {
  body?: unknown;
  formData?: FormData;
  retryOnUnauthorized?: boolean;
};

async function request<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const { body, formData, retryOnUnauthorized = true, headers, ...init } = options;
  const requestHeaders = new Headers(headers);
  const session = getSession();
  if (session.accessToken) {
    requestHeaders.set('Authorization', `Bearer ${session.accessToken}`);
  }
  let payload: BodyInit | undefined;
  if (formData) {
    payload = formData;
  } else if (body !== undefined) {
    requestHeaders.set('Content-Type', 'application/json');
    payload = JSON.stringify(body);
  }

  const response = await fetch(`${API_URL}${path}`, {
    ...init,
    body: payload,
    headers: requestHeaders,
    credentials: 'include',
  });

  if (response.status === 401 && retryOnUnauthorized && refreshHandler) {
    const refreshed = await refreshHandler();
    if (refreshed) {
      return request<T>(path, { ...options, retryOnUnauthorized: false });
    }
  }
  if (!response.ok) {
    throw await parseError(response);
  }
  if (response.status === 204) {
    return undefined as T;
  }
  return (await response.json()) as T;
}

async function fetchCsrfToken(): Promise<string> {
  const response = await fetch(`${API_URL}/api/v1/auth/csrf`, {
    credentials: 'include',
    headers: { Accept: 'application/json' },
  });
  if (!response.ok) {
    throw await parseError(response);
  }
  const body = (await response.json()) as { csrf_token?: string };
  if (!body.csrf_token) {
    throw new ApiError(500, 'The API did not return a CSRF token.');
  }
  return body.csrf_token;
}

export async function refreshAuthSession(): Promise<AuthResponse | null> {
  const csrf = await fetchCsrfToken();
  const response = await fetch(`${API_URL}/api/v1/auth/refresh`, {
    method: 'POST',
    credentials: 'include',
    headers: { 'X-CSRF-Token': csrf },
  });
  if (response.status === 401 || response.status === 403) {
    clearSession();
    return null;
  }
  if (!response.ok) {
    throw await parseError(response);
  }
  const auth = (await response.json()) as AuthResponse;
  setSession({ accessToken: auth.access_token, csrfToken: auth.csrf_token, user: auth.user });
  return auth;
}

export const authApi = {
  async register(input: RegisterRequest): Promise<AuthResponse> {
    const response = await fetch(`${API_URL}/api/v1/auth/register`, {
      method: 'POST',
      credentials: 'include',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(input),
    });
    if (!response.ok) throw await parseError(response);
    const auth = (await response.json()) as AuthResponse;
    setSession({ accessToken: auth.access_token, csrfToken: auth.csrf_token, user: auth.user });
    return auth;
  },

  async login(input: LoginRequest): Promise<AuthResponse> {
    const response = await fetch(`${API_URL}/api/v1/auth/login`, {
      method: 'POST',
      credentials: 'include',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(input),
    });
    if (!response.ok) throw await parseError(response);
    const auth = (await response.json()) as AuthResponse;
    setSession({ accessToken: auth.access_token, csrfToken: auth.csrf_token, user: auth.user });
    return auth;
  },

  async logout(): Promise<void> {
    const csrf = getSession().csrfToken ?? (await fetchCsrfToken());
    await fetch(`${API_URL}/api/v1/auth/logout`, {
      method: 'POST',
      credentials: 'include',
      headers: { 'X-CSRF-Token': csrf },
    });
    clearSession();
  },

  async logoutAll(): Promise<void> {
    try {
      await request<void>('/api/v1/auth/logout-all', { method: 'POST' });
    } finally {
      clearSession();
    }
  },
};

export const repositoriesApi = {
  list: () => request<Repository[]>('/api/v1/repositories'),
  create: (input: RepositoryCreateRequest) =>
    request<RepositoryCreateResponse>('/api/v1/repositories', {
      method: 'POST',
      body: input,
    }),
  createArchive: (file: File) => {
    const formData = new FormData();
    formData.append('file', file);
    return request<RepositoryCreateResponse>('/api/v1/repositories/archive', {
      method: 'POST',
      formData,
    });
  },
  reindex: (repositoryId: string) =>
    request<RepositoryCreateResponse>(`/api/v1/repositories/${repositoryId}/reindex`, {
      method: 'POST',
    }),
  remove: (repositoryId: string) =>
    request<void>(`/api/v1/repositories/${repositoryId}`, { method: 'DELETE' }),
  ingestionStatus: (repositoryId: string, jobId: string) =>
    request<IngestionStatus>(
      `/api/v1/repositories/${repositoryId}/ingestion/${jobId}`,
    ),
  source: (repositoryId: string, path: string, startLine: number, endLine: number) => {
    const query = new URLSearchParams({
      path,
      start_line: String(startLine),
      end_line: String(endLine),
    });
    return request<RepositorySourceResponse>(
      `/api/v1/repositories/${repositoryId}/source?${query.toString()}`,
    );
  },
};

export const conversationsApi = {
  list: () => request<ConversationSummary[]>('/api/v1/conversations'),
  get: (conversationId: string) =>
    request<Conversation>(`/api/v1/conversations/${conversationId}`),
  remove: (conversationId: string) =>
    request<void>(`/api/v1/conversations/${conversationId}`, { method: 'DELETE' }),
};

export const feedbackApi = {
  submit: (input: FeedbackRequest) =>
    request<void>('/api/v1/feedback', { method: 'POST', body: input }),
};

type StreamOptions = {
  signal?: AbortSignal;
  onEvent: (event: ChatStreamEvent) => void;
};

export type ChatStreamRequest = {
  repository_id: string;
  conversation_id?: string | null;
  query: string;
};

async function performChatRequest(
  input: ChatStreamRequest,
  signal: AbortSignal | undefined,
  retry: boolean,
): Promise<Response> {
  const session = getSession();
  const response = await fetch(`${API_URL}/api/v1/chat/stream`, {
    method: 'POST',
    credentials: 'include',
    headers: {
      'Content-Type': 'application/json',
      Accept: 'text/event-stream',
      ...(session.accessToken ? { Authorization: `Bearer ${session.accessToken}` } : {}),
    },
    body: JSON.stringify(input),
    signal,
  });
  if (response.status === 401 && retry && refreshHandler) {
    const refreshed = await refreshHandler();
    if (refreshed) {
      return performChatRequest(input, signal, false);
    }
  }
  return response;
}

export async function streamChat(
  input: ChatStreamRequest,
  { signal, onEvent }: StreamOptions,
): Promise<void> {
  const response = await performChatRequest(input, signal, true);
  if (!response.ok) {
    throw await parseError(response);
  }
  if (!response.body) {
    throw new ApiError(502, 'The chat stream returned no body.');
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = '';
  let eventId = 0;

  const dispatch = (block: string) => {
    let eventName = 'message';
    const dataLines: string[] = [];
    for (const rawLine of block.split('\n')) {
      const line = rawLine.replace(/\r$/, '');
      if (line.startsWith('event:')) eventName = line.slice(6).trim();
      if (line.startsWith('data:')) dataLines.push(line.slice(5).trimStart());
      if (line.startsWith('id:')) {
        const parsed = Number(line.slice(3).trim());
        if (Number.isFinite(parsed)) eventId = parsed;
      }
    }
    if (!dataLines.length) return;
    try {
      const data = JSON.parse(dataLines.join('\n')) as unknown;
      onEvent({ id: eventId, event: eventName, data } as ChatStreamEvent);
    } catch {
      throw new ApiError(502, 'The chat stream returned malformed event data.');
    }
  };

  try {
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      let separator = buffer.indexOf('\n\n');
      while (separator >= 0) {
        const block = buffer.slice(0, separator);
        buffer = buffer.slice(separator + 2);
        if (block.trim()) dispatch(block);
        separator = buffer.indexOf('\n\n');
      }
    }
    buffer += decoder.decode();
    if (buffer.trim()) dispatch(buffer);
  } finally {
    reader.releaseLock();
  }
}

export { API_URL };

