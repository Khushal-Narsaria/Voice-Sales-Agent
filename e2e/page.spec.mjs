import { test, expect } from '@playwright/test';

const sizes = { mobile: [375, 812], tablet: [768, 1024], desktop: [1280, 860] };

for (const [name, [width, height]] of Object.entries(sizes)) {
  test(`replay demo works at ${name}`, async ({ page }) => {
    const errors = [];
    page.on('pageerror', e => errors.push(e.message));
    page.on('console', m => { if (m.type() === 'error' && !m.text().includes('api/health') && !m.text().includes('404')) errors.push(m.text()); });
    await page.setViewportSize({ width, height });
    await page.goto('./');
    await expect(page.locator('.mode.demo')).toContainText('Demo mode');
    await page.getByRole('button', { name: 'Next turn' }).click();
    await page.getByRole('button', { name: 'Next turn' }).click();
    await expect(page.locator('.sim-log .bubble')).toHaveCount(5);
    await page.waitForTimeout(500);
    await page.screenshot({ path: `docs/screenshots/${name}.png`, fullPage: false });
    for (const tab of ['Overview', 'Calls', 'Voice', 'Iterations']) {
      const b = page.getByRole('tab', { name: tab });
      await b.click();
    }
    expect(errors).toEqual([]);
  });
}

test('replay plays a whole call to its end', async ({ page }) => {
  await page.goto('./');
  const next = page.locator('.sim-controls .primary');
  while (await next.isEnabled()) await next.click();
  await expect(page.locator('.sim-log .outcome')).toContainText('Ended as');
});
