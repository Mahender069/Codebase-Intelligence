import { RetrievedChunk } from '../types';

export function rrfFuse(dense: RetrievedChunk[], sparse: RetrievedChunk[], k = 60): RetrievedChunk[] {
  const map = new Map<string, RetrievedChunk>();

  dense.forEach((item, index) => {
    map.set(item.id, {
      ...item,
      score: 1 / (k + (index + 1) || 1000),
    });
  });

  sparse.forEach((item, index) => {
    const existing = map.get(item.id);
    const contribution = 1 / (k + (index + 1) || 1000);
    if (existing) {
      existing.score += contribution;
      map.set(item.id, existing);
    } else {
      map.set(item.id, {
        ...item,
        score: contribution,
      });
    }
  });

  return Array.from(map.values())
    .sort((a, b) => b.score - a.score)
    .slice(0, 10)
    .map((item) => ({ ...item, score: Number(item.score) }));
}
