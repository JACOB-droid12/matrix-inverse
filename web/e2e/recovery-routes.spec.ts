import { expect, test } from '@playwright/test';
import { defaults } from '../src/persistence';
import { gridDraft } from '../src/inputDraft';

const calculators = [
  { task: 'inverse', path: '/inverse', heading: 'Find an inverse', button: 'Find the inverse' },
  { task: 'system', path: '/solve', heading: 'Solve a system', button: 'Solve the system' },
  { task: 'reduction', path: '/reduction', heading: 'Row reduction', button: 'Find RREF and rank' },
] as const;
const problem = { a: [['7', '1'], ['1', '3']], b: ['5', '7'], labels: ['x₁', 'x₂'] };

for (const saved of calculators) {
  for (const requested of calculators.filter(calculator => calculator !== saved)) {
    test(`continuing a saved ${saved.task} draft keeps the requested ${requested.task} calculator`, async ({ page }) => {
      await page.addInitScript(session => localStorage.setItem('matrix-inverse-web-v1', JSON.stringify(session)), {
        format: 'matrix-inverse-web', version: 8, task: saved.task, problem, preferences: defaults,
        position: { stage: 1, cursor: 0 }, exploration: { operations: [] }, lessonId: null,
        input: gridDraft(problem), study: { name: '', notes: '', bookmarks: [], branches: [], practiceDraft: null, mistakeDrafts: {} },
        investigations: [],
      });
      await page.goto(requested.path);
      await page.getByRole('button', { name: 'Continue with restored input' }).click();
      await expect(page).toHaveURL(new RegExp(requested.path + '$'), { timeout: 2200 });
      await expect(page.getByRole('heading', { level: 1 })).toHaveText(requested.heading);
      await expect(page.getByRole('link', { name: requested.heading, exact: true })).toHaveAttribute('aria-current', 'page');
      await expect(page.getByRole('textbox', { name: 'A row 1, column 1', exact: true })).toHaveValue('7');
      await expect(page.getByRole('button', { name: requested.button, exact: true })).toBeEnabled();
    });
  }
}

test('resuming an inverse draft from a direct solve link restores the saved trace', async ({ page }) => {
  await page.addInitScript(session => localStorage.setItem('matrix-inverse-web-v1', JSON.stringify(session)), {
    format: 'matrix-inverse-web', version: 8, task: 'inverse', problem, preferences: defaults,
    position: { stage: 2, cursor: 1 }, exploration: { operations: [] }, lessonId: null,
    input: gridDraft(problem), study: { name: '', notes: '', bookmarks: [], branches: [], practiceDraft: null, mistakeDrafts: {} },
    investigations: [],
  });
  await page.goto('/solve');
  await page.getByRole('button', { name: 'Resume saved session' }).click();
  await expect(page).toHaveURL(/\/inverse$/);
  await expect(page.getByRole('heading', { level: 1 })).toHaveText('Find an inverse');
  await expect(page.getByLabel('Displayed step')).toHaveText('1');
});
