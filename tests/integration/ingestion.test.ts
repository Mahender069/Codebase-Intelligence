import { afterAll, beforeAll, describe, expect, it, vi } from 'vitest';
import { PrismaClient } from '@prisma/client';
import { StartedPostgreSqlContainer } from '@testcontainers/postgresql';
import { StartedRabbitMQContainer } from '@testcontainers/rabbitmq';
import { enqueueChunks } from '../../src/ingestion/producer';
import { startWorker } from '../../src/worker';
import { startPostgres, startRabbitMQ, stopPostgres } from '../setup/docker';

vi.mock('../../src/lib/mistralClient', () => ({
  embedTexts: vi.fn().mockResolvedValue([new Array(1024).fill(0.5)]),
  embedOne: vi.fn().mockResolvedValue(new Array(1024).fill(0.5)),
}));

let pgContainer: StartedPostgreSqlContainer;
let mqContainer: { getAmqpUrl(): string; stop(): Promise<void> };
let prisma: PrismaClient;

beforeAll(async () => {
  ({ container: pgContainer, prisma } = await startPostgres());
  mqContainer = await startRabbitMQ();
  process.env.RABBITMQ_URL = mqContainer.getAmqpUrl();
}, 90000);

afterAll(async () => {
  if (pgContainer && prisma) await stopPostgres(pgContainer, prisma);
  if (mqContainer) await mqContainer.stop();
});

describe('ingestion pipeline', () => {
  it('enqueues and processes a chunk into the DB', async () => {
    const chunk = {
      content: 'function login(user: string) { return authenticate(user); }',
      sourceType: 'CODE' as const,
      filePath: 'src/login.ts',
      language: 'typescript',
      metadata: {},
    };

    await enqueueChunks([chunk]);

    const stopWorker = await startWorker();
    await new Promise((r) => setTimeout(r, 3000));
    await stopWorker();

    const rows = await prisma.$queryRaw<{ content: string }[]>`
      SELECT content FROM chunks WHERE file_path = 'src/login.ts'
    `;
    expect(rows).toHaveLength(1);
    expect(rows[0].content).toContain('login');
  }, 20000);

  it('handles duplicate inserts gracefully (ON CONFLICT DO NOTHING)', async () => {
    const chunk = {
      content: 'duplicate chunk content',
      sourceType: 'DOC' as const,
      filePath: 'docs/dup.md',
      language: null,
      metadata: {},
    };

    await enqueueChunks([chunk, chunk]);
    const stopWorker = await startWorker();
    await new Promise((r) => setTimeout(r, 3000));
    await stopWorker();

    const rows = await prisma.$queryRaw<{ content: string }[]>`
      SELECT content FROM chunks WHERE file_path = 'docs/dup.md'
    `;
    expect(rows).toHaveLength(1);
  }, 20000);
});
