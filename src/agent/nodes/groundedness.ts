import { geminiComplete } from '../../lib/geminiClient';

export async function checkGroundedness(
  answer: string,
  chunks: Array<{ id: string; content: string }>,
  _relevantChunkIds?: string[],
): Promise<{ grounded: boolean; reason: string }> {
  try {
    const chunkText = chunks
      .slice(0, 4)
      .map((chunk) => `[${chunk.id}] ${chunk.content.slice(0, 700)}`)
      .join('\n\n');
    const prompt = `Is this answer fully supported by these chunks? Reply YES or NO then one sentence reason.\nAnswer: ${answer}\nChunks: ${chunkText}`;
    const response = await geminiComplete(prompt);
    const normalized = response.trim().toUpperCase();
    const grounded = normalized.startsWith('YES');
    const reason = response.replace(/^YES\s*|^NO\s*/i, '').trim() || 'No explicit support found in the retrieved context.';
    return { grounded, reason };
  } catch (error) {
    console.error('[agent] checkGroundedness failed:', error);
    return { grounded: false, reason: 'Groundedness check failed.' };
  }
}
