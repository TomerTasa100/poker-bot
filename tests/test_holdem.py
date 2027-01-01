"""Run after ./setup.sh with: .venv/bin/python -m unittest discover tests

The rules themselves are tested next to the Rust code, with `cargo test --release` in
engine/. These tests check the Python module, and the rules against PokerKit.
"""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

try:
    import holdem
    from compare_pokerkit import compare_many
except ImportError:
    raise unittest.SkipTest("the hold'em engine is not installed, run ./setup.sh")


class PythonModule(unittest.TestCase):
    def setUp(self):
        self.hand = holdem.Hand([200, 200], "As Ad Ks Kd 2c 7h 9d 3s 4c".split())

    def test_deck_has_52_different_cards(self):
        self.assertEqual(len(set(holdem.DECK)), 52)

    def test_play_a_hand(self):
        hand = self.hand
        self.assertEqual((hand.player_to_act, hand.bets), (1, [2, 1]))
        self.assertEqual(hand.legal_actions(), (True, 1, (4, 200)))
        hand.raise_to(200)
        hand.call()
        self.assertTrue(hand.is_over)
        self.assertEqual(hand.board, "2c 7h 9d 3s 4c".split())
        self.assertEqual(hand.pots(), [(400, [0, 1])])
        self.assertEqual(hand.payoffs(), [200, -200])

    def test_a_copy_does_not_change_the_original(self):
        copy = self.hand.copy()
        copy.fold()
        self.assertTrue(copy.is_over)
        self.assertFalse(self.hand.is_over)

    def test_mistakes_raise_value_error(self):
        for mistake in (
            lambda: self.hand.raise_to(3),
            lambda: self.hand.payoffs(),
            lambda: self.hand.hole_cards(2),
            lambda: holdem.Hand([200, 200], ["As"] * 9),
            lambda: holdem.rank_hand(["As", "Xx"]),
            lambda: holdem.rank_hand(["As"] * 5),
        ):
            with self.assertRaises(ValueError):
                mistake()


class AgainstPokerKit(unittest.TestCase):
    def test_a_thousand_random_hands(self):
        seen, mismatches = compare_many(range(1000))
        self.assertEqual(mismatches, [])
        self.assertEqual(seen["hands"], 1000)
        self.assertGreater(seen["showdowns with side pots"], 100)

    def test_a_thousand_random_hands_with_antes(self):
        seen, mismatches = compare_many(range(1000), antes=True)
        self.assertEqual(mismatches, [])
        self.assertEqual(seen["hands"], 1000)


if __name__ == "__main__":
    unittest.main()
