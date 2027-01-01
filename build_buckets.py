"""Group hold'em hands into buckets, and save the result in data/buckets.bin.

    .venv/bin/python build_buckets.py

The bot cannot learn every hand on every board apart, so hands with a similar future
share a bucket and one strategy. This takes a few minutes and is done once.
"""

import argparse
import os
import time

import holdem

BUCKETS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "buckets.bin")
STREETS = ["preflop", "flop", "turn", "river"]


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--threads", type=int, default=max(1, (os.cpu_count() or 2) - 4))
    args = parser.parse_args()

    os.makedirs(os.path.dirname(BUCKETS), exist_ok=True)
    start = time.time()
    holdem.build_buckets(BUCKETS, threads=args.threads)
    size = os.path.getsize(BUCKETS) / 1e6
    print(f"Wrote {BUCKETS} ({size:.0f} MB) in {time.time() - start:.0f} seconds")

    game = holdem.Game(BUCKETS)
    print("\nBuckets, from the weakest to the strongest:")
    for street, name in enumerate(STREETS):
        equity, share = game.equity(street), game.share(street)
        used = [s for s in share if s > 0]
        print(
            f"  {name:8} {len(used):3} buckets in use, the smallest holds {min(used):.2%} of the hands "
            f"and the largest {max(used):.2%}; chance to win from {min(equity):.0%} to {max(equity):.0%}"
        )


if __name__ == "__main__":
    main()
