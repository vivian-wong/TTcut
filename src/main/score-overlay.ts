// Burn the score tally into an exported combined video.
//
// The renderer draws one transparent full-frame PNG per scoreboard state (the same drawing
// as its live preview) and says when each is on screen. They become one image stream through
// FFmpeg's concat demuxer and are composited with `overlay`, which every FFmpeg build has --
// unlike `subtitles`, which needs libass.

import { access, mkdtemp, rm, writeFile } from 'node:fs/promises';
import os from 'node:os';
import path from 'node:path';
import { z } from 'zod';
import type { VideoMetadata } from '../shared/contracts';
import { resolveUsableMediaComponents } from './components';
import { outputPixelFormat, videoEncodingOptions } from './media-plan';
import { registerMediaPath } from './media-protocol';
import { probeVideo } from './probe';
import { runProcess } from './processes';

const base64Png = z.string().min(1).max(8_000_000).regex(/^[A-Za-z0-9+/=]+$/);

export const scoreOverlayRequestSchema = z.object({
  sourcePath: z.string().min(1),
  blank: base64Png,
  frames: z.array(z.object({
    start: z.number().finite().nonnegative(),
    end: z.number().finite().positive(),
    png: base64Png,
  }).strict()).min(1).max(4000),
}).strict();

export type { ScoreOverlayRequest, ScoreOverlayResult } from '../shared/api';
import type { ScoreOverlayRequest, ScoreOverlayResult } from '../shared/api';

/** ffconcat covering [0, duration]: each frame at its time, the blank image in the gaps. */
export function buildOverlayManifest(
  frames: readonly { start: number; end: number; file: string }[],
  blankFile: string,
  duration: number,
): string {
  const lines = ['ffconcat version 1.0'];
  const entry = (file: string, seconds: number) => {
    if (seconds <= 1e-6) return;
    lines.push(`file '${file.replace(/'/g, "'\\''")}'`, `duration ${seconds.toFixed(6)}`);
  };
  let at = 0;
  let last = blankFile;
  for (const frame of [...frames].sort((a, b) => a.start - b.start)) {
    const start = Math.max(at, Math.min(duration, frame.start));
    const end = Math.max(start, Math.min(duration, frame.end));
    entry(blankFile, start - at);
    entry(frame.file, end - start);
    if (end > start) last = frame.file;
    at = end;
  }
  if (duration - at > 1e-6) {
    entry(blankFile, duration - at);
    last = blankFile;
  }
  // the concat demuxer ignores the last entry's duration unless the file is repeated
  lines.push(`file '${last.replace(/'/g, "'\\''")}'`);
  return `${lines.join('\n')}\n`;
}

export function buildOverlayArgs(
  input: string,
  manifest: string,
  output: string,
  metadata: VideoMetadata,
  encoder: 'libx264' | 'libopenh264',
): string[] {
  return [
    '-hide_banner', '-nostdin', '-y',
    '-i', input,
    '-f', 'concat', '-safe', '0', '-i', manifest,
    '-filter_complex',
    `[1:v]format=rgba,scale=${metadata.width}:${metadata.height}[board];`
      + `[0:v:0][board]overlay=0:0:eof_action=repeat:format=auto,format=${outputPixelFormat(metadata, encoder)}[vout]`,
    '-map', '[vout]', '-map', '0:a?',
    ...videoEncodingOptions(metadata, encoder),
    '-c:a', 'copy',
    '-movflags', '+faststart',
    output,
  ];
}

async function exists(file: string): Promise<boolean> {
  try {
    await access(file);
    return true;
  } catch {
    return false;
  }
}

async function scoredOutputPath(source: string): Promise<string> {
  const directory = path.dirname(source);
  const base = path.basename(source, path.extname(source));
  for (let suffix = 1; ; suffix += 1) {
    const candidate = path.join(directory, suffix === 1 ? `${base} with score.mp4` : `${base} with score (${suffix}).mp4`);
    if (!(await exists(candidate))) return candidate;
  }
}

export async function burnScoreOverlay(request: ScoreOverlayRequest): Promise<ScoreOverlayResult> {
  const components = await resolveUsableMediaComponents();
  if (components.mediaEncoder !== 'libx264' && components.mediaEncoder !== 'libopenh264') {
    throw new Error('MEDIA_COMPONENT_UNAVAILABLE');
  }
  const metadata = await probeVideo(request.sourcePath);
  const work = await mkdtemp(path.join(os.tmpdir(), 'ttcut-score-'));
  try {
    const blankFile = path.join(work, 'blank.png');
    await writeFile(blankFile, Buffer.from(request.blank, 'base64'));
    const frames = await Promise.all(request.frames.map(async (frame, index) => {
      const file = path.join(work, `board-${String(index).padStart(5, '0')}.png`);
      await writeFile(file, Buffer.from(frame.png, 'base64'));
      return { start: frame.start, end: frame.end, file };
    }));
    const manifest = path.join(work, 'board.ffconcat');
    await writeFile(manifest, buildOverlayManifest(frames, blankFile, metadata.duration_seconds), 'utf8');
    const output = await scoredOutputPath(request.sourcePath);
    const result = await runProcess(components.ffmpeg, buildOverlayArgs(
      request.sourcePath, manifest, output, metadata, components.mediaEncoder,
    ));
    if (result.code !== 0) {
      await rm(output, { force: true });
      throw new Error(`SCORE_OVERLAY_FAILED: ${result.stderr.slice(-800)}`);
    }
    return { outputPath: output, outputName: path.basename(output), mediaUrl: registerMediaPath(output) };
  } finally {
    await rm(work, { recursive: true, force: true });
  }
}
