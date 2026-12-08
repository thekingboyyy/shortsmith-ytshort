import { expect, test } from '@playwright/test';

test('service diagnostics and persisted system appearance', async ({ page }) => {
  await page.goto('/');
  await expect(page.getByText('Studio is ready')).toBeVisible();
  await page.getByRole('button', { name: 'Dark theme', exact: true }).click();
  await page.reload();
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark');
  await expect(page.locator('html')).toHaveCSS('color-scheme', 'dark');
  await expect(page.getByRole('button', { name: 'Dark theme', exact: true })).toHaveAttribute('aria-pressed', 'true');
  await expect(page.getByRole('button', { name: 'Active speaker', exact: true })).not.toHaveCSS('background-color', 'rgb(255, 255, 255)');
  await page.screenshot({ path: 'test-results/create-dark.png', fullPage: true });
  await page.getByRole('button', { name: 'Studio status', exact: true }).click();
  const dialog = page.getByRole('dialog', { name: 'Studio status and accounts' });
  await expect(dialog.getByText('Connected', { exact: true })).toHaveCount(6);
  await page.screenshot({ path: 'test-results/services-dark.png' });
  await page.getByRole('button', { name: 'Close studio status' }).click();
  await page.getByRole('button', { name: 'System theme', exact: true }).click();
  await page.emulateMedia({ colorScheme: 'light' });
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'light');
  await page.emulateMedia({ colorScheme: 'dark' });
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark');
  await expect(page.getByText('The backend isn’t connected yet.', { exact: false })).toHaveCount(0);
});
