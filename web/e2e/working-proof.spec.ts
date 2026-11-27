import { expect, test } from '@playwright/test';

test('the phone editor reaches calculation before optional guidance', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto('/inverse');
  const calculate = page.getByRole('button', { name: 'Find the inverse', exact: true });
  const guidance = page.getByText('Why attach the identity?', { exact: true });
  const example = page.getByText('Choose an inverse example', { exact: true });
  await expect(calculate).toBeInViewport({ ratio: 1 });
  await expect(example).toBeInViewport({ ratio: 1 });
  expect((await guidance.boundingBox())!.y).toBeGreaterThan((await calculate.boundingBox())!.y);
  await page.getByRole('textbox', { name: 'A row 1, column 1', exact: true }).press('Enter');
  await expect(page.getByRole('textbox', { name: 'A row 2, column 1', exact: true })).toBeFocused();
});

test('the walkthrough starts combined and the result shows both exact products', async ({ page }) => {
  await page.goto('/inverse');
  const destinations = page.getByRole('navigation', { name: 'Workspace destinations' });
  const inverse = await destinations.getByRole('link', { name: 'Find an inverse' }).boundingBox();
  const solve = await destinations.getByRole('link', { name: 'Solve a system' }).boundingBox();
  expect(solve!.x).toBeGreaterThan(inverse!.x);
  expect(Math.abs(solve!.y - inverse!.y)).toBeLessThan(5);
  await page.getByRole('button', { name: 'Find the inverse', exact: true }).click();
  await page.getByRole('button', { name: /2 Row operations/ }).click();
  await expect(page.getByRole('region', { name: /Full augmented matrix/ })).toBeVisible();
  await page.getByRole('slider', { name: 'Choose operation step' }).fill('1');
  await expect(page.getByLabel('Displayed step')).toHaveText('1');
  await page.getByText('Compare before and after', { exact: true }).click();
  await expect(page.getByRole('region', { name: /Before the operation/ })).toBeVisible();
  await expect(page.getByRole('region', { name: /After the operation/ })).toBeVisible();
  await page.getByRole('button', { name: /3 Inverse & check/ }).click();
  for (const order of ['AA⁻¹', 'A⁻¹A']) {
    const product = page.getByRole('table', { name: order, exact: true });
    await expect(product).toBeVisible();
    await expect(product.locator('td')).toHaveCount(4);
  }
  await expect(page.getByRole('button', { name: 'Copy inverse', exact: true })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Copy answer', exact: true })).toHaveCount(0);
});
