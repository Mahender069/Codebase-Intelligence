import crypto from 'crypto';
import { Channel, ConsumeMessage } from 'amqplib';
import { getRabbitChannel } from './lib/rabbitmq';
import { prisma } from './lib/prisma';
import { getCached, setCached } from './lib/redis';
import { embedOne } from './lib/mistralClient';
import { ChunkSource } from './types';
import { updateJob } from './ingestion/jobs';

const EMBED_TTL_SECONDS = 24 * 60 * 60;

export async function startWorker(): Promise<() => Promise<void>> {
  const channel = await getRabbitChannel();
  await channel.prefetch(1);
  await channel.assertQueue('ingestion', { durable: true });

  const handleMessage = async (msg: ConsumeMessage | null): Promise<void> => {
    if (!msg) return;

    try {
      const payload = JSON.parse(msg.content.toString()) as ChunkSource;
      if (payload.jobId) updateJob(payload.jobId, { stage: 'embedding' });
      console.info('[worker.embedding.start]', { filePath: payload.filePath, jobId: payload.jobId });
      const cacheKey = `embed:${crypto.createHash('md5').update(payload.content).digest('hex')}`;
      const hits = await getCached(cacheKey);
      let embedding: number[] = [];

      if (!hits) {
        embedding = await embedWithRetry(payload.content);
        await setCached(cacheKey, JSON.stringify(embedding), EMBED_TTL_SECONDS);
      } else {
        embedding = JSON.parse(hits) as number[];
      }

      if (embedding.length !== 1024 || embedding.some((value) => !Number.isFinite(value))) {
        throw new Error(`Invalid embedding returned for ${payload.filePath}: expected 1024 finite values`);
      }

      const digest = crypto.createHash('sha256')
        .update(`${payload.filePath}:${payload.sourceType}:${payload.content}`)
        .digest('hex');
      const variantChar = ((parseInt(digest[16], 16) & 0x3) | 0x8).toString(16);
      const chunkId = [
        digest.slice(0, 8),
        digest.slice(8, 12),
        `4${digest.slice(13, 16)}`,
        `${variantChar}${digest.slice(17, 20)}`,
        digest.slice(20, 32),
      ].join('-');

      if (payload.jobId) updateJob(payload.jobId, { stage: 'storing' });
      console.info('[worker.storing.start]', { filePath: payload.filePath, jobId: payload.jobId });

      await prisma.$executeRawUnsafe(
        `
          INSERT INTO chunks (id, content, embedding, source_type, file_path, repo_url, language, metadata)
          VALUES ($1::uuid, $2, $3::vector, $4::"SourceType", $5, $6, $7, $8::jsonb)
          ON CONFLICT (id) DO UPDATE SET
            content = EXCLUDED.content,
            embedding = EXCLUDED.embedding,
            source_type = EXCLUDED.source_type,
            file_path = EXCLUDED.file_path,
            repo_url = EXCLUDED.repo_url,
            language = EXCLUDED.language,
            metadata = EXCLUDED.metadata
        `,
        chunkId,
        payload.content,
        `[${embedding.join(',')}]`,
        payload.sourceType,
        payload.filePath,
        payload.repoUrl ?? null,
        payload.language ?? null,
        JSON.stringify({ ...(payload.metadata ?? {}), repoUrl: payload.repoUrl ?? null, jobId: payload.jobId ?? null }),
      );

      if (payload.jobId) {
        const job = updateJob(payload.jobId, {});
        const embedded = (job?.embedded ?? 0) + 1;
        const stored = (job?.stored ?? 0) + 1;
        updateJob(payload.jobId, {
          stage: job && stored >= job.chunks ? 'ready' : 'storing',
          embedded,
          stored,
        });
      }

      channel.ack(msg);
      console.info('[worker.storing.complete]', { filePath: payload.filePath, jobId: payload.jobId });
    } catch (error) {
      console.error('[worker] message failed:', error);
      try {
        const payload = JSON.parse(msg.content.toString()) as ChunkSource;
        if (payload.jobId) {
          updateJob(payload.jobId, {
            stage: 'error',
            error: error instanceof Error ? error.message : 'Chunk processing failed',
          });
        }
      } catch {
        // Preserve the original worker failure if the message cannot be decoded.
      }
      // A tracked job exposes the failure to the UI; acknowledge the poison
      // message so a provider or payload error cannot loop forever in RabbitMQ.
      channel.ack(msg);
    }
  };

  await channel.consume('ingestion', handleMessage, { noAck: false });

  return async () => {
    try {
      await channel.close();
    } catch {
      // noop
    }

    try {
      const { closeRabbit } = await import('./lib/rabbitmq');
      await closeRabbit();
    } catch {
      // noop
    }
  };
}

async function embedWithRetry(content: string): Promise<number[]> {
  const delays = [2000, 5000, 10000];
  for (let attempt = 0; ; attempt += 1) {
    try {
      return await embedOne(content);
    } catch (error) {
      const status = (error as { statusCode?: number; status?: number }).statusCode
        ?? (error as { status?: number }).status;
      if (status !== 429 || attempt >= delays.length) throw error;
      console.warn('[worker.embedding.retry]', { attempt: attempt + 1, waitMs: delays[attempt] });
      await new Promise((resolve) => setTimeout(resolve, delays[attempt]));
    }
  }
}
