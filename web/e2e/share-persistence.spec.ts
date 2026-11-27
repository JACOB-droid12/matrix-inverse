import { expect, test, type Page } from '@playwright/test';

const shareInputs = (page: Page) => page.getByRole('textbox', { name: /^Share link / });

async function openShareDrawer(page: Page) {
  await page.goto('/inverse');
  await page.getByText('Share this workspace', { exact: true }).click();
}

test('creating and revoking links in two tabs preserves the other key', async ({ context, page }) => {
  const other = await context.newPage();
  await Promise.all([openShareDrawer(page), openShareDrawer(other)]);
  const responses = await Promise.all([page, other].map(async tab => {
    const response = tab.waitForResponse(r => r.url().endsWith('/api/shares') && r.status() === 201);
    await tab.getByRole('button', { name: 'Create share link', exact: true }).click();
    return (await response).json() as Promise<{ id: string; revokeToken: string }>;
  }));
  for (const tab of [page, other]) await expect(shareInputs(tab)).toHaveCount(2, { timeout: 2500 });

  const [first, second] = responses;
  const firstRow = page.getByRole('listitem').filter({ has: page.getByRole('textbox', { name: 'Share link ' + first.id }) });
  await firstRow.getByRole('button', { name: 'Revoke link' }).click();
  await expect(shareInputs(other)).toHaveCount(1);
  await openShareDrawer(other);
  const secondRow = other.getByRole('listitem').filter({ has: other.getByRole('textbox', { name: 'Share link ' + second.id }) });
  await secondRow.getByText('Save revocation key').click();
  await expect(secondRow.getByRole('textbox', { name: 'Revocation key' })).toHaveValue(second.revokeToken);
  expect((await page.request.get('/api/shares/' + first.id)).status()).toBe(404);
  expect((await page.request.get('/api/shares/' + second.id)).status()).toBe(200);
});

test('new links retain previously saved keys for all unexpired shares', async ({ page }) => {
  await page.addInitScript(() => {
    const links = Array.from({ length: 20 }, (_, index) => ({
      id: 'older' + index, revokeToken: 'key' + index, url: location.origin + '/s/older' + index,
      expiresAt: Date.now() / 1000 + 86400,
    }));
    localStorage.setItem('matrix-owned-links', JSON.stringify(links));
  });
  await openShareDrawer(page);
  await expect(shareInputs(page)).toHaveCount(20);
  await page.getByRole('button', { name: 'Create share link', exact: true }).click();
  await expect(shareInputs(page)).toHaveCount(21, { timeout: 2500 });
});

test('a damaged share list keeps valid legacy keys and discards invalid records', async ({ page }) => {
  const errors: string[] = [];
  page.on('pageerror', error => errors.push(error.message));
  await page.addInitScript(() => {
    const valid = { id: 'valid', revokeToken: 'validKey', url: location.origin + '/s/valid', expiresAt: Date.now() / 1000 + 3600 };
    localStorage.setItem('matrix-owned-links', JSON.stringify([
      null, {}, { ...valid, id: 'badToken', revokeToken: null }, { ...valid, id: 'badUrl', url: 'javascript:void(0)' },
      { ...valid, id: 'expired', expiresAt: 1 }, valid,
    ]));
    localStorage.setItem('matrix-owned-link:wrong', JSON.stringify({ link: { ...valid, id: 'wrong', url: '/s/wrong', expiresAt: '9999999999' } }));
  });
  await openShareDrawer(page);
  await expect(shareInputs(page)).toHaveCount(1, { timeout: 2500 });
  await expect(page.getByRole('textbox', { name: 'Share link valid' })).toHaveValue(/\/s\/valid$/);
  expect(errors).toEqual([]);
});

for (const [name, value] of [['null', 'null'], ['object', '{}']]) {
  test(`a saved share list containing a ${name} leaves the drawer usable`, async ({ page }) => {
    await page.addInitScript(raw => localStorage.setItem('matrix-owned-links', raw), value);
    await openShareDrawer(page);
    await expect(page.getByRole('button', { name: 'Create share link', exact: true })).toBeEnabled();
    await expect(shareInputs(page)).toHaveCount(0);
  });
}
