import { beforeEach, describe, expect, it, vi } from 'vitest';

vi.mock('../../src/lib/geminiClient', () => ({
  geminiComplete: vi.fn(),
}));
vi.mock('../../src/retrieval/hybrid', () => ({
  hybridRetrieve: vi.fn(),
}));
vi.mock('../../src/lib/redis', () => ({
  redis: { get: vi.fn().mockResolvedValue(null), set: vi.fn() },
}));

import { geminiComplete } from '../../src/lib/geminiClient';
import { classifyIntent } from '../../src/agent/nodes/classifyIntent';
import { generateAnswer } from '../../src/agent/nodes/generate';
import { checkGroundedness } from '../../src/agent/nodes/groundedness';
import type { RetrievedChunk } from '../../src/types';

const mockGemini = vi.mocked(geminiComplete);

beforeEach(() => {
  vi.resetAllMocks();
});

describe('classifyIntent', () => {
  it('returns FACTUAL for code questions', async () => {
    const result = await classifyIntent('What does the auth function do?');
    expect(result).toBe('FACTUAL');
  });

  it('routes repository questions to retrieval without relying on the LLM classifier', async () => {
    const result = await classifyIntent('What does this project do?');
    expect(result).toBe('FACTUAL');
    expect(mockGemini).not.toHaveBeenCalled();
  });

  it('returns CHAT for greetings', async () => {
    mockGemini.mockResolvedValueOnce('CHAT');
    const result = await classifyIntent('Hello there!');
    expect(result).toBe('CHAT');
  });

  it('returns COMPUTE for GitHub API queries', async () => {
    mockGemini.mockResolvedValueOnce('COMPUTE');
    const result = await classifyIntent('List all open issues');
    expect(result).toBe('COMPUTE');
  });

  it('defaults to FACTUAL on unexpected response', async () => {
    mockGemini.mockResolvedValueOnce('SOMETHING_RANDOM');
    const result = await classifyIntent('What is this?');
    expect(result).toBe('FACTUAL');
  });
});

describe('generateAnswer', () => {
  it('parses answer and source IDs from LLM response', async () => {
    mockGemini.mockResolvedValueOnce(
      'The auth function validates JWT tokens.\nSOURCES: [chunk-1, chunk-2]',
    );
    const chunks: RetrievedChunk[] = [
      { id: 'chunk-1', content: 'JWT validation code', sourceType: 'CODE', filePath: 'auth.ts', metadata: {}, score: 0.9 },
      { id: 'chunk-2', content: 'Auth docs', sourceType: 'DOC', filePath: 'auth.md', metadata: {}, score: 0.7 },
    ];
    const { answer, sources } = await generateAnswer('What does auth do?', chunks);
    expect(answer).toContain('JWT tokens');
    expect(sources).toContain('chunk-1');
    expect(sources).toContain('chunk-2');
  });
});

describe('checkGroundedness', () => {
  it('returns grounded=true on YES response', async () => {
    mockGemini.mockResolvedValueOnce('YES the answer is fully supported');
    const result = await checkGroundedness('answer text', [], []);
    expect(result.grounded).toBe(true);
  });

  it('returns grounded=false on NO response with reason', async () => {
    mockGemini.mockResolvedValueOnce('NO the answer mentions refresh tokens which are not in context');
    const result = await checkGroundedness('answer text', [], []);
    expect(result.grounded).toBe(false);
    expect(result.reason).toContain('refresh tokens');
  });
});
