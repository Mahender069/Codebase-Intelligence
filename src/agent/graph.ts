import { setCached } from '../lib/redis';
import { hybridRetrieve } from '../retrieval/hybrid';
import { AgentState } from '../types';
import { classifyIntent } from './nodes/classifyIntent';
import { directReply } from './nodes/directReply';
import { generateAnswer } from './nodes/generate';
import { checkGroundedness } from './nodes/groundedness';
import { ragPipeline } from './nodes/ragPipeline';
import { toolCall } from './nodes/toolCall';

export type RetrievedSource = {
  id: string;
  filePath: string;
  sourceType: string;
  score: number;
  preview: string;
};

type AgentResponse = {
  answer: string;
  sources: string[];
  retrievedChunks: RetrievedSource[];
  intent: string;
  retries: number;
};

function describeChunks(chunks: AgentState['chunks']): RetrievedSource[] {
  return chunks.map((chunk) => ({
    id: chunk.id,
    filePath: chunk.filePath,
    sourceType: chunk.sourceType,
    score: Number(chunk.score.toFixed(6)),
    preview: chunk.content.slice(0, 240),
  }));
}

export async function runAgent(query: string, repoUrl?: string): Promise<AgentResponse> {
  try {
    console.info('[agent.request]', { query });
    const state: AgentState = {
      query,
      intent: null,
      chunks: [],
      answer: '',
      sources: [],
      retries: 0,
      grounded: false,
    };

    state.intent = await classifyIntent(query);
    console.info('[agent.route]', { query, intent: state.intent });

    if (state.intent === 'CHAT') {
      state.answer = await directReply(query);
      return { answer: state.answer, sources: [], retrievedChunks: [], intent: state.intent, retries: 0 };
    }

    if (state.intent === 'COMPUTE') {
      state.answer = await toolCall(query);
      return { answer: state.answer, sources: [], retrievedChunks: [], intent: state.intent, retries: 0 };
    }

    const pipelineResult = await ragPipeline(query, repoUrl);
    console.info('[agent.retrieval]', { query, chunks: pipelineResult.chunks.length, cached: Boolean(pipelineResult.answer) });
    if (pipelineResult.answer) {
      return { answer: pipelineResult.answer, sources: pipelineResult.sources, retrievedChunks: [], intent: 'FACTUAL', retries: 0 };
    }

    if (pipelineResult.chunks.length === 0) {
      return {
        answer: repoUrl
          ? 'This repository is not ready for questions yet. Finish ingestion and embedding, then try again.'
          : 'Select and ingest a repository before asking a codebase question.',
        sources: [],
        retrievedChunks: [],
        intent: 'FACTUAL',
        retries: 0,
      };
    }

    state.chunks = pipelineResult.chunks;
    let currentQuery = query;

    while (state.retries < 3) {
      const generated = await generateAnswer(currentQuery, state.chunks);
      state.answer = generated.answer;
      state.sources = generated.sources;
      const grounded = await checkGroundedness(state.answer, state.chunks, state.sources);
      state.grounded = grounded.grounded;

      if (grounded.grounded) {
        await setCached(`query:${Buffer.from(currentQuery).toString('base64')}`, JSON.stringify({ answer: state.answer, sources: state.sources }), 60 * 60);
        console.info('[agent.response]', { query, intent: 'FACTUAL', sources: state.sources.length, retries: state.retries });
        return {
          answer: state.answer,
          sources: state.sources,
          retrievedChunks: describeChunks(state.chunks),
          intent: 'FACTUAL',
          retries: state.retries,
        };
      }

      state.retries += 1;
      currentQuery = `${currentQuery} Focus specifically on: ${grounded.reason}`;
      state.chunks = await hybridRetrieve(currentQuery, repoUrl);
    }

    return {
      answer: "I don't have enough information in this codebase to answer that.",
      sources: [],
      retrievedChunks: [],
      intent: 'FACTUAL',
      retries: state.retries,
    };
  } catch (error) {
    console.error('[agent] runAgent failed:', error);
    return {
      answer: "I don't have enough information in this codebase to answer that.",
      sources: [],
      retrievedChunks: [],
      intent: 'FACTUAL',
      retries: 0,
    };
  }
}
