export function precisionAtK(relevant: string[], retrieved: string[], k: number): number {
  const retrievedTop = retrieved.slice(0, k);
  const overlap = retrievedTop.filter((item) => relevant.includes(item)).length;
  return retrievedTop.length === 0 ? 0 : overlap / retrievedTop.length;
}

export function recallAtK(relevant: string[], retrieved: string[], k: number): number {
  const retrievedTop = retrieved.slice(0, k);
  const overlap = retrievedTop.filter((item) => relevant.includes(item)).length;
  return relevant.length === 0 ? 0 : overlap / relevant.length;
}

export function mrr(queries: Array<{ retrieved: string[]; relevant: string[] }>): number {
  const rr = queries.map((query) => {
    const rank = query.retrieved.findIndex((item) => query.relevant.includes(item));
    return rank === -1 ? 0 : 1 / (rank + 1);
  });
  return rr.length === 0 ? 0 : rr.reduce((sum, value) => sum + value, 0) / rr.length;
}
