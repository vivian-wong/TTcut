// Where each scoreboard state appears in an exported combined video.
//
// Custom clips never overlap and are concatenated in order, so a clip's place in the output
// is the running sum of the selected clips before it. During a point the board shows the
// score going into it; for the last moment of the clip it shows the score after, so the
// change lands as the point ends.

import type { ClipReading, GameScore } from './match-score';

export type ScoreBoard = {
  game: number;          // 0-based
  games: GameScore;      // games won by [A, B]
  score: GameScore;      // points in the current game
  serverIsA: boolean | null;
};

export type ScoreSpan = { start: number; end: number; board: ScoreBoard };

export const SCORE_CHANGE_SECONDS = 1.0;

const sameBoard = (a: ScoreBoard, b: ScoreBoard) => a.game === b.game
  && a.games[0] === b.games[0] && a.games[1] === b.games[1]
  && a.score[0] === b.score[0] && a.score[1] === b.score[1]
  && a.serverIsA === b.serverIsA;

/** `clips` are the exported clips in output order; `readings` decode those same clips. */
export function scoreTimeline(
  clips: readonly { start: number; end: number }[],
  readings: readonly ClipReading[],
): ScoreSpan[] {
  const spans: ScoreSpan[] = [];
  const push = (start: number, end: number, board: ScoreBoard) => {
    if (end - start <= 1e-6) return;
    const last = spans.at(-1);
    if (last && sameBoard(last.board, board) && Math.abs(last.end - start) < 1e-6) last.end = end;
    else spans.push({ start, end, board });
  };
  let current: ScoreBoard = { game: 0, games: [0, 0], score: [0, 0], serverIsA: null };
  let at = 0;
  clips.forEach((clip, index) => {
    const duration = Math.max(0, clip.end - clip.start);
    const reading = readings[index];
    if (!reading || reading.kind === 'extra') {
      push(at, at + duration, { ...current, serverIsA: null });
    } else {
      const before: ScoreBoard = {
        game: reading.game, games: reading.gamesBefore, score: reading.scoreBefore, serverIsA: reading.serverIsA,
      };
      const after: ScoreBoard = {
        game: reading.game, games: reading.gamesAfter, score: reading.scoreAfter, serverIsA: null,
      };
      const change = Math.min(SCORE_CHANGE_SECONDS, duration / 3);
      push(at, at + duration - change, before);
      push(at + duration - change, at + duration, after);
      // Keep the final score during non-points; the next game's first point resets it.
      current = after;
    }
    at += duration;
  });
  return spans;
}

/** Hold the latest board across source-video gaps, non-points and the final tail.
 * Compute from time rather than playback history so seeking backward also stays correct.
 */
export function sourceBoardAt(
  clips: readonly { start: number; end: number }[],
  readings: readonly ClipReading[],
  time: number,
): ScoreBoard | null {
  if (!readings.some((reading) => reading.kind !== 'extra')) return null;
  let current: ScoreBoard = { game: 0, games: [0, 0], score: [0, 0], serverIsA: null };
  const ordered = clips.map((clip, index) => ({ clip, reading: readings[index] }))
    .sort((a, b) => a.clip.start - b.clip.start);
  for (const { clip, reading } of ordered) {
    if (time < clip.start) break;
    if (!reading || reading.kind === 'extra') continue;
    const change = clip.end - Math.min(SCORE_CHANGE_SECONDS, (clip.end - clip.start) / 3);
    if (time < change) return {
      game: reading.game, games: reading.gamesBefore, score: reading.scoreBefore, serverIsA: reading.serverIsA,
    };
    current = {
      game: reading.game, games: reading.gamesAfter, score: reading.scoreAfter, serverIsA: null,
    };
  }
  return current;
}

export function boardAt(spans: readonly ScoreSpan[], time: number): ScoreBoard | null {
  for (const span of spans) if (time >= span.start && time < span.end) return span.board;
  return spans.at(-1)?.board ?? null;
}

/** Project a reviewed match onto an export without reassigning omitted points. */
export function selectedScoreTimeline(
  reviewed: readonly { clipId: string }[],
  readings: readonly ClipReading[],
  exported: readonly { clipId: string; start: number; end: number }[],
): ScoreSpan[] | null {
  if (reviewed.length !== readings.length) return null;
  const byId = new Map(reviewed.map((clip, index) => [clip.clipId, readings[index]!]));
  const selected = exported.map((clip) => byId.get(clip.clipId));
  return selected.every((reading) => reading !== undefined) ? scoreTimeline(exported, selected) : null;
}
