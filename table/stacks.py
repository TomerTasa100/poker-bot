"""Two players whose stacks differ.

A hand is played for the smaller stack: with 350 chips against 50, no more than 50 can
change hands. The engine follows the rules of the game, so it lets the bigger stack bet
more than that, and gives the chips that nobody could match back when the betting closes.
The table neither offers nor shows such chips: a bet stops at what the other player can
match. These functions give that view of a two-player `holdem.Hand`, and turn a bet of
that view into the one the engine takes.
"""


def matchable(hand, seat):
    """The largest total of this betting round that the other player can match."""
    other = 1 - seat
    return hand.bets[other] + hand.stacks[other]


def shown(hand):
    """(stacks, bets, pot) without the chips that the other player cannot match."""
    stacks, bets, pot = list(hand.stacks), list(hand.bets), hand.pot
    for seat in (0, 1):
        extra = bets[seat] - matchable(hand, seat)
        if extra > 0:
            bets[seat] -= extra
            stacks[seat] += extra
            pot -= extra
    return stacks, bets, pot


def raise_range(hand):
    """(smallest, largest) total that a bet or raise of the player to act can reach, or None.

    The largest is all-in, or what the other player can match when that is less. When
    even the smallest raise of the rules is more than the other player can match, the two
    are the same amount: the one raise left, which puts the other player all-in.
    """
    limits = hand.legal_actions()[2]
    if limits is None:
        return None
    largest = min(limits[1], matchable(hand, hand.player_to_act))
    return min(limits[0], largest), largest


def engine_total(hand, total):
    """What to give `hand.raise_to` for a bet or raise to `total`, a total of `raise_range`."""
    return max(total, hand.legal_actions()[2][0])
