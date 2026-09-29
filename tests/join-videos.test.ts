import { describe, expect, it, vi } from 'vitest';

vi.mock('electron', () => ({ app: { getPath: () => '/tmp' } }));

import { buildJoinCopyArgs, buildJoinReencodeArgs, canJoinByStreamCopy } from '../src/main/join-videos';
import { tableSamplingMetadata } from '../src/main/calibration';
import type { VideoMetadata } from '../src/shared/contracts';

const part = (overrides: Partial<VideoMetadata> = {}): VideoMetadata => ({
  path: '/v/a.mp4', duration_seconds: 600, width: 1280, height: 720, fps: 30, variable_frame_rate: false,
  video_codec: 'h264', audio_codec: 'aac', container: 'mp4', pixel_format: 'yuv420p', frame_count: 18000,
  nominal_fps_ratio: '30/1', ...overrides,
});

describe('joining videos', () => {
  it('stream-copies only parts that share codec, size and a constant frame rate', () => {
    expect(canJoinByStreamCopy([part(), part({ path: '/v/b.mp4' })])).toBe(true);
    expect(canJoinByStreamCopy([part(), part({ width: 1920, height: 1080 })])).toBe(false);
    expect(canJoinByStreamCopy([part(), part({ video_codec: 'hevc' })])).toBe(false);
    expect(canJoinByStreamCopy([part(), part({ variable_frame_rate: true })])).toBe(false);
    expect(canJoinByStreamCopy([part(), part({ audio_codec: null })])).toBe(false);
  });

  it('keeps the sound, in order, at the first part\'s frame', () => {
    expect(buildJoinCopyArgs('/tmp/list', '/v/out.mp4', true)).toEqual(expect.arrayContaining(['-c:v', 'copy', '-map', '0:a:0', '-c:a', 'aac']));
    expect(buildJoinCopyArgs('/tmp/list', '/v/out.mp4', false)).toContain('-an');
    const args = buildJoinReencodeArgs([part(), part({ path: '/v/b.mov', audio_codec: null, duration_seconds: 42 })], 'libx264', '/v/out.mp4');
    expect(args.filter((arg) => arg === '-i')).toHaveLength(2);
    const graph = args[args.indexOf('-filter_complex') + 1]!;
    expect(graph).toContain('scale=1280:720');
    expect(graph).toContain('fps=30/1');
    // the silent part gets silence of its own length
    expect(graph).toContain('anullsrc=r=48000:cl=stereo,atrim=duration=42.000[a1]');
    expect(graph).toContain('[v0][a0][v1][a1]concat=n=2:v=1:a=1[v][a]');
    expect(args).toEqual(expect.arrayContaining(['-map', '[a]', '-c:a', 'aac']));
  });

  it('looks for the table only inside the first part', () => {
    const joined = part({ duration_seconds: 1800, frame_count: 54000 });
    expect(tableSamplingMetadata(joined, 600)).toMatchObject({ duration_seconds: 600, frame_count: 18000 });
    expect(tableSamplingMetadata(joined)).toMatchObject({ duration_seconds: 1800, frame_count: 54000 });
    expect(tableSamplingMetadata(joined, 5000)).toMatchObject({ duration_seconds: 1800 });
  });
});
