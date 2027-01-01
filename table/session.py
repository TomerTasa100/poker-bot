"""One person's session against the bot: its matches, dealing, playing, and what the page is shown.

A session is a row of matches. Both sides start a match with `START` chips, and the
chips each side holds carry over from hand to hand. The match ends when one side holds
them all, and the next hand then starts a new match.

Nothing here knows about HTTP. `table/server.py` turns requests into calls on a `Session`
and its answers into JSON, as `table/api.md` describes.
"""

import json
import logging
import secrets
import threading
import time
from datetime import datetime, timezone

import holdem

from table.stacks import engine_total, raise_range, shown

START = 200  # chips of each side when a match begins
SMALL_BLIND, BIG_BLIND = 1, 2
SHUFFLE = secrets.SystemRandom()
log = logging.getLogger("table")


class Refused(Exception):
    """A request that cannot be carried out. The server answers it with status 400."""


class Session:
    """Matches between one person and one bot. Use it under `lock`."""

    def __init__(self, name, session, bot, store, explain=True):
        self.name, self.session = name, session
        self.bot, self.store, self.explain = bot, store, explain
        self.lock = threading.Lock()
        self.number = 0      # of the hand being played, from 1, counted over the whole session
        self.finished = 0    # hands that are over
        self.won = 0         # chips the person won in them
        self.match = 0       # of the match being played, from 1
        self.wins = {"you": 0, "bot": 0}  # matches that ended
        self.start_match()

    # The match

    def start_match(self):
        """Give both sides their starting chips and deal the first hand."""
        self.match += 1
        self.match_hands = 0  # hands of this match that are over
        self.stacks = {"you": START, "bot": START}  # outside the hand being played
        self.deal()

    def match_winner(self):
        """`"you"` or `"bot"` once one side holds every chip, and None until then."""
        if not self.hand.is_over:
            return None
        return "you" if self.stacks["bot"] == 0 else "bot" if self.stacks["you"] == 0 else None

    # The hand

    def deal(self):
        """Start the next hand. The person has the button in odd hands."""
        self.number += 1
        self.person_seat = 1 if self.number % 2 else 0
        self.bot_seat = 1 - self.person_seat
        self.deck = SHUFFLE.sample(holdem.DECK, len(holdem.DECK))
        self.before = dict(self.stacks)  # what each side holds as the hand begins
        stacks = [self.before[self.who(seat)] for seat in (0, 1)]
        self.hand = holdem.Hand(stacks, self.deck, SMALL_BLIND, BIG_BLIND)
        self.events, self.sent, self.reasons, self.result = [], 0, [], None
        try:
            self.bot.start_hand(self.bot_seat, list(stacks))
        except Exception:
            log.exception("the bot failed in start_hand")
        # A blind is what the player can pay of it and the other player can match.
        small = min(SMALL_BLIND, stacks[1], stacks[0])
        big = min(BIG_BLIND, stacks[0], stacks[1])
        self.events.append({
            "type": "blinds",
            "small": {"who": self.who(1), "amount": small},
            "big": {"who": self.who(0), "amount": big},
            "stacks": dict(self.before),
        })
        self.note_board(0)
        if self.hand.is_over:
            self.finish()  # The blinds took a player's last chips.
        else:
            self.let_the_bot_play()

    def next_hand(self):
        """Deal the next hand, which is the first hand of a new match after a match ended."""
        if not self.hand.is_over:
            raise Refused("the hand is not over yet")
        if self.match_winner():
            self.start_match()
        else:
            self.deal()

    def who(self, seat):
        return "you" if seat == self.person_seat else "bot"

    def person_acts(self, action, amount=None):
        """Play the person's action, then the bot's, until it is the person's turn or the end."""
        hand = self.hand
        if hand.is_over:
            raise Refused("the hand is over")
        action = {"check": "call", "bet": "raise"}.get(action, action)
        may_fold, limits = hand.legal_actions()[0], raise_range(hand)
        if action == "fold" and not may_fold:
            raise Refused("there is nothing to fold to, check instead")
        if action == "raise":
            if limits is None:
                raise Refused("there is no bet or raise here, only call or fold")
            if amount is None:
                raise Refused("a bet or a raise needs an amount")
            if not limits[0] <= amount <= limits[1]:
                raise Refused(f"a bet or a raise here is to {limits[0]} up to {limits[1]}, not {amount}")
        elif action not in ("fold", "call"):
            raise Refused(f"unknown action {action!r}: use fold, check, call, bet or raise")
        amount = amount if action == "raise" else 0

        try:
            self.bot.saw(hand.copy(), action, amount)
        except Exception:
            log.exception("the bot failed in saw")
        self.play(self.person_seat, action, amount)
        self.let_the_bot_play()

    def let_the_bot_play(self):
        while not self.hand.is_over and self.hand.player_to_act == self.bot_seat:
            self.bot_acts()

    def bot_acts(self):
        """Ask the bot for its action. A bot that fails checks when it can and folds otherwise."""
        hand = self.hand
        error = None
        start = time.perf_counter()
        try:
            action, amount, reason = self.bot.act(hand.copy())
            json.dumps(reason)  # It is saved with the hand, so it must be plain data.
            if not is_legal(hand, action, amount):
                error = f"illegal action from the bot: {action!r} {amount!r}"
                log.error(error)
        except Exception as exc:
            error = f"the bot failed: {type(exc).__name__}: {exc}"[:200]
            log.exception("the bot failed in act")
        noted = {"ms": round((time.perf_counter() - start) * 1000, 3)}
        if error:
            check_is_free = hand.legal_actions()[1] == 0
            action, amount, reason = ("call" if check_is_free else "fold"), 0, None
            noted["error"] = error
        self.reasons.append(reason)
        self.play(self.bot_seat, action, amount if action == "raise" else 0, noted)

    def play(self, seat, action, amount, noted=None):
        """Play a legal action on the hand and note everything that follows from it.

        `amount` is a total of `raise_range`. `noted` goes into the saved event only: the
        bot's thinking time and its error.
        """
        hand = self.hand
        _, to_call, _ = hand.legal_actions()
        street, cards_out, bets, stack = hand.street, len(hand.board), hand.bets, hand.stacks[seat]
        if action == "fold":
            hand.fold()
            name, chips = "fold", 0
        elif action == "call":
            hand.call()
            name, chips = ("call", min(to_call, stack)) if to_call else ("check", 0)
        else:
            hand.raise_to(engine_total(hand, amount))
            first_chips = street != "preflop" and max(bets) == 0
            name, chips = ("bet" if first_chips else "raise"), amount
        stacks, _, pot = shown(hand)
        event = {
            "type": "action",
            "who": self.who(seat),
            "action": name,
            "amount": chips,
            "all_in": action != "fold" and stacks[seat] == 0,
            "pot": pot,
            **(noted or {}),
        }
        self.events.append(event)
        self.note_board(cards_out)
        if hand.is_over:
            self.finish()

    def note_board(self, cards_out):
        """Note the board cards that came out since there were `cards_out` of them."""
        board = self.hand.board
        for street, start, end in (("flop", 0, 3), ("turn", 3, 4), ("river", 4, 5)):
            if cards_out < end <= len(board):
                self.events.append({"type": "deal", "street": street, "cards": board[start:end]})

    def finish(self):
        hand = self.hand
        payoffs = hand.payoffs()
        won = payoffs[self.person_seat]
        showdown = not hand.has_folded(0) and not hand.has_folded(1)
        if showdown:
            self.events.append({
                "type": "showdown",
                "you": self.cards_shown(self.person_seat),
                "bot": self.cards_shown(self.bot_seat),
            })
        winner = "you" if won > 0 else "bot" if won < 0 else "split"
        self.stacks = {who: self.before[who] + payoffs[seat]
                       for who, seat in (("you", self.person_seat), ("bot", self.bot_seat))}
        self.result = {"winner": winner, "won": won, "showdown": showdown, "stacks": dict(self.stacks)}
        self.events.append({"type": "result", **self.result})
        self.finished += 1
        self.match_hands += 1
        self.won += won
        match_winner = self.match_winner()
        if match_winner:
            self.wins[match_winner] += 1
        self.store.save(self.record())

    def cards_shown(self, seat):
        cards = self.hand.hole_cards(seat)
        return {"cards": cards, "hand": holdem.rank_hand(cards + self.hand.board)[1]}

    # What is shown and saved

    def state(self, with_events=True):
        """The `State` of `table/api.md`. The events in it are not sent again."""
        hand = self.hand
        over = hand.is_over
        if over:
            # The pot has been paid out.
            stacks = [self.stacks[self.who(seat)] for seat in (0, 1)]
            bets, pot, legal = [0, 0], 0, None
        else:
            stacks, bets, pot = shown(hand)
            may_fold, to_call, _ = hand.legal_actions()
            limits = raise_range(hand)
            raise_to = {"min": limits[0], "max": limits[1]} if limits else None
            legal = {"fold": may_fold, "call": to_call, "raise": raise_to}
        events = []
        if with_events:
            events = [public(event) for event in self.events[self.sent:]]
            self.sent = len(self.events)
        showdown = over and self.result["showdown"]
        return {
            "hand": self.number,
            "button": self.who(1),
            "street": hand.street,
            "board": hand.board,
            "pot": pot,
            "you": {
                "cards": hand.hole_cards(self.person_seat),
                "stack": stacks[self.person_seat],
                "bet": bets[self.person_seat],
            },
            "bot": {
                "cards": hand.hole_cards(self.bot_seat) if showdown else None,
                "stack": stacks[self.bot_seat],
                "bet": bets[self.bot_seat],
            },
            "to_act": None if over else "you",
            "legal": legal,
            "events": events,
            "over": over,
            "result": self.result,
            "match": {
                "number": self.match,
                "hands": self.match_hands,
                "stacks": dict(self.stacks),
                "winner": self.match_winner(),
                "wins": dict(self.wins),
            },
            "total": {
                "hands": self.finished,
                "won": self.won,
                "per_100": round(self.won / BIG_BLIND / self.finished * 100, 1) if self.finished else 0.0,
            },
            "explain": self.explain,
        }

    def record(self):
        """Everything about a finished hand, for the store."""
        hand = self.hand
        return {
            "name": self.name,
            "session": self.session,
            "hand": self.number,
            "match": self.match,
            "played_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "button": self.who(1),
            "seats": {"you": self.person_seat, "bot": self.bot_seat},
            "stacks": dict(self.before),
            "blinds": [SMALL_BLIND, BIG_BLIND],
            "you": hand.hole_cards(self.person_seat),
            "bot": hand.hole_cards(self.bot_seat),
            "board": hand.board,
            "full_board": self.deck[4:9],
            "events": self.events,
            "result": self.result,
            "reasons": self.reasons,
            "bot_version": str(getattr(self.bot, "version", "")),
        }


def is_legal(hand, action, amount):
    may_fold, limits = hand.legal_actions()[0], raise_range(hand)
    if action == "fold":
        return may_fold
    if action == "call":
        return True
    if action == "raise":
        return (limits is not None and type(amount) is int
                and limits[0] <= amount <= limits[1])
    return False


def public(event):
    """An event as the page gets it while the hand is played: without the bot's timing."""
    return {key: value for key, value in event.items() if key not in ("ms", "error")}


def public_record(record, explain):
    """The `HandRecord` of `table/api.md`, from what the store saved."""
    showdown = record["result"]["showdown"]
    return {
        "hand": record["hand"],
        "match": record["match"],
        "button": record["button"],
        "played_at": record["played_at"],
        "stacks": record["stacks"],
        "you": record["you"],
        "bot": record["bot"] if explain or showdown else None,
        "board": record["board"],
        "events": [{key: value for key, value in event.items() if key != "error"}
                   for event in record["events"]],
        "result": record["result"],
        "reasons": record["reasons"] if explain else None,
    }


def summary(record):
    """The `HandSummary` of `table/api.md`."""
    return {
        "hand": record["hand"],
        "match": record["match"],
        "button": record["button"],
        "you": record["you"],
        "board": record["board"],
        "won": record["result"]["won"],
        "showdown": record["result"]["showdown"],
    }
