import { prisma } from '../lib/prisma';
import { RetrievedChunk } from '../types';

export async function sparseRetrieve(query: string, topK = 20, repoUrl?: string): Promise<RetrievedChunk[]> {
  try {
    const rows = await prisma.$queryRaw<RetrievedChunk[]>`
      SELECT id, content, source_type as "sourceType", file_path as "filePath", metadata,
      ts_rank(ts_content, plainto_tsquery('english', ${query})) AS score
      FROM chunks
      WHERE ts_content @@ plainto_tsquery('english', ${query})
        AND (${repoUrl ?? null}::text IS NULL OR repo_url = ${repoUrl ?? null})
      ORDER BY score DESC
      LIMIT ${topK}
    `;

    return rows.map((row) => ({
      ...row,
      sourceType: row.sourceType as RetrievedChunk['sourceType'],
      metadata: (row.metadata ?? {}) as Record<string, unknown>,
      score: Number(row.score),
    }));
  } catch (error) {
    console.error('[retrieval] sparseRetrieve failed:', error);
    throw error;
  }
}
