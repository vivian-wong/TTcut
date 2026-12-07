import { describe, expect, it } from 'vitest';
import { boardAt, scoreTimeline, sourceBoardAt } from '../src/domain/score-timeline';
import type { ClipReading } from '../src/domain/match-score';

const clips = [{ start: 10, end: 16 }, { start: 20, end: 23 }, { start: 40, end: 46 }];
const readings: ClipReading[] = [
  { kind: 'point', game: 0, gamesBefore: [0, 0], scoreBefore: [10, 9], scoreAfter: [11, 9], gamesAfter: [1, 0], serverIsA: true },
  { kind: 'extra' },
  { kind: 'point', game: 1, gamesBefore: [1, 0], scoreBefore: [0, 0], scoreAfter: [0, 1], gamesAfter: [1, 0], serverIsA: false },
];

describe('persistent scoreboards', () => {
  it('holds the last update across rally boundaries, gaps and non-points', () => {
    const after = { game: 0, games: [1, 0], score: [11, 9], serverIsA: null };
    for (const time of [15, 16, 19, 20, 22, 23, 39.99]) {
      expect(sourceBoardAt(clips, readings, time)).toEqual(after);
    }
    expect(sourceBoardAt(clips, readings, 40)).toEqual({ game: 1, games: [1, 0], score: [0, 0], serverIsA: false });
    expect(sourceBoardAt(clips, readings, 100)).toEqual({ game: 1, games: [1, 0], score: [0, 1], serverIsA: null });
  });

  it('reconstructs the right board when seeking backward into a gap or before play', () => {
    sourceBoardAt(clips, readings, 100);
    expect(sourceBoardAt(clips, readings, 30)?.score).toEqual([11, 9]);
    expect(sourceBoardAt(clips, readings, 12)?.score).toEqual([10, 9]);
    expect(sourceBoardAt(clips, readings, 0)).toEqual({ game: 0, games: [0, 0], score: [0, 0], serverIsA: null });
  });

  it('keeps clip/reading associations when the input is not in time order', () => {
    expect(sourceBoardAt([clips[2]!, clips[0]!, clips[1]!], [readings[2]!, readings[0]!, readings[1]!], 30)?.score).toEqual([11, 9]);
    expect(sourceBoardAt(clips, [], 30)).toBeNull();
  });

  it('also holds a completed game through extra clips in a combined export', () => {
    const spans = scoreTimeline(clips, readings);
    expect(boardAt(spans, 7)).toEqual({ game: 0, games: [1, 0], score: [11, 9], serverIsA: null });
    expect(boardAt(spans, 9)?.score).toEqual([0, 0]);
    expect(boardAt(spans, 15)?.score).toEqual([0, 1]);
  });
});
