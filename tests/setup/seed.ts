import crypto from 'crypto';
import { PrismaClient } from '@prisma/client';

export const TEST_CHUNKS = [
  {
    id: crypto.randomUUID(),
    content: 'function authenticate(token: string): boolean { return verify(token); }',
    sourceType: 'CODE' as const,
    filePath: 'src/auth.ts',
    language: 'typescript',
    metadata: { lines: 1 },
  },
  {
    id: crypto.randomUUID(),
    content: '## Authentication\nThis module handles JWT token validation and refresh.',
    sourceType: 'DOC' as const,
    filePath: 'docs/auth.md',
    language: null,
    metadata: { heading: 'Authentication' },
  },
  {
    id: crypto.randomUUID(),
    content: 'Bug: token expiry not handled\nTokens do not refresh properly after 1 hour.',
    sourceType: 'ISSUE' as const,
    filePath: 'issues/42',
    language: null,
    metadata: { issueNumber: 42 },
  },
];

export const FAKE_EMBEDDING = new Array(1024).fill(0.1);

export async function seedChunks(prisma: PrismaClient): Promise<void> {
  for (const chunk of TEST_CHUNKS) {
    const embeddingStr = `[${FAKE_EMBEDDING.join(',')}]`;
    await prisma.$executeRawUnsafe(
      `
        INSERT INTO chunks (id, content, embedding, source_type, file_path, language, metadata)
        VALUES ($1::uuid, $2, $3::vector, $4::"SourceType", $5, $6, $7::jsonb)
        ON CONFLICT (id) DO NOTHING
      `,
      chunk.id,
      chunk.content,
      embeddingStr,
      chunk.sourceType,
      chunk.filePath,
      chunk.language,
      JSON.stringify(chunk.metadata),
    );
  }
}

export async function clearChunks(prisma: PrismaClient): Promise<void> {
  await prisma.$executeRawUnsafe('DELETE FROM chunks');
}
