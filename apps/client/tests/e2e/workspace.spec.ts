import AxeBuilder from '@axe-core/playwright';
import { expect, test, type Page } from '@playwright/test';

import type { Repository } from '../../src/types';
import { ids, installApiMocks, login } from './fixtures';

const repository: Repository = {
  id: ids.repository,
  source_url: 'https://github.com/example/project',
  source_type: 'github_public',
  history_enabled: true,
  last_indexed_at: new Date('2026-01-02T10:00:00Z').toISOString(),
};

function seriousViolations(
  violations: Awaited<ReturnType<AxeBuilder['analyze']>>['violations'],
) {
  return violations.filter(
    (violation) => violation.impact === 'serious' || violation.impact === 'critical',
  );
}

async function openWorkspace(page: Page) {
  await login(page);
  await page.getByRole('link', { name: 'Open workspace' }).click();
  await expect(page).toHaveURL(new RegExp(`/repositories/${ids.repository}$`));
  await expect(page.getByRole('heading', { name: 'example/project' })).toBeVisible();
}

test.describe('workspace', () => {
  test('queues a repository and reports completed ingestion', async ({ page }) => {
    const state = await installApiMocks(page);
    await login(page);

    await page
      .getByLabel('Public GitHub repository URL')
      .fill('https://github.com/example/project');
    await page.getByLabel(/Include public development history/i).check();
    await page.getByRole('button', { name: 'Index repository' }).click();

    await expect(page.getByRole('status').filter({ hasText: /Queued/ })).toBeVisible();
    await expect(
      page.getByRole('link', { name: /example\/project/ }).first(),
    ).toBeVisible({ timeout: 10_000 });
    await expect(page.getByText(/Indexed 120 chunks from 14 files/)).toBeVisible({
      timeout: 10_000,
    });
    expect(state.repositories).toHaveLength(1);
    expect(state.repositories[0].history_enabled).toBe(true);
  });

  test('streams a grounded answer with citations, source viewer, and feedback', async ({ page }) => {
    const state = await installApiMocks(page, { repositories: [repository] });
    await openWorkspace(page);

    const question = 'Where is authentication enforced?';
    await page.getByLabel('Ask a question about this repository').fill(question);
    await page.getByRole('button', { name: 'Send' }).click();

    await expect(page.getByLabel('Assistant answer')).toContainText(
      'Authentication is enforced in AuthMiddleware',
      { timeout: 10_000 },
    );
    await expect(page).toHaveURL(new RegExp(`conversation=${ids.conversation}`));
    await expect(page.getByText('Citations · 1')).toBeVisible();
    await expect(page.getByText('app/main.py:1-8')).toBeVisible();
    await expect(page.getByText(/Work trace · 2 steps/)).toBeVisible();
    await expect(page.getByText(question)).toBeVisible();

    await page.getByRole('button', { name: 'View source' }).click();
    const dialog = page.getByRole('dialog', { name: /source fragment/i });
    await expect(dialog).toBeVisible();
    await expect(dialog.getByText('from fastapi import FastAPI')).toBeVisible();
    expect(state.sourceRequests).toHaveLength(1);
    await dialog.getByRole('button', { name: 'Close source viewer' }).click();
    await expect(dialog).toBeHidden();

    await page.getByRole('button', { name: 'Helpful', exact: true }).click();
    await expect(page.getByText('Feedback saved')).toBeVisible();
    expect(state.feedback).toEqual({
      message_id: ids.assistantMessage,
      rating: 1,
      comment: null,
    });

    await expect(
      page.getByRole('link', { name: new RegExp(`Conversation ${ids.conversation}`) }),
    ).toBeVisible();
  });

  test('resumes a stored conversation from the URL', async ({ page }) => {
    await installApiMocks(page, {
      repositories: [repository],
      refreshAllowed: true,
      conversations: [
        {
          id: ids.conversation,
          repository_id: ids.repository,
          updated_at: new Date().toISOString(),
        },
      ],
      conversationMessages: [
        {
          id: 'user-msg-1',
          role: 'user',
          content: 'Where is authentication enforced?',
          created_at: new Date().toISOString(),
        },
        {
          id: ids.assistantMessage,
          role: 'assistant',
          content: 'Authentication is enforced in `AuthMiddleware`.',
          created_at: new Date().toISOString(),
        },
      ],
    });

    await page.goto(`/repositories/${ids.repository}?conversation=${ids.conversation}`);
    await expect(page.getByRole('heading', { name: 'example/project' })).toBeVisible();
    await expect(page.getByText('Where is authentication enforced?')).toBeVisible();
    await expect(page.getByText('Authentication is enforced in AuthMiddleware.')).toBeVisible();
  });

  test('shows an explicit provider error instead of a fabricated answer', async ({ page }) => {
    await installApiMocks(page, {
      repositories: [repository],
      chatMode: 'unavailable',
    });
    await openWorkspace(page);

    await page.getByLabel('Ask a question about this repository').fill('Explain the agent graph.');
    await page.getByRole('button', { name: 'Send' }).click();

    const alert = page.getByRole('alert').filter({ hasText: /No agent model provider/ });
    await expect(alert).toContainText('No agent model provider has been selected');
    await expect(alert).toContainText('Configure an LLM provider');
    await expect(page.getByLabel('Assistant answer')).toHaveCount(0);
  });

  test('is accessible and responsive on dashboard and repository views', async ({ page }) => {
    await installApiMocks(page, { repositories: [repository] });
    await login(page);

    const dashboardResults = await new AxeBuilder({ page })
      .withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa'])
      .analyze();
    expect(seriousViolations(dashboardResults.violations)).toEqual([]);

    await page.setViewportSize({ width: 390, height: 844 });
    const openNavigation = page.getByRole('button', { name: 'Open navigation' });
    await expect(openNavigation).toHaveAttribute('aria-expanded', 'false');
    const sidebar = page.getByRole('complementary', { name: 'Workspace navigation' });
    await expect(sidebar).not.toBeInViewport();

    await openNavigation.click();
    await expect(openNavigation).toHaveAttribute('aria-expanded', 'true');
    await expect(sidebar).toBeInViewport();

    await page.getByRole('link', { name: /example\/project/ }).click();
    await expect(page).toHaveURL(new RegExp(`/repositories/${ids.repository}$`));
    await expect(page.getByRole('heading', { name: 'example/project' })).toBeVisible();

    const repositoryResults = await new AxeBuilder({ page })
      .withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa'])
      .analyze();
    expect(seriousViolations(repositoryResults.violations)).toEqual([]);
  });
});
