import { describe, expect, it, vi } from 'vitest';

vi.mock('electron', () => ({ app: { isPackaged: false, getAppPath: () => '/app', getPath: () => '/tmp' } }));

const { buildOverlayArgs, buildOverlayManifest } = await import('../src/main/score-overlay');

describe('buildOverlayManifest', () => {
  it('covers the whole video, filling gaps with the blank board and repeating the last file', () => {
    const manifest = buildOverlayManifest([
      { start: 2, end: 5, file: '/w/b1.png' },
      { start: 5, end: 6, file: '/w/b2.png' },
    ], '/w/blank.png', 8);
    expect(manifest.split('\n').filter(Boolean)).toEqual([
      'ffconcat version 1.0',
      "file '/w/blank.png'", 'duration 2.000000',
      "file '/w/b1.png'", 'duration 3.000000',
      "file '/w/b2.png'", 'duration 1.000000',
      "file '/w/blank.png'", 'duration 2.000000',
      "file '/w/blank.png'",
    ]);
  });

  it('clips frames to the video and quotes awkward paths', () => {
    const manifest = buildOverlayManifest([{ start: 0, end: 20, file: "/w/it's.png" }], '/w/blank.png', 4);
    expect(manifest).toContain("file '/w/it'\\''s.png'\nduration 4.000000");
    expect(manifest.trim().endsWith("file '/w/it'\\''s.png'")).toBe(true);
  });
});

describe('buildOverlayArgs', () => {
  it('composites the board stream over the video and keeps the audio', () => {
    const args = buildOverlayArgs('/in.mp4', '/w/board.ffconcat', '/out.mp4', {
      width: 1280, height: 720, average_bitrate: 4_000_000, pixel_format: 'yuv420p',
    } as never, 'libx264');
    expect(args).toEqual(expect.arrayContaining(['-f', 'concat', '-safe', '0', '-map', '[vout]', '-map', '0:a?', '-c:a', 'copy']));
    const graph = args[args.indexOf('-filter_complex') + 1];
    expect(graph).toContain('[1:v]format=rgba,scale=1280:720[board]');
    expect(graph).toContain('overlay=0:0:eof_action=repeat');
    expect(args.at(-1)).toBe('/out.mp4');
  });
});
