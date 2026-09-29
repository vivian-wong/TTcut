import { mkdtemp, rm, writeFile } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import path from 'node:path';
import { afterEach, describe, expect, it } from 'vitest';
import { uniqueOutput } from '../src/main/export';

const temporaryDirectories: string[] = [];

afterEach(async () => {
  await Promise.all(temporaryDirectories.splice(0).map((directory) => rm(directory, { recursive: true, force: true })));
});

describe('batch output naming', () => {
  it('uses the source directory and increments collisions', async () => {
    const root = await mkdtemp(path.join(tmpdir(), 'ttcut-batch-output-'));
    temporaryDirectories.push(root);
    const source = path.join(root, 'match.mp4');
    const first = path.join(root, 'match - highlights 5+ bounces.mp4');
    await writeFile(source, 'source');
    await writeFile(first, 'existing');
    await expect(uniqueOutput(source, 'highlights 5+ bounces')).resolves.toBe(path.join(root, 'match - highlights 5+ bounces (2).mp4'));
  });

  it('exports a MOV source to an MP4 path', async () => {
    const root = await mkdtemp(path.join(tmpdir(), 'ttcut-batch-output-'));
    temporaryDirectories.push(root);
    const source = path.join(root, 'portrait match.MOV');
    await writeFile(source, 'source');
    await expect(uniqueOutput(source, 'all rallies')).resolves.toBe(path.join(root, 'portrait match - all rallies.mp4'));
  });
});
