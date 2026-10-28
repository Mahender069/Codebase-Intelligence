import React from 'react';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import App from './App';

afterEach(() => {
  vi.restoreAllMocks();
});

describe('Codebase Intelligence frontend', () => {
  it('renders repository and question controls', () => {
    render(<App />);

    expect(screen.getByText('Codebase Intelligence')).toBeInTheDocument();
    expect(screen.getByDisplayValue('https://github.com/Mahender069/Portfolio')).toBeInTheDocument();
    expect(screen.getByDisplayValue('What does this project do?')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Ingest repository' })).toBeEnabled();
    expect(screen.getByRole('button', { name: 'Ask' })).toBeEnabled();
  });

  it('ingests a repository and displays queued chunk status', async () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(
      new Response(JSON.stringify({ queued: 9 }), { status: 200 }),
    );

    render(<App />);
    fireEvent.click(screen.getByRole('button', { name: 'Ingest repository' }));

    await waitFor(() => expect(screen.getByText(/Queued 9 chunks/)).toBeInTheDocument());
    expect(fetch).toHaveBeenCalledWith('/api/ingest', expect.objectContaining({ method: 'POST' }));
  });

  it('submits a question and renders the answer with sources', async () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(
      new Response(JSON.stringify({
        answer: 'It is a portfolio application.',
        sources: ['README.md'],
        intent: 'FACTUAL',
        retries: 0,
      }), { status: 200 }),
    );

    render(<App />);
    fireEvent.submit(screen.getByRole('button', { name: 'Ask' }).closest('form') as HTMLFormElement);

    await waitFor(() => expect(screen.getByText('It is a portfolio application.')).toBeInTheDocument());
    expect(screen.getByText('FACTUAL')).toBeInTheDocument();
    expect(screen.getByText('README.md')).toBeInTheDocument();
    expect(fetch).toHaveBeenCalledWith('/api/query', expect.objectContaining({ method: 'POST' }));
  });

  it('shows a readable error when the query API fails', async () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(
      new Response(JSON.stringify({ error: 'Service unavailable' }), { status: 503 }),
    );

    render(<App />);
    fireEvent.submit(screen.getByRole('button', { name: 'Ask' }).closest('form') as HTMLFormElement);

    await waitFor(() => expect(screen.getByText('Service unavailable')).toBeInTheDocument());
    expect(screen.getByText('The system could not answer this question.')).toBeInTheDocument();
  });
});
