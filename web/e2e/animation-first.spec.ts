import { expect, test } from '@playwright/test';
import { defaults } from '../src/persistence';
import { gridDraft } from '../src/inputDraft';
import { emptyStudyRecord } from '../src/notebook';

for (const width of [390, 1280]) {
  test(`new inverse calculations open the walkthrough at width ${width}`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 });
    await page.goto('/inverse');
    await page.getByRole('button', { name: 'Find the inverse', exact: true }).click();
    await expect(page.getByRole('heading', { name: 'Turn A into the identity.', exact: true })).toBeVisible({ timeout: 3000 });
    await expect(page.getByRole('heading', { name: 'Turn A into the identity.', exact: true })).toBeInViewport({ ratio: 1 });
    await expect(page.getByRole('button', { name: /2 Row operations/ })).toHaveAttribute('aria-current', 'step');
    await expect(page.getByLabel('Displayed step', { exact: true })).toHaveText('0');
    const play = page.getByRole('button', { name: 'Play row operations', exact: true });
    await expect(play).toBeEnabled();
    await expect(page.getByRole('heading', { name: 'Your inverse is ready', exact: true })).toHaveCount(0);
    await page.getByRole('button', { name: 'Skip to answer', exact: true }).click();
    await expect(page.getByRole('heading', { name: 'Your inverse is ready', exact: true })).toBeVisible();
    await expect(page.getByRole('table', { name: 'AA⁻¹', exact: true })).toBeVisible();
  });
}

test('skipping a running walkthrough pauses it and keeps its place', async ({ page }) => {
  await page.goto('/inverse');
  await page.getByRole('button', { name: 'Find the inverse', exact: true }).click();
  await page.getByRole('button', { name: 'Play row operations', exact: true }).click();
  await expect(page.getByLabel('Displayed step', { exact: true })).toHaveText('1');
  await page.getByRole('button', { name: 'Skip to answer', exact: true }).click();
  await expect(page.getByRole('heading', { name: 'Your inverse is ready', exact: true })).toBeVisible();
  await page.getByRole('button', { name: 'Watch how this inverse was found', exact: true }).click();
  await expect(page.getByLabel('Displayed step', { exact: true })).toHaveText('1');
  await expect(page.getByRole('button', { name: 'Pause playback', exact: true })).toHaveCount(0);
  await expect(page.getByRole('button', { name: 'Play row operations', exact: true })).toBeEnabled();
});

test('resuming a saved answer restores the answer screen', async ({ page }) => {
  const problem = { a: [['2', '1'], ['1', '3']], b: ['5', '7'], labels: ['x₁', 'x₂'] };
  await page.addInitScript(session => localStorage.setItem('matrix-inverse-web-v1', JSON.stringify(session)), {
    format: 'matrix-inverse-web', version: 8, task: 'inverse', problem, preferences: defaults,
    position: { stage: 3, cursor: 0 }, exploration: { operations: [] }, lessonId: null,
    input: gridDraft(problem), study: emptyStudyRecord(), investigations: [],
  });
  await page.goto('/inverse');
  await page.getByRole('button', { name: 'Resume saved session', exact: true }).click();
  await expect(page.getByRole('heading', { name: 'Your inverse is ready', exact: true })).toBeVisible();
  await expect(page.getByRole('button', { name: /3 Inverse & check/ })).toHaveAttribute('aria-current', 'step');
});

test('an identity matrix can proceed directly when there are no operations to play', async ({ page }) => {
  await page.goto('/inverse');
  for (let row = 0; row < 2; row++) {
    for (let column = 0; column < 2; column++) {
      await page.getByRole('textbox', { name: `A row ${row + 1}, column ${column + 1}`, exact: true }).fill(row === column ? '1' : '0');
    }
  }
  await page.getByRole('button', { name: 'Find the inverse', exact: true }).click();
  await expect(page.getByLabel('Displayed step', { exact: true })).toHaveText('0');
  await expect(page.getByRole('button', { name: 'Play row operations', exact: true })).toBeDisabled();
  await page.getByRole('button', { name: 'View inverse result', exact: true }).click();
  await expect(page.getByRole('heading', { name: 'Your inverse is ready', exact: true })).toBeVisible();
});
