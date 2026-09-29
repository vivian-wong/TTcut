// Several recordings of one match, joined end to end into one video that the ordinary
// single-video flow then analyses. The table is looked for in the first part only.

import { randomUUID } from 'node:crypto';
import { mkdir, rename, rm, writeFile } from 'node:fs/promises';
import path from 'node:path';
import { app } from 'electron';
import { z } from 'zod';
import type { VideoMetadata } from '../shared/contracts';
import { resolveUsableMediaComponents, type MediaEncoder } from './components';
import { uniqueOutput } from './export';
import { logLine } from './logger';
import { buildConcatManifest, videoEncodingOptions } from './media-plan';
import { probeVideo } from './probe';
import { runProcess } from './processes';

export const MAX_JOINED_VIDEOS = 20;
export const JOINED_LABEL = 'joined';

export const joinVideosRequestSchema = z.object({
  paths: z.array(z.string().min(1)).min(2).max(MAX_JOINED_VIDEOS),
}).strict();

/** Stream copy only works when every part has the same picture format, a constant frame rate,
 * and either all or none of them have sound. */
export function canJoinByStreamCopy(parts: readonly VideoMetadata[]): boolean {
  const first = parts[0];
  if (!first) return false;
  return parts.every((part) => part.video_codec === first.video_codec
    && part.width === first.width
    && part.height === first.height
    && (part.pixel_format ?? null) === (first.pixel_format ?? null)
    && Math.abs(part.fps - first.fps) < 0.01
    && !part.variable_frame_rate
    && (part.audio_codec === null) === (first.audio_codec === null));
}

const AUDIO_RATE = 48_000;

export function buildJoinCopyArgs(manifest: string, output: string, hasAudio: boolean): string[] {
  // Picture is copied; sound is re-encoded, which is cheap and smooths any gap at a join.
  return [
    '-hide_banner', '-y', '-f', 'concat', '-safe', '0', '-i', manifest,
    '-map', '0:v:0', '-c:v', 'copy',
    ...(hasAudio ? ['-map', '0:a:0', '-c:a', 'aac', '-b:a', '192k', '-af', 'aresample=async=1'] : ['-an']),
    '-movflags', '+faststart', output,
  ];
}

/** Every part scaled and padded to the first part's frame, at its frame rate, then joined. */
export function buildJoinReencodeArgs(
  parts: readonly VideoMetadata[],
  encoder: MediaEncoder,
  output: string,
): string[] {
  const first = parts[0]!;
  const rate = first.nominal_fps_ratio ?? first.average_fps_ratio ?? String(first.fps);
  const { width, height } = first;
  // A part without sound gets silence of its own length, so the others' sound stays in sync.
  const audio = parts.some((part) => part.audio_codec !== null);
  const filters = parts.flatMap((part, index) => [
    `[${index}:v:0]scale=${width}:${height}:force_original_aspect_ratio=decrease,`
      + `pad=${width}:${height}:(ow-iw)/2:(oh-ih)/2,setsar=1,fps=${rate},format=yuv420p[v${index}]`,
    ...(!audio ? [] : part.audio_codec !== null
      ? [`[${index}:a:0]aresample=${AUDIO_RATE},aformat=channel_layouts=stereo[a${index}]`]
      : [`anullsrc=r=${AUDIO_RATE}:cl=stereo,atrim=duration=${part.duration_seconds.toFixed(3)}[a${index}]`]),
  ]);
  const joined = `${parts.map((_, index) => audio ? `[v${index}][a${index}]` : `[v${index}]`).join('')}`
    + `concat=n=${parts.length}:v=1:a=${audio ? 1 : 0}${audio ? '[v][a]' : '[v]'}`;
  return [
    '-hide_banner', '-y',
    ...parts.flatMap((part) => ['-i', part.path]),
    '-filter_complex', [...filters, joined].join(';'),
    '-map', '[v]',
    ...(audio ? ['-map', '[a]', '-c:a', 'aac', '-b:a', '192k'] : ['-an']),
    ...videoEncodingOptions(first, encoder),
    '-pix_fmt', 'yuv420p', '-movflags', '+faststart', output,
  ];
}

function joinedDurationMatches(output: VideoMetadata, parts: readonly VideoMetadata[]): boolean {
  const expected = parts.reduce((sum, part) => sum + part.duration_seconds, 0);
  return Math.abs(output.duration_seconds - expected) <= 1 + 0.5 * parts.length;
}

export type JoinedVideo = { path: string; firstPartSeconds: number; partCount: number };

export async function joinVideos(paths: readonly string[]): Promise<JoinedVideo> {
  const parts = [];
  for (const input of paths) parts.push(await probeVideo(input));
  const first = parts[0]!;
  const components = await resolveUsableMediaComponents();
  if (!components.ffmpeg) throw new Error('MEDIA_COMPONENT_MISSING');
  const taskId = randomUUID();
  const output = await uniqueOutput(first.path, JOINED_LABEL);
  const partial = path.join(path.dirname(output), `.${path.basename(output, '.mp4')}.${taskId}.partial.mp4`);
  const scratch = path.join(app.getPath('temp'), 'ttcut-join', taskId);
  await mkdir(scratch, { recursive: true });
  const totalSeconds = parts.reduce((sum, part) => sum + part.duration_seconds, 0);
  try {
    let joined = false;
    if (canJoinByStreamCopy(parts)) {
      const manifest = path.join(scratch, 'parts.ffconcat');
      await writeFile(manifest, buildConcatManifest(parts.map((part) => part.path)), 'utf8');
      try {
        await runProcess(components.ffmpeg, buildJoinCopyArgs(manifest, partial, first.audio_codec !== null), { timeoutMs: 10 * 60_000 });
        joined = joinedDurationMatches(await probeVideo(partial), parts);
        if (!joined) await logLine(taskId, 'WARN', 'Stream-copied join has the wrong duration; re-encoding.');
      } catch (error) {
        await logLine(taskId, 'WARN', `Stream-copy join failed; re-encoding: ${error instanceof Error ? error.message : String(error)}`);
      }
    }
    if (!joined) {
      const encoder = components.mediaEncoder === 'unavailable' ? null : components.mediaEncoder;
      if (!encoder) throw new Error('MEDIA_COMPONENT_MISSING');
      await runProcess(components.ffmpeg, buildJoinReencodeArgs(parts, encoder, partial), {
        // re-encoding runs at a few times real time; give slow machines plenty of room
        timeoutMs: 30 * 60_000 + totalSeconds * 2_000,
      });
      if (!joinedDurationMatches(await probeVideo(partial), parts)) throw new Error('JOIN_FAILED');
    }
    await rename(partial, output);
    await logLine(taskId, 'INFO', `Joined ${parts.length} videos into ${path.basename(output)}`);
    return { path: output, firstPartSeconds: first.duration_seconds, partCount: parts.length };
  } finally {
    await rm(partial, { force: true }).catch(() => undefined);
    await rm(scratch, { recursive: true, force: true }).catch(() => undefined);
  }
}
