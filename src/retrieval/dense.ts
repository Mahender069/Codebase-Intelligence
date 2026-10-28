import { prisma } from '../lib/prisma';
import { RetrievedChunk } from '../types';

export async function denseRetrieve(queryVec: number[], topK = 20, repoUrl?: string): Promise<RetrievedChunk[]> {
  try {
    const rows = await prisma.$queryRaw<RetrievedChunk[]>`
      SELECT id, content, source_type as "sourceType", file_path as "filePath", metadata,
      1 - (embedding <=> ${`[${queryVec.join(',')}]`}::vector) AS score
      FROM chunks
      WHERE (${repoUrl ?? null}::text IS NULL OR repo_url = ${repoUrl ?? null})
      ORDER BY embedding <=> ${`[${queryVec.join(',')}]`}::vector
      LIMIT ${topK}
    `;

    return rows.map((row) => ({
      ...row,
      sourceType: row.sourceType as RetrievedChunk['sourceType'],
      metadata: (row.metadata ?? {}) as Record<string, unknown>,
      score: Number(row.score),
    }));
  } catch (error) {
    console.error('[retrieval] denseRetrieve failed:', error);
    throw error;
  }
}
