#!/usr/bin/env python3
"""Reconstruct the point-by-point score from noisy per-clip signals plus the recorded score.

    .venv/bin/python scripts/match_decode.py \
        --signals artifacts/match/signals.json --games 17:15,11:7,10:12,3:11,11:8 \
        --out artifacts/match/score.json

Neither bounce signal is good enough alone -- the winner rule, run unconstrained, ended the
match at point 69 with 38 points to spare.  The recorded score is reliable, so this finds the
most likely assignment *subject to* every game finishing exactly as recorded.

One dynamic program over `(points scored, lets used, points for player A *in the current
game*)`.  A resets at every game boundary, and the transition that crosses one asserts the
game finished exactly as recorded.  Everything else
follows from those three numbers:

* which game a point belongs to, since each game's total is known;
* whether the game is at deuce -- a game only passes 11 for its winner by going through 10-10,
  which is always exactly 20 points in, so deuce is a property of the final score, not the path;
* who serves, from the rotation (every 2 points, every 1 from 10-10);
* which end each player is on, since ends switch every game and again mid-way through the
  deciding game when a player reaches 5.
"""
from __future__ import annotations

import argparse
import json
from dataclasses import dataclass
from pathlib import Path

NEAR, FAR = 0, 1
SIDE_NAME = {NEAR: "near", FAR: "far"}

# Negative-log-likelihood-ish costs. The serve signal measured ~95% accurate against the
# recorded score and the winner signal far worse, so serve disagreement is the more expensive.
SERVE_MISMATCH = 3.0
WINNER_MISMATCH = 1.0
MISSING_OBSERVATION = 0.5
LET_BASE_COST = 4.0
LET_SHAPE_BONUS = 2.0
# Without this the let slot simply absorbs whichever clip fits the signals worst, which is
# not the same thing as finding the let.
DECIDING_GAME_SWITCH_AT = 5


def parse_games(text: str) -> list[tuple[int, int]]:
    return [tuple(int(v) for v in part.strip().split(":")) for part in text.split(",")]


def game_layout(games) -> list[tuple[int, int, bool]]:
    """(game index, point index within game, deuce) for every point of the match."""
    layout = []
    for index, (x, y) in enumerate(games):
        deuce = max(x, y) > 11
        layout.extend((index, k, deuce) for k in range(x + y))
    return layout


def game_over(a: int, b: int) -> bool:
    return max(a, b) >= 11 and abs(a - b) >= 2


def server_slot(k: int, deuce: bool) -> int:
    """Which of a game's two servers serves point k. 0 = whoever served first that game."""
    return (k - 10) % 2 if (deuce and k >= 20) else (k // 2) % 2


@dataclass(frozen=True)
class Hypothesis:
    """The two facts the rules cannot supply: where player A starts, and who serves first."""
    a_side_first_game: int      # NEAR or FAR
    a_serves_first: int         # 1 if player A serves the first point of game 1


def side_of_a(games, hypothesis: Hypothesis, game: int, k: int, a: int) -> int:
    side = hypothesis.a_side_first_game ^ (game % 2)
    if game == len(games) - 1 and max(a, k - a) >= DECIDING_GAME_SWITCH_AT:
        side ^= 1
    return side


def decode(clips, games, hypothesis: Hypothesis):
    """Cheapest consistent reading of the clips. Returns (cost, decisions) or None."""
    layout = game_layout(games)
    total_points = len(layout)
    total_lets = len(clips) - total_points
    if total_lets < 0:
        raise SystemExit(f"{len(clips)} clips cannot cover {total_points} points")

    states = {(0, 0, 0): 0.0}
    history: list[dict] = []
    for clip in clips:
        nxt: dict = {}
        back: dict = {}

        def relax(key, cost, decision):
            if key not in nxt or cost < nxt[key]:
                nxt[key] = cost
                back[key] = decision

        for (index, lets, a), cost in states.items():
            if lets < total_lets:
                penalty = LET_BASE_COST - LET_SHAPE_BONUS * clip.get("let_shape", 0.0)
                relax((index, lets + 1, a), cost + penalty,
                      ((index, lets, a), "let", None, None, None))
            if index >= total_points:
                continue
            game, k, deuce = layout[index]
            x, y = games[game]
            b = k - a
            if a > x or b > y:
                continue
            a_here = side_of_a(games, hypothesis, game, k, a)
            first_server_is_a = hypothesis.a_serves_first ^ (game % 2)
            server_is_a = (server_slot(k, deuce) == 0) == bool(first_server_is_a)
            server_side = a_here if server_is_a else 1 - a_here
            serve_cost = (MISSING_OBSERVATION if clip.get("serve_side") is None
                          else (0.0 if clip["serve_side"] == server_side else SERVE_MISMATCH))

            for winner_is_a in (True, False):
                if (a + 1 > x) if winner_is_a else (b + 1 > y):
                    continue
                winner_side = a_here if winner_is_a else 1 - a_here
                # the last bounce of a point lands on the side of whoever failed to return it
                winner_cost = (MISSING_OBSERVATION if clip.get("loser_side") is None
                               else (0.0 if clip["loser_side"] != winner_side
                                     else WINNER_MISMATCH))
                a_after = a + (1 if winner_is_a else 0)
                b_after = k + 1 - a_after
                crosses = index + 1 >= total_points or layout[index + 1][0] != game
                if crosses:
                    # the game ends here, so it has to end on the recorded score
                    if (a_after, b_after) != (x, y):
                        continue
                    a_next = 0
                elif game_over(a_after, b_after):
                    # the recorded final score alone does not stop a path winning the game
                    # early and playing on -- 14-5 on the way to 17-15
                    continue
                else:
                    a_next = a_after
                relax((index + 1, lets, a_next),
                      cost + serve_cost + winner_cost,
                      ((index, lets, a), "point", winner_is_a, server_side, winner_side))
        if not nxt:
            return None
        history.append(back)
        states = nxt

    goal = (total_points, total_lets, 0)   # A's within-game tally resets on the last point
    if goal not in states:
        return None

    decisions = []
    key = goal
    for step in range(len(clips) - 1, -1, -1):
        entry = history[step][key]
        decisions.append((step, *entry))
        key = entry[0]
    decisions.reverse()
    return states[goal], decisions, layout


def narrate(clips, games, hypothesis, decisions, layout):
    """Turn the decoded path into a per-clip record with the running score."""
    records = []
    scores = [[0, 0] for _ in games]
    games_won = [0, 0]
    for step, previous, kind, winner_is_a, server_side, winner_side in decisions:
        index, lets, a = previous
        clip = clips[step]
        if kind == "let":
            game, k, _ = layout[min(index, len(layout) - 1)]
            records.append({
                **base(clip, game, games_won),
                "is_let": True, "point": None,
                "score": list(scores[game]),
                "server_side": None, "winner_side": None,
            })
            continue
        game, k, deuce = layout[index]
        a_here = side_of_a(games, hypothesis, game, k, a)
        before = list(scores[game])
        if winner_is_a:
            scores[game][0] += 1
        else:
            scores[game][1] += 1
        after = list(scores[game])
        records.append({
            **base(clip, game, games_won),
            "is_let": False,
            "point": index + 1,
            "point_in_game": k + 1,
            "score_before": before,
            "score": after,
            "a_side": a_here,
            "a_side_name": SIDE_NAME[a_here],
            "server_is_a": server_side == a_here,
            "server_side": server_side,
            "server_side_name": SIDE_NAME[server_side],
            "winner_side": winner_side,
            "winner_side_name": SIDE_NAME[winner_side],
            "winner_is_a": bool(winner_is_a),
            "serve_agrees": clip.get("serve_side") == server_side,
            "winner_agrees": (clip.get("loser_side") is not None
                              and clip["loser_side"] != winner_side),
        })
        if after == list(games[game]):
            games_won[0 if games[game][0] > games[game][1] else 1] += 1
    return records


def base(clip, game, games_won):
    return {
        "clip": clip["clip"],
        "start_seconds": clip["start_seconds"],
        "end_seconds": clip["end_seconds"],
        "game": game + 1,
        "games_won": list(games_won),
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--signals", type=Path, required=True)
    parser.add_argument("--games", required=True, help="e.g. 17:15,11:7,10:12,3:11,11:8")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()

    payload = json.loads(args.signals.read_text())
    clips = payload["clips"]
    games = parse_games(args.games)
    total_points = sum(x + y for x, y in games)
    print(f"{len(clips)} clips, {total_points} recorded points "
          f"-> {len(clips) - total_points} lets to place")

    results = []
    for a_side in (NEAR, FAR):
        for serves_first in (0, 1):
            hypothesis = Hypothesis(a_side, serves_first)
            outcome = decode(clips, games, hypothesis)
            if outcome:
                results.append((outcome[0], hypothesis, outcome))
    if not results:
        raise SystemExit("no hypothesis produces a consistent reading")
    results.sort(key=lambda item: item[0])
    print("\nhypotheses by cost (lower is a better fit to the bounce signals):")
    for cost, hypothesis, _ in results:
        print(f"  A starts {SIDE_NAME[hypothesis.a_side_first_game]:<4} "
              f"A serves first: {bool(hypothesis.a_serves_first)!s:<5}  cost {cost:7.2f}")

    cost, hypothesis, (_, decisions, layout) = results[0]
    records = narrate(clips, games, hypothesis, decisions, layout)
    points = [r for r in records if not r["is_let"]]
    lets = [r for r in records if r["is_let"]]
    serve_ok = sum(1 for r in points if r["serve_agrees"])
    winner_ok = sum(1 for r in points if r["winner_agrees"])
    print(f"\nchosen: A starts {SIDE_NAME[hypothesis.a_side_first_game]}, "
          f"A serves first: {bool(hypothesis.a_serves_first)}  (cost {cost:.2f})")
    print(f"serve signal agrees on  {serve_ok}/{len(points)} points ({serve_ok/len(points)*100:.0f}%)")
    print(f"winner signal agrees on {winner_ok}/{len(points)} points ({winner_ok/len(points)*100:.0f}%)")
    print(f"lets placed at clips: {[r['clip'] for r in lets]}")

    final = [[0, 0] for _ in games]
    for r in points:
        final[r["game"] - 1] = r["score"]
    print(f"reconstructed games: {[f'{a}:{b}' for a, b in final]}")
    assert final == [list(g) for g in games], "decode did not reproduce the recorded score"

    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps({
            "games": [list(g) for g in games],
            "a_side_first_game": SIDE_NAME[hypothesis.a_side_first_game],
            "a_serves_first": bool(hypothesis.a_serves_first),
            "cost": cost,
            "serve_agreement": serve_ok / len(points),
            "winner_agreement": winner_ok / len(points),
            "lets": [r["clip"] for r in lets],
            "clips": records,
        }, indent=2) + "\n")
        print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
