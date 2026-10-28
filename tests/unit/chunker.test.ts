import { describe, expect, it } from 'vitest';
import { chunkCode, chunkDoc, chunkIssue } from '../../src/ingestion/chunker';

describe('chunkDoc', () => {
  it('splits markdown by ## headings', () => {
    const md = `# Title\n\n## Intro\nSome intro text.\n\n## Setup\nInstall deps.`;
    const chunks = chunkDoc(md, 'README.md');
    expect(chunks).toHaveLength(2);
    expect(chunks[0].content).toContain('Intro');
    expect(chunks[1].content).toContain('Setup');
    expect(chunks[0].filePath).toBe('README.md');
    expect(chunks[0].sourceType).toBe('DOC');
  });

  it('returns single chunk when no headings', () => {
    const md = 'Just some plain markdown with no headings.';
    const chunks = chunkDoc(md, 'notes.md');
    expect(chunks).toHaveLength(1);
    expect(chunks[0].content).toBe(md);
  });

  it('handles empty content', () => {
    const chunks = chunkDoc('', 'empty.md');
    expect(chunks).toHaveLength(0);
  });
});

describe('chunkIssue', () => {
  it('returns 1 chunk per issue with title, body and comments', () => {
    const issue = {
      title: 'Auth bug',
      body: 'Token does not refresh',
      comments: ['Have you tried clearing cache?', 'This is a known issue'],
    };
    const chunks = chunkIssue(issue, 'issues/1');
    expect(chunks).toHaveLength(1);
    expect(chunks[0].content).toContain('Auth bug');
    expect(chunks[0].content).toContain('Token does not refresh');
    expect(chunks[0].content).toContain('Have you tried clearing cache?');
    expect(chunks[0].sourceType).toBe('ISSUE');
  });

  it('handles issue with no comments', () => {
    const issue = { title: 'Empty', body: 'No comments', comments: [] };
    const chunks = chunkIssue(issue, 'issues/2');
    expect(chunks).toHaveLength(1);
    expect(chunks[0].content).toContain('Empty');
  });
});

describe('chunkCode', () => {
  it('falls back to sliding window when tree-sitter fails', () => {
    const code = Array.from({ length: 300 }, (_, i) => `const x${i} = ${i};`).join('\n');
    const chunks = chunkCode(code, 'src/large.ts', 'typescript');
    expect(chunks.length).toBeGreaterThan(1);
    chunks.forEach((c) => {
      expect(c.sourceType).toBe('CODE');
      expect(c.filePath).toBe('src/large.ts');
    });
  });

  it('returns 1 chunk for tiny files', () => {
    const code = 'const x = 1;';
    const chunks = chunkCode(code, 'src/tiny.ts', 'typescript');
    expect(chunks).toHaveLength(1);
  });
});
