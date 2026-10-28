import { afterAll, beforeAll } from 'vitest';

process.env.NODE_ENV = 'test';
process.env.RABBITMQ_URL = 'amqp://guest:guest@localhost:5672';
process.env.REDIS_URL = 'redis://localhost:6379';
process.env.DATABASE_URL = process.env.DATABASE_URL ?? 'postgresql://postgres:postgres@localhost:5432/rag';

beforeAll(() => {
  // reserved for global test bootstrap
});

afterAll(() => {
  // reserved for cleanup
});
