import { ChunkSource, SourceType } from '../types';

export type Chunk = ChunkSource & { id?: string };

export function chunkDoc(content: string, filePath: string): Chunk[] {
  const trimmed = content.trim();
  if (!trimmed) return [];

  const lines = trimmed.split('\n');
  const sections: string[] = [];
  let buffer: string[] = [];

  for (const line of lines) {
    if (/^##+\s/.test(line)) {
      if (buffer.length > 0) {
        const section = buffer.join('\n').trim();
        if (section) sections.push(section);
        buffer = [];
      }
      buffer.push(line);
      continue;
    }

    if (buffer.length > 0) {
      buffer.push(line);
    }
  }

  if (buffer.length > 0) {
    const section = buffer.join('\n').trim();
    if (section) sections.push(section);
  }

  if (sections.length === 0) {
    return [{
      content: trimmed,
      sourceType: 'DOC',
      filePath,
      metadata: { filePath },
    }];
  }

  return sections.map((section) => ({
    content: section,
    sourceType: 'DOC' as const,
    filePath,
    metadata: { filePath },
  }));
}

export function chunkIssue(issue: { title: string; body?: string; comments?: string[] }, filePath: string): Chunk[] {
  const content = [issue.title ?? '', issue.body ?? '', ...(issue.comments ?? [])].filter(Boolean).join('\n\n');
  if (!content.trim()) return [];
  return [{
    content,
    sourceType: 'ISSUE',
    filePath,
    metadata: { filePath },
  }];
}

export function chunkCode(code: string, filePath: string, language: string): Chunk[] {
  const trimmed = code.trim();
  if (!trimmed) return [];

  const lines = trimmed.split('\n');
  if (lines.length <= 35) {
    return [{
      content: trimmed,
      sourceType: 'CODE',
      filePath,
      language,
      metadata: { filePath },
    }];
  }

  const chunks: Chunk[] = [];
  const windowSize = 150;
  const overlap = 20;
  for (let start = 0; start < lines.length; start += windowSize - overlap) {
    const end = Math.min(start + windowSize, lines.length);
    const slice = lines.slice(start, end).join('\n');
    if (!slice.trim()) continue;
    chunks.push({
      content: slice,
      sourceType: 'CODE',
      filePath,
      language,
      metadata: { filePath },
    });
  }
  return chunks;
}

export function splitFileContent(content: string, filePath: string, language?: string, type?: 'code' | 'doc' | 'issue'): Chunk[] {
  if (type === 'doc') return chunkDoc(content, filePath);
  if (type === 'issue') return chunkIssue({ title: filePath, body: content }, filePath);
  if (language) return chunkCode(content, filePath, language);
  return chunkCode(content, filePath, 'text');
}
