import crypto from 'crypto';
import { getCached, setCached } from '../lib/redis';
import { embedOne } from '../lib/mistralClient';

export async function embedQuery(query: string): Promise<number[]> {
  try {
    const key = `embed:query:${crypto.createHash('md5').update(query).digest('hex')}`;
    const cached = await getCached(key);
    if (cached) return JSON.parse(cached) as number[];

    const embedding = await embedOne(query);
    await setCached(key, JSON.stringify(embedding), 60 * 60);
    return embedding;
  } catch (error) {
    console.error('[retrieval] embedQuery failed:', error);
    throw error;
  }
}
