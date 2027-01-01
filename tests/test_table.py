"""Tests of the table's server with small fake bots: through its HTTP API, and a few that
set up stacks the API takes many hands to reach."""

import os
import random
import shutil
import tempfile
import threading
import unittest
import warnings

try:
    import holdem
except ImportError:
    holdem = None

if holdem:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")  # A notice about the next version of httpx.
        from fastapi.testclient import TestClient
    from table.server import create_app
    from table.session import Session
    from table.stacks import engine_total, raise_range, shown
    from table.store import Store


def reason(hand, chosen=0):
    """A small but well-formed `Reason`."""
    return {"street": hand.street, "cards": [], "board": hand.board, "group": 0, "groups": 1,
            "strength": 0.5, "pot": hand.pot, "to_call": hand.legal_actions()[1], "read": None,
            "options": [], "chosen": chosen, "note": None}


class CallingBot:
    """Checks or calls every time, and remembers how the server used it."""
    version = "calling-1"

    def __init__(self):
        self.seats, self.stacks, self.seen = [], [], []

    def start_hand(self, seat, stacks):
        self.seats.append(seat)
        self.stacks.append(stacks)
        self.seat = seat

    def saw(self, hand, action, amount=0):
        self.seen.append((hand.player_to_act, action, amount))

    def act(self, hand):
        return "call", 0, reason(hand)


class FoldingBot(CallingBot):
    """Folds whenever it may, and checks otherwise."""

    def act(self, hand):
        return ("fold" if hand.legal_actions()[0] else "call"), 0, reason(hand)


class RandomBot(CallingBot):
    def __init__(self, seed=None):
        super().__init__()
        self.rng = random.Random(seed)

    def act(self, hand):
        may_fold, limits = hand.legal_actions()[0], raise_range(hand)
        roll = self.rng.random()
        if roll < 0.2 and may_fold:
            return "fold", 0, reason(hand)
        if roll < 0.45 and limits:
            smallest, largest = limits
            total = largest if self.rng.random() < 0.2 else self.rng.randint(smallest, largest)
            return "raise", total, reason(hand)
        return "call", 0, reason(hand)


class ShovingBot(CallingBot):
    def act(self, hand):
        limits = raise_range(hand)
        return ("raise", limits[1], reason(hand)) if limits else ("call", 0, reason(hand))


class BrokenBot(CallingBot):
    def act(self, hand):
        raise RuntimeError("out of luck")


class IllegalBot(CallingBot):
    def act(self, hand):
        return "raise", 1, reason(hand)


class BlindBot(CallingBot):
    def saw(self, hand, action, amount=0):
        raise RuntimeError("cannot see")


class FakeTrained:
    def __init__(self, bot=CallingBot):
        self.bot, self.bots = bot, []

    def new_bot(self, seed=None):
        self.bots.append(self.bot())
        return self.bots[-1]


def replay(record, shown_legal=None):
    """Play a saved hand again in the engine. Checks each `legal` the person was shown."""
    holes = [None, None]
    holes[record["seats"]["you"]], holes[record["seats"]["bot"]] = record["you"], record["bot"]
    cards = holes[0] + holes[1] + record["full_board"]
    stacks = [None, None]
    for who in ("you", "bot"):
        stacks[record["seats"][who]] = record["stacks"][who]
    hand = holdem.Hand(stacks, cards + [card for card in holdem.DECK if card not in cards])
    decisions = iter(shown_legal or [])
    for event in record["events"]:
        if event["type"] != "action":
            continue
        seat = record["seats"][event["who"]]
        assert hand.player_to_act == seat, (event, hand.player_to_act)
        if event["who"] == "you" and shown_legal is not None:
            legal = next(decisions)
            limits = (legal["raise"]["min"], legal["raise"]["max"]) if legal["raise"] else None
            assert hand.legal_actions()[:2] + (raise_range(hand),) == (legal["fold"], legal["call"], limits)
        if event["action"] == "fold":
            hand.fold()
        elif event["action"] in ("check", "call"):
            hand.call()
        else:
            hand.raise_to(engine_total(hand, event["amount"]))
        assert shown(hand)[2] == event["pot"], event
    return hand


@unittest.skipIf(holdem is None, "the holdem module is not built: run ./setup.sh")
class TableTest(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp()
        self.store = Store(os.path.join(self.folder, "hands.db"))

    def tearDown(self):
        self.store.close()
        shutil.rmtree(self.folder)

    def start(self, bot=CallingBot, explain=True, name="Dana"):
        self.trained = FakeTrained(bot)
        self.client = TestClient(create_app(self.trained, self.store, explain=explain, web=self.folder))
        answer = self.client.post("/api/session", json={"name": name})
        self.assertEqual(answer.status_code, 200, answer.text)
        self.session = answer.json()["session"]
        return answer.json()["state"]

    def act(self, action, amount=None, status=200):
        body = {"session": self.session, "action": action}
        if amount is not None:
            body["amount"] = amount
        answer = self.client.post("/api/action", json=body)
        self.assertEqual(answer.status_code, status, answer.text)
        return answer.json()

    def next(self, status=200):
        answer = self.client.post("/api/next", json={"session": self.session})
        self.assertEqual(answer.status_code, status, answer.text)
        return answer.json()

    def get(self, path, status=200):
        answer = self.client.get(path, params={"session": self.session})
        self.assertEqual(answer.status_code, status, answer.text)
        return answer.json()


class OneHand(TableTest):
    def test_a_fold_before_the_flop(self):
        state = self.start(FoldingBot)
        self.assertEqual((state["hand"], state["button"], state["to_act"]), (1, "you", "you"))
        state = self.act("raise", 6)
        self.assertEqual(state["events"], [
            {"type": "action", "who": "you", "action": "raise", "amount": 6, "all_in": False, "pot": 8},
            {"type": "action", "who": "bot", "action": "fold", "amount": 0, "all_in": False, "pot": 4},
            {"type": "result", "winner": "you", "won": 2, "showdown": False,
             "stacks": {"you": 202, "bot": 198}},
        ])
        self.assertTrue(state["over"])
        self.assertEqual((state["street"], state["board"], state["to_act"], state["legal"]),
                         ("preflop", [], None, None))
        self.assertEqual(state["result"], {"winner": "you", "won": 2, "showdown": False,
                                           "stacks": {"you": 202, "bot": 198}})
        self.assertIsNone(state["bot"]["cards"])
        self.assertEqual((state["you"]["stack"], state["bot"]["stack"], state["pot"]), (202, 198, 0))
        self.assertEqual(state["match"], {"number": 1, "hands": 1, "stacks": {"you": 202, "bot": 198},
                                          "winner": None, "wins": {"you": 0, "bot": 0}})
        self.assertEqual(state["total"], {"hands": 1, "won": 2, "per_100": 100.0})

    def test_the_events_of_a_hand_in_order(self):
        state = self.start()
        self.assertEqual(state["events"], [
            {"type": "blinds", "small": {"who": "you", "amount": 1}, "big": {"who": "bot", "amount": 2},
             "stacks": {"you": 200, "bot": 200}}])
        self.assertEqual(state["legal"], {"fold": True, "call": 1, "raise": {"min": 4, "max": 200}})
        self.assertEqual(state["match"], {"number": 1, "hands": 0, "stacks": {"you": 200, "bot": 200},
                                          "winner": None, "wins": {"you": 0, "bot": 0}})

        state = self.act("call")
        flop = state["board"]
        self.assertEqual(len(flop), 3)
        # The bot checks its option, the flop comes, and the bot, now first, checks again.
        self.assertEqual(state["events"], [
            {"type": "action", "who": "you", "action": "call", "amount": 1, "all_in": False, "pot": 4},
            {"type": "action", "who": "bot", "action": "check", "amount": 0, "all_in": False, "pot": 4},
            {"type": "deal", "street": "flop", "cards": flop},
            {"type": "action", "who": "bot", "action": "check", "amount": 0, "all_in": False, "pot": 4},
        ])
        self.assertEqual(state["legal"], {"fold": False, "call": 0, "raise": {"min": 2, "max": 198}})
        self.assertEqual(self.get("/api/state")["events"], [])

        state = self.act("bet", 3)
        turn = state["board"][3:]
        self.assertEqual(state["events"], [
            {"type": "action", "who": "you", "action": "bet", "amount": 3, "all_in": False, "pot": 7},
            {"type": "action", "who": "bot", "action": "call", "amount": 3, "all_in": False, "pot": 10},
            {"type": "deal", "street": "turn", "cards": turn},
            {"type": "action", "who": "bot", "action": "check", "amount": 0, "all_in": False, "pot": 10},
        ])
        self.assertEqual(state["street"], "turn")

    def test_a_showdown(self):
        state = self.start()
        while not state["over"]:
            state = self.act("check" if state["legal"]["call"] == 0 else "call")
        showdown, result = state["events"][-2:]
        self.assertEqual(showdown["type"], "showdown")
        self.assertEqual(len(state["board"]), 5)
        self.assertEqual(state["bot"]["cards"], showdown["bot"]["cards"])
        mine = holdem.rank_hand(state["you"]["cards"] + state["board"])
        theirs = holdem.rank_hand(state["bot"]["cards"] + state["board"])
        self.assertEqual(showdown["you"], {"cards": state["you"]["cards"], "hand": mine[1]})
        self.assertEqual(showdown["bot"]["hand"], theirs[1])
        winner = "you" if mine[0] > theirs[0] else "bot" if mine[0] < theirs[0] else "split"
        won = {"you": 2, "bot": -2, "split": 0}[winner]
        self.assertEqual(result, {"type": "result", "winner": winner, "won": won, "showdown": True,
                                  "stacks": {"you": 200 + won, "bot": 200 - won}})
        self.assertEqual(state["you"]["stack"] + state["bot"]["stack"], 400)
        self.assertEqual(state["you"]["stack"], 200 + won)

        record = self.store.hand(self.session, 1)
        self.assertEqual(replay(record).payoffs()[record["seats"]["you"]], won)

    def test_an_all_in(self):
        state = self.start()
        state = self.act("raise", 200)
        events = state["events"]
        self.assertEqual(events[:2], [
            {"type": "action", "who": "you", "action": "raise", "amount": 200, "all_in": True, "pot": 202},
            {"type": "action", "who": "bot", "action": "call", "amount": 198, "all_in": True, "pot": 400},
        ])
        self.assertEqual([event.get("street") for event in events[2:5]], ["flop", "turn", "river"])
        self.assertEqual(sum((event["cards"] for event in events[2:5]), []), state["board"])
        self.assertEqual([event["type"] for event in events[5:]], ["showdown", "result"])
        self.assertTrue(state["over"])
        self.assertEqual(state["street"], "river")
        self.assertIn(state["result"]["won"], (-200, 0, 200))
        self.assertEqual(state["you"]["stack"], 200 + state["result"]["won"])
        record = self.store.hand(self.session, 1)
        self.assertEqual(replay(record).payoffs()[record["seats"]["you"]], state["result"]["won"])

    def test_the_bot_is_used_as_its_contract_says(self):
        self.start()
        self.act("raise", 10)
        bot = self.trained.bots[0]
        self.assertEqual((bot.seats, bot.stacks), ([0], [[200, 200]]))
        # The person's action is shown to the bot before it is played, so it is the
        # person's turn in the hand the bot sees.
        self.assertEqual(bot.seen, [(1, "raise", 10)])
        self.act("check")
        self.assertEqual(bot.seen[-1], (1, "call", 0))


class Hands(TableTest):
    def test_the_bot_acts_first_when_it_has_the_button(self):
        self.start()
        self.act("fold")
        state = self.next()
        self.assertEqual((state["hand"], state["button"]), (2, "bot"))
        # The person folded the small blind, so the bot holds 201 and the person 199.
        self.assertEqual((self.trained.bots[0].seats, self.trained.bots[0].stacks),
                         ([0, 1], [[200, 200], [199, 201]]))
        self.assertEqual(state["events"], [
            {"type": "blinds", "small": {"who": "bot", "amount": 1}, "big": {"who": "you", "amount": 2},
             "stacks": {"you": 199, "bot": 201}},
            {"type": "action", "who": "bot", "action": "call", "amount": 1, "all_in": False, "pot": 4},
        ])
        self.assertEqual(state["legal"], {"fold": False, "call": 0, "raise": {"min": 4, "max": 199}})
        self.assertEqual((state["you"]["bet"], state["bot"]["bet"]), (2, 2))
        self.assertEqual((state["you"]["stack"], state["bot"]["stack"]), (197, 199))

    def test_the_button_changes_sides_and_the_stacks_carry_over(self):
        state = self.start(FoldingBot)
        held = {"you": 200, "bot": 200}
        for number in range(1, 7):
            button = "you" if number % 2 else "bot"
            self.assertEqual((state["hand"], state["button"]), (number, button))
            self.assertEqual(state["events"][0]["stacks"], held)
            if button == "you":
                self.assertEqual(state["match"], {"number": 1, "hands": number - 1, "stacks": held,
                                                  "winner": None, "wins": {"you": 0, "bot": 0}})
                for who in ("you", "bot"):
                    self.assertEqual(state[who]["stack"] + state[who]["bet"], held[who])
                state = self.act("raise", 6)  # the bot folds its big blind
            else:
                self.assertTrue(state["over"])  # the bot folded its small blind
            won = state["result"]["won"]
            self.assertEqual(won, 2 if button == "you" else 1)
            held = {"you": held["you"] + won, "bot": held["bot"] - won}
            self.assertEqual(state["result"]["stacks"], held)
            self.assertEqual((state["you"]["stack"], state["bot"]["stack"]), (held["you"], held["bot"]))
            if number < 6:
                state = self.next()
        self.assertEqual(held, {"you": 209, "bot": 191})
        summaries = self.get("/api/hands")["hands"]
        self.assertEqual([summary["hand"] for summary in summaries], [6, 5, 4, 3, 2, 1])
        self.assertEqual([summary["button"] for summary in summaries], ["bot", "you"] * 3)
        self.assertEqual(state["total"], {"hands": 6, "won": 9, "per_100": 75.0})
        self.assertEqual(self.get("/api/hands/4")["stacks"], {"you": 205, "bot": 195})  # after +2, +1, +2

    def test_history(self):
        self.start()
        self.get("/api/hands/1", status=404)  # not over yet
        state = self.act("raise", 200)
        summary = self.get("/api/hands")["hands"][0]
        self.assertEqual(summary, {"hand": 1, "match": 1, "button": "you", "you": state["you"]["cards"],
                                   "board": state["board"], "won": state["result"]["won"],
                                   "showdown": True})
        record = self.get("/api/hands/1")
        self.assertEqual(record["result"], state["result"])
        self.assertEqual(record["bot"], state["bot"]["cards"])
        self.assertRegex(record["played_at"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")
        bot_actions = [event for event in record["events"] if event.get("who") == "bot"
                       and event["type"] == "action"]
        self.assertTrue(all(isinstance(event["ms"], (int, float)) for event in bot_actions))
        self.assertEqual(len(record["reasons"]), len(bot_actions))
        self.get("/api/hands/2", status=404)
        self.assertEqual(self.store.hand(self.session, 1)["bot_version"], "calling-1")


class Matches(TableTest):
    def test_a_match_ends_when_one_side_holds_every_chip(self):
        state = self.start()  # the bot calls everything
        while True:
            state = self.act("raise", state["legal"]["raise"]["max"])
            if state["result"]["won"] != 0:
                break
            state = self.next()  # a split pot, so the match goes on
            self.assertEqual(state["match"]["stacks"], {"you": 200, "bot": 200})
        winner = state["result"]["winner"]
        hands = state["match"]["hands"]
        wins = {"you": int(winner == "you"), "bot": int(winner == "bot")}
        held = {"you": 400 if winner == "you" else 0, "bot": 400 if winner == "bot" else 0}
        self.assertEqual(state["match"], {"number": 1, "hands": hands, "stacks": held,
                                          "winner": winner, "wins": wins})
        self.assertEqual(self.get("/api/state")["match"], state["match"])

        # The next hand is the first of a new match, and the hands go on being counted.
        state = self.next()
        self.assertEqual(state["match"], {"number": 2, "hands": 0, "stacks": {"you": 200, "bot": 200},
                                          "winner": None, "wins": wins})
        self.assertEqual((state["hand"], state["button"]), (hands + 1, "bot" if hands % 2 else "you"))
        self.assertEqual(state["events"][0]["stacks"], {"you": 200, "bot": 200})
        self.assertEqual(state["total"]["hands"], hands)
        self.assertEqual(state["total"]["won"], 200 if winner == "you" else -200)
        summaries = self.get("/api/hands")["hands"]
        self.assertEqual([summary["match"] for summary in summaries], [1] * hands)
        self.assertEqual(self.trained.bots[0].stacks[-1], [200, 200])


class UnequalStacks(TableTest):
    """Hands that begin with stacks a match takes long to reach, so the session is set up directly."""

    def deal(self, you, bot, button="you", bot_class=CallingBot):
        """A session whose hand begins with these chips. Returns it and its first state."""
        session = Session("Dana", "unequal", bot_class(), self.store)
        session.stacks = {"you": you, "bot": bot}
        session.number = 2 if button == "you" else 1  # the person has the button in odd hands
        session.deal()
        return session, session.state()

    def act(self, session, action, amount=None):
        session.person_acts(action, amount)
        return session.state()

    def check_record(self, session, state):
        record = self.store.hand("unequal", session.number)
        self.assertEqual(replay(record).payoffs()[record["seats"]["you"]], state["result"]["won"])
        self.assertEqual(state["you"]["stack"] + state["bot"]["stack"], 400)

    def test_the_views_of_a_hand_with_unequal_stacks(self):
        hand = holdem.Hand([300, 100], holdem.DECK)  # the big blind has 300 and the button 100
        self.assertEqual(raise_range(hand), (4, 100))
        hand.call()
        self.assertEqual(hand.legal_actions(), (False, 0, (4, 300)))
        self.assertEqual(raise_range(hand), (4, 100))
        hand.raise_to(250)  # the engine takes more than the button can match
        self.assertEqual((hand.stacks, hand.bets, hand.pot), ([50, 98], [250, 2], 252))
        self.assertEqual(shown(hand), ([200, 98], [100, 2], 102))
        self.assertIsNone(raise_range(hand))

        hand = holdem.Hand([3, 397], holdem.DECK)  # the big blind has one chip left
        self.assertEqual(hand.legal_actions(), (True, 1, (4, 397)))
        self.assertEqual(raise_range(hand), (3, 3))
        self.assertEqual(engine_total(hand, 3), 4)

    def test_a_bet_stops_at_what_the_other_side_can_match(self):
        session, state = self.deal(you=350, bot=50)
        self.assertEqual(state["events"][0]["stacks"], {"you": 350, "bot": 50})
        self.assertEqual(state["legal"], {"fold": True, "call": 1, "raise": {"min": 4, "max": 50}})
        with self.assertRaises(Exception):
            session.person_acts("raise", 51)
        state = self.act(session, "raise", 50)
        self.assertEqual(state["events"][:2], [
            {"type": "action", "who": "you", "action": "raise", "amount": 50, "all_in": False, "pot": 52},
            {"type": "action", "who": "bot", "action": "call", "amount": 48, "all_in": True, "pot": 100},
        ])
        self.assertIn(state["result"]["stacks"], ({"you": 400, "bot": 0}, {"you": 300, "bot": 100},
                                                  {"you": 350, "bot": 50}))
        self.assertEqual(state["match"]["winner"], "you" if state["result"]["won"] > 0 else None)
        self.check_record(session, state)

    def test_the_bigger_stack_of_the_bot_bets_no_more_than_the_person_has(self):
        session, state = self.deal(you=50, bot=350, button="bot", bot_class=ShovingBot)
        self.assertEqual(session.bot.stacks[-1], [50, 350])
        self.assertEqual(state["events"][1],
                         {"type": "action", "who": "bot", "action": "raise", "amount": 50, "all_in": False, "pot": 52})
        self.assertEqual(state["legal"], {"fold": True, "call": 48, "raise": None})
        self.assertEqual((state["bot"]["stack"], state["bot"]["bet"], state["pot"]), (300, 50, 52))
        state = self.act(session, "call")
        self.assertEqual(state["match"]["winner"], "bot" if state["result"]["won"] < 0 else None)
        self.check_record(session, state)

    def test_the_one_raise_left_puts_the_other_side_all_in(self):
        # The big blind has one chip behind, and the smallest raise of the rules is to 4.
        session, state = self.deal(you=397, bot=3)
        self.assertEqual(state["legal"], {"fold": True, "call": 1, "raise": {"min": 3, "max": 3}})
        state = self.act(session, "raise", 3)
        self.assertEqual(state["events"][:2], [
            {"type": "action", "who": "you", "action": "raise", "amount": 3, "all_in": False, "pot": 5},
            {"type": "action", "who": "bot", "action": "call", "amount": 1, "all_in": True, "pot": 6},
        ])
        self.assertIn(state["result"]["won"], (-3, 0, 3))
        self.check_record(session, state)

        # The same from the other side: the person is shown only the chips that can be matched.
        session, state = self.deal(you=3, bot=397, button="bot", bot_class=ShovingBot)
        self.assertEqual(state["events"][1],
                         {"type": "action", "who": "bot", "action": "raise", "amount": 3, "all_in": False, "pot": 5})
        self.assertEqual((state["bot"]["stack"], state["bot"]["bet"], state["pot"]), (394, 3, 5))
        self.assertEqual((state["you"]["stack"], state["you"]["bet"]), (1, 2))
        self.assertEqual(state["legal"], {"fold": True, "call": 1, "raise": None})
        state = self.act(session, "call")
        self.assertIn(state["result"]["won"], (-3, 0, 3))
        self.check_record(session, state)

    def test_a_blind_that_takes_the_last_chip_ends_the_hand_at_once(self):
        for button in ("you", "bot"):
            with self.subTest(button=button):
                self.tearDown()
                self.setUp()
                session, state = self.deal(you=399, bot=1, button=button)
                small, big = ("you", "bot") if button == "you" else ("bot", "you")
                self.assertEqual(state["events"][0], {
                    "type": "blinds", "small": {"who": small, "amount": 1}, "big": {"who": big, "amount": 1},
                    "stacks": {"you": 399, "bot": 1}})
                self.assertEqual([event["type"] for event in state["events"]],
                                 ["blinds", "deal", "deal", "deal", "showdown", "result"])
                self.assertTrue(state["over"])
                self.assertEqual(len(state["board"]), 5)
                won = state["result"]["won"]
                self.assertIn(won, (-1, 0, 1))
                self.assertEqual(state["result"]["stacks"], {"you": 399 + won, "bot": 1 - won})
                self.assertEqual(state["match"]["winner"], "you" if won == 1 else None)
                self.assertEqual(session.bot.seen, [])
                self.check_record(session, state)

    def test_the_big_blind_all_in_still_leaves_the_button_a_choice(self):
        session, state = self.deal(you=398, bot=2)
        self.assertFalse(state["over"])
        self.assertEqual(state["legal"], {"fold": True, "call": 1, "raise": None})
        self.assertEqual((state["bot"]["stack"], state["bot"]["bet"], state["pot"]), (0, 2, 3))
        state = self.act(session, "call")
        self.assertEqual(state["events"][0],
                         {"type": "action", "who": "you", "action": "call", "amount": 1, "all_in": False, "pot": 4})
        self.assertIn(state["result"]["won"], (-2, 0, 2))
        self.check_record(session, state)


class Refusals(TableTest):
    def assert_refused(self, action, amount=None, status=400):
        before = self.get("/api/state")
        answer = self.act(action, amount, status=status)
        self.assertIn("detail", answer)
        self.assertEqual(self.get("/api/state"), before)

    def test_illegal_actions_and_amounts(self):
        self.start()
        self.assert_refused("raise", 3)    # the smallest raise is to 4
        self.assert_refused("raise", 201)  # more than the stack
        self.assert_refused("raise")       # no amount
        self.assert_refused("raise", 12.5)
        self.assert_refused("raise", "lots")
        self.assert_refused("dance")
        self.assert_refused("raise", -4)
        state = self.act("call")
        self.assertEqual(state["legal"]["call"], 0)
        self.assert_refused("fold")        # nothing to fold to
        state = self.act("raise", 198)  # the bot calls
        self.assertTrue(state["over"])
        self.assert_refused("call")        # the hand is over

    def test_a_raise_where_only_a_call_is_left(self):
        self.start(ShovingBot)
        state = self.act("call")  # the bot goes all-in
        self.assertEqual(state["legal"], {"fold": True, "call": 198, "raise": None})
        self.assert_refused("raise", 200)

    def test_unknown_session(self):
        self.start()
        self.session = "nobody"
        self.act("call", status=404)
        self.next(status=404)
        self.get("/api/state", status=404)
        self.get("/api/hands", status=404)
        self.get("/api/hands/1", status=404)

    def test_next_before_the_hand_is_over(self):
        self.start()
        before = self.get("/api/state")
        self.assertIn("detail", self.next(status=400))
        self.assertEqual(self.get("/api/state"), before)

    def test_a_full_table(self):
        def table(idle_hours):
            app = create_app(FakeTrained(CallingBot), self.store, web=self.folder,
                             most_sessions=2, idle_hours=idle_hours)
            client = TestClient(app)
            sessions = []
            for name in ["Dana", "Noa"]:
                answer = client.post("/api/session", json={"name": name})
                self.assertEqual(answer.status_code, 200, answer.text)
                sessions.append(answer.json()["session"])
            return client, sessions

        # Both sessions are in use, so a third person is refused and nothing is lost.
        client, sessions = table(idle_hours=12)
        answer = client.post("/api/session", json={"name": "Gal"})
        self.assertEqual(answer.status_code, 503)
        self.assertIn("full", answer.json()["detail"])
        for session in sessions:
            self.assertEqual(client.get("/api/state", params={"session": session}).status_code, 200)

        # Sessions that count as idle give their places away.
        client, sessions = table(idle_hours=0)
        answer = client.post("/api/session", json={"name": "Gal"})
        self.assertEqual(answer.status_code, 200, answer.text)
        for session in sessions:
            self.assertEqual(client.get("/api/state", params={"session": session}).status_code, 404)
        new = answer.json()["session"]
        self.assertEqual(client.get("/api/state", params={"session": new}).status_code, 200)

    def test_names(self):
        self.start()
        for name in ["", "   ", "x" * 41]:
            self.assertEqual(self.client.post("/api/session", json={"name": name}).status_code, 400)
        self.assertEqual(self.client.post("/api/session", json={}).status_code, 400)
        self.assertEqual(self.client.post("/api/session", content=b"{not json").status_code, 400)
        self.assertEqual(self.client.post("/api/session", json={"name": "x" * 40}).status_code, 200)


class Explain(TableTest):
    def test_explain_off_hides_reasons_and_folded_cards(self):
        state = self.start(FoldingBot, explain=False)
        self.assertFalse(state["explain"])
        self.act("raise", 6)
        record = self.get("/api/hands/1")
        self.assertIsNone(record["bot"])
        self.assertIsNone(record["reasons"])
        saved = self.store.hand(self.session, 1)
        self.assertEqual(len(saved["bot"]), 2)
        self.assertEqual(len(saved["reasons"]), 1)
        self.assertEqual(saved["reasons"][0]["street"], "preflop")

    def test_explain_off_still_shows_cards_at_a_showdown(self):
        self.start(explain=False)
        state = self.act("raise", 200)
        record = self.get("/api/hands/1")
        self.assertEqual(record["bot"], state["bot"]["cards"])
        self.assertIsNone(record["reasons"])

    def test_explain_on_shows_folded_cards_after_the_hand(self):
        self.start(FoldingBot)
        state = self.act("raise", 6)
        self.assertIsNone(state["bot"]["cards"])
        record = self.get("/api/hands/1")
        self.assertEqual(record["bot"], self.store.hand(self.session, 1)["bot"])
        self.assertEqual(len(record["reasons"]), 1)


class BotFailures(TableTest):
    def test_a_bot_that_raises_checks_or_folds(self):
        with self.assertLogs("table", "ERROR"):
            self.start(BrokenBot)
            state = self.act("call")   # the bot may check, so it checks, twice
            self.assertEqual([event.get("action") for event in state["events"]],
                             ["call", "check", None, "check"])
            state = self.act("bet", 10)  # now it has to pay, so it folds
        self.assertEqual(state["result"]["won"], 2)
        saved = self.store.hand(self.session, 1)
        bot_actions = [event for event in saved["events"] if event.get("who") == "bot"]
        self.assertEqual([event["action"] for event in bot_actions], ["check", "check", "fold"])
        self.assertTrue(all("out of luck" in event["error"] for event in bot_actions))
        self.assertEqual(saved["reasons"], [None, None, None])
        self.assertNotIn("error", str(state["events"]))

    def test_a_bot_that_plays_an_illegal_action(self):
        with self.assertLogs("table", "ERROR"):
            self.start(IllegalBot)
            state = self.act("raise", 8)
        self.assertEqual(state["events"][1]["action"], "fold")
        saved = self.store.hand(self.session, 1)
        self.assertIn("illegal", saved["events"][2]["error"])

    def test_a_bot_that_fails_to_watch_goes_on(self):
        with self.assertLogs("table", "ERROR"):
            self.start(BlindBot)
            state = self.act("call")
        self.assertEqual(state["events"][1]["action"], "check")
        self.assertFalse(state["over"])


class Page(TableTest):
    def test_the_page_is_served_and_an_empty_folder_is_fine(self):
        self.start()
        self.assertEqual(self.client.get("/").status_code, 404)
        with open(os.path.join(self.folder, "index.html"), "w") as file:
            file.write("<h1>table</h1>")
        answer = self.client.get("/")
        self.assertEqual(answer.status_code, 200)
        self.assertIn("<h1>table</h1>", answer.text)


class Soak(TableTest):
    def play_hand(self, state, rng, shown_legal):
        while not state["over"]:
            self.assertEqual(state["to_act"], "you")
            self.check_chips(state)
            legal = state["legal"]
            shown_legal.append(legal)
            roll = rng.random()
            if roll < 0.15 and legal["fold"]:
                state = self.act("fold")
            elif roll < 0.45 and legal["raise"]:
                smallest, largest = legal["raise"]["min"], legal["raise"]["max"]
                total = largest if rng.random() < 0.15 else rng.randint(smallest, largest)
                state = self.act(rng.choice(["bet", "raise"]), total)
            else:
                state = self.act("check" if legal["call"] == 0 else "call")
        self.check_chips(state)
        return state

    def check_chips(self, state):
        self.assertEqual(state["you"]["stack"] + state["bot"]["stack"] + state["pot"], 400)
        for who in ("you", "bot"):
            self.assertGreaterEqual(state[who]["stack"], 0)
            if not state["over"]:
                # Nobody has chips in front that the other side could not match.
                other = "bot" if who == "you" else "you"
                self.assertLessEqual(state[who]["bet"], state[other]["bet"] + state[other]["stack"])

    def test_many_random_hands(self):
        rng = random.Random(7)
        state = self.start(lambda: RandomBot(rng.random()))
        hands, total, showdowns = 2000, 0, 0
        held, match, wins, shortest = {"you": 200, "bot": 200}, 1, {"you": 0, "bot": 0}, 200
        for number in range(1, hands + 1):
            self.assertEqual((state["match"]["number"], state["events"][0]["stacks"]), (match, held))
            shortest = min(shortest, *held.values())
            shown_legal = []
            state = self.play_hand(state, rng, shown_legal)
            record = self.store.hand(self.session, number)
            self.assertEqual((record["match"], record["stacks"]), (match, held))
            payoffs = replay(record, shown_legal).payoffs()
            won = state["result"]["won"]
            self.assertEqual(payoffs[record["seats"]["you"]], won)
            total += won
            showdowns += state["result"]["showdown"]
            held = {"you": held["you"] + won, "bot": held["bot"] - won}
            self.assertEqual(state["result"]["stacks"], held)
            winner = "you" if held["bot"] == 0 else "bot" if held["you"] == 0 else None
            self.assertEqual(state["match"]["winner"], winner)
            if winner:
                wins[winner] += 1
                held, match = {"you": 200, "bot": 200}, match + 1
            self.assertEqual(state["match"]["wins"], wins)
            if number < hands:
                state = self.next()
        self.assertEqual(state["total"]["hands"], hands)
        self.assertEqual(state["total"]["won"], total)
        self.assertEqual(len(self.get("/api/hands")["hands"]), hands)
        self.assertGreater(showdowns, 100)
        # The matches went all the way down to the shortest stacks and ended many times.
        self.assertLessEqual(shortest, 3)
        self.assertGreater(min(wins.values()), 5)

    def test_several_people_at_once(self):
        self.start()
        app = self.client.app

        def play(seed, failures):
            try:
                client = TestClient(app)
                rng = random.Random(seed)
                session = client.post("/api/session", json={"name": f"p{seed}"}).json()["session"]
                for _ in range(40):
                    state = client.get("/api/state", params={"session": session}).json()
                    while not state["over"]:
                        action = "raise" if rng.random() < 0.3 and state["legal"]["raise"] else "call"
                        body = {"session": session, "action": action}
                        if action == "raise":
                            body["amount"] = state["legal"]["raise"]["max"]
                        answer = client.post("/api/action", json=body)
                        assert answer.status_code == 200, answer.text
                        state = answer.json()
                    client.post("/api/next", json={"session": session})
            except Exception as exc:
                failures.append(exc)

        failures = []
        threads = [threading.Thread(target=play, args=(seed, failures)) for seed in range(4)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(failures, [])


if __name__ == "__main__":
    unittest.main()
