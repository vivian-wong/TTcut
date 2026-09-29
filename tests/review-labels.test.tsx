import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { buildReviewLabels } from '../src/domain/review-labels';
import type { CustomRallyClip } from '../src/domain/custom-clips';
import type { AnalysisResultV1 } from '../src/shared/contracts';
import { CustomCutPage } from '../src/renderer/CustomCutPage';
import { messages } from '../src/renderer/i18n';

vi.mock('electron', () => ({ app: { getPath: () => '/tmp' }, shell: { openPath: vi.fn() } }));
const { reviewLabelsSchema } = await import('../src/main/review-labels');

afterEach(() => cleanup());

const analysis: AnalysisResultV1 = {
  schema_version: 1,
  video: { path: '/m.mp4', duration_seconds: 60, width: 1280, height: 720, fps: 30, variable_frame_rate: false, video_codec: 'h264', audio_codec: 'aac', container: 'mp4' },
  rallies: [
    { id: 'rally_001', index: 1, bounce_count: 5, start_time_seconds: 1, end_time_seconds: 7, confidence: 0.95, serve_side: 1, last_bounce_side: 0 },
    { id: 'rally_002', index: 2, bounce_count: 1, start_time_seconds: 9, end_time_seconds: 12, confidence: 0.6 },
    { id: 'rally_003', index: 3, bounce_count: 1, start_time_seconds: 14, end_time_seconds: 17, confidence: 0.7 },
    { id: 'rally_004', index: 4, bounce_count: 6, start_time_seconds: 20, end_time_seconds: 26, confidence: 0.9 },
  ],
  bounce_times_seconds: [],
};
const detected = (id: string, index: number, start: number, end: number, selected: boolean): CustomRallyClip => ({
  clipId: id, source: 'detected', sourceRallyId: id, rallyIndex: index, bounceCount: 1,
  defaultStart: start, defaultEnd: end, start, end, selected,
});
// rally_003 was removed with the delete tool; a rally at 30-35 s was added by hand
const clips: CustomRallyClip[] = [
  detected('rally_001', 1, 1, 7.5, true),
  detected('rally_002', 2, 9, 12, false),
  detected('rally_004', 3, 20, 26, true),
  { clipId: 'manual_1', source: 'manual', sourceRallyId: null, rallyIndex: 4, bounceCount: null, defaultStart: 30, defaultEnd: 35, start: 30, end: 35, selected: true },
];

describe('buildReviewLabels', () => {
  const record = buildReviewLabels({
    analysisId: '11111111-1111-4111-8111-111111111111', analysis, videoName: 'm.mp4', clips,
    reasons: new Map([['rally_002', 'let' as const]]), flags: new Map([['rally_002', 'check' as const]]),
    matchScore: { names: ['', ''], text: '' }, savedAt: new Date('2026-09-28T12:00:00Z'),
  });

  it('labels kept clips as rallies, unchecked and deleted ones as junk, and added ones as missed', () => {
    expect(record.clips.map((clip) => [clip.clip_id, clip.label, clip.reason])).toEqual([
      ['rally_001', 'rally', null],
      ['rally_002', 'junk', 'let'],
      ['rally_003', 'junk', 'handed_back'],
      ['rally_004', 'rally', null],
      ['manual_1', 'missed', null],
    ]);
  });

  it('keeps the evidence the analysis had and the operator’s edits', () => {
    const first = record.clips[0]!;
    expect(first).toMatchObject({ end_seconds: 7.5, detected_end_seconds: 7, confidence: 0.95, serve_side: 1, last_bounce_side: 0 });
    expect(record.clips[1]).toMatchObject({ flag: 'check', confidence: 0.6, serve_side: null });
    expect(record.match_score).toBeNull();
  });

  it('is accepted by the main process', () => {
    expect(() => reviewLabelsSchema.parse(record)).not.toThrow();
  });
});

describe('removal reasons on the review page', () => {
  it('asks why an unchecked clip was removed and reports the answer', () => {
    const onReasonChange = vi.fn();
    render(<CustomCutPage video={{ path: '/m.mp4', name: 'm.mp4', size: 1, mediaUrl: 'ttcut-media://m' }} analysis={analysis}
      clips={clips} translations={messages('en')} mediaAvailable onClipsChange={vi.fn()} onToggleAll={vi.fn()}
      outputs={{ combined_video: true, rally_videos: false, premiere_xml: false }} onOutputsChange={vi.fn()} onExport={vi.fn()}
      reasons={new Map()} onReasonChange={onReasonChange} />);
    const pickers = screen.getAllByRole('combobox', { name: /Why removed\?/ });
    expect(pickers).toHaveLength(1);
    expect(pickers[0]).toHaveValue('handed_back');
    fireEvent.change(pickers[0]!, { target: { value: 'let' } });
    expect(onReasonChange).toHaveBeenCalledWith('rally_002', 'let');
  });
});
