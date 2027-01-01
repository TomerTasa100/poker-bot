"""Look at what the trained hold'em bot does before the flop.

    .venv/bin/python show_bot.py                 the button's first decision
    .venv/bin/python show_bot.py --after 2       the big blind, after action 2 (a raise to 4)
    .venv/bin/python show_bot.py --stack 20      the strategy for stacks of 20 chips
    .venv/bin/python show_bot.py --bot data/bot-001.bin

Each cell is one kind of starting hand: pairs on the diagonal, suited hands above it,
unsuited hands below it. The number is how often, out of 100, the bot takes the action.
"""

import argparse
import os

import holdem

DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
RANKS = "AKQJT98765432"


def hand_name(row, column):
    """Row and column count down from the ace. The higher rank is written first."""
    if row == column:
        return RANKS[row] * 2
    return RANKS[row] + RANKS[column] + "s" if row < column else RANKS[column] + RANKS[row] + "o"


def bucket(row, column):
    """The engine numbers ranks up from the deuce, and keeps suited hands at high * 13 + low."""
    return (12 - row) * 13 + (12 - column)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--stack", type=int, default=200, help="chips each player starts the hand with")
    parser.add_argument("--bot", help="a strategy file trained for that stack (default: the one in data/depths)")
    parser.add_argument("--after", type=int, nargs="*", default=[], help="action numbers already played")
    args = parser.parse_args()
    args.bot = args.bot or os.path.join(DATA, "depths", f"bot-{args.stack:03}.bin")

    game = holdem.Game(os.path.join(DATA, "buckets.bin"), args.stack)
    decision = game.decision(args.after)
    strategy = game.strategy(args.bot, args.after)
    seat = "button" if decision["player"] == 1 else "big blind"
    print(f"The {seat} decides on the {decision['street']}: pot {decision['pot']}, {decision['to_call']} to call")

    share = game.share(0)
    for number, action in enumerate(decision["actions"]):
        overall = sum(share[b] * strategy[b][number] for b in range(169))
        print(f"\nAction {number}: {action}, {overall:.0%} of all hands")
        print("     " + "".join(f"{rank:>4}" for rank in RANKS))
        for row in range(13):
            cells = "".join(f"{round(100 * strategy[bucket(row, column)][number]):>4}" for column in range(13))
            print(f"  {RANKS[row]}  {cells}")


if __name__ == "__main__":
    main()
