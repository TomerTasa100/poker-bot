"""Run from the project folder with: python3 -m unittest discover tests"""

import sys
import unittest
from fractions import Fraction as F
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from cfr import CFRTrainer
from evaluate import best_response_value, expected_value, exploitability
from kuhn import KuhnPoker

J, Q, K = 0, 1, 2


def mix(bet_probability):
    return [1 - bet_probability, bet_probability]


def known_equilibrium(alpha):
    """Kuhn's 1950 solution: one equilibrium for every alpha from 0 to 1/3."""
    return {
        "J": mix(alpha), "Q": mix(F(0)), "K": mix(3 * alpha),
        "Jpb": mix(F(0)), "Qpb": mix(alpha + F(1, 3)), "Kpb": mix(F(1)),
        "Jp": mix(F(1, 3)), "Qp": mix(F(0)), "Kp": mix(F(1)),
        "Jb": mix(F(0)), "Qb": mix(F(1, 3)), "Kb": mix(F(1)),
    }


class GameRules(unittest.TestCase):
    def test_payoffs(self):
        game = KuhnPoker()
        self.assertEqual(game.payoff((K, Q), "pp"), 1)
        self.assertEqual(game.payoff((J, Q), "pp"), -1)
        self.assertEqual(game.payoff((J, K), "bp"), 1)
        self.assertEqual(game.payoff((K, J), "pbp"), -1)
        self.assertEqual(game.payoff((K, J), "bb"), 2)
        self.assertEqual(game.payoff((Q, K), "pbb"), -2)

    def test_player_sees_only_their_own_card(self):
        game = KuhnPoker()
        self.assertEqual(game.info_set((Q, J), "pb"), game.info_set((Q, K), "pb"))


class Evaluator(unittest.TestCase):
    """Checks the measuring tool in exact fractions, without the trainer."""

    def test_known_equilibria_are_worth_minus_1_18_and_unexploitable(self):
        for alpha in (F(0), F(1, 6), F(1, 3)):
            with self.subTest(alpha=alpha):
                profile = known_equilibrium(alpha)
                self.assertEqual(expected_value(KuhnPoker(), profile), F(-1, 18))
                self.assertEqual(exploitability(KuhnPoker(), profile), 0)

    def test_bluffing_too_much_is_exploitable(self):
        profile = known_equilibrium(F(1, 3))
        profile["J"] = mix(F(1, 2))
        self.assertGreater(exploitability(KuhnPoker(), profile), 0)

    def test_random_play_is_exploitable(self):
        profile = {key: mix(F(1, 2)) for key in known_equilibrium(F(0))}
        self.assertEqual(best_response_value(KuhnPoker(), profile, 0), F(1, 2))
        self.assertEqual(best_response_value(KuhnPoker(), profile, 1), F(5, 12))


class Trainer(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        trainer = CFRTrainer(KuhnPoker())
        trainer.train(20_000)
        cls.profile = trainer.average_strategy()

    def test_reaches_the_known_value(self):
        self.assertAlmostEqual(expected_value(KuhnPoker(), self.profile), -1 / 18, delta=0.001)

    def test_is_nearly_unexploitable(self):
        self.assertLess(exploitability(KuhnPoker(), self.profile), 0.003)

    def test_matches_the_known_strategy(self):
        expected = known_equilibrium(self.profile["J"][1])
        for key, (_, bet) in expected.items():
            with self.subTest(info_set=key):
                self.assertAlmostEqual(self.profile[key][1], bet, delta=0.03)


if __name__ == "__main__":
    unittest.main()
