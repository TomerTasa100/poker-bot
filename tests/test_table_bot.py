"""Tests of the trained bot at a real table (`table/bot.py`).

The bot keeps its place in its reduced game while a real hand is played, reads the
opponent's bets as sizes on its menu, and answers with real actions.
"""

import hashlib
import itertools
import json
import os
import random
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

try:
    import holdem
except ImportError:
    holdem = None

BUCKETS = ROOT / "data" / "buckets.bin"
BOT = ROOT / "data" / "bot.bin"
READY = holdem is not None and BUCKETS.exists() and BOT.exists()
if READY:
    from measure_translation import play_deals
    from table.bot import MARGIN, Trained
    from table.translate import chance_of_smaller


class Draws(random.Random):
    """A random generator that gives these numbers, in turn, and then 0.5."""

    def __init__(self, *draws):
        super().__init__()
        self.draws = list(draws)

    def random(self):
        return self.draws.pop(0) if self.draws else 0.5


def play(hand, action, amount=0):
    if action == "fold":
        hand.fold()
    elif action == "call":
        hand.call()
    else:
        hand.raise_to(amount)


def random_action(hand, rng):
    """Any legal action, with amounts of every kind: smallest, all-in, odd, any size."""
    fold, to_call, limits = hand.legal_actions()
    roll = rng.random()
    if fold and roll < 0.1:
        return "fold", 0
    if limits is None or roll < 0.4:
        return "call", 0
    smallest, largest = limits
    kind = rng.random()
    if kind < 0.3:
        amount = smallest
    elif kind < 0.45:
        amount = largest
    elif kind < 0.6:
        amount = smallest + rng.randint(1, 5)
    elif kind < 0.8:
        amount = rng.randint(smallest, largest)
    else:
        price = hand.bets[hand.player_to_act] + to_call
        amount = price + int(rng.uniform(0, 3) * (hand.pot + to_call))
    return "raise", min(max(amount, smallest), largest)


def deck(cards):
    """A deck that starts with these cards, by seat and then the board."""
    cards = cards.split()
    return cards + [card for card in holdem.DECK if card not in cards]


@unittest.skipUnless(READY, "data/buckets.bin or data/bot.bin is missing")
class TableBot(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.trained = Trained(str(BUCKETS), str(BOT))

    def new(self, seat, cards, *draws):
        """A bot in `seat` and a new real hand dealt from `cards`."""
        bot = self.trained.new_bot(1)
        if draws:
            bot.rng = Draws(*draws)
        bot.start_hand(seat)
        return bot, holdem.Hand([200, 200], deck(cards))

    def spot(self, bot):
        return self.trained.spot(bot.path)

    def opponent(self, bot, hand, action, amount=0):
        bot.saw(hand, action, amount)
        play(hand, action, amount)

    def bot_plays(self, bot, hand, move):
        """The bot plays one menu action, as `act` does when its place is the real one."""
        spot = self.spot(bot)
        choice = spot.moves.index(move)
        action, amount = bot.real_action(spot, choice, hand)
        bot.path += (choice,)
        play(hand, action, amount)

    def check_reason(self, reason, hand, action, amount):
        """The `Reason` is well formed, its options are legal, and it names the action played."""
        fold, to_call, limits = hand.legal_actions()
        json.dumps(reason)
        self.assertEqual(reason["street"], hand.street)
        self.assertEqual((reason["pot"], reason["to_call"]), (hand.pot, to_call))
        self.assertTrue(0 <= reason["group"] < reason["groups"])
        self.assertIn(reason["note"], (None, "off_tree"))
        if reason["read"] is not None:
            self.assertEqual(set(reason["read"]), {"share", "as_share", "as_all_in", "menu"})
            self.assertEqual(reason["read"]["menu"], sorted(reason["read"]["menu"]))
        options = reason["options"]
        self.assertAlmostEqual(sum(option["chance"] for option in options), 1, places=6)
        for option in options:
            self.assertTrue(0 <= option["chance"] <= 1)
            name, chips = option["action"], option["amount"]
            if name == "fold":
                self.assertTrue(fold)
                self.assertEqual(chips, 0)
            elif name == "check":
                self.assertEqual((to_call, chips), (0, 0))
            elif name == "call":
                self.assertEqual(chips, to_call)
                self.assertGreater(to_call, 0)
            else:
                self.assertIn(name, ("bet", "raise"))
                self.assertIsNotNone(limits)
                self.assertTrue(limits[0] <= chips <= limits[1])
                self.assertEqual(option["all_in"], chips == limits[1])
                self.assertEqual(name == "bet", to_call == 0 and hand.street != "preflop")
        chosen = options[reason["chosen"]]
        played = {"fold": "fold", "check": "call", "call": "call", "bet": "raise", "raise": "raise"}
        self.assertEqual(played[chosen["action"]], action)
        if action == "raise":
            self.assertEqual(chosen["amount"], amount)

    def check_legal(self, hand, action, amount):
        fold, _, limits = hand.legal_actions()
        self.assertIn(action, ("fold", "call", "raise"))
        if action == "fold":
            self.assertTrue(fold)
        elif action == "raise":
            self.assertIsNotNone(limits)
            self.assertTrue(limits[0] <= amount <= limits[1])
        else:
            self.assertEqual(amount, 0)

    def test_version_names_the_strategy_file(self):
        with open(BOT, "rb") as file:
            version = hashlib.sha1(file.read()).hexdigest()[:12]
        self.assertEqual(self.trained.version, version)
        self.assertEqual(self.trained.new_bot().version, version)

    def test_groups_run_from_weak_to_strong(self):
        for cards, group in [("Kd 2c As Ah", 168), ("Kd 2c 3c 2d", 0)]:
            bot, hand = self.new(1, cards)
            _, _, reason = bot.act(hand)
            self.assertEqual((reason["group"], reason["groups"]), (group, 169))

    def test_a_seed_makes_the_bot_repeatable(self):
        def actions(seed):
            bot, rng, seen = self.trained.new_bot(seed), random.Random(5), []
            for number in range(200):
                hand = holdem.Hand([200, 200], rng.sample(holdem.DECK, 9))
                bot.start_hand(number % 2)
                while not hand.is_over:
                    if hand.player_to_act == number % 2:
                        action, amount, _ = bot.act(hand)
                        seen.append((action, amount))
                    else:
                        action, amount = random_action(hand, rng)
                        bot.saw(hand, action, amount)
                    play(hand, action, amount)
            return seen

        self.assertEqual(actions(7), actions(7))
        self.assertNotEqual(actions(7), actions(8))

    def test_against_menu_sizes_its_place_is_always_the_true_one(self):
        rng = random.Random(11)
        bot, other = self.trained.new_bot(1), self.trained.new_bot(2)
        for number in range(3000):
            hand = holdem.Hand([200, 200], rng.sample(holdem.DECK, 9))
            seats = [bot, other] if number % 2 else [other, bot]
            for seat, player in enumerate(seats):
                player.start_hand(seat)
            path = []
            while not hand.is_over:
                actor = seats[hand.player_to_act]
                action, amount, reason = actor.act(hand)
                if actor is bot:
                    self.assertIsNone(reason["read"])
                    self.assertIsNone(reason["note"])
                seats[1 - hand.player_to_act].saw(hand, action, amount)
                moves = self.trained.game.decision(path)["moves"]
                path.append(moves.index((action, amount)))
                play(hand, action, amount)
                self.assertEqual(list(bot.path), path)
                self.assertEqual(list(other.path), path)
                self.assertIsNone(bot.read)
            self.assertTrue(self.trained.game.is_over(path))

    def test_random_opponent_never_makes_it_fail(self):
        rng = random.Random(3)
        bot = self.trained.new_bot(4)
        decisions = off_tree = reads = 0
        for number in range(20_000):
            hand = holdem.Hand([200, 200], rng.sample(holdem.DECK, 9))
            seat = number % 2
            bot.start_hand(seat)
            while not hand.is_over:
                if hand.player_to_act == seat:
                    action, amount, reason = bot.act(hand)
                    self.check_legal(hand, action, amount)
                    self.check_reason(reason, hand, action, amount)
                    decisions += 1
                    off_tree += reason["note"] == "off_tree"
                    reads += reason["read"] is not None
                else:
                    action, amount = random_action(hand, rng)
                    bot.saw(hand, action, amount)
                play(hand, action, amount)
        # The opponent took the bot off its tree, and its bets were read, many times.
        self.assertGreater(off_tree, decisions // 50)
        self.assertGreater(reads, decisions // 10)

    def test_the_same_strategy_on_menu_sizes_wins_nothing(self):
        bot, other = self.trained.new_bot(21), self.trained.new_bot(22)
        pairs = 50_000
        total, squares = play_deals(bot, other, pairs, random.Random(23))
        mean = total / pairs
        error = ((squares / pairs - mean * mean) / pairs) ** 0.5
        # In big blinds per 100 hands: zero within three standard errors, of about 3.
        self.assertLess(abs(mean), 3 * error)
        self.assertLess(error * 50, 3)

    # Reading the opponent's bets, at the edges of the menu.

    def reads(self, spot, hand, amount, draws=4000):
        bot = self.trained.new_bot(0)
        bot.rng = random.Random(9)
        return [bot.read_bet(spot, hand, amount) for _ in range(draws)]

    def after_open_and_call(self, cards="As Ah"):
        """The flop after the button (the bot) raised to 6 and the big blind called: a pot of 12."""
        bot, hand = self.new(1, f"7c 2d {cards} 9h 5s 3d Kc Qs")
        self.bot_plays(bot, hand, ("raise", 6))
        self.opponent(bot, hand, "call")
        return bot, hand

    def test_a_bet_below_the_smallest_size_is_sometimes_read_as_no_bet(self):
        bot, hand = self.after_open_and_call()
        spot = self.spot(bot)
        third = spot.shares[spot.moves.index(("raise", 4))]
        reads = self.reads(spot, hand, 2)
        as_check = sum(choice == spot.call for choice, _ in reads) / len(reads)
        self.assertAlmostEqual(as_check, chance_of_smaller(0, third, 2 / 12), delta=0.03)
        self.assertEqual({read["as_share"] for _, read in reads}, {0.0, round(third, 3)})
        self.assertEqual({read["share"] for _, read in reads}, {round(2 / 12, 3)})

    def test_a_bet_above_the_largest_size_is_read_as_pot_or_all_in(self):
        bot, hand = self.after_open_and_call()
        spot = self.spot(bot)
        reads = self.reads(spot, hand, 42)
        pot, all_in = spot.moves.index(("raise", 12)), spot.all_in
        self.assertEqual({choice for choice, _ in reads}, {pot, all_in})
        as_pot = sum(choice == pot for choice, _ in reads) / len(reads)
        self.assertAlmostEqual(as_pot, chance_of_smaller(1, 194 / 12, 42 / 12), delta=0.03)
        self.assertTrue(all(read["as_all_in"] == (choice == all_in) for choice, read in reads))

    def test_a_real_all_in_is_all_in(self):
        bot, hand = self.after_open_and_call()
        spot = self.spot(bot)
        self.assertEqual(set(self.reads(spot, hand, 194, draws=10)), {(spot.all_in, None)})

    def test_a_raise_where_the_menu_offers_only_all_in(self):
        bot, hand = self.new(1, "7c 2d As Ah 9h 5s 3d Kc Qs")
        self.bot_plays(bot, hand, ("raise", 6))
        self.opponent(bot, hand, "raise", 18)
        self.bot_plays(bot, hand, ("raise", 54))
        spot = self.spot(bot)
        self.assertEqual(spot.moves, [("fold", 0), ("call", 0), ("raise", 200)])
        reads = self.reads(spot, hand, 120)
        self.assertEqual(reads[0][1]["menu"], [])
        as_call = sum(choice == spot.call for choice, _ in reads) / len(reads)
        expected = chance_of_smaller(0, (200 - 54) / 108, (120 - 54) / 108)
        self.assertAlmostEqual(as_call, expected, delta=0.03)

    def test_a_raise_where_the_menu_offers_no_raise_is_a_call(self):
        bot, hand = self.new(0, "As Ah 7c 2d 9h 5s 3d Kc Qs")
        spot = self.trained.spot((4,))  # The button went all-in in the reduced game.
        self.assertEqual(spot.moves, [("fold", 0), ("call", 0)])
        play(hand, "raise", 100)  # but only to 100 at the table.
        reads = self.reads(spot, hand, 199, draws=10)
        self.assertEqual({choice for choice, _ in reads}, {spot.call})
        read = {"share": round(99 / 200, 3), "as_share": 0.0, "as_all_in": False, "menu": []}
        self.assertEqual(reads[0][1], read)

    # When the real hand and the reduced game fall out of step.

    def test_a_bet_read_as_a_check_then_called(self):
        bot, hand = self.after_open_and_call()
        bot.rng = Draws(0.0)  # The bet of 2 is read as no bet.
        self.opponent(bot, hand, "raise", 2)
        read = {"share": 0.167, "as_share": 0.0, "as_all_in": False, "menu": [0.333, 0.667, 1.0]}
        self.assertEqual(bot.read, read)
        action, amount, reason = bot.act(hand)
        self.check_reason(reason, hand, action, amount)
        self.assertEqual((action, reason["note"]), ("call", "off_tree"))
        self.assertEqual([option["action"] for option in reason["options"]], ["fold", "call"])
        self.assertEqual(reason["read"]["share"], 0.167)
        path = bot.path
        play(hand, action, amount)
        # On the turn the reduced game catches up: the bot checked behind on the flop.
        self.opponent(bot, hand, "call")
        self.assertEqual(bot.path[:len(path) + 1], path + (self.trained.spot(path).call,))
        _, _, reason = bot.act(hand)
        self.assertEqual((reason["street"], reason["note"]), ("turn", None))

    def test_a_raise_read_as_a_call_then_answered(self):
        bot, hand = self.new(0, "As Ah 7c 2d 9h 5s 3d Kc Qs")
        self.opponent(bot, hand, "raise", 6)
        self.bot_plays(bot, hand, ("call", 0))
        self.bot_plays(bot, hand, ("raise", 12))
        bot.rng = Draws(0.0)  # The smallest raise, to 24, is read as a call.
        self.opponent(bot, hand, "raise", 24)
        self.assertEqual(bot.read, {"share": 0.333, "as_share": 0.0, "as_all_in": False, "menu": [1.0]})
        self.assertEqual(self.spot(bot).street, 2)  # The reduced game is on the turn already.
        action, amount, reason = bot.act(hand)
        self.check_reason(reason, hand, action, amount)
        self.assertEqual((reason["street"], action, reason["note"]), ("flop", "call", "off_tree"))
        play(hand, action, amount)
        _, _, reason = bot.act(hand)
        self.assertEqual((reason["street"], reason["note"], reason["read"]), ("turn", None, None))

    def test_after_calling_a_bet_read_as_all_in_it_plays_to_the_showdown(self):
        # 50 is read as all-in, and the aces call what they take for an all-in.
        bot, hand = self.new(0, "As Ah 7c 2d Kh Qh Jh Th 2c", 0.999, 0.999)
        self.opponent(bot, hand, "raise", 50)
        self.assertTrue(bot.read["as_all_in"])
        action, amount, reason = bot.act(hand)
        self.assertEqual((action, reason["note"]), ("call", None))
        self.assertTrue(bot.committed)
        play(hand, action, amount)
        action, _, reason = bot.act(hand)
        self.assertEqual((action, reason["note"]), ("call", "off_tree"))  # a check
        play(hand, action)
        self.opponent(bot, hand, "raise", 149)
        action, _, reason = bot.act(hand)
        self.assertEqual((action, reason["note"]), ("call", "off_tree"))

    def test_a_strong_hand_calls_a_cheap_bet_read_as_all_in(self):
        # Rule 3: the strategy folds some hands to what it reads as all-in, but a real bet
        # of 13 into 12 costs little, and a strong enough hand calls it.
        bot, _ = self.after_open_and_call()
        facing_path = bot.path + (self.spot(bot).all_in,)
        facing = self.trained.spot(facing_path)
        price = 13 / (25 + 13)
        taken = set("7c 2d 9h 5s 3d Kc Qs".split())
        for first, second in itertools.combinations(holdem.DECK, 2):
            if first in taken or second in taken:
                continue
            bucket = self.trained.game.bucket([first, second], ["9h", "5s", "3d"])
            fold = self.trained.strategy.probabilities(list(facing_path), bucket)[facing.fold]
            if fold > 0.05 and self.trained.equity[1][bucket] >= price + 0.3:
                break
        else:
            self.skipTest("no hand here is folded to an all-in and strong enough")
        bot, hand = self.after_open_and_call(f"{first} {second}")
        bot.rng = Draws(0.99, 0.0)  # 13 is read as all-in, and the strategy folds.
        self.opponent(bot, hand, "raise", 13)
        self.assertEqual(bot.path, facing_path)
        self.assertTrue(bot.read["as_all_in"])
        action, amount, reason = bot.act(hand)
        self.check_reason(reason, hand, action, amount)
        self.assertEqual((action, reason["note"]), ("call", "off_tree"))
        self.assertGreater(reason["options"][0]["chance"], 0.05)  # what the strategy said
        self.assertFalse(bot.committed)
        play(hand, action, amount)
        self.opponent(bot, hand, "call")
        _, _, reason = bot.act(hand)
        self.assertEqual(reason["note"], "off_tree")

    def test_off_the_tree_it_calls_only_with_the_price_beaten(self):
        bot, hand = self.after_open_and_call()
        bot.rng = Draws(0.0)
        self.opponent(bot, hand, "raise", 2)
        self.assertTrue(bot.worth_a_call(hand, 0.125 + MARGIN, MARGIN))
        self.assertFalse(bot.worth_a_call(hand, 0.124 + MARGIN, MARGIN))


if __name__ == "__main__":
    unittest.main()
