"""Train the hold'em bot at a ladder of stack sizes, for matches in which the stacks change.

    .venv/bin/python train_depths.py                  # every depth that is not trained yet
    .venv/bin/python train_depths.py --stacks 40 60   # only these

With two players a hand is played for the smaller of the two stacks: 350 chips against 50
is the same hand as 50 against 50, because no more than 50 can change hands. So one
strategy for each size of the smaller stack covers every pair of stacks. This trains the
same bot as train_holdem.py once for each stack in DEPTHS, and at the table the bot plays
the strategy of the depth nearest to the smaller stack (table/bot.py).

A shorter stack makes a smaller game, so each depth trains for a time in proportion to
the numbers it has to learn: --minutes is the time a 200-chip stack would get. The
200-chip strategy itself is data/bot.bin, which train_holdem.py already trained, unless
--fresh is given.

After training, each depth plays the simple bots at its own stack size. Results are in
big blinds won per 100 hands, with the range that holds the true number 19 times out of 20.

Writes data/depths/bot-NNN.bin, where NNN is the stack in chips, and the numbers in
data/depths/training.json. Needs data/buckets.bin, which build_buckets.py makes.
"""

import argparse
import json
import os
import shutil
import time

import holdem

from train_holdem import BIG_BLIND, BOT, BUCKETS, DATA, SIMPLE_BOTS, match

# Chips, with blinds of 1 and 2: from 1 big blind to 100. Each step is at most half as
# much again as the one before, so the nearest depth is never more than a fifth away.
DEPTHS = [2, 3, 4, 6, 8, 12, 16, 20, 30, 40, 60, 80, 100, 120, 160, 200]
FULL_STACK = 200
FOLDER = os.path.join(DATA, "depths")
LOG = os.path.join(FOLDER, "training.json")
BLOCKS = 64


def strategy_file(stack):
    return os.path.join(FOLDER, f"bot-{stack:03}.bin")


def load_log():
    if os.path.exists(LOG):
        with open(LOG) as file:
            return json.load(file)
    return {"depths": []}


def save_log(log):
    log["depths"].sort(key=lambda depth: depth["stack"])
    with open(LOG, "w") as file:
        json.dump(log, file, indent=1)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--minutes", type=float, default=15,
                        help="training time a 200-chip stack would get; shorter stacks get their share")
    parser.add_argument("--least", type=float, default=0.5, help="the least minutes any depth trains")
    parser.add_argument("--stacks", type=int, nargs="*", default=DEPTHS, help="the stacks to train, in chips")
    parser.add_argument("--fresh", action="store_true",
                        help="train again what is already trained, the 200-chip stack too")
    parser.add_argument("--threads", type=int, default=max(1, (os.cpu_count() or 2) - 4))
    parser.add_argument("--hands", type=int, default=1_000_000, help="hands in each match against a simple bot")
    parser.add_argument("--seed", type=int, default=1)
    args = parser.parse_args()
    if not os.path.exists(BUCKETS):
        parser.error("data/buckets.bin is missing. Run build_buckets.py first.")
    os.makedirs(FOLDER, exist_ok=True)

    full = holdem.Game(BUCKETS, FULL_STACK)
    log = load_log()
    print(f"Training on {args.threads} threads. A 200-chip stack would get {args.minutes:g} minutes.\n")
    print(f"{'Stack':>5} {'Big blinds':>10} {'Decisions':>10} {'Minutes':>8} {'Deals':>14}   "
          + "  ".join(f"{name:>15}" for name in SIMPLE_BOTS))

    for stack in sorted(args.stacks):
        path = strategy_file(stack)
        known = next((depth for depth in log["depths"] if depth["stack"] == stack), None)
        if known and os.path.exists(path) and not args.fresh:
            continue
        game = full if stack == FULL_STACK else full.with_stack(stack)
        depth = {"stack": stack, "big_blinds": stack / BIG_BLIND, "decisions": sum(game.decisions),
                 "info_sets": game.info_sets, "file": os.path.basename(path)}
        if stack == FULL_STACK and os.path.exists(BOT) and not args.fresh:
            shutil.copyfile(BOT, path)
            depth["copied_from"] = "data/bot.bin"
        else:
            minutes = max(args.least, args.minutes * game.table_size / full.table_size)
            trainer = holdem.Trainer(game)
            start = time.time()
            for _ in range(BLOCKS):
                deals = trainer.train(minutes * 60 / BLOCKS, threads=args.threads, seed=args.seed)
            trainer.save(path)
            depth["minutes"] = round((time.time() - start) / 60, 2)
            depth["deals"] = deals
        depth["against"] = {
            name: match(game, path, name, args.hands, args.threads, seed=stack) for name in SIMPLE_BOTS
        }
        log["depths"] = [other for other in log["depths"] if other["stack"] != stack] + [depth]
        save_log(log)
        minutes = f"{depth['minutes']:.2f}" if "minutes" in depth else "copied"
        deals = f"{depth['deals']:,}" if "deals" in depth else ""
        results = "  ".join(f"{won:+8.1f} ±{margin:<5.1f}" for won, margin in depth["against"].values())
        print(f"{stack:>5} {stack / BIG_BLIND:>10g} {depth['decisions']:>10,} {minutes:>8} {deals:>14}   {results}",
              flush=True)

    print(f"\nSaved the strategies in {FOLDER} and the numbers in {LOG}")


if __name__ == "__main__":
    main()
