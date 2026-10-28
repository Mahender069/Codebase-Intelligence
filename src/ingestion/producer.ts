import { Channel } from 'amqplib';
import { getRabbitChannel } from '../lib/rabbitmq';
import { ChunkSource } from '../types';
import { updateJob } from './jobs';

export async function enqueueChunks(chunks: ChunkSource[]): Promise<void> {
  try {
    const channel = await getRabbitChannel();
    await channel.assertQueue('ingestion', { durable: true });
    for (const chunk of chunks) {
      const payload = Buffer.from(JSON.stringify(chunk));
      channel.sendToQueue('ingestion', payload, { persistent: true });
    }
    const jobId = chunks[0]?.jobId;
    if (jobId) updateJob(jobId, { stage: 'queued', chunks: chunks.length });
    console.log(`[producer] enqueued ${chunks.length} chunks`);
  } catch (error) {
    console.error('[producer] enqueue failed:', error);
    throw error;
  }
}
