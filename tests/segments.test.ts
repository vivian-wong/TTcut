import { describe, expect, it } from 'vitest';
import { buildCutGroups, selectRallies } from '../src/domain/segments';
import type { AnalysisResultV1, Rally } from '../src/shared/contracts';

function rally(id: string, start: number, end: number, bounceCount = 4, index = 1): Rally {
  return {
    id,
    index,
    bounce_count: bounceCount,
    start_time_seconds: start,
    end_time_seconds: end,
  };
}

describe('buildCutGroups', () => {
  it('keeps every rally in its own cut group, however close together', () => {
    // Grouping nearby rallies used to merge separate points into one clip.
    expect(buildCutGroups([rally('rally_001', 10, 15), rally('rally_002', 15.5, 21)], 0, 0, 60))
      .toHaveLength(2);
    expect(buildCutGroups([rally('rally_001', 10, 15), rally('rally_002', 19.999, 21)], 0, 0, 60))
      .toHaveLength(2);
  });

  it('adds no padding of its own', () => {
    // The worker's rally bounds already carry the fitted lead-in/lead-out.
    expect(buildCutGroups([rally('rally_001', 10, 15)], 0, 0, 60)).toEqual([{
      rallyIds: ['rally_001'], rawStart: 10, rawEnd: 15, start: 10, end: 15,
    }]);
  });

  it('sorts, deduplicates and clamps to the source', () => {
    const first = rally('rally_001', 1, 3, 4, 1);
    const groups = buildCutGroups([
      rally('rally_003', 12, 14, 4, 3),
      first,
      rally('rally_002', 8, 9, 4, 2),
      first,
    ], 2.5, 4, 15);
    expect(groups.map((group) => group.rallyIds)).toEqual([['rally_001'], ['rally_002'], ['rally_003']]);
    expect(groups[0]?.start).toBe(0);      // clamped at the start of the source
    expect(groups.at(-1)?.end).toBe(15);   // clamped at its end
  });

  it('splits overlapping padding at the midpoint of the gap rather than merging', () => {
    // 2s pre-roll and 2s post-roll would make these two clips overlap between 9 and 12.
    const groups = buildCutGroups([
      rally('rally_001', 5, 10, 4, 1),
      rally('rally_002', 11, 16, 4, 2),
    ], 2, 2, 60);
    expect(groups).toHaveLength(2);
    expect(groups[0]?.end).toBe(10.5);     // midpoint of the 10 -> 11 gap
    expect(groups[1]?.start).toBe(10.5);
    // neither clip loses any of the rally it was built from
    expect(groups[0]?.end).toBeGreaterThanOrEqual(10);
    expect(groups[1]?.start).toBeLessThanOrEqual(11);
  });

  it('returns empty for invalid input', () => {
    expect(buildCutGroups([], 2.5, 2, 60)).toEqual([]);
    expect(buildCutGroups([rally('rally_001', 1, 2)], 2.5, 2, 0)).toEqual([]);
  });

  it('applies the configured post-roll to each rally', () => {
    expect(buildCutGroups([
      rally('rally_001', 10, 15),
      rally('rally_002', 18, 20),
    ], 0, 2, 60)).toEqual([
      { rallyIds: ['rally_001'], rawStart: 10, rawEnd: 15, start: 10, end: 17 },
      { rallyIds: ['rally_002'], rawStart: 18, rawEnd: 20, start: 18, end: 22 },
    ]);
  });

  it('ends at the source boundary when the final closing time exceeds it', () => {
    expect(buildCutGroups([rally('rally_001', 55, 59)], 0, 4, 60)[0]?.end).toBe(60);
  });
});

describe('selectRallies', () => {
  const result: AnalysisResultV1 = {
    schema_version: 1,
    video: {
      path: 'D:/match.mp4', duration_seconds: 30, width: 1280, height: 720,
      fps: 60, variable_frame_rate: false, video_codec: 'h264', audio_codec: 'aac', container: 'mp4',
    },
    rallies: [rally('rally_001', 1, 2, 5, 1), rally('rally_002', 4, 6, 6, 2)],
  };

  it('uses strict highlight threshold', () => {
    expect(selectRallies(result, {
      mode: 'highlight', highlight_threshold: 5, pre_roll_seconds: 2.5, post_roll_seconds: 2,
    }).map((item) => item.id)).toEqual(['rally_002']);
  });
});
