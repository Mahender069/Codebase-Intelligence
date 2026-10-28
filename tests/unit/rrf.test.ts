import { describe, expect, it } from 'vitest';
import { rrfFuse } from '../../src/retrieval/rrf';

const makeChunk = (id: string) => ({
  id,
  content: `content of ${id}`,
  sourceType: 'CODE' as const,
  filePath: `src/${id}.ts`,
  metadata: {},
  score: 0,
});

describe('rrfFuse', () => {
  it('returns top 10 chunks max', () => {
    const dense = Array.from({ length: 20 }, (_, i) => makeChunk(`chunk_${i}`));
    const sparse = Array.from({ length: 20 }, (_, i) => makeChunk(`chunk_${i}`));
    const result = rrfFuse(dense, sparse);
    expect(result).toHaveLength(10);
  });

  it('chunk top in both lists scores highest', () => {
    const shared = makeChunk('shared');
    const dense = [shared, makeChunk('d1'), makeChunk('d2')];
    const sparse = [shared, makeChunk('s1'), makeChunk('s2')];
    const result = rrfFuse(dense, sparse);
    expect(result[0].id).toBe('shared');
  });

  it('chunk only in dense still gets a score', () => {
    const dense = [makeChunk('dense_only')];
    const sparse = [makeChunk('sparse_only')];
    const result = rrfFuse(dense, sparse, 60);
    expect(result).toHaveLength(2);
    result.forEach((r) => expect(r.score).toBeGreaterThan(0));
  });

  it('k=1 amplifies rank-1 dominance vs k=120', () => {
    const dense = [makeChunk('a'), makeChunk('b')];
    const sparse = [makeChunk('a'), makeChunk('b')];
    const lowK = rrfFuse(dense, sparse, 1);
    const highK = rrfFuse(dense, sparse, 120);
    const gapLow = lowK[0].score - lowK[1].score;
    const gapHigh = highK[0].score - highK[1].score;
    expect(gapLow).toBeGreaterThan(gapHigh);
  });

  it('empty dense list still returns sparse results', () => {
    const result = rrfFuse([], [makeChunk('s1'), makeChunk('s2')]);
    expect(result).toHaveLength(2);
  });

  it('both empty returns empty', () => {
    expect(rrfFuse([], [])).toHaveLength(0);
  });
});
