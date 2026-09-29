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
      // a finished game carries into the next point as 0-0 of the next game
      current = reading.gamesAfter[0] + reading.gamesAfter[1] > reading.gamesBefore[0] + reading.gamesBefore[1]
        ? { game: reading.game + 1, games: reading.gamesAfter, score: [0, 0], serverIsA: null }
        : after;
    }
    at += duration;
  });
  return spans;
}

export function boardAt(spans: readonly ScoreSpan[], time: number): ScoreBoard | null {
  for (const span of spans) if (time >= span.start && time < span.end) return span.board;
  return spans.at(-1)?.board ?? null;
}
