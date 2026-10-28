import { embedQuery } from './embed';
import { denseRetrieve } from './dense';
import { sparseRetrieve } from './sparse';
import { rrfFuse } from './rrf';
import { RetrievedChunk } from '../types';

export async function hybridRetrieve(query: string, repoUrl?: string): Promise<RetrievedChunk[]> {
  try {
    const [embeddedQuery, denseResults, sparseResults] = await Promise.all([
      embedQuery(query),
      denseRetrieve(await embedQuery(query), 20, repoUrl),
      sparseRetrieve(query, 20, repoUrl),
    ]);

    const fused = rrfFuse(denseResults, sparseResults, 60);
    console.info('[retrieval.hybrid]', {
      query,
      dense: denseResults.length,
      sparse: sparseResults.length,
      fused: fused.length,
    });
    return fused.slice(0, 10).map((item) => ({ ...item, score: Number(item.score) }));
  } catch (error) {
    console.error('[retrieval] hybridRetrieve failed:', error);
    throw error;
  }
}
