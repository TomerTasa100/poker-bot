"""How much does the bot lose when its opponent bets sizes that are not on its menu?

    .venv/bin/python measure_translation.py --hands 200000 --processes 4

The table bot (`table/bot.py`) plays matches in the real rules engine. Every deal is
played twice with the seats swapped, so neither side wins by being dealt better cards.
Results are big blinds per 100 hands that the bot wins (negative: that it loses), with
the range that holds the true number 19 times out of 20.

The first opponents are the bot's own strategy with every bet resized: the same choices,
but each bet or raise adds a different part of the pot than the menu says (all-in stays
all-in). At 1.0 it is the bot itself, so it must come out at zero. The others are simple
players built to find a weak spot in the translation: some bet one odd size at every
chance and never fold, and the "honest" ones bet one odd size with strong hands only.

Both players start every hand with 200 chips, the deepest stack the bot trained for.

Writes data/translation.json. Needs data/buckets.bin and the strategies of data/depths.
"""

import argparse
import json
import multiprocessing
import os
import random
import time

import holdem

from table.bot import TableBot, Trained
from table.stacks import engine_total, raise_range, shown

DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
LOG = os.path.join(DATA, "translation.json")
BIG_BLIND = 2
STACK = 200


class ResizedBot(TableBot):
    """The bot's own strategy, but every bet it makes is `factor` times the size it learned.

    A factor of 0 makes every bet the smallest one allowed.
    """

    def __init__(self, trained, seed, factor):
        super().__init__(trained, seed)
        self.factor = factor

    def resize(self, size):
        return size * self.factor


class SizeBettor:
    """Bets or raises by `size` times the pot at every chance, and calls when it cannot.

    A size of 0 is the smallest bet or raise allowed. It never folds and never looks at
    its cards.
    """

    def __init__(self, size):
        self.size = size

    def start_hand(self, seat, stacks):
        pass

    def saw(self, hand, action, amount=0):
        pass

    def act(self, hand):
        to_call, limits = hand.legal_actions()[1], raise_range(hand)
        if limits is None:
            return "call", 0, None
        price = hand.bets[hand.player_to_act] + to_call
        total = price + int(self.size * (hand.pot + to_call) + 0.5)
        return "raise", min(max(total, limits[0]), limits[1]), None


class HonestBettor(SizeBettor):
    """Bets strong hands by `size` times the pot, calls when the price is right, never bluffs.

    The same rule as the "honest" player of the engine's matches, with one odd bet size.
    """

    def __init__(self, size, trained):
        super().__init__(size)
        self.trained = trained

    def start_hand(self, seat, stacks):
        self.seat = seat

    def act(self, hand):
        fold, to_call, limits = hand.legal_actions()[0], hand.legal_actions()[1], raise_range(hand)
        street = ["preflop", "flop", "turn", "river"].index(hand.street)
        bucket = self.trained.game.bucket(hand.hole_cards(self.seat), hand.board)
        strength = self.trained.equity[street][bucket]
        strong = 0.65 if to_call == 0 else 0.72
        if limits is not None and strength >= strong:
            return super().act(hand)
        if not fold or strength >= to_call / (shown(hand)[2] + to_call) + 0.08:
            return "call", 0, None
        return "fold", 0, None


# name: (what it does, how to make it from a Trained and a seed)
OPPONENTS = {
    "resize 0.5": ("its own bets at 0.5 times the size", lambda t, s: ResizedBot(t, s, 0.5)),
    "resize 0.75": ("its own bets at 0.75 times the size", lambda t, s: ResizedBot(t, s, 0.75)),
    "resize 1.0": ("the bot itself, the baseline", lambda t, s: ResizedBot(t, s, 1.0)),
    "resize 1.25": ("its own bets at 1.25 times the size", lambda t, s: ResizedBot(t, s, 1.25)),
    "resize 1.5": ("its own bets at 1.5 times the size", lambda t, s: ResizedBot(t, s, 1.5)),
    "resize min": ("its own bets, each the smallest allowed", lambda t, s: ResizedBot(t, s, 0)),
    "min-raiser": ("the smallest bet or raise at every chance", lambda t, s: SizeBettor(0)),
    "tenth pot": ("a tenth of the pot at every chance", lambda t, s: SizeBettor(0.1)),
    "half pot": ("half the pot at every chance", lambda t, s: SizeBettor(0.5)),
    "pot and a half": ("one and a half pots at every chance", lambda t, s: SizeBettor(1.5)),
    "three pots": ("three pots at every chance", lambda t, s: SizeBettor(3)),
    "honest half": ("strong hands bet half the pot, no bluffs", lambda t, s: HonestBettor(0.5, t)),
    "honest 1.5": ("strong hands bet 1.5 pots, no bluffs", lambda t, s: HonestBettor(1.5, t)),
    "honest 3": ("strong hands bet three pots, no bluffs", lambda t, s: HonestBettor(3, t)),
}


class Watched:
    """Passes everything to a bot, and counts its decisions and those off the tree."""

    def __init__(self, bot):
        self.bot = bot
        self.decisions = self.off_tree = 0

    def start_hand(self, seat, stacks):
        self.bot.start_hand(seat, stacks)

    def saw(self, hand, action, amount=0):
        self.bot.saw(hand, action, amount)

    def act(self, hand):
        action, amount, reason = self.bot.act(hand)
        self.decisions += 1
        self.off_tree += reason["note"] == "off_tree"
        return action, amount, reason


def play_hand(players, deck, stacks=(STACK, STACK)):
    """Chips each seat wins in one real hand. Seat 0 is the big blind, seat 1 the button."""
    hand = holdem.Hand(list(stacks), deck)
    for seat, player in enumerate(players):
        player.start_hand(seat, list(stacks))
    while not hand.is_over:
        seat = hand.player_to_act
        action, amount, _ = players[seat].act(hand)
        players[1 - seat].saw(hand, action, amount)
        if action == "fold":
            hand.fold()
        elif action == "call":
            hand.call()
        else:
            hand.raise_to(engine_total(hand, amount))
    return hand.payoffs()


def play_deals(bot, opponent, pairs, rng, stacks=(STACK, STACK)):
    """(sum, sum of squares) of the chips `bot` wins per deal, each deal played from both seats.

    `stacks` are the chips of `bot` and of `opponent`, whichever seat they sit in.
    """
    total = squares = 0.0
    mine, theirs = stacks
    for _ in range(pairs):
        deck = rng.sample(holdem.DECK, 9)
        here = play_hand([bot, opponent], deck, (mine, theirs))[0]
        there = play_hand([opponent, bot], deck, (theirs, mine))[1]
        won = (here + there) / 2
        total += won
        squares += won * won
    return total, squares


TRAINED = None


def load(buckets, strategies):
    global TRAINED
    TRAINED = Trained(buckets, strategies)


def work(task):
    """One process's share of one match: (name, sum, sum of squares, decisions, off the tree)."""
    name, pairs, seed = task
    rng = random.Random(seed)
    bot = Watched(TRAINED.new_bot(rng.random()))
    opponent = OPPONENTS[name][1](TRAINED, rng.random())
    total, squares = play_deals(bot, opponent, pairs, rng)
    return name, total, squares, bot.decisions, bot.off_tree


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--hands", type=int, default=200_000, help="hands against each opponent")
    parser.add_argument("--processes", type=int, default=4)
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--buckets", default=os.path.join(DATA, "buckets.bin"))
    parser.add_argument("--strategies", default=os.path.join(DATA, "depths"))
    args = parser.parse_args()
    for path in (args.buckets, args.strategies):
        if not os.path.exists(path):
            parser.error(f"{path} is missing")

    # Every process plays its share of every match with its own seed.
    pairs = max(1, args.hands // 2 // args.processes)
    tasks = [
        (name, pairs, args.seed * 1_000_003 + 1000 * number + part)
        for number, name in enumerate(OPPONENTS)
        for part in range(args.processes)
    ]
    print(f"{pairs * 2 * args.processes:,} hands against each of {len(OPPONENTS)} opponents "
          f"on {args.processes} processes\n")
    start = time.time()
    files = (args.buckets, args.strategies)
    with multiprocessing.Pool(args.processes, initializer=load, initargs=files) as pool:
        parts = pool.map(work, tasks, chunksize=1)
    seconds = time.time() - start

    per_100 = 100 / BIG_BLIND
    results = {}
    for name, (what, _) in OPPONENTS.items():
        mine = [part for part in parts if part[0] == name]
        count = pairs * len(mine)
        mean = sum(part[1] for part in mine) / count
        variance = sum(part[2] for part in mine) / count - mean * mean
        error = (variance / count) ** 0.5
        decisions = sum(part[3] for part in mine)
        off_tree = sum(part[4] for part in mine)
        results[name] = {
            "what": what,
            "bb_per_100": round(mean * per_100, 1),
            "range": round(1.96 * error * per_100, 1),
            "off_tree": round(off_tree / decisions, 4),
        }
        result = results[name]
        print(f"{name:15} {what:43} {result['bb_per_100']:+8.1f} ±{result['range']:<5}"
              f"  off the tree {100 * result['off_tree']:4.1f}% of decisions")

    hands = 2 * pairs * args.processes * len(OPPONENTS)
    print(f"\n{hands:,} hands in {seconds:.0f} seconds, {hands / seconds:,.0f} a second")
    log = {
        "hands_per_opponent": 2 * pairs * args.processes,
        "processes": args.processes,
        "seed": args.seed,
        "seconds": round(seconds, 1),
        "strategy": Trained(args.buckets, args.strategies).version,
        "opponents": results,
    }
    with open(LOG, "w") as file:
        json.dump(log, file, indent=1)
    print(f"Saved the numbers in {LOG}")


if __name__ == "__main__":
    main()
