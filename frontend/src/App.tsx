import { FormEvent, useMemo, useState } from 'react';

const API_BASE = import.meta.env.VITE_API_BASE ?? '/api';

type QueryResponse = {
  answer: string;
  sources: string[];
  retrievedChunks?: Array<{
    id: string;
    filePath: string;
    sourceType: string;
    score: number;
    preview: string;
  }>;
  intent: string;
  retries: number;
  error?: string;
};

type IngestionStatus = {
  stage: 'crawling' | 'chunking' | 'queued' | 'embedding' | 'storing' | 'ready' | 'error';
  crawled: number;
  chunks: number;
  embedded: number;
  stored: number;
  error?: string;
};

const stages: Array<{ key: IngestionStatus['stage']; label: string }> = [
  { key: 'crawling', label: 'Crawl repository' },
  { key: 'chunking', label: 'Create chunks' },
  { key: 'queued', label: 'Queue chunks' },
  { key: 'embedding', label: 'Convert to embeddings' },
  { key: 'storing', label: 'Store vectors' },
  { key: 'ready', label: 'Ready to answer' },
];

export default function App() {
  const [repoUrl, setRepoUrl] = useState('https://github.com/Mahender069/Portfolio');
  const [query, setQuery] = useState('What does this project do?');
  const [answer, setAnswer] = useState('');
  const [sources, setSources] = useState<string[]>([]);
  const [retrievedChunks, setRetrievedChunks] = useState<NonNullable<QueryResponse['retrievedChunks']>>([]);
  const [intent, setIntent] = useState('');
  const [loading, setLoading] = useState(false);
  const [ingesting, setIngesting] = useState(false);
  const [status, setStatus] = useState('Ready');
  const [ingestion, setIngestion] = useState<IngestionStatus | null>(null);

  const repoName = useMemo(() => {
    const match = repoUrl.match(/github\.com[:/](.+?)(?:\.git)?$/i);
    return match ? match[1] : 'repository';
  }, [repoUrl]);

  const canAsk = !ingestion || ingestion.stage === 'ready' || ingestion.stored > 0;

  async function ingestRepo() {
    setIngesting(true);
    setStatus(`Ingesting ${repoName}...`);
    console.info('[frontend.ingest.request]', { repoUrl });

    try {
      const response = await fetch(`${API_BASE}/ingest`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ repoUrl }),
      });

      const data = await response.json();
      console.info('[frontend.ingest.response]', { status: response.status, data });
      if (!response.ok) {
        throw new Error(data?.error ?? 'Failed to ingest repository');
      }

      if (data.status) setIngestion(data.status);
      if (!data.jobId) {
        setStatus(`Queued ${data.queued ?? 0} chunks from ${repoName}`);
      } else {
        setStatus(`Tracking ${repoName}...`);
      }
      if (data.jobId) {
        let finished = false;
        while (!finished) {
          await new Promise((resolve) => setTimeout(resolve, 1000));
          const progressResponse = await fetch(`${API_BASE}/ingest/${data.jobId}`);
          const progress: IngestionStatus = await progressResponse.json();
          setIngestion(progress);
          setStatus(progress.stage === 'ready' ? `Ready: ${progress.stored} chunks indexed` : `Pipeline: ${progress.stage}`);
          finished = progress.stage === 'ready' || progress.stage === 'error';
        }
      }
    } catch (error) {
      console.error('[frontend.ingest.error]', error);
      setStatus(error instanceof Error ? error.message : 'Ingest failed');
    } finally {
      setIngesting(false);
    }
  }

  async function askQuestion(event: FormEvent) {
    event.preventDefault();
    setLoading(true);
    setStatus('Querying codebase...');
    setAnswer('');
    setSources([]);
    setRetrievedChunks([]);
    setIntent('');
    console.info('[frontend.query.request]', { query });

    try {
      const response = await fetch(`${API_BASE}/query`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ query, repoUrl }),
      });

      const data: QueryResponse = await response.json();
      console.info('[frontend.query.response]', { status: response.status, data });
      if (!response.ok) {
        throw new Error(data.error ?? data.answer ?? 'Unable to answer question');
      }

      setAnswer(data.answer ?? 'No answer returned.');
      setSources(data.sources ?? []);
      setRetrievedChunks(data.retrievedChunks ?? []);
      setIntent(data.intent ?? 'FACTUAL');
      setStatus('Answer generated');
    } catch (error) {
      console.error('[frontend.query.error]', error);
      setStatus(error instanceof Error ? error.message : 'Query failed');
      setAnswer('The system could not answer this question.');
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <div className="brand">Codebase Intelligence</div>
        <div className="section-label">Repository</div>
        <input
          value={repoUrl}
          onChange={(event) => setRepoUrl(event.target.value)}
          placeholder="https://github.com/owner/repo"
        />
        <button className="primary" onClick={ingestRepo} disabled={ingesting || !repoUrl.trim()}>
          {ingesting ? 'Ingesting…' : 'Ingest repository'}
        </button>

          <div className="status-box">
          <span className="status-dot" />
          {status}
          {ingestion && ingestion.stage === 'storing' && ingestion.stored > 0 && ' Partial index available'}
        </div>

        {ingestion && (
          <div className="pipeline-card">
            <div className="section-label">Ingestion pipeline</div>
            {stages.map((stage) => {
              const active = ingestion.stage === stage.key;
              const complete = stages.findIndex((item) => item.key === ingestion.stage) > stages.findIndex((item) => item.key === stage.key) || ingestion.stage === 'ready';
              return (
                <div className={`pipeline-step ${active ? 'active' : ''} ${complete ? 'complete' : ''}`} key={stage.key}>
                  <span className="step-icon">{complete ? '✓' : active ? '…' : '○'}</span>
                  <span>{stage.label}</span>
                </div>
              );
            })}
            {ingestion.stage === 'error' && (
              <div className="pipeline-error">Pipeline stopped: {ingestion.error ?? 'unknown error'}</div>
            )}
            <div className="pipeline-counts">
              <span>Files {ingestion.crawled}</span>
              <span>Chunks {ingestion.chunks}</span>
              <span>Embedded {ingestion.embedded}</span>
              <span>Stored {ingestion.stored}</span>
            </div>
          </div>
        )}
      </aside>

      <main className="main-panel">
        <form onSubmit={askQuestion} className="query-form">
          <textarea
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            placeholder="Ask a question about the repository..."
            rows={5}
          />
          <div className="actions-row">
            <button type="submit" className="primary" disabled={loading || !query.trim() || !canAsk}>
              {loading ? 'Thinking…' : 'Ask'}
            </button>
          </div>
        </form>

        <section className="card response-card">
          <div className="card-header">Response</div>
          <div className="answer-box">{answer || 'Your answer will appear here.'}</div>
        </section>

        <section className="card meta-card">
          <div className="meta-row">
            <span>Intent</span>
            <strong>{intent || '—'}</strong>
          </div>
          <div className="meta-row">
            <span>Sources</span>
            <strong>{sources.length ? `${sources.length} found` : 'None'}</strong>
          </div>
          {sources.length > 0 && (
            <ul className="source-list">
              {sources.map((source) => (
                <li key={source}>{source}</li>
              ))}
            </ul>
          )}
          {retrievedChunks.length > 0 && (
            <div className="retrieved-list">
              <div className="retrieved-title">Retrieved chunks</div>
              {retrievedChunks.map((chunk) => (
                <article className="retrieved-chunk" key={chunk.id}>
                  <div className="retrieved-heading">
                    <strong>{chunk.filePath}</strong>
                    <span>{chunk.score.toFixed(4)}</span>
                  </div>
                  <div className="retrieved-meta">{chunk.sourceType} · {chunk.id}</div>
                  <p>{chunk.preview}</p>
                </article>
              ))}
            </div>
          )}
        </section>
      </main>
    </div>
  );
}
