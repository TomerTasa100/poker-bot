"""Leduc Poker: Kuhn's bigger sibling, with a shared card and a second betting round.

Six cards (two each of J < Q < K), two players, one private card each. Both ante
1 chip. After the first betting round one shared card is turned over, and a second
betting round follows. Bets are 2 chips in the first round and 4 in the second,
with at most one bet and one raise per round. The first player opens both rounds.

At showdown a pair with the shared card wins, otherwise the higher card wins, and
two equal cards split the pot.

A history is a string of the moves so far:
    f = fold
    c = check, or call when facing a bet
    r = bet, or raise when facing a bet
"""

from functools import lru_cache
from itertools import permutations

CARD_NAMES = "JQK"
ANTE = 1
BET_SIZES = (2, 4)
MAX_RAISES = 2  # per round, counting the opening bet


class LeducPoker:
    def deals(self):
        """All 120 equally likely deals, as (first player's card, second player's
        card, shared card). Suits never matter, so only the ranks are kept and
        many of the deals repeat.
        """
        deck = [0, 0, 1, 1, 2, 2]
        return list(permutations(deck, 3))

    def actions(self, history):
        """The legal moves. Unlike Kuhn, they depend on what has happened so far."""
        raises = _split_rounds(history)[-1].count("r")
        if raises == 0:
            return "cr"
        return "fcr" if raises < MAX_RAISES else "fc"

    def is_terminal(self, history):
        if history.endswith("f"):
            return True
        rounds = _split_rounds(history)
        return len(rounds) == 2 and _is_round_over(rounds[1])

    def player_to_act(self, history):
        return len(_split_rounds(history)[-1]) % 2

    def info_set(self, deal, history):
        """What the player to act knows, for example "Q:r" in the first round or
        "QK:rc/c" in the second: own card, shared card once it is visible, betting.
        """
        rounds = _split_rounds(history)
        cards = CARD_NAMES[deal[self.player_to_act(history)]]
        if len(rounds) == 2:
            cards += CARD_NAMES[deal[2]]
        return cards + ":" + "/".join(rounds)

    def payoff(self, deal, history):
        """Chips won by the first player (the second player wins the negative of it)."""
        paid = _chips_paid(history)
        if history.endswith("f"):
            folder = (len(_split_rounds(history)[-1]) - 1) % 2
            return -paid[0] if folder == 0 else paid[1]
        first, second = (_strength(card, deal[2]) for card in deal[:2])
        if first == second:
            return 0
        return paid[0] if first > second else -paid[0]


def _strength(card, shared):
    return (card == shared, card)


def _is_round_over(moves):
    """A round ends when a player checks back or calls: any c except the first move."""
    return len(moves) >= 2 and moves[-1] == "c"


@lru_cache(maxsize=None)
def _split_rounds(history):
    """Cut the history into betting rounds: "rccr" becomes ("rc", "cr")."""
    for end in range(2, len(history) + 1):
        if _is_round_over(history[:end]):
            return history[:end], history[end:]
    return (history,)


@lru_cache(maxsize=None)
def _chips_paid(history):
    """Chips each player has put in the pot, antes included."""
    paid = [ANTE, ANTE]
    for moves, bet in zip(_split_rounds(history), BET_SIZES):
        for turn, move in enumerate(moves):
            if move == "c":
                paid[turn % 2] = max(paid)
            elif move == "r":
                paid[turn % 2] = max(paid) + bet
    return tuple(paid)
