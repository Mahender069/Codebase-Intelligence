import type { components } from './api-schema';

type Schemas = components['schemas'];

export type AuthUser = Schemas['AuthUser'];
export type AuthResponse = Schemas['AuthResponse'];
export type LoginRequest = Schemas['LoginRequest'];
export type RegisterRequest = Schemas['RegisterRequest'];
export type Repository = Schemas['RepositoryResponse'];
export type RepositoryCreateResponse = Schemas['RepositoryCreateResponse'];
export type RepositoryCreateRequest = Schemas['RepositoryCreateRequest'];
export type ConversationSummary = Schemas['ConversationSummaryResponse'];
export type ConversationMessage = Schemas['ConversationMessageResponse'];
export type Conversation = Schemas['ConversationResponse'];
export type FeedbackRequest = Schemas['FeedbackRequest'];
export type RepositorySourceResponse = Schemas['RepositorySourceResponse'];
export type RepositorySourceFragment = Schemas['RepositorySourceFragment'];
export type ApiErrorBody = { detail?: string | { msg?: string }[] };

export type IngestionStatus = {
  job_id: string;
  repository_id?: string | null;
  status: 'queued' | 'running' | 'retrying' | 'completed' | 'failed' | string;
  chunks: number;
  stored: number;
  crawled: number;
  stage: string;
  error_code: string | null;
  counts: Record<string, number>;
};

export type ChatProgressEvent = {
  node: string;
  step: number;
  tool: string | null;
};

export type CitationFile = {
  path: string;
  status: string;
};

export type ChatCitation = {
  evidence_id: string;
  source_type: string;
  title: string;
  content: string;
  source_url: string | null;
  path: string | null;
  start_line: number | null;
  end_line: number | null;
  score: number;
  files: CitationFile[];
};

export type ChatAnswer = {
  message_id: string | null;
  answer: string;
  citations: ChatCitation[];
  insufficient: boolean;
  usage: {
    provider: string | null;
    model: string | null;
    input_tokens: number | null;
    output_tokens: number | null;
    cost_usd: number | null;
  };
};

export type ChatStreamEvent =
  | { id: number; event: 'meta'; data: { conversation_id: string; trace_id: string } }
  | { id: number; event: 'progress'; data: ChatProgressEvent }
  | { id: number; event: 'answer'; data: ChatAnswer }
  | {
      id: number;
      event: 'complete';
      data: { conversation_id: string; trace_id: string; status: string };
    }
  | {
      id: number;
      event: 'error';
      data: { code: string; message: string; trace_id?: string };
    };
