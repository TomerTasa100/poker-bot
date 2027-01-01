"""Train a Kuhn Poker bot by self-play and measure how good it is.

    python3 train.py
    python3 train.py --bet 0.5
"""

import argparse
import time

from cfr import CFRTrainer
from evaluate import expected_value, exploitability
from kuhn import CARD_NAMES, KuhnPoker

SITUATIONS = [
    ("First player, opening", "", "bet"),
    ("First player, checked and now facing a bet", "pb", "call"),
    ("Second player, after a check", "p", "bet"),
    ("Second player, facing a bet", "b", "call"),
]


def run_training(game, iterations):
    """Train on any game, printing the progress. Returns the learned strategy."""
    trainer = CFRTrainer(game)
    print(f"{'iterations':>10}  {'first player value':>18}  {'exploitability':>14}")
    done, checkpoint, seconds = 0, 1, 0.0
    while done < iterations:
        target = min(checkpoint, iterations)
        start = time.perf_counter()
        trainer.train(target - done)
        seconds += time.perf_counter() - start
        done, checkpoint = target, checkpoint * 10
        profile = trainer.average_strategy()
        value = float(expected_value(game, profile))
        print(f"{done:>10,}  {value:>18.5f}  {float(exploitability(game, profile)):>14.5f}", flush=True)
    print(f"\nTraining time: {seconds:.1f} seconds")
    return profile


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--iterations", type=int, default=100_000)
    parser.add_argument("--bet", type=float, default=1.0, help="bet size in chips (each ante is 1)")
    args = parser.parse_args()
    if args.iterations < 1 or args.bet <= 0:
        parser.error("--iterations must be at least 1 and --bet must be positive")

    profile = run_training(KuhnPoker(bet=args.bet), args.iterations)
    if args.bet == 1:
        print(f"Known value for the first player: -1/18 = {-1 / 18:.5f}")

    print("\nHow often the bot puts chips in:")
    for title, history, verb in SITUATIONS:
        odds = "   ".join(f"{card} {profile[card + history][1]:6.1%}" for card in CARD_NAMES)
        print(f"  {title:<43} {verb:<5} {odds}")


if __name__ == "__main__":
    main()
