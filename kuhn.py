"""Kuhn Poker: the smallest game that still has bluffing.

Three cards (J < Q < K), two players, one card each. Both ante 1 chip, then
there is a single betting round where the bet size is fixed.

A history is a string of the moves so far:
    p = pass  (check, or fold when facing a bet)
    b = bet   (bet, or call when facing a bet)
"""

from itertools import permutations

CARD_NAMES = "JQK"
ACTIONS = "pb"
TERMINAL = {"pp", "bp", "bb", "pbp", "pbb"}


class KuhnPoker:
    def __init__(self, bet=1):
        self.bet = bet

    def deals(self):
        """All 6 equally likely deals, as (first player's card, second player's card)."""
        return list(permutations(range(3), 2))

    def actions(self, history):
        """The legal moves, which are always the same two in Kuhn."""
        return ACTIONS

    def is_terminal(self, history):
        return history in TERMINAL

    def player_to_act(self, history):
        return len(history) % 2

    def info_set(self, deal, history):
        """What the player to act knows: their own card and the betting, nothing else."""
        return CARD_NAMES[deal[self.player_to_act(history)]] + history

    def payoff(self, deal, history):
        """Chips won by the first player (the second player wins the negative of it)."""
        if history == "bp":  # second player folded
            return 1
        if history == "pbp":  # first player folded
            return -1
        stake = 1 if history == "pp" else 1 + self.bet
        return stake if deal[0] > deal[1] else -stake
