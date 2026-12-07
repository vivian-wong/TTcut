import { expect, test } from '@playwright/test';
import { chromium, type Browser, type Page } from 'playwright';
import { execFileSync, spawn, type ChildProcess } from 'node:child_process';
import { mkdir, readFile, writeFile } from 'node:fs/promises';
import type { AppEvent } from '../../src/shared/api';
import { createServer } from 'node:net';
import os from 'node:os';
import path from 'node:path';
import { setTimeout as delay } from 'node:timers/promises';

const projectRoot = path.resolve(process.cwd());
const arch = process.env.TTCUT_MAC_ARCH?.trim() || 'arm64';
const electronPath = process.env.TTCUT_E2E_ELECTRON
  ?? path.join(projectRoot, `out/Vivian's TT Cutting Tool-darwin-${arch}/Vivian's TT Cutting Tool.app/Contents/MacOS/Vivian's TT Cutting Tool`);

declare global { interface Window { __ttcutReleaseEvents: AppEvent[] } }

async function taskResult(page: Page, taskId: string, type: AppEvent['type']): Promise<AppEvent> {
  let result: AppEvent | undefined;
  await expect.poll(async () => {
    result = await page.evaluate(({ taskId, type }) => window.__ttcutReleaseEvents.find(
      (event) => event.type !== 'progress' && event.taskId === taskId && (event.type === type || event.type === 'error'),
    ), { taskId, type });
    return Boolean(result);
  }, { timeout: 18 * 60_000, intervals: [1000] }).toBe(true);
  if (!result || result.type === 'error') throw new Error(JSON.stringify(result));
  expect(result.type).toBe(type);
  return result;
}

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
  test.setTimeout(process.env.TTCUT_MAC_REAL_VIDEO ? 30 * 60_000 : 90_000);
  const userData = path.join(os.tmpdir(), `ttcut-e2e-${process.pid}-${Date.now()}`);
  await mkdir(userData, { recursive: true });
  const port = await freePort();
  const child = spawn(electronPath, [
    `--remote-debugging-port=${port}`,
    '--remote-allow-origins=*',
    `--user-data-dir=${userData}`,
  ], {
    cwd: projectRoot,
    stdio: ['ignore', 'ignore', 'pipe'],
    env: { ...process.env, ELECTRON_ENABLE_LOGGING: '1' },
  });
  let browser: Browser | null = null;
  let page: Page | null = null;
  let stderr = '';
  child.stderr?.on('data', (chunk) => { stderr += String(chunk); });
  try {
    ({ browser, page } = await waitForPage(port, child));
    await page.waitForLoadState('domcontentloaded');
    await expect(page.getByRole('button', { name: /设置|Settings/, exact: true })).toBeVisible();
    await page.getByRole('button', { name: /设置|Settings/, exact: true }).click();
    await expect(page.locator('h1').filter({ hasText: /^(设置|Settings)$/ })).toBeVisible();
    await expect(page.locator('h2').filter({ hasText: /^(本地组件|Local components)$/ })).toBeVisible();
    await expect(page.locator('.setup-manual')).toHaveCount(0);
    await expect(page.locator('body')).not.toContainText('Windows');
    const bootstrap = await page.evaluate(() => window.ttcut.bootstrap());
    expect(bootstrap.logsPath.startsWith(userData)).toBe(true);
    await page.evaluate(() => {
      window.__ttcutReleaseEvents = [];
      window.ttcut.onTaskEvent((event) => window.__ttcutReleaseEvents.push(event));
    });
    if (process.env.TTCUT_MAC_INSTALL_RUNTIME === '1') {
      const task = await page.evaluate(() => window.ttcut.installAnalysisComponent(true));
      await taskResult(page, task, 'component-result');
    }
    const videoPath = process.env.TTCUT_MAC_REAL_VIDEO;
    if (videoPath) {
      const status = await page.evaluate(() => window.ttcut.refreshComponents());
      expect(status.analysis.available, JSON.stringify(status)).toBe(true);
      expect(status.media.available, JSON.stringify(status)).toBe(true);
      const video = await page.evaluate((file) => window.ttcut.acceptDroppedVideo(file), path.resolve(videoPath));
      const task = await page.evaluate((file) => window.ttcut.startAnalysis({
        videoPath: file, calibrationChoice: { method: 'automatic' }, device: 'auto',
        historyVisibility: 'visible', analysisMode: 'full', blurballConfidenceThreshold: 0.5,
        blurballStage1ConfidenceThreshold: 0.5, blurballStage2ConfidenceThreshold: 0.5,
      }), video.path);
      const analysis = await taskResult(page, task, 'analysis-result');
      if (analysis.type !== 'analysis-result') throw new Error('Missing analysis');
      expect(analysis.data.rallies.length).toBeGreaterThan(0);
      expect(analysis.data.model_provenance?.analysis?.segmentation?.player_pose).toBe(true);
      const exportTask = await page.evaluate(({ id, rallies }) => window.ttcut.startExport({
        analysis_id: id, destination: 'source', outputs: { combined_video: true, rally_videos: true, premiere_xml: true },
        selection: { mode: 'custom', segments: rallies.map((rally) => ({
          source: 'detected' as const, clip_id: rally.id, rally_id: rally.id, display_index: rally.index,
          start_time_seconds: rally.start_time_seconds, end_time_seconds: rally.end_time_seconds,
        })) },
      }), { id: analysis.analysisId, rallies: analysis.data.rallies.slice(0, 3) });
      const exported = await taskResult(page, exportTask, 'export-result');
      if (exported.type !== 'export-result' || exported.data.kind !== 'custom-artifacts') throw new Error('Missing export');
      expect(exported.data.partialSuccess).toBe(false);
      expect(exported.data.failedRallies).toEqual([]);
      expect(exported.data.rallyVideos).toHaveLength(Math.min(3, analysis.data.rallies.length));
      expect(exported.data.allRalliesVideo).toBeTruthy();
      expect(exported.data.premiereXml).toBeTruthy();
      expect(await readFile(exported.data.premiereXml!.outputPath, 'utf8')).toContain('<xmeml');
      const outputPath = exported.data.allRalliesVideo!.outputPath;
      const metadata = await page.evaluate((file) => window.ttcut.probeVideo(file), outputPath);
      expect(metadata.duration_seconds).toBeGreaterThan(0);
      const playable = await page.evaluate(async (file) => {
        const source = await window.ttcut.acceptDroppedVideo(file);
        const media = document.createElement('video');
        media.muted = true;
        document.body.append(media);
        try {
          await new Promise<void>((resolve, reject) => {
            media.onloadeddata = () => resolve();
            media.onerror = () => reject(new Error('Export cannot be decoded'));
            media.src = source.mediaUrl;
          });
          await media.play();
          return { width: media.videoWidth, height: media.videoHeight, duration: media.duration };
        } finally { media.pause(); media.remove(); }
      }, outputPath);
      expect(playable.width).toBeGreaterThan(0);
      const reopened = await page.evaluate((id) => window.ttcut.openHistory(id), analysis.analysisId);
      expect(reopened.analysis.rallies).toEqual(analysis.data.rallies);
      await mkdir(path.join(projectRoot, 'output', 'release-verification'), { recursive: true });
      await writeFile(path.join(projectRoot, 'output', 'release-verification', 'receipt.json'), JSON.stringify({
        version: bootstrap.version, arch, runtimeInstalled: process.env.TTCUT_MAC_INSTALL_RUNTIME === '1',
        components: status, rallyCount: analysis.data.rallies.length,
        provenance: analysis.data.model_provenance, exported: exported.data, playable,
      }, null, 2));
      // Analysis must not mutate sealed resources (for example, Python caches).
      execFileSync('codesign', ['--verify', '--deep', '--strict', path.resolve(electronPath, '../../..')]);
    }
  } finally {
    if (test.info().status !== test.info().expectedStatus) console.error(stderr);
    if (page && !page.isClosed()) await page.evaluate(() => window.ttcut.confirmClose('exit')).catch(() => undefined);
    if (browser) await browser.close().catch(() => undefined);
    if (child.exitCode === null) child.kill();
  }
});
