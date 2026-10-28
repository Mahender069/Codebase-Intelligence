import { geminiComplete } from '../../lib/geminiClient';
import { AgentIntent } from '../../types';

export async function classifyIntent(query: string): Promise<AgentIntent> {
  try {
    const normalizedQuery = query.trim().toLowerCase();
    const repositoryQuestion = /\b(project|repository|repo|codebase|code|file|function|class|component|technology|technologies|stack|feature|readme)\b/.test(normalizedQuery);
    if (repositoryQuestion) {
      console.info('[agent.intent]', { query, intent: 'FACTUAL', reason: 'repository-keyword' });
      return 'FACTUAL';
    }

    const prompt = `Classify this query as exactly one word: FACTUAL (needs code/doc retrieval), COMPUTE (needs GitHub API or DB call), or CHAT (conversational). Query: ${query}`;
    const result = await geminiComplete(prompt);
    const normalized = result.trim().toUpperCase();
    if (normalized === 'FACTUAL' || normalized === 'COMPUTE' || normalized === 'CHAT') {
      console.info('[agent.intent]', { query, intent: normalized, reason: 'llm' });
      return normalized;
    }
    console.info('[agent.intent]', { query, intent: 'FACTUAL', reason: 'invalid-llm-response' });
    return 'FACTUAL';
  } catch (error) {
    console.error('[agent] classifyIntent failed:', error);
    return 'FACTUAL';
  }
}
