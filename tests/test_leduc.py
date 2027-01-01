"""Run from the project folder with: python3 -m unittest discover tests"""

import random
import sys
import unittest
from fractions import Fraction as F
from itertools import product
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from cfr import CFRTrainer
from evaluate import best_response_value, expected_value, exploitability
from kuhn import KuhnPoker
from leduc import LeducPoker

J, Q, K = 0, 1, 2


def all_info_sets(game):
    """{info set: (player to act, legal actions)}, found by walking the whole game."""
    found = {}

    def visit(deal, history):
        if game.is_terminal(history):
            return
        actions = game.actions(history)
        found[game.info_set(deal, history)] = (game.player_to_act(history), actions)
        for action in actions:
            visit(deal, history + action)

    for deal in set(game.deals()):
        visit(deal, "")
    return found


def random_profile(game, rng):
    profile = {}
    for key, (_, actions) in all_info_sets(game).items():
        weights = [rng.randint(0, 5) for _ in actions]
        weights[0] += 1
        profile[key] = [F(w, sum(weights)) for w in weights]
    return profile


class GameRules(unittest.TestCase):
    def setUp(self):
        self.game = LeducPoker()

    def test_deals(self):
        self.assertEqual(len(self.game.deals()), 120)
        self.assertNotIn((J, J, J), self.game.deals())

    def test_legal_actions_allow_one_bet_and_one_raise_per_round(self):
        for history, actions in {"": "cr", "c": "cr", "r": "fcr", "rr": "fc", "crr": "fc",
                                 "cc": "cr", "rrc": "cr", "rcr": "fcr", "rcrr": "fc"}.items():
            with self.subTest(history=history):
                self.assertEqual(self.game.actions(history), actions)

    def test_first_player_opens_both_rounds(self):
        for history, player in {"": 0, "c": 1, "cc": 0, "rc": 0, "crc": 0, "crcc": 1}.items():
            with self.subTest(history=history):
                self.assertEqual(self.game.player_to_act(history), player)

    def test_payoffs(self):
        for deal, history, chips in [
            ((K, Q, J), "cccc", 1),        # antes only, higher card wins
            ((K, Q, Q), "cccc", -1),       # a pair beats the higher card
            ((J, K, J), "rcrc", 7),        # 1 + 2 + 4
            ((J, K, Q), "rrcrrc", -13),    # everything in: 1 + 4 + 8
            ((K, K, J), "rrcrrc", 0),      # equal cards split
            ((J, K, Q), "rf", 1),          # second player folds, loses the ante
            ((K, J, Q), "rrf", -3),        # first player bet 2, then folded
            ((K, J, Q), "rcrf", 3),        # second player called once, then folded
            ((K, J, K), "crccrf", -3),     # a winning hand still loses if folded
        ]:
            with self.subTest(deal=deal, history=history):
                self.assertTrue(self.game.is_terminal(history))
                self.assertEqual(self.game.payoff(deal, history), chips)

    def test_shared_card_is_hidden_until_the_second_round(self):
        self.assertEqual(self.game.info_set((Q, J, J), "r"), self.game.info_set((Q, J, K), "r"))
        self.assertNotEqual(self.game.info_set((Q, J, J), "rc"), self.game.info_set((Q, J, K), "rc"))

    def test_opponents_card_is_never_visible(self):
        self.assertEqual(self.game.info_set((Q, J, J), "rc"), self.game.info_set((Q, K, J), "rc"))

    def test_number_of_information_sets(self):
        # 3 cards x 6 betting spots, plus 9 card pairs x 5 first rounds x 6 spots
        self.assertEqual(len(all_info_sets(self.game)), 3 * 6 + 9 * 5 * 6)


class BestResponse(unittest.TestCase):
    """The best response is the ruler for everything else, so check it separately."""

    def test_matches_trying_every_strategy_in_kuhn(self):
        game, rng = KuhnPoker(), random.Random(1)
        info_sets = all_info_sets(game)
        for _ in range(10):
            profile = random_profile(game, rng)
            for player, sign in ((0, 1), (1, -1)):
                own = [key for key, (owner, _) in info_sets.items() if owner == player]
                brute_force = max(
                    sign * expected_value(game, {**profile, **dict(zip(own, choice))})
                    for choice in product([(1, 0), (0, 1)], repeat=len(own))
                )
                self.assertEqual(best_response_value(game, profile, player), brute_force)

    def test_wins_exactly_the_ante_from_someone_who_folds_to_any_bet(self):
        game = LeducPoker()
        profile = {key: [1] + [0] * (len(actions) - 1) for key, (_, actions) in all_info_sets(game).items()}
        self.assertEqual(best_response_value(game, profile, 0), 1)
        self.assertEqual(best_response_value(game, profile, 1), 1)

    def test_no_single_change_improves_it_in_leduc(self):
        from evaluate import best_response

        game = LeducPoker()
        profile = random_profile(game, random.Random(2))
        for player, sign in ((0, 1), (1, -1)):
            response = best_response(game, profile, player)
            best = best_response_value(game, profile, player)
            for key, odds in response.items():
                for i in range(len(odds)):
                    changed = {**profile, **response, key: [int(i == j) for j in range(len(odds))]}
                    self.assertLessEqual(sign * expected_value(game, changed), best)


class Trainer(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.game = LeducPoker()
        trainer = CFRTrainer(cls.game)
        trainer.train(1_000)
        cls.profile = trainer.average_strategy()

    def test_learns_every_information_set(self):
        self.assertEqual(set(self.profile), set(all_info_sets(self.game)))

    def test_is_far_less_exploitable_than_random_play(self):
        uniform = {key: [1 / len(odds)] * len(odds) for key, odds in self.profile.items()}
        self.assertGreater(exploitability(self.game, uniform), 2)
        self.assertLess(exploitability(self.game, self.profile), 0.05)

    def test_never_folds_a_pair_to_the_first_bet_it_expects_to_face(self):
        for card in "JQK":
            self.assertLess(self.profile[f"{card}{card}:rc/r"][0], 0.01)


if __name__ == "__main__":
    unittest.main()
