import { expect, test, type Page } from '@playwright/test';

const firstEntry = (page: Page) => page.getByRole('textbox', { name: 'A row 1, column 1', exact: true });

async function openEditor(page: Page) {
  await page.goto('/inverse');
  const continueDraft = page.getByRole('button', { name: 'Continue with restored input' });
  if (await continueDraft.isVisible()) await continueDraft.click();
}

async function leavePage(page: Page) {
  await page.goto('about:blank');
}

test('an untouched visit does not create a recovery prompt', async ({ page }) => {
  await page.goto('/inverse');
  await leavePage(page);
  await page.goto('/inverse');
  await expect(firstEntry(page)).toBeEnabled();
});

test('leaving an untouched tab preserves a newer draft from another tab', async ({ context, page }) => {
  const stale = await context.newPage();
  await openEditor(page);
  await openEditor(stale);
  await firstEntry(page).fill('17');
  await leavePage(page);
  await leavePage(stale);
  await page.goto('/inverse');
  await expect(firstEntry(page)).toHaveValue('17');
});

test('edits from two tabs remain separately recoverable', async ({ context, page }) => {
  const other = await context.newPage();
  await openEditor(page);
  await openEditor(other);
  await firstEntry(page).fill('17');
  await leavePage(page);
  await firstEntry(other).fill('23');
  await leavePage(other);
  await page.goto('/inverse');
  await expect(firstEntry(page)).toHaveValue('23');
  await page.getByRole('button', { name: 'Resume other saved draft', exact: true }).click();
  await expect(firstEntry(page)).toHaveValue('17');
});
import { defaults } from '../src/persistence';
import { gridDraft } from '../src/inputDraft';

test('resuming a readable draft preserves explicit recovery for a damaged draft', async ({ page }) => {
  const problem = { a: [['7']], b: ['2'], labels: ['x'] };
  await page.addInitScript(session => {
    localStorage.setItem('matrix-inverse-web-v1', JSON.stringify(session));
    localStorage.setItem('matrix-inverse-draft:damaged', '{broken envelope');
  }, {
    format: 'matrix-inverse-web', version: 8, task: 'inverse', problem, preferences: defaults,
    position: { stage: 1, cursor: 0 }, exploration: { operations: [] }, lessonId: null,
    input: gridDraft(problem), study: { name: '', notes: '', bookmarks: [], branches: [], practiceDraft: null, mistakeDrafts: {} },
    investigations: [],
  });
  await page.goto('/inverse');
  const download = page.getByRole('button', { name: 'Download protected draft', exact: true });
  await expect(download).toBeVisible();
  await page.getByRole('button', { name: 'Resume saved session', exact: true }).click();
  await expect(download).toBeVisible();
  await page.getByRole('button', { name: 'Discard protected draft', exact: true }).click();
  await expect(download).toHaveCount(0);
  await expect(firstEntry(page)).toBeEnabled();
  await expect(firstEntry(page)).toHaveValue('7');
});
