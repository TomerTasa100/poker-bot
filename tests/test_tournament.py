"""Tests of antes, the Independent Chip Model and push/fold."""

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


def percent(chances):
    """The part of all hands that goes all-in. Pairs are 6 combinations, suited hands 4."""
    combos = [6 if b // 13 == b % 13 else 4 if b // 13 > b % 13 else 12 for b in range(169)]
    return 100 * sum(n * chance for n, chance in zip(combos, chances)) / 1326


def trained(stacks, deals, **options):
    """(the trainer, {(seat, what was done before): the part of all hands for each action})"""
    game = holdem.PushFold(stacks, **options)
    for _ in range(20):
        game.train(deals // 20, threads=1)
    return game, {
        (seat, tuple(before)): {action: percent(chances) for action, chances in does.items()}
        for seat, before, does in game.strategy()
    }


@unittest.skipUnless(hasattr(holdem, "PushFold"), "the holdem module is not built: run ./setup.sh")
class PushFold(unittest.TestCase):
    def test_every_player_ends_with_little_to_gain(self):
        fresh = holdem.PushFold([20] * 4, big_blind_ante=2)
        game, _ = trained([20] * 4, 3_000_000, big_blind_ante=2)
        self.assertGreater(max(low for low, _ in fresh.gains(200_000)), 0.5)
        # Chips per hand, with a big blind of 2.
        self.assertLess(max(high for _, high in game.gains(4_000_000)), 0.05)

    def test_when_the_winner_takes_all_prizes_are_chips(self):
        """Then the worth of a stack is its part of the chips, so nothing should change."""
        _, chips = trained([20, 30, 14], 2_000_000, big_blind_ante=2)
        _, money = trained([20, 30, 14], 2_000_000, prizes=[64], big_blind_ante=2)
        for spot in chips:
            self.assertAlmostEqual(chips[spot]["all-in"], money[spot]["all-in"], delta=2)

    def test_one_place_from_the_money_calls_get_tighter(self):
        _, chips = trained([20] * 4, 2_000_000, big_blind_ante=2)
        _, money = trained([20] * 4, 2_000_000, prizes=[50, 30, 20], big_blind_ante=2)
        for first in (0, 2, 3):
            call = (1, ((first, "all-in"),))
            self.assertLess(money[call]["all-in"], chips[call]["all-in"] / 2)
        self.assertGreater(money[0, ()]["all-in"], chips[0, ()]["all-in"])  # So the small blind can push more.

    def test_bad_input(self):
        two, three = holdem.PushFold([20, 20]), holdem.PushFold([20, 20, 20])
        self.assertRaises(ValueError, two.gains, 100, playing=three)
        self.assertRaises(ValueError, holdem.PushFold, [1, 1])
        self.assertRaises(ValueError, holdem.PushFold, [20, 20], open=3)
        self.assertRaises(ValueError, two.gains, 100, playing=holdem.PushFold([20, 20], open=4))

    def test_small_raises(self):
        stacks = dict(stacks=[150, 90, 220, 150], small_blind=5, big_blind=10, big_blind_ante=10, open=22)
        game, does = trained(deals=4_000_000, **stacks)
        for spot in does.values():
            self.assertAlmostEqual(sum(spot.values()), 100, places=3)
        self.assertEqual(set(does[2, ()]), {"fold", "open", "all-in"})
        over = does[3, ((2, "open"),)]
        self.assertEqual(set(over), {"fold", "all-in"})
        self.assertIn((2, ((2, "open"), (3, "all-in"), (1, "all-in"))), does)
        # Chips per hand, with a big blind of 10.
        self.assertGreater(max(low for low, _ in holdem.PushFold(**stacks).gains(200_000)), 5)
        self.assertLess(max(high for _, high in game.gains(4_000_000)), 0.5)

    def test_with_two_players_small_raises_match_a_separate_solution(self):
        """The numbers come from a program that shares only the ranking of hands."""
        _, does = trained([150, 150], 20_000_000, small_blind=5, big_blind=10, open=22)
        self.assertAlmostEqual(does[1, ()]["fold"], 30.7, delta=2)
        self.assertAlmostEqual(does[0, ((1, "open"),)]["all-in"], 46.0, delta=2)


if __name__ == "__main__":
    unittest.main()
