import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { CustomCutPage } from '../src/renderer/CustomCutPage';
import { MatchScoreFields, reviewFlags, ScorePreview, EMPTY_MATCH_SCORE } from '../src/renderer/MatchScore';
import { messages } from '../src/renderer/i18n';
import type { CustomRallyClip } from '../src/domain/custom-clips';
import type { AnalysisResultV1, Rally } from '../src/shared/contracts';

const t = messages('en');
afterEach(() => { cleanup(); vi.restoreAllMocks(); });

const rallies: Rally[] = [
  { id: 'rally_001', index: 1, bounce_count: 5, start_time_seconds: 1, end_time_seconds: 7, confidence: 0.95 },
  { id: 'rally_002', index: 2, bounce_count: 1, start_time_seconds: 9, end_time_seconds: 12, confidence: 0.6 },
  { id: 'rally_003', index: 3, bounce_count: 6, start_time_seconds: 14, end_time_seconds: 20, confidence: 0.9 },
];
const clips: CustomRallyClip[] = rallies.map((rally) => ({
  clipId: rally.id, source: 'detected', sourceRallyId: rally.id, rallyIndex: rally.index, bounceCount: rally.bounce_count,
  defaultStart: rally.start_time_seconds, defaultEnd: rally.end_time_seconds,
  start: rally.start_time_seconds, end: rally.end_time_seconds, selected: true,
}));
const analysis: AnalysisResultV1 = {
  schema_version: 1,
  video: { path: '/m.mp4', duration_seconds: 30, width: 1280, height: 720, fps: 30, variable_frame_rate: false, video_codec: 'h264', audio_codec: 'aac', container: 'mp4' },
  rallies,
  bounce_times_seconds: [],
};

describe('match score entry', () => {
  it('summarises a legal score and explains an illegal one', () => {
    const onChange = vi.fn();
    const { rerender } = render(<MatchScoreFields value={{ ...EMPTY_MATCH_SCORE, text: '11-7, 9-11, 11-5' }} onChange={onChange} translations={t} />);
    expect(screen.getByText('11-7, 9-11, 11-5 (3 games, 54 points)')).toBeVisible();
    rerender(<MatchScoreFields value={{ ...EMPTY_MATCH_SCORE, text: '11-10' }} onChange={onChange} translations={t} />);
    expect(screen.getByRole('alert')).toHaveTextContent('Use one number per game');
    fireEvent.change(screen.getByRole('textbox', { name: 'Player A' }), { target: { value: 'Vivian' } });
    expect(onChange).toHaveBeenCalledWith({ names: ['Vivian', ''], text: '11-10' });
  });
});

describe('review flags', () => {
  it('flags low-confidence clips without a score and lists them first on request', () => {
    const flags = reviewFlags(clips, new Map(rallies.map((rally) => [rally.id, rally])), null);
    expect([...flags]).toEqual([['rally_002', 'check']]);
    render(<CustomCutPage video={{ path: '/m.mp4', name: 'm.mp4', size: 1, mediaUrl: 'ttcut-media://m' }} analysis={analysis}
      clips={clips} translations={t} mediaAvailable onClipsChange={vi.fn()} onToggleAll={vi.fn()}
      outputs={{ combined_video: true, rally_videos: false, premiere_xml: false }} onOutputsChange={vi.fn()} onExport={vi.fn()} flags={flags} />);
    expect(screen.getByText('1 to check')).toBeVisible();
    const rows = () => within(document.querySelector('.custom-rally-table') as HTMLElement).getAllByRole('row');
    expect(rows()[0]).toHaveTextContent('Rally 1');
    fireEvent.click(screen.getByRole('button', { name: 'Flagged first' }));
    expect(rows()[0]).toHaveTextContent('Rally 2');
    expect(rows()[0]).toHaveTextContent('Check');
  });
});

describe('playback speed', () => {
  it('switches the review video between 1x, 2x and 5x with the keys and the buttons', () => {
    const { container } = render(<CustomCutPage video={{ path: '/m.mp4', name: 'm.mp4', size: 1, mediaUrl: 'ttcut-media://m' }} analysis={analysis}
      clips={clips} translations={t} mediaAvailable onClipsChange={vi.fn()} onToggleAll={vi.fn()}
      outputs={{ combined_video: true, rally_videos: false, premiere_xml: false }} onOutputsChange={vi.fn()} onExport={vi.fn()} />);
    const player = container.querySelector('video')!;
    fireEvent.keyDown(window, { key: '5' });
    expect(player.playbackRate).toBe(5);
    expect(screen.getByRole('button', { name: '5×' })).toHaveAttribute('aria-pressed', 'true');
    fireEvent.keyDown(window, { key: '2' });
    expect(player.playbackRate).toBe(2);
    fireEvent.click(screen.getByRole('button', { name: '1×' }));
    expect(player.playbackRate).toBe(1);
  });
});

describe('acting on the score', () => {
  it('unchecks every clip the score says is not a point in one click', () => {
    const onClipsChange = vi.fn();
    render(<CustomCutPage video={{ path: '/m.mp4', name: 'm.mp4', size: 1, mediaUrl: 'ttcut-media://m' }} analysis={analysis}
      clips={clips} translations={t} mediaAvailable onClipsChange={onClipsChange} onToggleAll={vi.fn()}
      outputs={{ combined_video: true, rally_videos: false, premiere_xml: false }} onOutputsChange={vi.fn()} onExport={vi.fn()}
      flags={new Map([['rally_002', 'not-point' as const], ['rally_003', 'check' as const]])} />);
    fireEvent.click(screen.getByRole('button', { name: "Uncheck clips that aren't points (1)" }));
    const next = onClipsChange.mock.calls[0]![0] as CustomRallyClip[];
    expect(next.map((clip) => clip.selected)).toEqual([true, false, true]);
  });
});

describe('score preview', () => {
  const spans = [{ start: 0, end: 5, board: { game: 0, games: [0, 0] as const, score: [0, 0] as const, serverIsA: true } }];

  it('offers the score overlay only when there is a tally, and saves it on request', async () => {
    vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockReturnValue(null);
    vi.spyOn(HTMLCanvasElement.prototype, 'toDataURL').mockReturnValue('data:image/png;base64,AAAA');
    const onSave = vi.fn().mockResolvedValue(undefined);
    const { rerender } = render(<ScorePreview mediaUrl="ttcut-media://out" spans={null} names={['A', 'B']} translations={t} onSave={onSave} />);
    expect(screen.queryByRole('checkbox', { name: 'Show score' })).toBeNull();
    rerender(<ScorePreview mediaUrl="ttcut-media://out" spans={spans} names={['A', 'B']} translations={t} onSave={onSave} />);
    const toggle = screen.getByRole('checkbox', { name: 'Show score' });
    fireEvent.click(toggle);
    expect(screen.queryByRole('button', { name: 'Save video with score' })).toBeNull();
    fireEvent.click(toggle);
    fireEvent.click(screen.getByRole('button', { name: 'Save video with score' }));
    await waitFor(() => expect(onSave).toHaveBeenCalledWith([], 'AAAA'));
  });
});
