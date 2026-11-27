import { expect, test } from '@playwright/test';
import { createRequire } from 'node:module';
const require = createRequire(import.meta.url);
const axe = require.resolve('axe-core/axe.min.js');

test('interactive row and mathematical labels include their visible content', async ({ page }) => {
  for (const path of ['/inverse', '/solve']) {
    await page.goto(path);
    await page.waitForLoadState('networkidle');
    await page.addScriptTag({ path: axe });
    const failures = await page.evaluate(async () => {
      const runtime = window as unknown as { axe: { run: (options: unknown) => Promise<{ violations: { id: string; nodes: unknown[] }[] }> } };
      const result = await runtime.axe.run({ runOnly: ['label-content-name-mismatch'] });
      return result.violations;
    });
    expect(failures).toEqual([]);
  }
});
