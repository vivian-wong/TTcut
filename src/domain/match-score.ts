// Reconstruct the running score from a recorded final score and per-clip bounce evidence.
//
// Two facts make it recoverable: a serve lands first on the server's own side, and the last
// good bounce of a point is on the side of whoever then failed to return it. Neither is
// reliable alone, so this finds the cheapest reading of every clip -- a point, not a point
// (a ball handed back for the next serve, a let), or two points the cutter merged into one
// clip -- subject to every game being legal and finishing exactly as recorded.
// Port of scripts/match_decode.py, extended with the not-a-point and two-point readings.

export type Side = 0 | 1;
export type GameScore = readonly [number, number];
/** A confirmed outcome, in point order for clips containing two rallies. */
export type RallyOutcome = 'a' | 'b' | 'extra' | 'aa' | 'ab' | 'ba' | 'bb';

export type ClipEvidence = {
  durationSeconds: number;
  serveSide?: Side;
  lastBounceSide?: Side;
  confidence?: number;
  outcome?: RallyOutcome;
};

export type ScoredClip = {
  kind: 'point' | 'double';
  game: number;                 // 0-based game of the clip's last point
  gamesBefore: GameScore;       // games won by [A, B] before this clip
  scoreBefore: GameScore;       // points in the clip's game before it ([0, 0] if it opened one)
  scoreAfter: GameScore;
  gamesAfter: GameScore;
  serverIsA: boolean;           // who served the clip's first point
  outcome?: Exclude<RallyOutcome, 'extra'>;
};

export type ClipReading = { kind: 'extra' } | ScoredClip;

export type MatchReading = {
  clips: ClipReading[];
  cost: number;
  extras: number;
};

const SERVE_MISMATCH = 3.0;
const WINNER_MISMATCH = 1.0;
const MISSING_OBSERVATION = 0.5;
// A clip that is not a point costs this much, less when it looks like one: low confidence
// and short.
const EXTRA_COST = 4.0;
const EXTRA_LOW_CONFIDENCE_BONUS = 1.5;
const EXTRA_SHORT_BONUS = 1.0;
const EXTRA_SHORT_SECONDS = 4.5;
export const LOW_CONFIDENCE = 0.8;
const DOUBLE_COST = 3.0;
// Clips before the first point are warm-up, which looks just like play, so they are cheap to
// leave out: the match is read back from its last point, however much hitting came before.
// Not free, or a clean opening point is traded for a later clip with no evidence. On match 1
// with six point-like warm-up clips in front, 2.0 left all six out and flagged no extra real
// points; the full 4.0 left three in and flagged three real points; 1.0 also flags real ones.
const WARMUP_COST = 2.0;
const DECIDING_GAME_SWITCH_AT = 5;
const MAX_GAME_POINTS = 128;      // includes all accepted two-digit shorthand scores

/**
 * The match score, one entry per game, in either form:
 *   shorthand  "5, 5, -4, 10"  -- the loser's points; positive when player A won, negative
 *                                 when A lost. Up to 9 the winner had 11; from 10 it went to
 *                                 deuce and the winner had two more. "-0" is a 0-11 loss.
 *   full       "11-5, 4-11, 12-10"
 * Returns [A, B] points per game, or null when it is not a legal match score.
 */
export function parseMatchScore(text: string): GameScore[] | null {
  const tokens = text.split(/[,;\s]+/).filter(Boolean);
  if (tokens.length && tokens.every((token) => /^[+-]?\d{1,2}$/.test(token))) {
    return tokens.map((token) => {
      const loser = Math.abs(Number(token));
      const winner = loser >= 10 ? loser + 2 : 11;
      return token.startsWith('-') ? [loser, winner] as const : [winner, loser] as const;
    });
  }
  const fullScore = /(\d{1,2})\s*[-:–]\s*(\d{1,2})/g;
  if (text.replace(fullScore, '').replace(/[,;\s]/g, '')) return null;
  const games = [...text.matchAll(fullScore)]
    .map((match) => [Number(match[1]), Number(match[2])] as const);
  if (!games.length || !games.every(([a, b]) => legalFinal(a, b))) return null;
  return games;
}

/** "11-5, 4-11, 12-10": how a parsed score reads back to the operator. */
export function formatMatchScore(games: readonly GameScore[]): string {
  return games.map(([a, b]) => `${a}-${b}`).join(', ');
}

function legalFinal(a: number, b: number): boolean {
  const high = Math.max(a, b);
  const low = Math.min(a, b);
  return high >= 11 && (high === 11 ? low <= 9 : high - low === 2);
}

function gameOver(a: number, b: number): boolean {
  return Math.max(a, b) >= 11 && Math.abs(a - b) >= 2;
}

type Layout = { game: number; k: number; deuce: boolean };

function layoutOf(games: readonly GameScore[]): Layout[] {
  const layout: Layout[] = [];
  games.forEach(([x, y], game) => {
    const deuce = Math.max(x, y) > 11;
    for (let k = 0; k < x + y; k += 1) layout.push({ game, k, deuce });
  });
  return layout;
}

function serverSlot(k: number, deuce: boolean): number {
  return deuce && k >= 20 ? (k - 10) % 2 : Math.floor(k / 2) % 2;
}

type Hypothesis = { aSideFirstGame: Side; aServesFirst: 0 | 1 };

function sideOfA(gameCount: number, h: Hypothesis, game: number, k: number, a: number): Side {
  let side = (h.aSideFirstGame ^ (game % 2)) as Side;
  if (game === gameCount - 1 && Math.max(a, k - a) >= DECIDING_GAME_SWITCH_AT) side = (side ^ 1) as Side;
  return side;
}

type Step = { from: number; kind: ClipReading['kind']; serverIsA: boolean; winners: boolean[] };

function extraCost(clip: ClipEvidence): number {
  let cost = EXTRA_COST;
  if (clip.confidence !== undefined && clip.confidence < LOW_CONFIDENCE) cost -= EXTRA_LOW_CONFIDENCE_BONUS;
  if (clip.durationSeconds < EXTRA_SHORT_SECONDS) cost -= EXTRA_SHORT_BONUS;
  return cost;
}

const stateKey = (index: number, a: number) => index * MAX_GAME_POINTS + a;
const stateIndex = (key: number) => Math.floor(key / MAX_GAME_POINTS);
const stateA = (key: number) => key % MAX_GAME_POINTS;

function decodeHypothesis(clips: readonly ClipEvidence[], games: readonly GameScore[], h: Hypothesis) {
  const layout = layoutOf(games);
  const total = layout.length;
  // A completed match only reaches a deciding game when games won were tied before it.
  const decidingGame = games.slice(0, -1).reduce((balance, [a, b]) => balance + (a > b ? 1 : -1), 0) === 0;

  // Point number `index` scored with A on `a` points in its game. Returns the next state and
  // its cost, or null if the recorded score makes this impossible.
  const point = (index: number, a: number, winnerIsA: boolean, serveObs?: Side, loserObs?: Side) => {
    const place = layout[index];
    const final = place && games[place.game];
    if (!place || !final) return null;
    const { game, k, deuce } = place;
    const aAfter = a + (winnerIsA ? 1 : 0);
    const bAfter = k + 1 - aAfter;
    if (aAfter > final[0] || bAfter > final[1]) return null;
    const crosses = index + 1 >= total || layout[index + 1]?.game !== game;
    if (crosses ? aAfter !== final[0] || bAfter !== final[1] : gameOver(aAfter, bAfter)) return null;
    const aHere = sideOfA(decidingGame ? games.length : 0, h, game, k, a);
    const firstServerIsA = Boolean(h.aServesFirst ^ (game % 2));
    const serverIsA = (serverSlot(k, deuce) === 0) === firstServerIsA;
    const serverSide = serverIsA ? aHere : ((aHere ^ 1) as Side);
    const winnerSide = winnerIsA ? aHere : ((aHere ^ 1) as Side);
    const cost = (serveObs === undefined ? MISSING_OBSERVATION : serveObs === serverSide ? 0 : SERVE_MISMATCH)
      + (loserObs === undefined ? MISSING_OBSERVATION : loserObs !== winnerSide ? 0 : WINNER_MISMATCH);
    return { next: stateKey(index + 1, crosses ? 0 : aAfter), cost, serverIsA };
  };

  let states = new Map<number, number>([[stateKey(0, 0), 0]]);
  const history: Map<number, Step>[] = [];
  for (const clip of clips) {
    const next = new Map<number, number>();
    const back = new Map<number, Step>();
    const relax = (to: number, cost: number, step: Step) => {
      const known = next.get(to);
      if (known === undefined || cost < known) {
        next.set(to, cost);
        back.set(to, step);
      }
    };
    for (const [state, cost] of states) {
      const index = stateIndex(state);
      const a = stateA(state);
      const extra = index === 0 ? Math.min(WARMUP_COST, extraCost(clip)) : extraCost(clip);
      if (!clip.outcome || clip.outcome === 'extra') {
        relax(state, cost + extra, { from: state, kind: 'extra', serverIsA: true, winners: [] });
      }
      if (clip.outcome === 'extra') continue;
      if (index >= total) continue;
      for (const winnerIsA of [true, false]) {
        const firstWinner = winnerIsA ? 'a' : 'b';
        if (clip.outcome && !clip.outcome.startsWith(firstWinner)) continue;
        const first = point(index, a, winnerIsA, clip.serveSide, clip.lastBounceSide);
        if (!first) continue;
        if (!clip.outcome || clip.outcome.length === 1) {
          relax(first.next, cost + first.cost,
            { from: state, kind: 'point', serverIsA: first.serverIsA, winners: [winnerIsA] });
        }
        if (clip.outcome?.length === 1) continue;
        const secondIndex = stateIndex(first.next);
        if (secondIndex >= total) continue;
        // One overlay cannot show two different games inside the same clip.
        if (layout[secondIndex]?.game !== layout[index]?.game) continue;
        for (const secondWinnerIsA of [true, false]) {
          if (clip.outcome && clip.outcome[1] !== (secondWinnerIsA ? 'a' : 'b')) continue;
          // a merged clip: its serve belongs to the first point, its last bounce to the second
          const firstServeOnly = point(index, a, winnerIsA, clip.serveSide, undefined);
          const second = point(secondIndex, stateA(first.next), secondWinnerIsA, undefined, clip.lastBounceSide);
          if (!second || !firstServeOnly) continue;
          relax(second.next, cost + DOUBLE_COST + firstServeOnly.cost + second.cost, {
            from: state, kind: 'double', serverIsA: first.serverIsA, winners: [winnerIsA, secondWinnerIsA],
          });
        }
      }
    }
    if (!next.size) return null;
    history.push(back);
    states = next;
  }
  const goal = stateKey(total, 0);
  const cost = states.get(goal);
  if (cost === undefined) return null;
  const steps: Step[] = [];
  let at = goal;
  for (let i = history.length - 1; i >= 0; i -= 1) {
    const step = history[i]?.get(at);
    if (!step) return null;
    steps.push(step);
    at = step.from;
  }
  steps.reverse();
  return { cost, steps, layout };
}

/** What the operator knows about the first point, each ruling out half the readings. */
export type FirstServeHint = {
  firstServerIsA?: boolean;     // "Viv served first"
  firstServerSide?: Side;       // "the player nearest the camera served first"
};

/** The cheapest consistent reading, or null if the clips cannot account for the score. */
export function decodeMatch(
  clips: readonly ClipEvidence[],
  games: readonly GameScore[],
  hint: FirstServeHint = {},
): MatchReading | null {
  if (!games.length || games.some(([a, b]) => !Number.isInteger(a) || !Number.isInteger(b)
    || a < 0 || b < 0 || a >= MAX_GAME_POINTS || b >= MAX_GAME_POINTS || !legalFinal(a, b))) return null;
  let best: NonNullable<ReturnType<typeof decodeHypothesis>> | null = null;
  for (const aSideFirstGame of [0, 1] as const) {
    for (const aServesFirst of [0, 1] as const) {
      if (hint.firstServerIsA !== undefined && Boolean(aServesFirst) !== hint.firstServerIsA) continue;
      const firstServerSide = aServesFirst ? aSideFirstGame : ((aSideFirstGame ^ 1) as Side);
      if (hint.firstServerSide !== undefined && firstServerSide !== hint.firstServerSide) continue;
      const outcome = decodeHypothesis(clips, games, { aSideFirstGame, aServesFirst });
      if (outcome && (!best || outcome.cost < best.cost)) best = outcome;
    }
  }
  return best ? narrate(best.steps, best.layout, games, best.cost) : null;
}

function narrate(steps: Step[], layout: Layout[], games: readonly GameScore[], cost: number): MatchReading {
  const scores = games.map(() => [0, 0] as [number, number]);
  const won: [number, number] = [0, 0];
  let index = 0;
  let extras = 0;
  const clips: ClipReading[] = steps.map((step): ClipReading => {
    if (step.kind === 'extra') {
      extras += 1;
      return { kind: 'extra' };
    }
    const firstGame = layout[index]?.game ?? 0;
    const gamesBefore: GameScore = [won[0], won[1]];
    const before = scores[firstGame] ?? [0, 0];
    const scoreBefore: GameScore = [before[0], before[1]];
    let game = firstGame;
    for (const winnerIsA of step.winners) {
      game = layout[index]?.game ?? game;
      const tally = scores[game];
      const final = games[game];
      if (!tally || !final) break;
      tally[winnerIsA ? 0 : 1] += 1;
      index += 1;
      if (tally[0] === final[0] && tally[1] === final[1]) won[final[0] > final[1] ? 0 : 1] += 1;
    }
    const after = scores[game] ?? [0, 0];
    return {
      kind: step.kind,
      game,
      gamesBefore,
      scoreBefore: game === firstGame ? scoreBefore : [0, 0],
      scoreAfter: [after[0], after[1]],
      gamesAfter: [won[0], won[1]],
      serverIsA: step.serverIsA,
      outcome: step.winners.map((a) => a ? 'a' : 'b').join('') as Exclude<RallyOutcome, 'extra'>,
    };
  });
  return { clips, cost, extras };
}
