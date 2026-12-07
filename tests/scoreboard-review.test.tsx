import { useState } from 'react';
import { cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { CustomCutPage } from '../src/renderer/CustomCutPage';
import { decodeClips, scoreFromSelection, type MatchScoreInput } from '../src/renderer/MatchScore';
import type { CustomRallyClip } from '../src/domain/custom-clips';
import { parseMatchScore, type ScoredClip } from '../src/domain/match-score';
import { boardAt, selectedScoreTimeline } from '../src/domain/score-timeline';
import type { AnalysisResultV1, Rally } from '../src/shared/contracts';
import { messages } from '../src/renderer/i18n';
import fixture from './fixtures/scoreboard-match7.json';

const clips = fixture.clips as CustomRallyClip[];
const rallies = fixture.rallies as Rally[];
const rallyIndex = new Map(rallies.map((rally) => [rally.id, rally]));
const value: MatchScoreInput = { names: ['V', 'A'], text: '9-11,13-15,7-11', firstServer: 'a' };
const games = parseMatchScore(value.text)!;
const initial = scoreFromSelection(value, clips);
const decode = (score: MatchScoreInput) => decodeClips(clips, rallyIndex, games, score.firstServer, undefined, score.outcomes);
const t = messages('en');
afterEach(() => { cleanup(); vi.restoreAllMocks(); });

describe('scoreboard on the saved 2884731297 review', () => {
  it('fits all three recorded games, including deuce, and respects the existing cut decisions', () => {
    const reading = decode(initial)!;
    expect(reading).not.toBeNull();
    expect(clips.filter((clip) => clip.selected)).toHaveLength(67);
    clips.forEach((clip, index) => {
      if (!clip.selected) expect(reading.clips[index]?.kind).toBe('extra');
    });
    expect((reading.clips.filter((clip) => clip.kind !== 'extra').at(-1) as ScoredClip).gamesAfter).toEqual([0, 3]);
    for (let game = 0; game < games.length; game += 1) {
      const points = reading.clips.filter((clip): clip is ScoredClip => clip.kind !== 'extra' && clip.game === game);
      expect(points.at(-1)?.scoreAfter).toEqual(games[game]);
    }
    const last = clips.filter((clip, index) => reading.clips[index]?.kind !== 'extra').at(-1)!;
    const corrected = decode({ ...initial, outcomes: { ...initial.outcomes, [last.clipId]: 'b' } })!;
    expect((corrected.clips[clips.indexOf(last)] as ScoredClip).outcome).toBe('b');
    expect(decode({ ...initial, outcomes: { ...initial.outcomes, [last.clipId]: 'a' } })).toBeNull();
  });

  it('exports the reviewed score even when earlier points are omitted', () => {
    const reading = decode(initial)!;
    const index = reading.clips.map((clip, index) => clip.kind === 'point' ? index : -1).filter((index) => index >= 0).at(-1)!;
    const clip = clips[index]!;
    const point = reading.clips[index] as ScoredClip;
    const spans = selectedScoreTimeline(clips, reading.clips, [clip])!;
    expect(boardAt(spans, 0)?.score).toEqual(point.scoreBefore);
    expect(boardAt(spans, clip.end - clip.start - 0.01)?.score).toEqual([7, 11]);
    expect(selectedScoreTimeline(clips, reading.clips, [{ ...clip, clipId: 'missing' }])).toBeNull();
  });

  it('edits by clip id, reverses review order, and shows conflicts without losing controls', () => {
    vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockReturnValue(null);
    const analysis: AnalysisResultV1 = {
      schema_version: 1, rallies, bounce_times_seconds: [],
      video: { path: '/match7.mp4', duration_seconds: 1594.018333, width: 1280, height: 720,
        fps: 30, variable_frame_rate: false, video_codec: 'h264', audio_codec: 'aac', container: 'mp4' },
    };
    function Review() {
      const [score, setScore] = useState(initial);
      return <CustomCutPage video={{ path: '/match7.mp4', name: fixture.video, size: 1, mediaUrl: '' }}
        analysis={analysis} clips={clips} translations={t} mediaAvailable onClipsChange={vi.fn()} onToggleAll={vi.fn()}
        outputs={{ combined_video: true, rally_videos: false, premiere_xml: false }} onOutputsChange={vi.fn()} onExport={vi.fn()}
        scoreReview={{ value: score, onChange: setScore, reading: decode(score) }} />;
    }
    const { container } = render(<Review />);
    fireEvent.click(screen.getByRole('button', { name: 'Last rally first' }));
    const last = clips.at(-1)!;
    const firstRow = within(container.querySelector('.custom-rally-table')!).getAllByRole('row')[0]!;
    expect(firstRow).toHaveTextContent(`Rally ${last.rallyIndex}`);
    const winner = screen.getByRole('combobox', { name: `Point winner Rally ${last.rallyIndex}` });
    fireEvent.change(winner, { target: { value: 'b' } });
    expect(firstRow).toHaveTextContent('Confirmed');
    expect(firstRow).toHaveTextContent('7–11');
    fireEvent.change(winner, { target: { value: 'a' } });
    expect(screen.getByRole('alert')).toHaveTextContent('confirmed outcomes do not fit');
    expect(winner).toHaveValue('a');
    fireEvent.change(winner, { target: { value: '' } });
    expect(screen.queryByRole('alert')).toBeNull();
    expect(firstRow).toHaveTextContent('Draft');
  });
});
