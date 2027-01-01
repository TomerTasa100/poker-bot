"""Tests of Kuhn for several players, and of the trainer and the evaluator on it."""

import random
import unittest
from itertools import product

from evaluate import best_response_value, deviation_gains, expected_value
from kuhn import KuhnPoker
from kuhn_table import KuhnTable

try:
    import holdem
except ImportError:
    holdem = None


def histories(game, history=""):
    yield history
    if not game.is_terminal(history):
        for action in game.actions(history):
            yield from histories(game, history + action)


def random_profile(game, seed):
    rng, profile = random.Random(seed), {}
    for history in histories(game):
        if not game.is_terminal(history):
            for card in game.names:
                bet = rng.random()
                profile[card + history] = [1 - bet, bet]
    return profile


class Rules(unittest.TestCase):
    def test_two_players_play_the_kuhn_of_step_1(self):
        table, kuhn = KuhnTable(2), KuhnPoker()
        for history in histories(table):
            self.assertEqual(table.is_terminal(history), kuhn.is_terminal(history))
            if table.is_terminal(history):
                for deal in table.deals():
                    won = kuhn.payoff(deal, history)
                    self.assertEqual(table.payoffs(deal, history), [won, -won])

    def test_hands_of_three_players(self):
        game, deal = KuhnTable(3), (3, 0, 2)  # ace, jack, king
        for history, won in {
            "ppp": [2, -1, -1],
            "bpp": [2, -1, -1],
            "bbb": [4, -2, -2],
            "bpb": [3, -1, -2],
            "ppbpp": [-1, -1, 2],
            "ppbbp": [3, -1, -2],
            "pbbp": [-1, -2, 3],
        }.items():
            self.assertTrue(game.is_terminal(history))
            self.assertEqual(game.payoffs(deal, history), won, history)

    def test_sizes_and_that_chips_are_never_made_or_lost(self):
        for players, ends in ((2, 5), (3, 13), (4, 33)):
            game = KuhnTable(players)
            finished = [history for history in histories(game) if game.is_terminal(history)]
            self.assertEqual(len(finished), ends)
            for deal in game.deals():
                for history in finished:
                    self.assertEqual(sum(game.payoffs(deal, history)), 0)


class Evaluator(unittest.TestCase):
    def test_best_response_matches_trying_every_plan(self):
        """A player's cards do not affect one another, so each card's best plan is found alone."""
        game = KuhnTable(3)
        for seed in range(3):
            profile = random_profile(game, seed)
            for player in range(3):
                spots = [h for h in histories(game) if not game.is_terminal(h) and game.player_to_act(h) == player]
                best = dict(profile)
                for card in game.names:
                    plans = [
                        {card + spot: [1 - move, move] for spot, move in zip(spots, plan)}
                        for plan in product((0, 1), repeat=len(spots))
                    ]
                    best.update(max(plans, key=lambda plan: expected_value(game, {**profile, **plan}, player)))
                self.assertAlmostEqual(
                    best_response_value(game, profile, player), expected_value(game, best, player), places=12
                )


@unittest.skipUnless(hasattr(holdem, "solve_kuhn"), "the holdem module is not built: run ./setup.sh")
class Trainer(unittest.TestCase):
    def test_two_players_reach_the_known_value(self):
        game = KuhnTable(2)
        profile = holdem.solve_kuhn(2, 3_000_000, seed=1)
        self.assertAlmostEqual(expected_value(game, profile), -1 / 18, delta=0.002)
        self.assertLess(max(deviation_gains(game, profile)), 0.005)

    def test_with_three_players_nobody_gains_much_by_changing(self):
        game = KuhnTable(3)
        profile = holdem.solve_kuhn(3, 3_000_000, seed=1)
        self.assertEqual(len(profile), 48)
        self.assertLess(max(deviation_gains(game, profile)), 0.005)
        self.assertGreater(max(deviation_gains(game, random_profile(game, 1))), 0.1)


if __name__ == "__main__":
    unittest.main()
