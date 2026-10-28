import { geminiComplete } from '../../lib/geminiClient';
import { RetrievedChunk } from '../../types';

const MAX_PROMPT_CHUNKS = 4;
const MAX_CHUNK_CHARS = 1200;
const MAX_PROMPT_CHARS = 8000;

export function truncateForPrompt(text: string, maxChars = MAX_CHUNK_CHARS): string {
  if (text.length <= maxChars) return text;
  return `${text.slice(0, maxChars - 3).trim()}...`;
}

export function buildGenerationContext(chunks: Array<{ id: string; content: string }>): string {
  let used = 0;
  const selected: string[] = [];

  for (const chunk of chunks.slice(0, MAX_PROMPT_CHUNKS)) {
    const block = `[${chunk.id}] ${truncateForPrompt(chunk.content)}`;
    if (used + block.length + 4 > MAX_PROMPT_CHARS) {
      break;
    }
    selected.push(block);
    used += block.length + 4;
  }

  return selected.join('\n\n');
}

export async function generateAnswer(
  query: string,
  chunks: RetrievedChunk[],
): Promise<{ answer: string; sources: string[] }> {
  try {
    const context = buildGenerationContext(chunks);

    const prompt = `System: "Answer using ONLY the provided context chunks. After your answer write: SOURCES: [comma separated chunk ids]"\nUser: "Question: ${query}\n\nContext:\n${context}"`;
    const response = await geminiComplete(prompt);

    const sourceMatch = response.match(/SOURCES:\s*\[(.*?)\]/i);
    const sourceIds = sourceMatch ? sourceMatch[1].split(',').map((id) => id.trim()).filter(Boolean) : [];
    const answer = response.replace(/SOURCES:\s*\[[^\]]*\]/i, '').trim();

    return { answer, sources: sourceIds };
  } catch (error) {
    console.error('[agent] generateAnswer failed:', error);
    throw error;
  }
}
