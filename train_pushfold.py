r"""Train push/fold for a tournament table, for chips and for prize money, and compare them.

    .venv/bin/python train_pushfold.py                                # 8 players, 10 big blinds each
    .venv/bin/python train_pushfold.py --stacks 10 10 10 10           # one place from the money
    .venv/bin/python train_pushfold.py --stacks 4 12 20 8 --show 3    # also draw a seat's hands
    .venv/bin/python train_pushfold.py --stacks 15 9 22 15 40 12 --open 2.2 \
        --ask BTN K9o CO:open --ask BB 44 HJ:open CO:all-in --ask HJ A5s

--ask takes any seat, any hand, and what was done before in order (nothing, if everyone who
had a turn folded), and prints what the strategy does there.

Stacks are in big blinds, in the order small blind, big blind, and on to the button. With two
players the first is the big blind. Every player folds or goes all-in, once. With --open the
first player in may also make a small raise. The others then fold or go all-in over it, and
the opener folds or calls (see engine/src/pushfold.rs).

Prizes are parts of the prize money still to be won, from first place down. A chip is worth
what the Independent Chip Model says.

Writes data/pushfold.json, or data/pushfold-open.json with --open: what every player does
when first in, in answer to one player, and as an opener against one all-in, as the chance
of each action but folding with each kind of hand.
"""

import argparse
import json
import os
import time

import holdem

DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
SMALL_BLIND, BIG_BLIND = 5, 10  # chips, so that stacks can be given in tenths
RANKS = "23456789TJQKA"
EARLY, LATE = ["UTG", "UTG+1", "UTG+2"], ["LJ", "HJ", "CO", "BTN"]


def name_of(bucket):
    """(name, number of card combinations) of one of the 169 kinds of hand."""
    row, column = divmod(bucket, 13)
    if row == column:
        return RANKS[row] * 2, 6
    # Suited hands have the higher card in the row, the others have it in the column.
    return (RANKS[row] + RANKS[column] + "s", 4) if row > column else (RANKS[column] + RANKS[row] + "o", 12)


HANDS = [name_of(bucket) for bucket in range(169)]


def share(chances):
    """The part of all hands, in percent, that takes an action with these chances."""
    return 100 * sum(combos * chance for (_, combos), chance in zip(HANDS, chances)) / 1326


def seat_names(players):
    if players == 2:
        return ["BB", "SB"]
    others = players - 2
    return ["SB", "BB"] + EARLY[:max(0, others - 4)] + LATE[-min(others, 4):]


def draw(chances):
    """The 13 x 13 chart: pairs on the diagonal, suited hands above it."""
    chance = {name: chance for (name, _), chance in zip(HANDS, chances)}
    lines = ["     " + "   ".join(reversed(RANKS))]
    for i, first in enumerate(reversed(RANKS)):
        cells = []
        for j, second in enumerate(reversed(RANKS)):
            high, low = (first, second) if i <= j else (second, first)
            name = high + low + ("" if i == j else "s" if i < j else "o")
            cells.append(f"{100 * chance[name]:3.0f}")
        lines.append(f"  {first} " + " ".join(cells))
    return "\n".join(lines)


def new_game(args, prizes):
    stacks = [round(stack * BIG_BLIND) for stack in args.stacks]
    return holdem.PushFold(
        stacks, SMALL_BLIND, BIG_BLIND, big_blind_ante=round(args.ante * BIG_BLIND), prizes=prizes,
        open=round(args.open * BIG_BLIND) if args.open else None,
    )


def train(args, prizes):
    game = new_game(args, prizes)
    for _ in range(args.blocks):
        game.train(args.deals // args.blocks, threads=args.threads, seed=args.seed)
    return game


def question(words, names, known):
    """Reads `BTN K9o CO:open` as (the spot, the number of the hand, the words)."""
    hands = [name for name, _ in HANDS]
    if len(words) < 2 or words[0] not in names or words[1] not in hands:
        raise ValueError(f"cannot read {' '.join(words)!r}: give a seat ({', '.join(names)}) and a hand like AKs, K9o or 44")
    before = tuple((names.index(seat) if seat in names else None, action)
                   for seat, _, action in (word.partition(":") for word in words[2:]))
    spot = (names.index(words[0]), before)
    if spot not in known:
        raise ValueError(f"{' '.join(words)!r} cannot happen here: give what was done before in order, "
                         "as SEAT:open or SEAT:all-in, and only the first player in can open")
    return spot, hands.index(words[1]), " ".join(words)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--stacks", type=float, nargs="+", default=[10] * 8, help="in big blinds")
    parser.add_argument("--ante", type=float, default=1, help="the big blind's ante for the table, in big blinds")
    parser.add_argument("--open", type=float, help="allow a small raise to this many big blinds, such as 2.2")
    parser.add_argument("--prizes", type=float, nargs="+", default=[50, 30, 20])
    parser.add_argument("--deals", type=int, default=60_000_000, help="hands of training, for each of the two games")
    parser.add_argument("--check", type=int, default=20_000_000, help="hands for measuring each strategy")
    parser.add_argument("--blocks", type=int, default=40)
    parser.add_argument("--threads", type=int, default=max(1, (os.cpu_count() or 2) - 4))
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--show", type=int, nargs="*", default=[], help="seats whose all-in hands to draw")
    parser.add_argument("--ask", nargs="+", action="append", default=[], metavar=("SEAT HAND", "SEAT:ACTION"),
                        help="print what the strategy does in any situation")
    args = parser.parse_args()

    names, start = seat_names(len(args.stacks)), time.time()
    prizes = [100 * prize / sum(args.prizes) for prize in args.prizes]
    try:
        known = {(seat, tuple(before)) for seat, before, _ in new_game(args, None).strategy()}
        questions = [question(words, names, known) for words in args.ask]
    except ValueError as error:
        parser.error(str(error))
    games = {"chips": train(args, None), "prizes": train(args, prizes)}
    print(f"{2 * args.deals:,} hands in {time.time() - start:.0f} seconds")
    spots = {goal: {(seat, tuple(before)): does for seat, before, does in game.strategy()}
             for goal, game in games.items()}

    def row(label, spot, actions):
        """One line: the part of all hands for each action and goal."""
        cells = [share(spots[goal][spot][action]) if action in spots[goal][spot] else None
                 for action in actions for goal in games]
        print(f"  {label:20}" + "".join(f"{'-' if cell is None else format(cell, '.1f'):>15}" for cell in cells))

    def title(text, actions):
        heads = [f"{action} {goal}" if len(actions) > 1 else goal for action in actions for goal in games]
        print(f"\n{text}\n  {'':20}" + "".join(f"{head:>15}" for head in heads))

    every_spot = spots["chips"]
    first_in = sorted((spot for spot in every_spot if not spot[1]), key=lambda spot: (spot[0] < 2, spot[0]))
    big_blind = names.index("BB")
    actions = ["open", "all-in"] if args.open else ["all-in"]
    title("First in, in percent of all hands:", actions)
    for spot in first_in:
        row(f"{names[spot[0]]} ({args.stacks[spot[0]]:g} bb)", spot, actions)
    title("The big blind calls one all-in:", ["all-in"])
    for seat, _ in first_in:
        if (big_blind, ((seat, "all-in"),)) in every_spot:
            row(f"from {names[seat]}", (big_blind, ((seat, "all-in"),)), ["all-in"])
    openers = [seat for seat, _ in first_in if "open" in every_spot[seat, ()]]
    for goal in games if openers else ():
        print(f"\nOver a small raise, playing for {goal}. Going all-in, in percent of all hands, and in"
              f"\nbrackets how often the opener then calls, in percent of the hands it opens:")
        print(f"  {'Opener':8}" + "".join(f"{names[seat]:>12}" for seat, _ in first_in[1:] + [(big_blind, ())]))
        for opener in openers:
            opens, cells = spots[goal][opener, ()]["open"], []
            for seat, _ in first_in[1:] + [(big_blind, ())]:
                spot, answer = (seat, ((opener, "open"),)), (opener, ((opener, "open"), (seat, "all-in")))
                if spot not in every_spot:
                    cells.append("-")
                    continue
                cell = f"{share(spots[goal][spot]['all-in']):.1f}"
                if answer in every_spot and share(opens) > 0:
                    calls = [x * y for x, y in zip(opens, spots[goal][answer]["all-in"])]
                    cell += f" ({100 * share(calls) / share(opens):.0f})"
                cells.append(cell)
            print(f"  {names[opener]:8}" + "".join(f"{cell:>12}" for cell in cells))
    for spot, hand, words in questions:
        print(f"\n{words}")
        for goal in games:
            does = spots[goal][spot]
            print(f"  for {goal:7}" + "".join(f"   {action} {100 * does[action][hand]:.0f}%"
                                              for action in ("fold", "open", "all-in") if action in does))
    for seat in args.show:
        for goal in games:
            print(f"\n{names[seat]} all-in first, playing for {goal}, in percent:\n{draw(spots[goal][seat, ()]['all-in'])}")

    # How good is each, and what does it cost in prize money to play for chips?
    hands = args.check
    gains = {
        "chips, in big blinds": [[g / BIG_BLIND for g in gain] for gain in games["chips"].gains(hands, args.threads)],
        "prizes, in percent of the prize money": games["prizes"].gains(hands, args.threads),
        "playing for chips when the prizes count": games["prizes"].gains(hands, args.threads, playing=games["chips"]),
    }
    print("\nThe most that one player could gain per hand by changing alone, between two estimates:")
    for what, gain in gains.items():
        low, high = max(gain, key=lambda pair: pair[1])
        print(f"  {what:42} {low:.4f} to {high:.4f}")

    log = {
        "stacks": args.stacks, "ante": args.ante, "open": args.open, "prizes": prizes, "deals": args.deals, "seats": names,
        "hands": [name for name, _ in HANDS],
        "gains": gains,
        "spots": [
            {"seat": names[seat], "after": [[names[other], action] for other, action in before],
             **{goal: {action: [round(chance, 3) for chance in chances]
                       for action, chances in spots[goal][seat, before].items() if action != "fold"} for goal in games}}
            for seat, before in sorted(every_spot)
            if len(before) < 2 or len(before) == 2 and before[0] == (seat, "open")
        ],
    }
    path = os.path.join(DATA, "pushfold-open.json" if args.open else "pushfold.json")
    with open(path, "w") as file:
        json.dump(log, file)
    print(f"\nSaved in {path}. {time.time() - start:.0f} seconds in all.")


if __name__ == "__main__":
    main()
