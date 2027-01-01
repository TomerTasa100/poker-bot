"""Two measurements of the ladder of stack depths that train_depths.py trained.

    .venv/bin/python measure_ladder.py --hands 2000000

1. The ladder against one strategy. Before the ladder the bot had one strategy, trained
   for 200 chips, and would have played it with any stack. Here the bot with the whole
   ladder plays the bot that has only the 200-chip strategy, both holding the same
   shorter stack.

2. A stack between two rungs. With a stack that is not on the ladder the bot plays the
   nearest rung. This trains a strategy for exactly that stack, with the same rule for
   the training time as train_depths.py, and the bot with the ladder plays the bot with
   the exact strategy. What it loses is the price of having 16 rungs and not a strategy
   for every stack.

Both are real hands at the table's rules, with each bot reading the other's bets as it
reads a person's (table/bot.py). Results are big blinds per 100 hands that the bot with
the ladder wins, with the range that holds the true number 19 times out of 20. Every deal
is played twice with the seats swapped.

Writes data/depths/ladder.json, and the exact strategies in data/depths/exact.
Needs data/buckets.bin and the strategies of data/depths.
"""

import argparse
import json
import multiprocessing
import os
import random
import time

import holdem

from measure_translation import play_deals
from table.bot import Trained
from train_depths import BLOCKS, FOLDER, FULL_STACK
from train_holdem import BIG_BLIND, BUCKETS

EXACT = os.path.join(FOLDER, "exact")
LOG = os.path.join(FOLDER, "ladder.json")
AGAINST_ONE = [4, 8, 12, 20, 40, 60, 100, 160]
BETWEEN = [5, 10, 25, 50, 70, 140, 180]

PLAYERS = {}


def train_exact(stacks, minutes, threads, seed):
    """A strategy for each of `stacks`, trained as train_depths.py trains a rung."""
    os.makedirs(EXACT, exist_ok=True)
    full = holdem.Game(BUCKETS, FULL_STACK)
    for stack in stacks:
        path = os.path.join(EXACT, f"bot-{stack:03}.bin")
        if os.path.exists(path):
            continue
        game = full.with_stack(stack)
        share = max(0.5, minutes * game.table_size / full.table_size)
        trainer = holdem.Trainer(game)
        start = time.time()
        for _ in range(BLOCKS):
            trainer.train(share * 60 / BLOCKS, threads=threads, seed=seed)
        trainer.save(path)
        print(f"Trained a strategy for exactly {stack} chips in {(time.time() - start) / 60:.1f} minutes", flush=True)


def load(between):
    PLAYERS["ladder"] = Trained(BUCKETS, FOLDER)
    PLAYERS["one"] = Trained(BUCKETS, FOLDER, only=[FULL_STACK])
    if between:
        PLAYERS["exact"] = Trained(BUCKETS, EXACT, only=between)


def work(task):
    """One process's share of one match: (opponent, stack, sum, sum of squares)."""
    opponent, stack, pairs, seed = task
    rng = random.Random(seed)
    bot = PLAYERS["ladder"].new_bot(rng.random())
    other = PLAYERS[opponent].new_bot(rng.random())
    total, squares = play_deals(bot, other, pairs, rng, (stack, stack))
    return opponent, stack, total, squares


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--hands", type=int, default=2_000_000, help="hands in each match")
    parser.add_argument("--processes", type=int, default=max(1, (os.cpu_count() or 2) - 4))
    parser.add_argument("--minutes", type=float, default=15,
                        help="training time a 200-chip stack would get, as in train_depths.py")
    parser.add_argument("--against-one", type=int, nargs="*", default=AGAINST_ONE, metavar="STACK")
    parser.add_argument("--between", type=int, nargs="*", default=BETWEEN, metavar="STACK")
    parser.add_argument("--seed", type=int, default=1)
    args = parser.parse_args()
    for path, maker in [(BUCKETS, "build_buckets.py"), (os.path.join(FOLDER, f"bot-{FULL_STACK:03}.bin"), "train_depths.py")]:
        if not os.path.exists(path):
            parser.error(f"{os.path.relpath(path)} is missing. Run {maker} first.")

    ladder = Trained(BUCKETS, FOLDER)
    on_a_rung = [stack for stack in args.between if stack in ladder.depths]
    if on_a_rung:
        parser.error(f"--between takes stacks that are not on the ladder, and {on_a_rung} are")
    train_exact(args.between, args.minutes, args.processes, args.seed)

    pairs = max(1, args.hands // 2 // args.processes)
    matches = [("one", stack) for stack in args.against_one] + [("exact", stack) for stack in args.between]
    tasks = [
        (opponent, stack, pairs, args.seed * 1_000_003 + 1000 * number + part)
        for number, (opponent, stack) in enumerate(matches)
        for part in range(args.processes)
    ]
    print(f"{pairs * 2 * args.processes:,} hands in each of {len(matches)} matches on {args.processes} processes",
          flush=True)
    start = time.time()
    with multiprocessing.Pool(args.processes, initializer=load, initargs=(args.between,)) as pool:
        parts = pool.map(work, tasks, chunksize=1)
    seconds = time.time() - start

    def result(opponent, stack):
        mine = [part for part in parts if part[:2] == (opponent, stack)]
        count = pairs * len(mine)
        mean = sum(part[2] for part in mine) / count
        variance = sum(part[3] for part in mine) / count - mean * mean
        per_100 = 100 / BIG_BLIND
        return {"stack": stack, "big_blinds": stack / BIG_BLIND, "rung": ladder.depth([stack, stack]).stack,
                "bb_per_100": round(mean * per_100, 1), "range": round(1.96 * (variance / count) ** 0.5 * per_100, 1)}

    log = {"hands_per_match": 2 * pairs * args.processes, "processes": args.processes, "seed": args.seed,
           "seconds": round(seconds, 1), "strategy": ladder.version,
           "against_one": [result("one", stack) for stack in args.against_one],
           "between": [result("exact", stack) for stack in args.between]}

    print("\nThe bot with the ladder against the bot with only the 200-chip strategy:\n")
    print(f"{'Stack':>5} {'Big blinds':>11} {'Rung':>5} {'The ladder wins':>20}")
    for row in log["against_one"]:
        print(f"{row['stack']:>5} {row['big_blinds']:>11g} {row['rung']:>5} {row['bb_per_100']:>+12.1f} ±{row['range']}")
    print("\nThe bot with the ladder, on the nearest rung, against a strategy trained for the exact stack:\n")
    print(f"{'Stack':>5} {'Big blinds':>11} {'Rung':>5} {'The ladder wins':>20}")
    for row in log["between"]:
        print(f"{row['stack']:>5} {row['big_blinds']:>11g} {row['rung']:>5} {row['bb_per_100']:>+12.1f} ±{row['range']}")

    with open(LOG, "w") as file:
        json.dump(log, file, indent=1)
    hands = log["hands_per_match"] * len(matches)
    print(f"\n{hands:,} hands in {seconds:.0f} seconds. Saved the numbers in {LOG}")


if __name__ == "__main__":
    main()
