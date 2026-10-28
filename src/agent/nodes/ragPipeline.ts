import crypto from 'crypto';
import { getCached } from '../../lib/redis';
import { hybridRetrieve } from '../../retrieval/hybrid';
import { RetrievedChunk } from '../../types';

export type RAGPipelineResult = {
  answer: string;
  sources: string[];
  chunks: RetrievedChunk[];
  grounded: boolean;
};

export async function ragPipeline(query: string, repoUrl?: string): Promise<RAGPipelineResult> {
  try {
    const cacheKey = `query:${crypto.createHash('md5').update(`${repoUrl ?? 'all'}:${query}`).digest('hex')}`;
    const cached = await getCached(cacheKey);
    if (cached) {
      const parsed = JSON.parse(cached) as { answer: string; sources: string[] };
      console.info('[agent.cache-hit]', { query, sources: parsed.sources.length });
      return { answer: parsed.answer, sources: parsed.sources, chunks: [], grounded: true };
    }

    const chunks = await hybridRetrieve(query, repoUrl);
    console.info('[agent.cache-miss]', { query, chunks: chunks.length });
    return { answer: '', sources: [], chunks, grounded: false };
  } catch (error) {
    console.error('[agent] ragPipeline failed:', error);
    throw error;
  }
}
