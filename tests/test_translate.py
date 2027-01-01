"""Tests of the pseudo-harmonic mapping that reads a real bet as a size on the bot's menu."""

import random
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from table.translate import chance_of_smaller, share, translate


class NoDraw(random.Random):
    """A random generator that must not be used."""

    def random(self):
        raise AssertionError("a draw was made")


class Fixed(random.Random):
    """A random generator whose every draw is the same number."""

    def __init__(self, draw):
        super().__init__()
        self.draw = draw

    def random(self):
        return self.draw


class TheFormula(unittest.TestCase):
    def test_known_points(self):
        # A bet of exactly a size is that size.
        self.assertEqual(chance_of_smaller(0, 1, 0), 1)
        self.assertEqual(chance_of_smaller(0, 1, 1), 0)
        # Between a check and a pot-sized bet, a third of the pot is the even point,
        # as the paper says.
        self.assertAlmostEqual(chance_of_smaller(0, 1, 1 / 3), 0.5)
        # (B - x)(1 + A) / ((B - A)(1 + x)) with A = 1, B = 4, x = 2.
        self.assertAlmostEqual(chance_of_smaller(1, 4, 2), 4 / 9)
        # Half the pot between a third and two thirds.
        self.assertAlmostEqual(chance_of_smaller(0.33, 0.67, 0.5), (0.17 * 1.33) / (0.34 * 1.5))

    def test_an_opponent_who_calls_y_with_chance_1_over_1_plus_y_calls_as_often(self):
        rng = random.Random(1)
        for _ in range(1000):
            a, b = sorted(rng.uniform(0, 50) for _ in range(2))
            x = rng.uniform(a, b)
            f = chance_of_smaller(a, b, x)
            self.assertAlmostEqual(f / (1 + a) + (1 - f) / (1 + b), 1 / (1 + x))

    def test_larger_bets_are_read_as_the_larger_size_more_often(self):
        for a, b in [(0, 0.33), (0.33, 0.67), (1, 4), (1, 49.5)]:
            chances = [chance_of_smaller(a, b, a + (b - a) * step / 100) for step in range(101)]
            for before, after in zip(chances, chances[1:]):
                self.assertLess(after, before)
            self.assertTrue(all(0 <= chance <= 1 for chance in chances))

    def test_share_counts_the_pot_after_the_call(self):
        # Facing a bet of 4 into 8, a raise to 16 adds 12 to a pot of 16.
        self.assertEqual(share(16, 4, 16), 0.75)
        self.assertEqual(share(4, 4, 16), 0)


class Translate(unittest.TestCase):
    sizes = [0.0, 0.33, 0.67, 1.0, 16.0]  # no bet, three sizes, all-in

    def test_a_size_on_the_menu_is_read_as_itself_without_a_draw(self):
        for place, size in enumerate(self.sizes):
            self.assertEqual(translate(size, self.sizes, NoDraw()), place)

    def test_bets_outside_the_menu_go_to_its_ends(self):
        self.assertEqual(translate(-1, self.sizes, NoDraw()), 0)
        self.assertEqual(translate(20, self.sizes, NoDraw()), 4)

    def assert_reads(self, x, sizes, smaller, draws=20_000):
        rng = random.Random(2)
        places = [translate(x, sizes, rng) for _ in range(draws)]
        self.assertEqual(set(places), {smaller, smaller + 1})
        expected = chance_of_smaller(sizes[smaller], sizes[smaller + 1], x)
        self.assertAlmostEqual(places.count(smaller) / draws, expected, delta=0.015)

    def test_a_bet_below_the_smallest_size_is_sometimes_no_bet(self):
        self.assert_reads(0.1, self.sizes, 0)

    def test_a_bet_between_two_sizes(self):
        self.assert_reads(0.5, self.sizes, 1)
        self.assert_reads(0.8, self.sizes, 2)

    def test_a_bet_between_the_largest_size_and_all_in(self):
        self.assert_reads(3.0, self.sizes, 3)

    def test_a_raise_when_the_menu_has_only_all_in(self):
        self.assert_reads(2.0, [0.0, 6.0], 0)

    def test_a_raise_when_the_menu_has_no_raise(self):
        self.assertEqual(translate(2.0, [0.0], NoDraw()), 0)

    def test_the_read_grows_with_the_bet(self):
        # With the same draw, a larger bet is never read as a smaller size.
        for draw in [0.01, 0.25, 0.5, 0.75, 0.99]:
            rng = Fixed(draw)
            places = [translate(step / 100, self.sizes, rng) for step in range(-10, 2000)]
            self.assertEqual(places, sorted(places))
            self.assertEqual((places[0], places[-1]), (0, 4))

if __name__ == "__main__":
    unittest.main()
