"""Train a Leduc Poker bot by self-play and measure how good it is.

    python3 train_leduc.py
    python3 train_leduc.py --iterations 100000
"""

import argparse

from evaluate import best_response_value, expected_value
from leduc import CARD_NAMES, LeducPoker
from train import run_training

FIRST_ROUND = [
    ("First player, opening", ""),
    ("Second player, after a check", "c"),
    ("Second player, facing a bet", "r"),
]
SECOND_ROUND = [
    ("First player bet and was called, opening again", "rc"),
    ("Both checked the first round, opening again", "cc"),
]


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--iterations", type=int, default=10_000)
    args = parser.parse_args()
    if args.iterations < 1:
        parser.error("--iterations must be at least 1")

    game = LeducPoker()
    bot = run_training(game, args.iterations)
    print(f"Information sets: {len(bot)}")
    # Neither seat can be pushed below these, so the true value lies in between.
    low = -float(best_response_value(game, bot, 1))
    high = float(best_response_value(game, bot, 0))
    print(f"The exact first player value is between {low:.5f} and {high:.5f}")

    print("\nChips per hand the bot wins, averaged over both seats:")
    for name, opponent in [("random player", random_player(game, bot)), ("player who always calls", always_calls(game, bot))]:
        print(f"  against a {name:<24} {float(average_win(game, bot, opponent)):.3f}")

    print("\nFirst round:")
    for title, history in FIRST_ROUND:
        print(f"  {title}")
        for card in CARD_NAMES:
            print(f"    {card}              {describe(game, bot, card, history)}")
    print("\nSecond round:")
    for title, history in SECOND_ROUND:
        print(f"  {title}")
        for shared in CARD_NAMES:
            for card in CARD_NAMES:
                print(f"    {card}, shared {shared}    {describe(game, bot, card + shared, history)}")


def describe(game, bot, cards, history):
    facing_bet = "f" in game.actions(history)
    names = {"f": "fold", "c": "call" if facing_bet else "check", "r": "raise" if facing_bet else "bet"}
    key = cards + ":" + history + ("/" if len(cards) == 2 else "")
    return "   ".join(f"{names[a]} {p:6.1%}" for a, p in zip(game.actions(history), bot[key]))


def random_player(game, bot):
    return {key: [1 / len(odds)] * len(odds) for key, odds in bot.items()}


def always_calls(game, bot):
    """Never folds and never bets: checks when possible, otherwise calls."""
    return {key: [int(a == "c") for a in game.actions(_history(key))] for key in bot}


def average_win(game, bot, opponent):
    """Chips per hand for the bot, playing half the hands in each seat."""

    def seated(first, second):
        return {key: (first, second)[game.player_to_act(_history(key))][key] for key in bot}

    as_first = expected_value(game, seated(bot, opponent))
    as_second = -expected_value(game, seated(opponent, bot))
    return (as_first + as_second) / 2


def _history(key):
    return key.split(":")[1].replace("/", "")


if __name__ == "__main__":
    main()
