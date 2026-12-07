import { describe, expect, it } from 'vitest';
import { decodeMatch, parseMatchScore, type ClipEvidence, type ScoredClip } from '../src/domain/match-score';
import { boardAt, scoreTimeline } from '../src/domain/score-timeline';

// Player A starts on side 1 and serves first. With clean evidence a point A wins has its
// serve on the server's side and its last bounce on B's side.
function point(serverSide: 0 | 1, aWins: boolean, aSide: 0 | 1 = 1): ClipEvidence {
  const bSide = (aSide ^ 1) as 0 | 1;
  return { durationSeconds: 6, serveSide: serverSide, lastBounceSide: aWins ? bSide : aSide, confidence: 0.95 };
}

describe('parseMatchScore', () => {
  it('reads games in any separator and rejects impossible scores', () => {
    expect(parseMatchScore('11-7, 9-11 12:10')).toEqual([[11, 7], [9, 11], [12, 10]]);
    expect(parseMatchScore('11-10')).toBeNull();
    expect(parseMatchScore('13-10')).toBeNull();
    expect(parseMatchScore('10-8')).toBeNull();
    expect(parseMatchScore('no score')).toBeNull();
    expect(parseMatchScore('11-7, unfinished')).toBeNull();
    expect(parseMatchScore('-11-7')).toBeNull();
  });

  it('reads the one-number-per-game shorthand, inferring 11 or deuce', () => {
    expect(parseMatchScore('5, 5, -4, 10')).toEqual([[11, 5], [11, 5], [4, 11], [12, 10]]);
    expect(parseMatchScore('-0 13')).toEqual([[0, 11], [15, 13]]);
    expect(parseMatchScore('9,-9')).toEqual([[11, 9], [9, 11]]);
  });
});

// An 11-0 single game is also the deciding game, so ends change once A reaches 5.
// A serves points 1-2, 5-6, 9-10; B serves 3-4, 7-8, 11.
const elevenLove = Array.from({ length: 11 }, (_, k) => {
  const aSide = (k >= 5 ? 0 : 1) as 0 | 1;
  const aServes = Math.floor(k / 2) % 2 === 0;
  return point(aServes ? aSide : ((aSide ^ 1) as 0 | 1), true, aSide);
});

describe('decodeMatch', () => {
  it('honors confirmed winners and redistributes unconfirmed points to retain the final score', () => {
    const clips: ClipEvidence[] = Array.from({ length: 18 }, () => ({ durationSeconds: 6 }));
    clips[0]!.outcome = 'b';
    clips[17]!.outcome = 'a';
    const reading = decodeMatch(clips, [[11, 7]]);
    expect((reading?.clips[0] as ScoredClip).scoreAfter).toEqual([0, 1]);
    expect((reading?.clips[17] as ScoredClip).outcome).toBe('a');
    expect((reading?.clips[17] as ScoredClip).scoreAfter).toEqual([11, 7]);
  });

  it('never silently overrides impossible corrections', () => {
    const clips = elevenLove.map((clip) => ({ ...clip, outcome: 'a' as const }));
    expect(decodeMatch([{ ...clips[0]!, outcome: 'b' }, ...clips.slice(1)], [[11, 0]])).toBeNull();
  });

  it('keeps confirmed non-points and merged point order', () => {
    const clips: ClipEvidence[] = [
      { durationSeconds: 6, outcome: 'extra' },
      { durationSeconds: 12, outcome: 'ba' },
      ...Array.from({ length: 10 }, () => ({ durationSeconds: 6, outcome: 'a' as const })),
    ];
    const reading = decodeMatch(clips, [[11, 1]]);
    expect(reading?.clips[0]?.kind).toBe('extra');
    expect(reading?.clips[1]).toMatchObject({ kind: 'double', outcome: 'ba', scoreAfter: [1, 1] });
    expect((reading?.clips.at(-1) as ScoredClip).scoreAfter).toEqual([11, 1]);
  });

  it('rejects invalid public decoder input', () => {
    expect(decodeMatch(elevenLove, [])).toBeNull();
    expect(decodeMatch(elevenLove, [[11, 10]])).toBeNull();
    expect(decodeMatch(elevenLove, [[NaN, 0]])).toBeNull();
  });
  it('reproduces the recorded score from clean evidence', () => {
    const reading = decodeMatch(elevenLove, [[11, 0]]);
    expect(reading?.extras).toBe(0);
    const last = reading?.clips.at(-1) as ScoredClip;
    expect(last.scoreAfter).toEqual([11, 0]);
    expect(last.gamesAfter).toEqual([1, 0]);
  });

  it('reads a short, unsure clip between points as not a point', () => {
    const toss: ClipEvidence = { durationSeconds: 3.5, confidence: 0.6 };
    const clips = [...elevenLove.slice(0, 5), toss, ...elevenLove.slice(5)];
    const reading = decodeMatch(clips, [[11, 0]]);
    expect(reading?.extras).toBe(1);
    expect(reading?.clips[5]?.kind).toBe('extra');
  });

  it('reads warm-up before the first point as not points, however point-like it looks', () => {
    // the first six clips repeat the opening points' evidence exactly
    const warmUp = elevenLove.slice(0, 6);
    const reading = decodeMatch([...warmUp, ...elevenLove], [[11, 0]]);
    expect(reading?.clips.slice(0, 6).every((clip) => clip.kind === 'extra')).toBe(true);
    expect((reading?.clips[6] as ScoredClip).scoreAfter).toEqual([1, 0]);
    expect((reading?.clips.at(-1) as ScoredClip).scoreAfter).toEqual([11, 0]);
  });

  it('reads one clip as two points when the cutter merged them', () => {
    const merged = [...elevenLove.slice(0, 3), { ...elevenLove[3]!, durationSeconds: 12 }, ...elevenLove.slice(5)];
    const reading = decodeMatch(merged, [[11, 0]]);
    expect(reading?.clips.filter((clip) => clip.kind === 'double')).toHaveLength(1);
    expect((reading?.clips.at(-1) as ScoredClip).scoreAfter).toEqual([11, 0]);
  });

  it('never plays on after a game is won', () => {
    const reading = decodeMatch([...elevenLove, ...elevenLove.slice(0, 7)], [[11, 0], [7, 11]]);
    for (const clip of reading?.clips ?? []) {
      if (clip.kind === 'extra') continue;
      const [a, b] = clip.scoreBefore;
      expect(Math.max(a, b) >= 11 && Math.abs(a - b) >= 2).toBe(false);
    }
  });

  it('takes the operator at their word on who served first', () => {
    const aFirst = decodeMatch(elevenLove, [[11, 0]], { firstServerIsA: true });
    const bFirst = decodeMatch(elevenLove, [[11, 0]], { firstServerIsA: false });
    expect((aFirst?.clips[0] as ScoredClip).serverIsA).toBe(true);
    expect((bFirst?.clips[0] as ScoredClip).serverIsA).toBe(false);
    // the evidence says A served first, so insisting on B costs more
    expect(bFirst!.cost).toBeGreaterThan(aFirst!.cost);
  });

  it('takes "the player at this end served first" without knowing who that is', () => {
    // A starts on side 1 in this data, so side 1 serving first means A did
    const agrees = decodeMatch(elevenLove, [[11, 0]], { firstServerSide: 1 });
    const disagrees = decodeMatch(elevenLove, [[11, 0]], { firstServerSide: 0 });
    expect((agrees?.clips[0] as ScoredClip).serverIsA).toBe(true);
    // forcing the first server onto the other end goes against the bounces, so costs more
    expect(disagrees!.cost).toBeGreaterThan(agrees!.cost);
  });

  it('returns null when the clips cannot hold the score', () => {
    expect(decodeMatch(elevenLove.slice(0, 3), [[11, 0]])).toBeNull();
  });
});

describe('scoreTimeline', () => {
  it('places each clip on the output timeline and flips the score as the point ends', () => {
    const clips = [{ start: 10, end: 16 }, { start: 30, end: 33 }, { start: 50, end: 56 }];
    const games = [[11, 0]] as const;
    const reading = decodeMatch([elevenLove[0]!, { durationSeconds: 3, confidence: 0.5 }, ...elevenLove.slice(1)], games);
    expect(reading).not.toBeNull();
    const spans = scoreTimeline(clips, reading!.clips.slice(0, 3));
    expect(boardAt(spans, 0.5)?.score).toEqual([0, 0]);
    expect(boardAt(spans, 5.5)?.score).toEqual([1, 0]);   // last second of the first point
    expect(boardAt(spans, 7)?.score).toEqual([1, 0]);     // the extra clip keeps the score
    expect(boardAt(spans, 9.5)?.score).toEqual([1, 0]);   // going into point two
    expect(boardAt(spans, 14.5)?.score).toEqual([2, 0]);
    expect(spans.at(-1)?.end).toBeCloseTo(15, 6);          // 6 + 3 + 6 seconds of output
  });
});
