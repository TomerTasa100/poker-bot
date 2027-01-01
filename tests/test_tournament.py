"""Tests of antes and of the Independent Chip Model."""

import random
import unittest
from itertools import permutations

try:
    import holdem
except ImportError:
    holdem = None


def icm_by_hand(stacks, prizes):
    """Go over every order in which the players can finish."""
    worth = [0.0] * len(stacks)
    for order in permutations(range(len(stacks))):
        chance, left = 1.0, sum(stacks)
        for player in order:
            chance *= stacks[player] / left
            left -= stacks[player]
        for player, prize in zip(order, prizes):
            worth[player] += chance * prize
    return worth


@unittest.skipUnless(hasattr(holdem, "icm"), "the holdem module is not built: run ./setup.sh")
class Icm(unittest.TestCase):
    def test_it_matches_going_over_every_order(self):
        rng = random.Random(1)
        for _ in range(40):
            stacks = [rng.randint(1, 500) for _ in range(rng.randint(1, 7))]
            prizes = sorted((rng.randint(0, 100) for _ in range(rng.randint(1, 8))), reverse=True)
            for ours, slow in zip(holdem.icm(stacks, prizes), icm_by_hand(stacks, prizes)):
                self.assertAlmostEqual(ours, slow, places=9)

    def test_one_prize_is_the_same_as_chips(self):
        for worth, share in zip(holdem.icm([10, 30, 60], [100]), [10, 30, 60]):
            self.assertAlmostEqual(worth, share)

    def test_no_prize_money_is_made_or_lost_in_a_hand(self):
        rng, prizes = random.Random(2), [50, 30, 20]
        for _ in range(300):
            players = rng.randint(3, 9)
            stacks = [rng.randint(1, 40) for _ in range(players)]
            hand = holdem.Hand(stacks, rng.sample(holdem.DECK, 52), big_blind_ante=2)
            while not hand.is_over:
                limits = hand.legal_actions()[2]
                hand.raise_to(limits[1]) if limits and rng.random() < 0.5 else hand.call()
            after = [stack + won for stack, won in zip(stacks, hand.payoffs())]
            self.assertAlmostEqual(sum(holdem.icm_after_hand(stacks, after, prizes)), 100)

    def test_bad_input(self):
        for bad in (lambda: holdem.icm([5, 0], [1]), lambda: holdem.icm([], [1]),
                    lambda: holdem.icm_after_hand([5, 5], [10], [1])):
            self.assertRaises(ValueError, bad)


@unittest.skipUnless(hasattr(holdem, "icm"), "the holdem module is not built: run ./setup.sh")
class Antes(unittest.TestCase):
    # Seat 0 holds the best hand, then seat 1, then seat 2.
    DECK = "As Ah Ks Kh Qs Qh 2c 7d 9h 3s 4d".split()

    def test_an_ante_from_everyone(self):
        hand = holdem.Hand([50, 50, 50], self.DECK, ante=3)
        self.assertEqual((hand.pot, hand.bets, hand.stacks), (12, [1, 2, 0], [46, 45, 47]))
        self.assertEqual(hand.legal_actions(), (True, 2, (4, 47)))  # An ante is not part of a call.

    def test_the_shortest_stack_can_win_the_whole_big_blind_ante(self):
        hand = holdem.Hand([1, 50, 50], self.DECK, big_blind_ante=4)
        self.assertEqual((hand.pot, hand.stacks), (7, [0, 44, 50]))
        hand.call()
        hand.raise_to(hand.legal_actions()[2][1])
        hand.fold()
        # Seat 0 wins 1 from each and the ante of 4. Seat 1 gets back the chip seat 2 left.
        self.assertEqual(hand.payoffs(), [6, -4, -2])

    def test_a_hand_has_one_kind_of_ante(self):
        self.assertRaises(ValueError, holdem.Hand, [50, 50], self.DECK, 1, 2, 1, 1)


if __name__ == "__main__":
    unittest.main()
