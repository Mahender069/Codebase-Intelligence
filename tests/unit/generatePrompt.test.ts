import { describe, expect, it } from 'vitest';
import { buildGenerationContext, truncateForPrompt } from '../../src/agent/nodes/generate';

describe('generation prompt sizing', () => {
  it('limits context to the top chunks and trims large chunk text', () => {
    const chunks = Array.from({ length: 10 }, (_, index) => ({
      id: `chunk_${index}`,
      content: `content-${index}-${'x'.repeat(index === 0 ? 2000 : 400)}`,
    }));

    const context = buildGenerationContext(chunks);

    expect(context).toContain('[chunk_0]');
    expect(context).not.toContain('[chunk_5]');
    expect(context.length).toBeLessThan(8000);
  });

  it('truncates any single chunk to a safe maximum length', () => {
    const text = 'a'.repeat(2000);
    const result = truncateForPrompt(text);

    expect(result).toHaveLength(1200);
  });
});
