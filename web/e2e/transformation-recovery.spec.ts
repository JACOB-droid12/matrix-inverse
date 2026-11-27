import { expect, test } from '@playwright/test';

test('restoring a previous valid vector clears a transformation error', async ({ page }) => {
  await page.goto('/understand');
  const evidence = page.locator('.transformation-lab');
  await expect(evidence.getByRole('heading', { name: 'Original vector' })).toBeVisible();
  const coordinate = page.getByRole('textbox', { name: 'Vector horizontal coordinate' });
  await coordinate.fill('1/0');
  await expect(evidence.getByRole('alert')).toContainText('denominator');
  await coordinate.fill('1');
  await expect(evidence.getByRole('heading', { name: 'Original vector' })).toBeVisible({ timeout: 2500 });
  await expect(evidence.getByRole('alert')).toHaveCount(0);
  await page.getByRole('link', { name: 'Learning', exact: true }).click();
  await page.getByRole('link', { name: 'Understand the method', exact: true }).click();
  await expect(evidence.getByRole('heading', { name: 'Original vector' })).toBeVisible();
});
