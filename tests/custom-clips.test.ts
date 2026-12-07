import { describe, expect, it } from 'vitest';
import {
  calculateManualBounceCount,
  createCustomClipDraft,
  createManualCustomClip,
  customExportSegments,
  deleteCustomClip,
  joinCustomClipWithNext,
  InvalidCustomSegmentsError,
  resizeCustomClip,
  setCustomClipSelected,
  validateAndBuildCustomCutGroups,
  validateCustomExportSegments,
} from '../src/domain/custom-clips';
import type { AnalysisResultV1, CustomExportSegmentInput, Rally } from '../src/shared/contracts';
import { cutSelectionSchema, exportRequestSchema } from '../src/shared/contracts';

function rally(id: string, index: number, start: number, end: number): Rally {
  return { id, index, bounce_count: index + 2, start_time_seconds: start, end_time_seconds: end };
}

function analysis(rallies: Rally[] = [rally('rally_001', 1, 10, 12), rally('rally_002', 2, 15, 17)]): AnalysisResultV1 {
  return {
    schema_version: 1,
    video: {
      path: 'D:/match.mp4', duration_seconds: 30, width: 1280, height: 720, fps: 30,
      variable_frame_rate: false, video_codec: 'h264', audio_codec: 'aac', container: 'mp4',
    },
    rallies,
    bounce_times_seconds: [1.25, 2.25, 4.75, 12, 16.5],
  };
}

describe('custom rally clip draft', () => {
  it('applies configured rolls and source clamping', () => {
    const clips = createCustomClipDraft([rally('rally_001', 1, 1, 2), rally('rally_002', 2, 28, 29.5)], 2.5, 2, 30, 30);
    expect(clips.map((clip) => [clip.start, clip.end])).toEqual([[0, 4], [25.5, 30]]);
    expect(clips[0]).toMatchObject({ clipId: 'rally_001', source: 'detected', sourceRallyId: 'rally_001' });
  });

  it('splits default overlap at its midpoint', () => {
    const clips = createCustomClipDraft([rally('rally_001', 1, 10, 12), rally('rally_002', 2, 14, 16)], 2.5, 2, 30, 30);
    expect(clips[0]?.end).toBe(12.75);
    expect(clips[1]?.start).toBe(12.75);
  });

  it('constrains detected handles to selected neighbors and one source frame', () => {
    const clips = createCustomClipDraft([rally('rally_001', 1, 10, 12), rally('rally_002', 2, 15, 17)], 0, 0, 30, 30);
    const expanded = resizeCustomClip(clips, 'rally_001', 'end', 16, 30, 30);
    expect(expanded[0]?.end).toBe(expanded[1]?.start);
    const oneFrame = resizeCustomClip(expanded, 'rally_001', 'start', 99, 30, 30);
    expect(oneFrame[0]!.end - oneFrame[0]!.start).toBeCloseTo(1 / 30, 5);
    expect(oneFrame[0]?.bounceCount).toBe(3);
  });

  it('keeps hidden detected clips out of detected-resize constraints and restores a conflicting region when reselected', () => {
    const initial = createCustomClipDraft([rally('rally_001', 1, 5, 6), rally('rally_002', 2, 10, 11), rally('rally_003', 3, 20, 21)], 1, 1, 30, 30);
    const hidden = setCustomClipSelected(initial, 'rally_002', false, 30, 30);
    const expanded = resizeCustomClip(hidden, 'rally_001', 'end', 12, 30, 30);
    expect(customExportSegments(expanded).map((segment) => segment.clip_id)).toEqual(['rally_001', 'rally_003']);
    const restored = setCustomClipSelected(expanded, 'rally_002', true, 30, 30);
    expect(restored[0]!.end).toBeLessThanOrEqual(restored[1]!.start);
    expect(restored[2]!.start).toBe(initial[2]!.start);
  });

  it('creates a selected exact one-second Manual Rally Clip and reindexes all clips by time', () => {
    const detected = createCustomClipDraft([rally('rally_001', 8, 5, 6)], 0, 0, 20, 30);
    const created = createManualCustomClip(detected, 'manual_a', 2, 20, [2, 2.4, 3, 5.2]);
    expect(created).not.toBeNull();
    expect(created?.map((clip) => [clip.clipId, clip.rallyIndex])).toEqual([['manual_a', 1], ['rally_001', 2]]);
    expect(created?.[0]).toMatchObject({ source: 'manual', sourceRallyId: null, start: 2, end: 3, bounceCount: 2, selected: true });
  });

  it('rejects a manual creation outside source bounds or overlapping every draft clip, including an unselected clip', () => {
    const initial = createManualCustomClip([], 'manual_a', 4, 6, []);
    expect(initial).not.toBeNull();
    const hidden = setCustomClipSelected(initial!, 'manual_a', false, 6, 30);
    expect(createManualCustomClip(hidden, 'manual_b', 4.25, 6, [])).toBeNull();
    expect(createManualCustomClip(hidden, 'manual_c', 5.1, 6, [])).toBeNull();
  });

  it('uses every draft neighbor for manual resize and recomputes only manual board counts', () => {
    const first = createManualCustomClip([], 'manual_a', 2, 10, [2.2, 4.9, 5, 5.2]);
    const clips = createManualCustomClip(first!, 'manual_b', 5, 10, [2.2, 4.9, 5, 5.2])!;
    const resized = resizeCustomClip(clips, 'manual_a', 'end', 9, 10, 30, [2.2, 4.9, 5, 5.2]);
    expect(resized[0]).toMatchObject({ end: 5, bounceCount: 2 });
    expect(calculateManualBounceCount(2, 5, undefined)).toBeNull();
  });

  it('deletes from only the draft and reindexes the retained clips', () => {
    const first = createManualCustomClip([], 'manual_a', 1, 10, [])!;
    const clips = createManualCustomClip(first, 'manual_b', 4, 10, [])!;
    expect(deleteCustomClip(clips, 'manual_a')).toMatchObject([{ clipId: 'manual_b', rallyIndex: 1 }]);
  });
});

describe('custom export validation', () => {
  it('accepts legacy detected segments and source-aware manual/detected segments', () => {
    expect(cutSelectionSchema.parse({ mode: 'custom', segments: [{ rally_id: 'rally_001', start_time_seconds: 8, end_time_seconds: 14 }] })).toEqual({ mode: 'custom', segments: [{ rally_id: 'rally_001', start_time_seconds: 8, end_time_seconds: 14 }] });
    const groups = validateCustomExportSegments(analysis(), [
      { clip_id: 'rally_001', source: 'detected', rally_id: 'rally_001', display_index: 1, start_time_seconds: 8, end_time_seconds: 14 },
      { clip_id: 'manual_one', source: 'manual', display_index: 2, start_time_seconds: 14, end_time_seconds: 15 },
    ]);
    expect(groups).toMatchObject([
      { clipId: 'rally_001', source: 'detected', sourceRallyId: 'rally_001', rallyIndex: 1 },
      { clipId: 'manual_one', source: 'manual', sourceRallyId: null, rallyIndex: 2 },
    ]);
    expect(cutSelectionSchema.safeParse({ mode: 'custom', selected_rally_ids: ['rally_001'], pre_roll_seconds: 2.5, post_roll_seconds: 2 }).success).toBe(false);
  });

  it('merges touching source-aware ranges for combined export while preserving their clip IDs', () => {
    expect(validateAndBuildCustomCutGroups(analysis(), [
      { clip_id: 'rally_001', source: 'detected', rally_id: 'rally_001', display_index: 1, start_time_seconds: 8, end_time_seconds: 14 },
      { clip_id: 'manual_one', source: 'manual', display_index: 2, start_time_seconds: 14, end_time_seconds: 20 },
    ])).toEqual([{ rallyIds: ['rally_001', 'manual_one'], rawStart: 8, rawEnd: 20, start: 8, end: 20 }]);
  });

  it('validates custom artifact output combinations without changing legacy requests', () => {
    const base = { analysis_id: '11111111-1111-4111-8111-111111111111', selection: { mode: 'custom' as const, segments: [{ rally_id: 'rally_001', start_time_seconds: 8, end_time_seconds: 14 }] }, destination: 'source' as const };
    expect(exportRequestSchema.safeParse(base).success).toBe(true);
    expect(exportRequestSchema.safeParse({ ...base, outputs: { combined_video: false, rally_videos: true, premiere_xml: true } }).success).toBe(true);
    // rally videos plus one video of them all
    expect(exportRequestSchema.safeParse({ ...base, outputs: { combined_video: true, rally_videos: true, premiere_xml: false } }).success).toBe(true);
    expect(exportRequestSchema.safeParse({ ...base, outputs: { combined_video: true, rally_videos: false, premiere_xml: true } }).success).toBe(false);
    expect(exportRequestSchema.safeParse({ ...base, outputs: { combined_video: false, rally_videos: false, premiere_xml: false } }).success).toBe(false);
  });

  const invalidSegments: CustomExportSegmentInput[][] = [
    [{ clip_id: 'missing', source: 'detected', rally_id: 'missing', display_index: 1, start_time_seconds: 1, end_time_seconds: 2 }],
    [{ clip_id: 'manual_a', source: 'manual', display_index: 1, start_time_seconds: 1, end_time_seconds: 2 }, { clip_id: 'manual_a', source: 'manual', display_index: 2, start_time_seconds: 3, end_time_seconds: 4 }],
    [{ clip_id: 'manual_a', source: 'manual', display_index: 1, start_time_seconds: -1, end_time_seconds: 2 }],
    [{ clip_id: 'manual_a', source: 'manual', display_index: 1, start_time_seconds: 1, end_time_seconds: Number.POSITIVE_INFINITY }],
    [{ clip_id: 'manual_a', source: 'manual', display_index: 1, start_time_seconds: 2, end_time_seconds: 2.01 }],
    [{ clip_id: 'manual_b', source: 'manual', display_index: 2, start_time_seconds: 10, end_time_seconds: 12 }, { clip_id: 'manual_a', source: 'manual', display_index: 1, start_time_seconds: 8, end_time_seconds: 9 }],
    [{ clip_id: 'manual_a', source: 'manual', display_index: 1, start_time_seconds: 8, end_time_seconds: 11 }, { clip_id: 'manual_b', source: 'manual', display_index: 2, start_time_seconds: 10, end_time_seconds: 12 }],
  ];

  invalidSegments.forEach((segments, index) => {
    it(`rejects invalid custom range case ${index + 1}`, () => {
      expect(() => validateAndBuildCustomCutGroups(analysis(), segments)).toThrow(InvalidCustomSegmentsError);
    });
  });
});

describe('createManualCustomClipRange', () => {
  const clip = (clipId: string, start: number, end: number): import('../src/domain/custom-clips').CustomRallyClip => ({
    clipId, source: 'detected', sourceRallyId: clipId, rallyIndex: 1, bounceCount: 3,
    defaultStart: start, defaultEnd: end, start, end, selected: true,
  });

  it('draws either way and stops at a neighbouring rally', async () => {
    const { createManualCustomClipRange } = await import('../src/domain/custom-clips');
    const existing = [clip('rally_001', 10, 14)];
    const backwards = createManualCustomClipRange(existing, 'manual_1', 8, 3, 60, []);
    expect(backwards?.find((c) => c.clipId === 'manual_1')).toMatchObject({ start: 3, end: 8 });
    const across = createManualCustomClipRange(existing, 'manual_2', 6, 20, 60, []);
    expect(across?.find((c) => c.clipId === 'manual_2')).toMatchObject({ start: 6, end: 10 });
    expect(createManualCustomClipRange(existing, 'manual_3', 12, 20, 60, [])).toBeNull();
    expect(createManualCustomClipRange(existing, 'manual_4', 5, 5.1, 60, [])).toBeNull();
  });
});

it('preserves favorites through resizing, selection changes, IPC validation and export', () => {
  const result = analysis();
  let clips = createCustomClipDraft(result.rallies, 0, 0, 30, 30);
  clips = clips.map((clip, i) => ({ ...clip, favorite: i === 0 }));
  clips = resizeCustomClip(clips, clips[0]!.clipId, 'start', 9, 30, 30);
  clips = setCustomClipSelected(clips, clips[0]!.clipId, false, 30, 30);
  expect(customExportSegments(clips)).toHaveLength(1);
  clips = setCustomClipSelected(clips, clips[0]!.clipId, true, 30, 30);
  const selection = cutSelectionSchema.parse({ mode: 'custom', segments: customExportSegments(clips) });
  if (selection.mode !== 'custom') throw new Error('wrong mode');
  expect(validateCustomExportSegments(result, selection.segments)[0]).toMatchObject({ favorite: true, start: 9 });
});

describe('joining split rallies', () => {
  it('restores the gap, retains favorites and exports one manually corrected rally', () => {
    const result = analysis([rally('a', 1, 2, 4), rally('b', 2, 5, 8), rally('c', 3, 12, 15)]);
    const clips = createCustomClipDraft(result.rallies, 0, 0, 30, 30);
    clips[1]!.favorite = true;
    const joined = joinCustomClipWithNext(clips, 'a', 'manual_joined', [2.5, 4.5, 6, 8])!;
    expect(joined).toHaveLength(2);
    expect(joined[0]).toMatchObject({ start: 2, end: 8, defaultStart: 2, defaultEnd: 8,
      source: 'manual', sourceRallyId: null, favorite: true, bounceCount: 3, selected: true });
    expect(joined[1]!.rallyIndex).toBe(2);
    expect(clips).toHaveLength(3);
    expect(clips[0]!.end).toBe(4);
    const exported = validateCustomExportSegments(result, customExportSegments(joined));
    expect(exported[0]).toMatchObject({ start: 2, end: 8, source: 'manual' });
  });

  it('does not skip unchecked neighbors or join the final clip', () => {
    const clips = createCustomClipDraft(analysis().rallies, 0, 0, 30, 30);
    expect(joinCustomClipWithNext(clips, clips[1]!.clipId, 'manual_joined')).toBeNull();
    clips[1]!.selected = false;
    expect(joinCustomClipWithNext(clips, clips[0]!.clipId, 'manual_joined')).toBeNull();
  });

  it('supports repeated joins and leaves the bounce count unknown without timestamps', () => {
    const clips = createCustomClipDraft([rally('a', 1, 1, 3), rally('b', 2, 4, 6), rally('c', 3, 7, 9)], 0, 0, 30, 30);
    const first = joinCustomClipWithNext(clips, 'a', 'manual_first')!;
    const joined = joinCustomClipWithNext(first, 'manual_first', 'manual_second')!;
    expect(joined).toHaveLength(1);
    expect(joined[0]).toMatchObject({ start: 1, end: clips[2]!.end, bounceCount: null });
  });
});
