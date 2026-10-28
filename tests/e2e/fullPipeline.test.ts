import { afterAll, beforeAll, describe, expect, it, vi } from 'vitest';
import { StartedPostgreSqlContainer } from '@testcontainers/postgresql';
import { PrismaClient } from '@prisma/client';
import { hybridRetrieve } from '../../src/retrieval/hybrid';
import { runAgent } from '../../src/agent/graph';
import { startPostgres, stopPostgres } from '../setup/docker';
import { seedChunks } from '../setup/seed';

vi.mock('../../src/retrieval/embed', () => ({
  embedQuery: vi.fn().mockResolvedValue(new Array(1024).fill(0.1)),
}));

const TEST_EMBEDDING = new Array(1024).fill(0.1);
vi.mock('../../src/lib/geminiClient', () => ({
  geminiComplete: vi.fn(),
}));
vi.mock('../../src/lib/redis', () => ({
  redis: { get: vi.fn().mockResolvedValue(null), set: vi.fn() },
  getCached: vi.fn().mockResolvedValue(null),
  setCached: vi.fn().mockResolvedValue(undefined),
}));

let container: StartedPostgreSqlContainer;
let prisma: PrismaClient;

beforeAll(async () => {
  ({ container, prisma } = await startPostgres());
  await seedChunks(prisma);
}, 60000);

afterAll(async () => {
  await stopPostgres(container, prisma);
});

describe('full pipeline e2e', () => {
  beforeEach(async () => {
    const { geminiComplete } = await import('../../src/lib/geminiClient');
    vi.mocked(geminiComplete).mockReset();
  });

  it('retrieves relevant chunks for auth query', async () => {
    const chunks = await hybridRetrieve('authenticate token');
    expect(chunks.length).toBeGreaterThan(0);
    const contents = chunks.map((c) => c.content.toLowerCase());
    expect(contents.some((c) => c.includes('auth') || c.includes('token'))).toBe(true);
  });

  it('agent returns grounded answer with sources', async () => {
    const { geminiComplete } = await import('../../src/lib/geminiClient');
    vi.mocked(geminiComplete)
      .mockResolvedValueOnce("The authenticate function validates tokens.\nSOURCES: [fake-id]")
      .mockResolvedValueOnce('YES the answer is supported');
    const result = await runAgent('What does the authenticate function do?');
    expect(result.answer).toBeTruthy();
    expect(result.answer).not.toBe("I don't have enough information in this codebase to answer that.");
    expect(result.sources.length).toBeGreaterThan(0);
    expect(result.intent).toBe('FACTUAL');
    expect(result.retries).toBeLessThan(3);
  });

  it('agent handles CHAT intent without retrieval', async () => {
    const { geminiComplete } = await import('../../src/lib/geminiClient');
    vi.mocked(geminiComplete)
      .mockResolvedValueOnce('CHAT')
      .mockResolvedValueOnce('Hello! How can I help you with the codebase?');

    const result = await runAgent('Hello there!');
    expect(result.answer).toBeTruthy();
    expect(result.intent).toBe('CHAT');
    expect(result.sources).toHaveLength(0);
  });
});
