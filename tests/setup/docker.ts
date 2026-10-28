import { PrismaClient } from '@prisma/client';
import { PostgreSqlContainer, StartedPostgreSqlContainer } from '@testcontainers/postgresql';
import { GenericContainer, Wait } from 'testcontainers';
import * as fs from 'fs';
import * as path from 'path';
import { Client } from 'pg';

export async function startPostgres(): Promise<{
  container: StartedPostgreSqlContainer;
  prisma: PrismaClient;
}> {
  const container = await new PostgreSqlContainer('pgvector/pgvector:pg16')
    .withDatabase('rag_test')
    .withUsername('postgres')
    .withPassword('postgres')
    .withStartupTimeout(180000)
    .start();

  const url = container.getConnectionUri();
  process.env.DATABASE_URL = url;

  const prisma = new PrismaClient({ datasources: { db: { url } } });

  const setupSql = fs.readFileSync(path.join(__dirname, '../../prisma/setup.sql'), 'utf8');
  const client = new Client({ connectionString: url });
  await client.connect();
  try {
    await client.query(setupSql);
  } finally {
    await client.end();
  }

  return { container, prisma };
}

type StartedRabbitMQLike = {
  getAmqpUrl(): string;
  stop(): Promise<void>;
};

export async function startRabbitMQ(): Promise<StartedRabbitMQLike> {
  const container = new GenericContainer('rabbitmq:3-management')
    .withExposedPorts(5672, 15672)
    .withEnvironment({
      RABBITMQ_DEFAULT_USER: 'guest',
      RABBITMQ_DEFAULT_PASS: 'guest',
    })
    .withWaitStrategy(Wait.forListeningPorts())
    .withStartupTimeout(60000);

  const started = await container.start();

  return {
    getAmqpUrl: () => `amqp://${started.getHost()}:${started.getMappedPort(5672)}`,
    stop: async () => {
      await started.stop();
    },
  } satisfies StartedRabbitMQLike;
}

export async function stopPostgres(
  container: StartedPostgreSqlContainer,
  prisma?: PrismaClient,
): Promise<void> {
  if (prisma) await prisma.$disconnect();
  await container.stop();
}
