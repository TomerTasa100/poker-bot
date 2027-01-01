"""Kuhn Poker for two to four players.

One card each, from a deck with one card more than the players. Everyone antes 1 chip.
Each player in turn may check or bet 1. After a bet, each of the others in turn calls or
folds, and the hand is over. There is no raising.

A history is a string of the moves so far, as in `kuhn.py`:
    p = pass  (check, or fold when facing a bet)
    b = bet   (bet, or call when facing a bet)
"""

from itertools import permutations

CARD_NAMES = {2: "JQK", 3: "JQKA", 4: "TJQKA"}


class KuhnTable:
    def __init__(self, players=3):
        self.players = players
        self.names = CARD_NAMES[players]

    def deals(self):
        """All equally likely deals, as one card for each player."""
        return list(permutations(range(self.players + 1), self.players))

    def actions(self, history):
        return "pb"

    def is_terminal(self, history):
        if "b" not in history:
            return len(history) == self.players
        return len(history) == history.index("b") + self.players

    def player_to_act(self, history):
        return len(history) % self.players

    def info_set(self, deal, history):
        return self.names[deal[self.player_to_act(history)]] + history

    def payoffs(self, deal, history):
        """Chips won by each player."""
        # Those who put in a chip after the ante fight for the pot, or everyone if nobody did.
        bettors = {i % self.players for i, move in enumerate(history) if move == "b"}
        winner = max(bettors or range(self.players), key=lambda player: deal[player])
        paid = [2 if player in bettors else 1 for player in range(self.players)]
        return [sum(paid) - chips if player == winner else -chips for player, chips in enumerate(paid)]
