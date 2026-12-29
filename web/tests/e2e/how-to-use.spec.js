import { expect, test } from '@playwright/test';
import { readFile } from 'node:fs/promises';

test('guide downloads the Python module on mobile', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto('/');
  await page.getByRole('button', { name: 'How to Use' }).click();
  await expect(page.getByRole('heading', { name: 'How to Use AMCAP' })).toBeVisible();
  await expect(page.getByRole('heading', { name: 'Manual Mode', exact: false })).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth)).toBe(false);
  const pending = page.waitForEvent('download');
  await page.getByRole('button', { name: 'Download Module' }).click();
  const download = await pending;
  expect(download.suggestedFilename()).toBe('amcap_client.py');
  const source = await readFile(await download.path(), 'utf8');
  expect(source).toContain('class AMCAPClient');
  expect(source).not.toContain('"__AMCAP_REGISTRY_URL__"');
  expect(source).not.toContain('"__AMCAP_RUNTIME_BUNDLE__"');
});
