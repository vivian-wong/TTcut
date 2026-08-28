import { expect, test } from '@playwright/test';
import { chromium, type Browser, type Page } from 'playwright';
import { spawn, type ChildProcess } from 'node:child_process';
import { mkdir } from 'node:fs/promises';
import { createServer } from 'node:net';
import os from 'node:os';
import path from 'node:path';
import { setTimeout as delay } from 'node:timers/promises';

const projectRoot = path.resolve(process.cwd());
const arch = process.env.TTCUT_MAC_ARCH?.trim() || process.arch;
const electronPath = process.env.TTCUT_E2E_ELECTRON
  ?? path.join(projectRoot, `out/TTcut-darwin-${arch}/TTcut.app/Contents/MacOS/TTcut`);

async function freePort(): Promise<number> {
  const server = createServer();
  await new Promise<void>((resolve, reject) => {
    server.once('error', reject);
    server.listen(0, '127.0.0.1', () => resolve());
  });
  const address = server.address();
  if (!address || typeof address === 'string') throw new Error('Could not allocate a CDP port.');
  await new Promise<void>((resolve, reject) => server.close((error) => error ? reject(error) : resolve()));
  return address.port;
}

async function waitForPage(port: number, child: ChildProcess): Promise<{ browser: Browser; page: Page }> {
  const deadline = Date.now() + 45_000;
  while (Date.now() < deadline) {
    if (child.exitCode !== null) throw new Error(`TTcut exited before startup (${child.exitCode}).`);
    try {
      const response = await fetch(`http://127.0.0.1:${port}/json/version`);
      if (response.ok) {
        const browser = await chromium.connectOverCDP(`http://127.0.0.1:${port}`);
        const page = browser.contexts().flatMap((context) => context.pages())
          .find((candidate) => candidate.url().startsWith('file:'));
        if (page) return { browser, page };
        await delay(100);
      }
    } catch {
      // The packaged application is still starting.
    }
    await delay(200);
  }
  throw new Error('Timed out waiting for the packaged macOS app.');
}

test('packaged macOS app launches and exposes the native setup surface', async () => {
  test.skip(process.platform !== 'darwin', 'This smoke test targets the macOS packaged app.');
  test.setTimeout(90_000);
  const userData = path.join(os.tmpdir(), `ttcut-e2e-${process.pid}-${Date.now()}`);
  await mkdir(userData, { recursive: true });
  const port = await freePort();
  const child = spawn(electronPath, [
    `--remote-debugging-port=${port}`,
    '--remote-allow-origins=*',
    '--no-sandbox',
    '--disable-gpu',
    `--user-data-dir=${userData}`,
  ], {
    cwd: projectRoot,
    stdio: ['ignore', 'ignore', 'pipe'],
    env: { ...process.env, ELECTRON_ENABLE_LOGGING: '1' },
  });
  let browser: Browser | null = null;
  let page: Page | null = null;
  try {
    ({ browser, page } = await waitForPage(port, child));
    await page.waitForLoadState('domcontentloaded');
    await expect(page.getByRole('heading', { name: /选择比赛视频|Select a match video/ })).toBeVisible();
    await page.getByRole('button', { name: /设置|Settings/, exact: true }).click();
    await expect(page.locator('h1').filter({ hasText: /^(设置|Settings)$/ })).toBeVisible();
    await expect(page.locator('h2').filter({ hasText: /^(本地组件|Local components)$/ })).toBeVisible();
    await expect(page.locator('.setup-manual')).toHaveCount(0);
    await expect(page.locator('body')).not.toContainText('Windows');
  } finally {
    if (page && !page.isClosed()) await page.evaluate(() => window.ttcut.confirmClose('exit')).catch(() => undefined);
    if (browser) await browser.close().catch(() => undefined);
    if (child.exitCode === null) child.kill();
  }
});
