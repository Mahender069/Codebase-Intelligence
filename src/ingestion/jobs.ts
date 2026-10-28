import crypto from 'crypto';

export type IngestionStage = 'crawling' | 'chunking' | 'queued' | 'embedding' | 'storing' | 'ready' | 'error';

export type IngestionJob = {
  id: string;
  repoUrl: string;
  stage: IngestionStage;
  crawled: number;
  chunks: number;
  embedded: number;
  stored: number;
  error?: string;
  updatedAt: string;
};

const jobs = new Map<string, IngestionJob>();
const stageRank: Record<IngestionStage, number> = {
  crawling: 0,
  chunking: 1,
  queued: 2,
  embedding: 3,
  storing: 4,
  ready: 5,
  error: 6,
};

export function createJob(repoUrl: string): IngestionJob {
  const job: IngestionJob = {
    id: crypto.randomUUID(),
    repoUrl,
    stage: 'crawling',
    crawled: 0,
    chunks: 0,
    embedded: 0,
    stored: 0,
    updatedAt: new Date().toISOString(),
  };
  jobs.set(job.id, job);
  return job;
}

export function updateJob(id: string, update: Partial<IngestionJob>): IngestionJob | undefined {
  const job = jobs.get(id);
  if (!job) return undefined;
  if (update.stage && update.stage !== 'error' && job.stage !== 'error' && stageRank[update.stage] < stageRank[job.stage]) {
    delete update.stage;
  }
  Object.assign(job, update, { updatedAt: new Date().toISOString() });
  return job;
}

export function getJob(id: string): IngestionJob | undefined {
  return jobs.get(id);
}
