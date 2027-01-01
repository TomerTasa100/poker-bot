"""Tests of the hold'em bot's trainer and of the smaller game it learns."""

import os
import unittest

from evaluate import expected_value, exploitability
from leduc import LeducPoker

try:
    import holdem
except ImportError:
    holdem = None

DATA = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data")
BUCKETS = os.path.join(DATA, "buckets.bin")
BOT = os.path.join(DATA, "bot.bin")


@unittest.skipIf(holdem is None, "the holdem module is not built: run ./setup.sh")
class TrainerOnLeduc(unittest.TestCase):
    """Leduc is small enough to measure a strategy exactly, with code the trainer never saw."""

    def test_self_play_ends_close_to_perfect_play(self):
        game = LeducPoker()
        profile = holdem.solve_leduc(3_000_000, blocks=20, threads=1, seed=1)
        self.assertEqual(len(profile), 288)
        for probabilities in profile.values():
            self.assertAlmostEqual(sum(probabilities), 1, places=5)
        # A perfect opponent wins under 0.01 chips a hand, in a game with an ante of 1.
        self.assertLess(exploitability(game, profile), 0.01)
        # The first player loses 0.0856 chips a hand when both play perfectly.
        self.assertAlmostEqual(expected_value(game, profile), -0.0856, delta=0.004)

    def test_more_training_gives_a_better_strategy(self):
        game = LeducPoker()
        short, long = (
            exploitability(game, holdem.solve_leduc(deals, blocks=20, threads=1, seed=2))
            for deals in (30_000, 3_000_000)
        )
        self.assertLess(long * 3, short)


@unittest.skipUnless(holdem and os.path.exists(BUCKETS), "data/buckets.bin is missing: run build_buckets.py")
class SmallerHoldem(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.game = holdem.Game(BUCKETS)

    def test_the_button_opens_with_a_short_menu(self):
        decision = self.game.decision([])
        self.assertEqual(decision["player"], 1)
        self.assertEqual((decision["street"], decision["pot"], decision["to_call"]), ("preflop", 3, 1))
        self.assertEqual(decision["actions"], ["fold", "call", "raise to 4", "raise to 6", "all-in"])
        with self.assertRaises(ValueError):
            self.game.decision([0])  # A fold ends the hand.
        with self.assertRaises(ValueError):
            self.game.decision([9])

    def test_sizes(self):
        self.assertEqual(self.game.decisions[0], 28)
        situations = sum(count * buckets for count, buckets in zip(self.game.decisions, [169, 200, 200, 200]))
        self.assertEqual(self.game.info_sets, situations)

    def test_buckets_run_from_weak_to_strong(self):
        for street in range(4):
            equity, share = self.game.equity(street), self.game.share(street)
            self.assertAlmostEqual(sum(share), 1, places=3)
            self.assertAlmostEqual(sum(e * s for e, s in zip(equity, share)), 0.5, places=2)
            if street:
                self.assertEqual(equity, sorted(equity))

    def test_known_hands_land_where_they_should(self):
        aces, worst = self.game.bucket(["As", "Ad"], []), self.game.bucket(["7c", "2d"], [])
        self.assertEqual((aces, worst), (12 * 13 + 12, 0 * 13 + 5))
        self.assertAlmostEqual(self.game.equity(0)[aces], 0.85, delta=0.01)
        self.assertAlmostEqual(self.game.equity(0)[worst], 0.35, delta=0.02)
        # The nuts are in the top river bucket, and the weakest hand in the bottom one.
        board = ["Ks", "8s", "3d", "9h", "2c"]
        self.assertEqual(self.game.bucket(["Kh", "Kd"], board), 199)
        self.assertLess(self.game.bucket(["4h", "5d"], board), 3)
        # A set and a missed hand on the flop.
        flop = board[:3]
        self.assertGreater(self.game.bucket(["Kh", "Kd"], flop), 190)
        self.assertLess(self.game.bucket(["5h", "4c"], flop), 60)

    def test_a_flush_draw_looks_different_from_a_pair(self):
        draw, draw_average = holdem.hand_future(["As", "5s"], ["Ks", "8s", "3d"])
        pair, pair_average = holdem.hand_future(["8h", "7h"], ["Ks", "8s", "3d"])
        self.assertAlmostEqual(sum(draw), 1, places=4)
        self.assertGreater(draw[9], pair[9] + 0.2)
        self.assertLess(abs(draw_average - pair_average), 0.15)

    def test_matches_between_simple_bots(self):
        chips, error = self.game.duel("caller", "caller", 2000, threads=2)
        self.assertEqual((chips, error), (0, 0))
        # Calling everything beats shoving everything by nothing, and loses to honest bets.
        chips, error = self.game.duel("honest", "caller", 200_000, threads=4)
        self.assertGreater(chips - 3 * error, 0)


@unittest.skipUnless(holdem and os.path.exists(BOT), "data/bot.bin is missing: run train_holdem.py")
class TrainedBot(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.game = holdem.Game(BUCKETS)

    def test_it_clearly_beats_every_simple_bot(self):
        for opponent in ("random", "caller", "shover", "honest"):
            chips, error = self.game.duel(BOT, opponent, 400_000, threads=4)
            # More than 20 big blinds per 100 hands, beyond any doubt from luck.
            self.assertGreater(chips - 3 * error, 0.4, opponent)

    def test_it_opens_good_hands_and_folds_the_worst(self):
        decision = self.game.decision([])
        strategy = self.game.strategy(BOT, [])
        fold = decision["actions"].index("fold")
        aces, seven_two = self.game.bucket(["As", "Ad"], []), self.game.bucket(["7c", "2d"], [])
        self.assertLess(strategy[aces][fold], 0.01)
        self.assertGreater(strategy[seven_two][fold], 0.9)
        for probabilities in strategy:
            self.assertAlmostEqual(sum(probabilities), 1, places=4)

    def test_a_strategy_for_other_buckets_is_refused(self):
        with open(BOT, "rb") as file:
            content = bytearray(file.read())
        content[8] ^= 1  # The file names the buckets it was trained with.
        other = BOT + ".test"
        with open(other, "wb") as file:
            file.write(content)
        try:
            with self.assertRaises(OSError):
                self.game.strategy(other, [])
        finally:
            os.remove(other)


if __name__ == "__main__":
    unittest.main()
