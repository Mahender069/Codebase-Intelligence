import AxeBuilder from '@axe-core/playwright';
import { expect, test } from '@playwright/test';

import { installApiMocks, login } from './fixtures';

test.describe('authentication', () => {
  test('validates credentials locally before calling the API', async ({ page }) => {
    await installApiMocks(page);
    await page.goto('/login');
    await expect(page.getByRole('heading', { name: /sign in/i })).toBeVisible();

    await page.getByLabel('Email').fill('not-an-email');
    await page.getByLabel('Password').fill('');
    await page.getByRole('button', { name: 'Sign in' }).click();

    await expect(page.getByText('Enter a valid email address.')).toBeVisible();
    await expect(page.getByText('Password is required.')).toBeVisible();
    await expect(page).toHaveURL(/\/login$/);
  });

  test('signs in and lands on the dashboard', async ({ page }) => {
    await installApiMocks(page);
    await login(page);
    await expect(page.getByRole('heading', { name: /workspace overview/i })).toBeVisible();
    await expect(page.locator('#repository-list-heading')).toBeVisible();
    await expect(page.getByText(idsEmail)).toBeVisible();
  });

  test('registers a new account with client-side password rules', async ({ page }) => {
    await installApiMocks(page);
    await page.goto('/register');
    await expect(page.getByRole('heading', { name: /create your workspace/i })).toBeVisible();

    await page.getByLabel('Email').fill('new-user@example.com');
    await page.getByLabel('Password', { exact: true }).fill('short');
    await page.getByLabel('Confirm password').fill('short');
    await page.getByRole('button', { name: 'Create account' }).click();
    await expect(page.getByText('Use at least 12 characters.')).toBeVisible();
    await expect(page).toHaveURL(/\/register$/);

    await page.getByLabel('Password', { exact: true }).fill('correct-horse-battery');
    await page.getByLabel('Confirm password').fill('correct-horse-battery');
    await page.getByRole('button', { name: 'Create account' }).click();
    await expect(page).toHaveURL(/\/dashboard$/);
  });

  test('login page has no serious accessibility violations', async ({ page }) => {
    await installApiMocks(page);
    await page.goto('/login');
    await expect(page.getByRole('button', { name: 'Sign in' })).toBeVisible();
    const results = await new AxeBuilder({ page })
      .withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa'])
      .analyze();
    expect(
      results.violations.filter(
        (violation) => violation.impact === 'serious' || violation.impact === 'critical',
      ),
    ).toEqual([]);
  });
});

const idsEmail = 'dev@example.com';
