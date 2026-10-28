import { describe, expect, it } from 'vitest';
import { mrr, precisionAtK, recallAtK } from '../../src/eval/metrics';

describe('precisionAtK', () => {
  it('perfect retrieval = 1.0', () => {
    expect(precisionAtK(['a', 'b', 'c'], ['a', 'b', 'c'], 3)).toBe(1.0);
  });

  it('no overlap = 0.0', () => {
    expect(precisionAtK(['a', 'b'], ['c', 'd'], 2)).toBe(0.0);
  });

  it('partial overlap', () => {
    expect(precisionAtK(['a', 'b', 'c'], ['a', 'd', 'e'], 3)).toBeCloseTo(1 / 3);
  });

  it('k limits the retrieved set', () => {
    expect(precisionAtK(['a', 'b', 'c'], ['x', 'y', 'a'], 2)).toBe(0.0);
  });
});

describe('recallAtK', () => {
  it('all relevant retrieved = 1.0', () => {
    expect(recallAtK(['a', 'b'], ['a', 'b', 'c'], 3)).toBe(1.0);
  });

  it('none retrieved = 0.0', () => {
    expect(recallAtK(['a', 'b'], ['c', 'd'], 2)).toBe(0.0);
  });

  it('partial recall', () => {
    expect(recallAtK(['a', 'b'], ['a', 'c', 'd'], 3)).toBe(0.5);
  });
});

describe('mrr', () => {
  it('first result relevant = 1.0', () => {
    expect(mrr([{ retrieved: ['a', 'b'], relevant: ['a'] }])).toBe(1.0);
  });

  it('second result relevant = 0.5', () => {
    expect(mrr([{ retrieved: ['x', 'a'], relevant: ['a'] }])).toBe(0.5);
  });

  it('not found = 0', () => {
    expect(mrr([{ retrieved: ['x', 'y'], relevant: ['a'] }])).toBe(0.0);
  });

  it('averages across multiple queries', () => {
    const queries = [
      { retrieved: ['a', 'b'], relevant: ['a'] },
      { retrieved: ['x', 'a'], relevant: ['a'] },
    ];
    expect(mrr(queries)).toBe(0.75);
  });
});
