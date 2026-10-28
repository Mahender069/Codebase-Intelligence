import 'dotenv/config';
import express, { Request, Response } from 'express';
import { crawlRepo } from './ingestion/crawler';
import { enqueueChunks } from './ingestion/producer';
import { runAgent } from './agent/graph';
import { splitFileContent } from './ingestion/chunker';
import { createJob, getJob, updateJob } from './ingestion/jobs';
import { startWorker } from './worker';

export const app = express();
app.use(express.json());

app.get('/health', (_req: Request, res: Response) => {
  res.status(200).json({ ok: true });
});

app.post('/query', async (req: Request, res: Response) => {
  try {
    const query = typeof req.body?.query === 'string' ? req.body.query.trim() : '';
    console.info('[api.query]', { query, valid: Boolean(query) });
    if (!query) {
      return res.status(400).json({ error: 'query is required' });
    }

    const repoUrl = typeof req.body?.repoUrl === 'string' ? req.body.repoUrl.trim() : undefined;
    const result = await runAgent(query, repoUrl);
    console.info('[api.query.response]', {
      intent: result.intent,
      sources: result.sources.length,
      retrievedChunks: result.retrievedChunks?.length ?? 0,
      retries: result.retries,
    });
    return res.status(200).json(result);
  } catch (error) {
    console.error('[api] query failed:', error);
    return res.status(500).json({ error: 'Unable to process query' });
  }
});

app.post('/ingest', async (req: Request, res: Response) => {
  const repoUrl = typeof req.body?.repoUrl === 'string' ? req.body.repoUrl.trim() : '';
  console.info('[api.ingest]', { repoUrl, valid: Boolean(repoUrl) });
  if (!repoUrl) return res.status(400).json({ error: 'repoUrl is required' });

  const job = createJob(repoUrl);
  void processIngestion(job.id, repoUrl, req.body?.githubToken ?? process.env.GITHUB_TOKEN);
  return res.status(200).json({ jobId: job.id, queued: 0, status: job });
});

app.get('/ingest/:jobId', (req: Request, res: Response) => {
  const jobId = typeof req.params.jobId === 'string' ? req.params.jobId : req.params.jobId[0];
  const job = getJob(jobId);
  if (!job) return res.status(404).json({ error: 'ingestion job not found' });
  return res.status(200).json(job);
});

async function processIngestion(jobId: string, repoUrl: string, token?: string): Promise<void> {
  try {
    const crawled = await crawlRepo(repoUrl, token);
    updateJob(jobId, { stage: 'chunking', crawled: crawled.length });
    const chunks = crawled.flatMap((item) => {
      if (item.type === 'issue') return splitFileContent(item.content, item.path, undefined, 'issue');
      if (item.type === 'doc') return splitFileContent(item.content, item.path, undefined, 'doc');
      return splitFileContent(item.content, item.path, item.language, 'code');
    });

    if (chunks.length === 0) {
      updateJob(jobId, { stage: 'ready', chunks: 0 });
      console.info('[api.ingest.response]', { repoUrl, jobId, crawled: crawled.length, queued: 0 });
      return;
    }

    await enqueueChunks(chunks.map((chunk) => ({
      content: chunk.content,
      sourceType: chunk.sourceType,
      filePath: chunk.filePath,
      language: chunk.language ?? null,
      metadata: chunk.metadata ?? {},
      repoUrl,
      jobId,
    })));
    updateJob(jobId, { stage: 'queued', chunks: chunks.length });
    console.info('[api.ingest.response]', { repoUrl, jobId, crawled: crawled.length, queued: chunks.length });
  } catch (error) {
    console.error('[api] ingest failed:', error);
    updateJob(jobId, { stage: 'error', error: error instanceof Error ? error.message : 'Unable to ingest repository' });
  }
}

const port = Number(process.env.PORT ?? 3000);
if (process.env.NODE_ENV !== 'test') {
  app.listen(port, () => {
    console.log(`[api] listening on http://localhost:${port}`);
  });
  startWorker().then(() => console.info('[worker] started with API')).catch((error) => console.error('[worker] failed to start:', error));
}

export default app;
