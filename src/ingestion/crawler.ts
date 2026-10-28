import { Octokit } from '@octokit/rest';
import crypto from 'crypto';
import { SourceType } from '../types';

export type CrawlItem = {
  path: string;
  content: string;
  type: 'code' | 'doc' | 'issue';
  language?: string;
};

const ALLOWED_EXTENSIONS = new Set(['.ts', '.js', '.py', '.md']);

export async function crawlRepo(repoUrl: string, token?: string): Promise<CrawlItem[]> {
  try {
    const normalized = repoUrl.replace(/\.git$/, '');
    const match = normalized.match(/github\.com[:/](.+?)\/(.+)$/);
    if (!match) {
      throw new Error('Invalid GitHub repository URL');
    }
    const [, owner, repo] = match;

    const octokit = new Octokit({ auth: token ?? process.env.GITHUB_TOKEN });
    const treeResponse = await octokit.git.getTree({
      owner,
      repo,
      tree_sha: 'HEAD',
      recursive: 'true',
    });

    const items: CrawlItem[] = [];
    const files = (treeResponse.data.tree ?? []).filter(
      (entry) => entry.type === 'blob' && entry.path && entry.path.includes('/') !== false,
    );

    for (const file of files) {
      if (!file.path) continue;
      const ext = file.path.includes('.') ? file.path.slice(file.path.lastIndexOf('.')).toLowerCase() : '';
      if (!ALLOWED_EXTENSIONS.has(ext)) continue;

      const fileResponse = await octokit.repos.getContent({
        owner,
        repo,
        path: file.path,
      });

      if (Array.isArray(fileResponse.data)) continue;
      const payload = fileResponse.data as unknown as { content?: string | null };
      if (typeof payload.content !== 'string' || payload.content.length === 0) continue;

      const content = Buffer.from(payload.content, 'base64').toString('utf8');
      items.push({
        path: file.path,
        content,
        type: ext === '.md' ? 'doc' : 'code',
        language: ext === '.ts' ? 'typescript' : ext === '.js' ? 'javascript' : ext === '.py' ? 'python' : undefined,
      });
    }

    const issuesResponse = await octokit.issues.listForRepo({
      owner,
      repo,
      state: 'open',
      per_page: 100,
    });

    for (const issue of issuesResponse.data) {
      const title = issue.title ?? 'Untitled issue';
      const body = issue.body ?? '';
      const comments: string[] = [];
      if (issue.number) {
        const commentResponse = await octokit.issues.listComments({
          owner,
          repo,
          issue_number: issue.number,
          per_page: 5,
        });
        comments.push(...commentResponse.data.map((comment) => comment.body ?? ''));
      }
      items.push({
        path: `issues/${issue.number ?? crypto.randomUUID()}`,
        content: [title, body, ...comments].filter(Boolean).join('\n\n'),
        type: 'issue',
      });
    }

    return items;
  } catch (error) {
    console.error('[crawler] failed:', error);
    throw error;
  }
}

export function normalizeSourceType(type: CrawlItem['type']): SourceType {
  if (type === 'code') return 'CODE';
  if (type === 'issue') return 'ISSUE';
  return 'DOC';
}
