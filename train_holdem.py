"""Train the two-player hold'em bot by self-play, and measure it while it learns.

    .venv/bin/python train_holdem.py --minutes 30

Training runs in blocks of equal length. The strategy is saved after blocks 1, 2, 4, 8
and so on, and each saved version plays the simple bots. At the end the last version
plays every earlier one. Results are in big blinds won per 100 hands, with the range
that holds the true number 19 times out of 20.

Needs data/buckets.bin, which build_buckets.py makes.
"""

import argparse
import json
import os
import shutil
import time

import holdem

DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
BUCKETS = os.path.join(DATA, "buckets.bin")
BOT = os.path.join(DATA, "bot.bin")
LOG = os.path.join(DATA, "training.json")
BIG_BLIND = 2
SIMPLE_BOTS = {
    "random": "picks any action",
    "caller": "always calls",
    "shover": "always goes all-in",
    "honest": "bets strong hands, never bluffs",
}


def match(game, first, second, hands, threads, seed):
    """(big blinds per 100 hands that `first` wins from `second`, half the width of the range)."""
    chips, error = game.duel(first, second, hands, threads=threads, seed=seed)
    per_100 = 100 / BIG_BLIND
    return round(chips * per_100, 1), round(1.96 * error * per_100, 1)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--minutes", type=float, default=30, help="total training time")
    parser.add_argument("--blocks", type=int, default=64)
    parser.add_argument("--threads", type=int, default=max(1, (os.cpu_count() or 2) - 4))
    parser.add_argument("--hands", type=int, default=4_000_000, help="hands in each match against a simple bot")
    parser.add_argument("--seed", type=int, default=1)
    args = parser.parse_args()
    if not os.path.exists(BUCKETS):
        parser.error("data/buckets.bin is missing. Run build_buckets.py first.")

    game = holdem.Game(BUCKETS)
    trainer = holdem.Trainer(game)
    print(f"{sum(game.decisions):,} decision points, {game.info_sets:,} situations, "
          f"{game.table_size:,} numbers to learn")
    print(f"Training for {args.minutes:g} minutes in {args.blocks} blocks on {args.threads} threads\n")

    seconds = args.minutes * 60 / args.blocks
    log = {"minutes": args.minutes, "blocks": args.blocks, "threads": args.threads,
           "hands_per_match": args.hands, "versions": []}
    spent = 0.0
    for block in range(1, args.blocks + 1):
        start = time.time()
        deals = trainer.train(seconds, threads=args.threads, seed=args.seed)
        spent += time.time() - start
        if block & (block - 1) and block != args.blocks:
            continue  # Not a power of two, and not the last block.

        path = os.path.join(DATA, f"bot-{block:03}.bin")
        trainer.save(path)
        version = {"block": block, "minutes": round(spent / 60, 2), "deals": deals, "file": os.path.basename(path)}
        version["against"] = {
            name: match(game, path, name, args.hands, args.threads, seed=block) for name in SIMPLE_BOTS
        }
        log["versions"].append(version)
        results = "  ".join(f"{name} {won:+8.1f} ±{margin:<5.1f}" for name, (won, margin) in version["against"].items())
        print(f"block {block:3}  {spent / 60:5.1f} min  {deals:>13,} deals   {results}", flush=True)
        with open(LOG, "w") as file:
            json.dump(log, file, indent=1)

    last = log["versions"][-1]
    shutil.copyfile(os.path.join(DATA, last["file"]), BOT)
    # Two versions of the bot are close, so these matches are longer.
    hands = 4 * args.hands
    print(f"\nThe last version against each earlier one ({hands:,} hands each):")
    for version in log["versions"][:-1]:
        earlier = os.path.join(DATA, version["file"])
        version["last_version_wins"] = match(game, BOT, earlier, hands, args.threads, seed=1000 + version["block"])
        won, margin = version["last_version_wins"]
        print(f"  against block {version['block']:3} ({version['minutes']:5.1f} min): {won:+7.1f} ±{margin}")
    with open(LOG, "w") as file:
        json.dump(log, file, indent=1)
    print(f"\nSaved the bot in {BOT} and the numbers in {LOG}")


if __name__ == "__main__":
    main()
