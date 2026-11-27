import { expect, test } from '@playwright/test';

for (const route of ['/docs', '/redoc']) {
  test(`API documentation renders under the public content security policy at ${route}`, async ({ page }) => {
    const errors: string[] = [];
    page.on('pageerror', error => errors.push(error.message));
    page.on('console', message => { if (message.type() === 'error') errors.push(message.text()); });
    await page.route(`**${route}`, async routing => {
      const response = await routing.fetch();
      if (routing.request().resourceType() === 'document') {
        await routing.fulfill({ response, headers: {
          ...response.headers(),
          'Content-Security-Policy': "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; font-src 'self'; img-src 'self' data:; connect-src 'self'; object-src 'none'; base-uri 'self'; frame-ancestors 'none'" + (route === '/redoc' ? "; worker-src 'self' blob:" : ''),
        } });
      } else await routing.fulfill({ response });
    });
    await page.goto(route);
    await expect(page.getByText('Matrix Inverse local API', { exact: false }).first()).toBeVisible({ timeout: 3500 });
    expect(errors).toEqual([]);
  });
}
