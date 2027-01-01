"""Deal one hold'em hand to players who act at random, and show every decision.

    .venv/bin/python show_hand.py                       # a new hand every time
    .venv/bin/python show_hand.py --players 3 --seed 7  # the same hand every time
    .venv/bin/python show_hand.py --uneven              # different stacks, for side pots
"""

import argparse
import random

import holdem


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--players", type=int, default=6, choices=range(2, 10))
    parser.add_argument("--seed", type=int, default=None)
    parser.add_argument("--uneven", action="store_true", help="stacks of 20 to 200 chips")
    args = parser.parse_args()

    seed = random.randrange(10_000) if args.seed is None else args.seed
    rng = random.Random(seed)
    stacks = [rng.randint(20, 200) if args.uneven else 200 for _ in range(args.players)]
    hand = holdem.Hand(stacks, rng.sample(holdem.DECK, len(holdem.DECK)))

    print(f"Hand {seed}. Seat {args.players - 1} is the button.")
    for seat, stack in enumerate(stacks):
        print(f"  seat {seat}: {' '.join(hand.hole_cards(seat))}, {stack} chips, posts {hand.bets[seat]}")

    street = None
    while not hand.is_over:
        if hand.street != street:
            street = hand.street
            print(f"\n{street.upper()} {' '.join(hand.board)} (pot {hand.pot})")
        play_randomly(hand, rng)

    print(f"\nEND {' '.join(hand.board)}")
    showdown = sum(not hand.has_folded(seat) for seat in range(args.players)) > 1
    for chips, seats in hand.pots():
        print(f"  pot of {chips} between seats {', '.join(map(str, seats))}")
    for seat, payoff in enumerate(hand.payoffs()):
        if hand.has_folded(seat):
            what = "folded"
        elif showdown:
            what = holdem.rank_hand(hand.hole_cards(seat) + hand.board)[1]
        else:
            what = "everyone else folded"
        print(f"  seat {seat}: {payoff:+5}  {what}")


def play_randomly(hand, rng):
    seat = hand.player_to_act
    may_fold, call, raise_limits = hand.legal_actions()
    options = [f"call {call}" if call else "check"]
    if may_fold:
        options.insert(0, "fold")
    if raise_limits:
        options.append("raise to {}-{}".format(*raise_limits))

    choice = rng.choice(options)
    if choice == "fold":
        hand.fold()
    elif choice.startswith("raise"):
        smallest, largest = raise_limits
        total = rng.randint(smallest, min(largest, smallest * 3))
        hand.raise_to(total)
        choice = f"raise to {total}"
    else:
        hand.call()
    print(f"  seat {seat}: {choice:14} options: {', '.join(options)}")


if __name__ == "__main__":
    main()
