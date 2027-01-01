"""Play the same random hands in our engine and in PokerKit, and compare every step.

PokerKit is an independent, well-tested poker library. Before every decision both must
agree on whose turn it is, the legal actions and their sizes, the chips and the board.
When the hand ends they must agree on what everyone won or lost.

    .venv/bin/python compare_pokerkit.py                  # 100,000 hands
    .venv/bin/python compare_pokerkit.py --hands 2000
    .venv/bin/python compare_pokerkit.py --antes          # with an ante in every hand
"""

import argparse
import random
import time
import warnings
from collections import Counter
from concurrent.futures import ProcessPoolExecutor

import holdem
from pokerkit import Automation, NoLimitTexasHoldem

SMALL_BLIND, BIG_BLIND = 1, 2
STREETS = ("preflop", "flop", "turn", "river")
AUTOMATIONS = (
    Automation.ANTE_POSTING,
    Automation.BET_COLLECTION,
    Automation.BLIND_OR_STRADDLE_POSTING,
    Automation.HOLE_CARDS_SHOWING_OR_MUCKING,
    Automation.HAND_KILLING,
    Automation.CHIPS_PUSHING,
    Automation.CHIPS_PULLING,
)


class Mismatch(Exception):
    pass


def compare_hand(seed, antes=False):
    """Play one random hand in both. Returns what happened in it, for the summary."""
    rng = random.Random(seed)
    players = rng.randint(2, 9)
    # Half the hands use the project's fixed stacks. Side pots, short blinds and short
    # all-ins need uneven ones.
    if seed % 2:
        stacks = [200] * players
    else:
        stacks = [rng.randint(1, rng.choice((5, 60, 400))) for _ in range(players)]
    deck = rng.sample(holdem.DECK, 2 * players + 5)

    # Either every player posts an ante, or the big blind posts one for the table. PokerKit
    # calls the first kind trimmed: a short stack can win only its own ante from each.
    each = rng.randint(1, 3) if antes and rng.random() < 0.5 else 0
    for_table = rng.randint(1, 4) if antes and not each else 0
    posted = [each] * players
    if for_table:
        posted[1] = for_table  # the big blind: with two players PokerKit turns the seats around

    ours = holdem.Hand(stacks, deck, SMALL_BLIND, BIG_BLIND, each, for_table)
    if not ours.is_over and not any(ours.bets):
        # The ante took the last chips of both blinds. Ours still asks the others for a full
        # big blind, as tournament rules do. PokerKit lets them check, so the two cannot be
        # compared.
        return Counter({"hands": 1, "no chips left for the blinds": 1})
    theirs = NoLimitTexasHoldem.create_state(
        AUTOMATIONS, not for_table, posted, (SMALL_BLIND, BIG_BLIND), BIG_BLIND, stacks, players,
        full_blind_or_straddle_status=True,  # a short big blind still costs a full call
    )
    seen = Counter(hands=1)
    log = [f"seed {seed}, stacks {stacks}, antes {posted}, deck {' '.join(deck)}"]

    def check(name, our_value, their_value):
        if our_value != their_value:
            log.append(f"{name}: ours {our_value}, PokerKit {their_value}")
            raise Mismatch("\n".join(log))

    while True:
        advance(theirs, deck, players, ours, seen)
        check("hand is over", ours.is_over, not theirs.status)
        if ours.is_over:
            break

        seat = ours.player_to_act
        may_fold, call, raise_limits = ours.legal_actions()
        smallest = theirs.min_completion_betting_or_raising_to_amount
        largest = theirs.max_completion_betting_or_raising_to_amount
        check("player to act", seat, theirs.actor_index)
        check("street", ours.street, STREETS[theirs.street_index])
        check("board", ours.board, [repr(card) for cards in theirs.board_cards for card in cards])
        check("stacks", ours.stacks, list(theirs.stacks))
        check("bets", ours.bets, list(theirs.bets))
        check("pot", ours.pot, theirs.total_pot_amount)
        check("may fold", may_fold, theirs.can_fold())
        check("chips to call", call, theirs.checking_or_calling_amount)
        check("raise limits", raise_limits, None if smallest is None else (smallest, largest))
        seen["decisions"] += 1
        if call and not raise_limits and call < ours.stacks[seat]:
            seen["decisions where raising is closed"] += 1

        choice = rng.random()
        if may_fold and choice < 0.15:
            log.append(f"seat {seat} folds")
            ours.fold()
            theirs.fold()
        elif raise_limits and choice > 0.65:
            low, high = raise_limits
            total = rng.choice((low, high, rng.randint(low, high), rng.randint(low, min(high, 3 * low))))
            log.append(f"seat {seat} raises to {total}")
            ours.raise_to(total)
            theirs.complete_bet_or_raise_to(total)
        else:
            log.append(f"seat {seat} calls {call}")
            ours.call()
            theirs.check_or_call()

    payoffs = ours.payoffs()
    check("payoffs", payoffs, list(theirs.payoffs))
    check("sum of payoffs", sum(payoffs), 0)

    left = [seat for seat in range(players) if not ours.has_folded(seat)]
    if len(left) > 1:
        seen["showdowns"] += 1
        seen["showdowns with side pots"] += len(ours.pots()) > 1
        for amount, seats in ours.pots():
            best = max(strength(ours, seat) for seat in seats)
            if sum(strength(ours, seat) == best for seat in seats) > 1:
                seen["split pots"] += 1
    return seen


def strength(hand, seat):
    return holdem.rank_hand(hand.hole_cards(seat) + hand.board)[0]


def advance(state, deck, players, ours, seen):
    """Deal PokerKit the cards it waits for, until a player has a real decision."""
    while state.status:
        if state.can_burn_card():
            state.burn_card("??")
        elif state.can_deal_hole():
            seat = state.hole_dealee_index
            state.deal_hole("".join(deck[2 * seat:2 * seat + 2]))
        elif state.can_deal_board():
            dealt = sum(map(len, state.board_cards))
            count = state.board_dealing_count
            state.deal_board("".join(deck[2 * players + dealt:][:count]))
        elif is_forced_check(state) and ours.player_to_act != state.actor_index:
            # PokerKit asks for a check even when everyone else is all-in. Ours skips it.
            state.check_or_call()
            seen["forced checks skipped"] += 1
        else:
            return


def is_forced_check(state):
    seat = state.actor_index
    return (
        seat is not None
        and state.bets[seat] >= max(state.bets)
        and state.min_completion_betting_or_raising_to_amount is None
    )


def compare_many(seeds, antes=False):
    # PokerKit only warns about folding when a check is free. As an error, can_fold()
    # reports it as not allowed.
    warnings.simplefilter("error")
    seen, mismatches = Counter(), []
    for seed in seeds:
        try:
            seen += compare_hand(seed, antes)
        except Mismatch as error:
            seen["hands"] += 1
            mismatches.append(str(error))
    return seen, mismatches


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--hands", type=int, default=100_000)
    parser.add_argument("--antes", action="store_true", help="an ante in every hand")
    parser.add_argument("--workers", type=int, default=12)
    args = parser.parse_args()

    start = time.time()
    seen, mismatches = Counter(), []
    batches = [range(i, min(i + 500, args.hands)) for i in range(0, args.hands, 500)]
    with ProcessPoolExecutor(args.workers) as pool:
        for batch_seen, batch_mismatches in pool.map(compare_many, batches, [args.antes] * len(batches)):
            seen += batch_seen
            mismatches += batch_mismatches

    for name, count in seen.items():
        print(f"{name:36} {count:>10,}")
    print(f"{'hands that differ':36} {len(mismatches):>10,}")
    print(f"took {time.time() - start:.0f} seconds")
    for mismatch in mismatches[:3]:
        print("\n" + mismatch)
    raise SystemExit(bool(mismatches))


if __name__ == "__main__":
    main()
