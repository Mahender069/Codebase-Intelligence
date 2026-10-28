export type SourceType = 'CODE' | 'ISSUE' | 'DOC';

export type ChunkSource = {
  content: string;
  sourceType: SourceType;
  filePath: string;
  language?: string | null;
  metadata?: Record<string, unknown>;
  repoUrl?: string;
  jobId?: string;
};

export type RetrievedChunk = {
  id: string;
  content: string;
  sourceType: SourceType;
  filePath: string;
  metadata: Record<string, unknown>;
  score: number;
};

export type AgentIntent = 'FACTUAL' | 'COMPUTE' | 'CHAT';

export type AgentState = {
  query: string;
  intent: AgentIntent | null;
  chunks: RetrievedChunk[];
  answer: string;
  sources: string[];
  retries: number;
  grounded: boolean;
};
