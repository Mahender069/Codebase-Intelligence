import { beforeAll, afterAll, describe, expect, it, vi } from 'vitest';
import { PrismaClient } from '@prisma/client';
import { StartedPostgreSqlContainer } from '@testcontainers/postgresql';
import { denseRetrieve } from '../../src/retrieval/dense';
import { hybridRetrieve } from '../../src/retrieval/hybrid';
import { sparseRetrieve } from '../../src/retrieval/sparse';
import { startPostgres, stopPostgres } from '../setup/docker';
import { clearChunks, seedChunks } from '../setup/seed';

vi.mock('../../src/retrieval/embed', () => ({
  embedQuery: vi.fn().mockResolvedValue(new Array(1024).fill(0.1)),
}));

const TEST_EMBEDDING = new Array(1024).fill(0.1);

let container: StartedPostgreSqlContainer;
let prisma: PrismaClient;

beforeAll(async () => {
  ({ container, prisma } = await startPostgres());
  await seedChunks(prisma);
}, 60000);

afterAll(async () => {
  await clearChunks(prisma);
  await stopPostgres(container, prisma);
});

describe('denseRetrieve', () => {
  it('returns results sorted by cosine similarity', async () => {
    const results = await denseRetrieve(TEST_EMBEDDING, 10);
    expect(results.length).toBeGreaterThan(0);
    for (let i = 1; i < results.length; i++) {
      expect(results[i - 1].score).toBeGreaterThanOrEqual(results[i].score);
    }
  });

  it('respects topK limit', async () => {
    const results = await denseRetrieve(TEST_EMBEDDING, 2);
    expect(results.length).toBeLessThanOrEqual(2);
  });

  it('returns correct fields on each chunk', async () => {
    const results = await denseRetrieve(TEST_EMBEDDING, 5);
    results.forEach((r) => {
      expect(r).toHaveProperty('id');
      expect(r).toHaveProperty('content');
      expect(r).toHaveProperty('sourceType');
      expect(r).toHaveProperty('filePath');
      expect(r).toHaveProperty('score');
    });
  });
});

describe('sparseRetrieve', () => {
  it('finds chunk by exact keyword', async () => {
    const results = await sparseRetrieve('authenticate token', 10);
    expect(results.length).toBeGreaterThan(0);
    expect(results[0].content.toLowerCase()).toMatch(/auth|token/);
  });

  it('returns empty for garbage query', async () => {
    const results = await sparseRetrieve('xyzzy_nonexistent_word_123', 10);
    expect(results).toHaveLength(0);
  });

  it('scores descending', async () => {
    const results = await sparseRetrieve('token authentication', 10);
    for (let i = 1; i < results.length; i++) {
      expect(results[i - 1].score).toBeGreaterThanOrEqual(results[i].score);
    }
  });
});

describe('hybridRetrieve', () => {
  it('returns up to 10 results', async () => {
    const results = await hybridRetrieve('authentication token');
    expect(results.length).toBeLessThanOrEqual(10);
    expect(results.length).toBeGreaterThan(0);
  });

  it('deduplicates chunks that appear in both lists', async () => {
    const results = await hybridRetrieve('token');
    const ids = results.map((r) => r.id);
    const unique = new Set(ids);
    expect(ids.length).toBe(unique.size);
  });

  it('result has fused score field', async () => {
    const results = await hybridRetrieve('authentication');
    results.forEach((r) => expect(r).toHaveProperty('score'));
  });
});
