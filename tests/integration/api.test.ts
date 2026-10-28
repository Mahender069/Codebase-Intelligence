import { afterAll, beforeAll, describe, expect, it, vi } from 'vitest';
import supertest from 'supertest';
import { app } from '../../src/index';

vi.mock('../../src/agent/graph', () => ({
  runAgent: vi.fn().mockResolvedValue({
    answer: 'The authenticate function validates JWT tokens.',
    sources: ['src/auth.ts'],
    intent: 'FACTUAL',
    retries: 0,
  }),
}));
vi.mock('../../src/ingestion/producer', () => ({
  enqueueChunks: vi.fn().mockResolvedValue(undefined),
}));
vi.mock('../../src/ingestion/crawler', () => ({
  crawlRepo: vi.fn().mockResolvedValue([
    { content: 'test', sourceType: 'CODE', filePath: 'src/test.ts', metadata: {} },
  ]),
}));
vi.mock('../../src/lib/redis', () => ({
  redis: { get: vi.fn().mockResolvedValue(null), set: vi.fn() },
}));

describe('POST /query', () => {
  it('returns answer and sources', async () => {
    const res = await supertest(app)
      .post('/query')
      .send({ query: 'What does authenticate do?' })
      .expect(200);

    expect(res.body).toHaveProperty('answer');
    expect(res.body).toHaveProperty('sources');
    expect(res.body).toHaveProperty('intent');
    expect(res.body.answer).toContain('JWT');
  });

  it('returns 400 when query is missing', async () => {
    await supertest(app).post('/query').send({}).expect(400);
  });

  it('returns 400 when query is empty string', async () => {
    await supertest(app).post('/query').send({ query: '' }).expect(400);
  });
});

describe('POST /ingest', () => {
  it('enqueues chunks and returns count', async () => {
    const res = await supertest(app)
      .post('/ingest')
      .send({ repoUrl: 'https://github.com/test/repo' })
      .expect(200);

    expect(res.body).toHaveProperty('queued');
    expect(typeof res.body.queued).toBe('number');
  });

  it('returns 400 when repoUrl is missing', async () => {
    await supertest(app).post('/ingest').send({}).expect(400);
  });
});

describe('GET /health', () => {
  it('returns 200', async () => {
    await supertest(app).get('/health').expect(200);
  });
});
