import { expect, test } from '@playwright/test';

test('destinations preserve the inverse trace, investigation input and notebook', async ({ page }) => {
  const nav = page.getByRole('navigation', { name: 'Workspace destinations' });
  await page.goto('/inverse');
  await page.getByRole('button', { name: 'Find the inverse', exact: true }).click();
  await page.getByRole('button', { name: /2 Row operations/ }).click();
  await page.getByRole('slider', { name: 'Choose operation step' }).fill('1');
  await expect(page.getByLabel('Displayed step')).toHaveText('1');

  await nav.getByRole('link', { name: 'Investigations' }).click();
  await page.getByRole('textbox', { name: 'Comparison matrix C' }).fill('1 2\n3 4');
  await nav.getByRole('link', { name: 'My study' }).click();
  await page.getByRole('textbox', { name: 'Study notes' }).fill('Keep the two blocks together.');

  await page.goBack();
  await expect(page.getByRole('textbox', { name: 'Comparison matrix C' })).toHaveValue('1 2\n3 4');
  await page.getByRole('button', { name: 'Back to workspace' }).click();
  await expect(page.getByLabel('Displayed step')).toHaveText('1');
  await nav.getByRole('link', { name: 'My study' }).click();
  await expect(page.getByRole('textbox', { name: 'Study notes' })).toHaveValue('Keep the two blocks together.');
  await page.getByRole('button', { name: 'Saved workspaces', exact: true }).click();
  await expect(page).toHaveURL(/\/study\?tab=saved$/);
  await expect(page.getByRole('heading', { name: 'Saved workspaces' })).toBeVisible();
  await page.goBack();
  await expect(page.getByRole('textbox', { name: 'Study notes' })).toHaveValue('Keep the two blocks together.');
});

test('partial practice can be restored after visiting Learning', async ({ page }) => {
  await page.goto('/inverse');
  await page.getByRole('button', { name: 'Find the inverse', exact: true }).click();
  await page.getByRole('tab', { name: /Practice/ }).click();
  await page.getByRole('button', { name: 'Start this operation' }).click();
  const answer = page.locator('.practice-answer-row input').first();
  await answer.fill('123');
  await page.getByRole('link', { name: 'Learning', exact: true }).click();
  await expect(page.getByRole('heading', { name: 'Lesson library' })).toBeVisible();
  await page.getByRole('button', { name: 'Back to workspace' }).click();
  await page.getByRole('button', { name: 'Restore unfinished practice' }).click();
  await expect(answer).toHaveValue('123');
});

test('a shared snapshot stays read-only and opens a separate editable copy', async ({ page, browser }) => {
  await page.goto('/inverse');
  await page.getByRole('textbox', { name: 'A row 1, column 1', exact: true }).fill('7');
  await page.getByText('Share this workspace', { exact: true }).click();
  await page.getByRole('button', { name: 'Create share link' }).click();
  const link = page.getByRole('textbox', { name: /^Share link / });
  await expect(link).toHaveValue(/\/s\//);
  const visitor = await browser.newPage();
  try {
    await visitor.goto(await link.inputValue());
    await expect(visitor.getByRole('heading', { name: 'Shared matrix workspace' })).toBeVisible();
    await expect(visitor.getByRole('region', { name: /Original matrix A matrix/ })).toContainText('7');
    await expect(visitor.getByRole('navigation', { name: 'Workspace destinations' })).toHaveCount(0);
    await visitor.getByRole('link', { name: 'Open an editable copy' }).click();
    await expect(visitor.getByRole('textbox', { name: 'A row 1, column 1', exact: true })).toHaveValue('7');
    await expect(visitor).toHaveURL(/\/inverse$/);
  } finally {
    await visitor.close();
  }
});

test('every destination supports direct entry and the compact menu fits a phone', async ({ browser, page }) => {
  for (const [path, heading] of [
    ['/solve', 'Solve a system'],
    ['/reduction', 'Row reduction'],
    ['/understand', 'Understand the method'],
    ['/investigations', 'Investigations'],
    ['/learning', 'Learning'],
    ['/study?tab=saved', 'My study'],
  ]) {
    const fresh = await browser.newPage({ viewport: { width: 390, height: 780 } });
    try {
      await fresh.goto(new URL(path, test.info().project.use.baseURL).href);
      await expect(fresh.getByRole('heading', { name: heading, exact: true })).toBeVisible();
      expect(await fresh.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    } finally {
      await fresh.close();
    }
  }
  await page.setViewportSize({ width: 390, height: 780 });
  await page.goto('/study?tab=saved');
  await page.getByRole('button', { name: 'Menu' }).click();
  const menu = page.getByRole('dialog');
  await expect(menu).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(page.getByRole('button', { name: 'Menu' })).toBeFocused();
  await page.getByRole('button', { name: 'Menu' }).click();
  await menu.getByRole('link', { name: 'Find an inverse' }).click();
  await expect(page.getByRole('heading', { name: 'Find an inverse', exact: true })).toBeFocused();
});

