import { geminiComplete } from '../../lib/geminiClient';

export async function directReply(query: string): Promise<string> {
  try {
    return await geminiComplete(query);
  } catch (error) {
    console.error('[agent] directReply failed:', error);
    throw error;
  }
}
