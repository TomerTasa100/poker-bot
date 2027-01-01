"""The trained bot at a real table.

The bot learned a reduced game: a short menu of bet sizes, and hands in groups. A real
opponent bets any amount. `TableBot` follows a real hand, keeps its place in the reduced
game, and answers with a real action.

The server uses it like this, and nothing else of it:

    trained = Trained()                    # once, shared by every table
    bot = trained.new_bot()                # one for each table
    bot.start_hand(seat, stacks)           # the bot's seat in the new holdem.Hand, and the
                                           # chips of both seats before the blinds
    while not hand.is_over:
        if hand.player_to_act == seat:
            action, amount, reason = bot.act(hand)
        else:
            action, amount = ...           # from the person
            bot.saw(hand, action, amount)  # before the action is played on `hand`
        ...                                # the server plays the action on `hand`

An action is "fold", "call" (which is also a check) or "raise". `amount` is the total
that the bet reaches in this betting round, as `holdem.Hand.raise_to` takes it, and 0
for a fold or a call. `reason` is the `Reason` of `table/api.md`.

Stacks of any size
------------------

The two players rarely hold the same chips, and a hand is played for the smaller stack:
350 against 50 is the same hand as 50 against 50. The bot has one trained strategy for
each stack size of `train_depths.py`, and plays every hand with the one trained for the
stack nearest to the smaller of the two. Its bets stop at what the opponent can match
(`table/stacks.py`), and that amount is its all-in.

The real stack is seldom exactly a trained one, so the chips behind differ between the
real hand and the reduced game. That is one more way for the two to fall out of step,
and the rules below cover it as they cover a bet that was read as another size.

How the bot keeps its place
---------------------------

Its place in the reduced game is the list of menu actions played so far. Every real
action becomes one menu action:

- A fold is a fold, and a check or a call is a call.
- A real bet or raise of the opponent is read as a size on the menu with the mapping of
  `table/translate.py`. A real all-in is always read as all-in, and a raise is read as a
  call ("no raise") when it lands there, or when the menu has no raise at all.
- The bot's own menu action is turned into real chips: the same part of the real pot,
  moved inside the legal range. All-in stays all-in.

After a bet was read as another size, the reduced game and the real hand hold different
pots, and the two can fall out of step. The rules for that:

1. The bot plays its trained strategy only when the two agree: the reduced game is at a
   decision of the bot, on the same street, and the bot has chips to call in both or in
   neither. Otherwise it is "off the tree" for this decision.
2. Off the tree, the bot never bets. With nothing to call it checks. Facing a bet it
   calls when its hand's strength (its chance to beat a random hand) is at least the
   price of the call (the call as a part of the pot after calling) plus a margin of
   0.1, and folds otherwise. The `Reason` says `"off_tree"`.
3. A real bet that leaves chips behind but is read as all-in costs less than the
   all-in the strategy answers. When the strategy folds to it, the bot still calls if
   its strength beats the real price plus a margin of 0.3, and the `Reason` says
   `"off_tree"`. Without this rule a player who bets three pots at every chance,
   whatever his cards, broke even against the bot; with a margin of 0.1, a player who
   bets 1.5 pots with strong hands only won 70 big blinds per 100 hands from it.
4. When the strategy itself calls such a bet, it chose to play for all its chips. The
   reduced hand then waits only for the cards while the real one goes on, and the bot
   checks and calls every bet to the showdown. After a call made by rule 3 the reduced
   hand has ended too, and the bot follows rule 2 for the rest of the hand.
5. Once the real hand reaches a new street, a reduced game that is still on an earlier
   street is moved on with calls. This is the case of a real bet read as a check that
   the bot called: the call closes the real round, and the reduced round closes with a
   check.
6. A reduced game that is a street ahead (a real raise read as a call closed the reduced
   round, but the bot still has to answer it) waits, untouched, until the real hand
   reaches that street. The bot's answer off the tree is a call or a fold, so the real
   round closes right after it and the two are in step again.
7. While off the tree, the opponent's actions do not move the reduced game. A reduced
   game that has ended (rule 4, or a river raise read as a call) stays ended, and every
   later decision of that hand is off the tree.
"""

import hashlib
import math
import os
import random
import re

import holdem

from table.stacks import raise_range, shown
from table.translate import share, translate

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STREETS = ["preflop", "flop", "turn", "river"]
# The reduced game follows only the betting, so its cards do not matter.
ANY_CARDS = holdem.DECK[:9]
# Off the tree, a call needs this much more strength than its price.
MARGIN = 0.1
# Against a bet read as all-in that is not all-in (rule 3), chosen with measure_translation.py.
SHORT_ALL_IN_MARGIN = 0.3
# Two sizes closer than this are the same size.
SAME = 1e-9


def full_path(path):
    return path if os.path.isabs(path) else os.path.join(ROOT, path)


class Spot:
    """A place in the reduced game, reached by a list of menu actions."""

    def __init__(self, game, path, hand):
        self.hand = hand  # a holdem.Hand that holds the chips of the reduced game
        self.over = hand.is_over
        if self.over:
            return
        decision = game.decision(list(path))
        self.player = decision["player"]
        self.street = STREETS.index(decision["street"])
        self.pot = decision["pot"]
        self.to_call = decision["to_call"]
        self.moves = decision["moves"]
        self.fold = next((i for i, move in enumerate(self.moves) if move[0] == "fold"), None)
        self.call = next(i for i, move in enumerate(self.moves) if move[0] == "call")
        price = hand.bets[self.player] + self.to_call
        # Each raise as a part of the pot, the last raise being all-in.
        self.shares = [
            share(total, price, self.pot + self.to_call) if kind == "raise" else None
            for kind, total in self.moves
        ]
        self.all_in = len(self.moves) - 1 if self.moves[-1][0] == "raise" else None


class Depth:
    """The strategy trained for one stack size, and the spots of its reduced game."""

    def __init__(self, game, strategy):
        self.game, self.strategy, self.stack = game, strategy, game.stack
        self.spots = {(): Spot(game, (), holdem.Hand([self.stack, self.stack], ANY_CARDS))}

    def spot(self, path):
        """The `Spot` reached by `path`, a tuple of menu actions. Each is made once."""
        spot = self.spots.get(path)
        if spot is None:
            parent = self.spot(path[:-1])
            kind, total = parent.moves[path[-1]]
            hand = parent.hand.copy()
            if kind == "fold":
                hand.fold()
            elif kind == "call":
                hand.call()
            else:
                hand.raise_to(total)
            spot = self.spots[path] = Spot(self.game, path, hand)
        return spot


class Trained:
    """What every table shares: the hand groups and the trained strategies, loaded once.

    `strategies` is the folder of `train_depths.py`, with one file `bot-NNN.bin` for each
    stack size NNN that was trained. `only` keeps just those stack sizes, for measuring
    what the others add.
    """

    def __init__(self, buckets="data/buckets.bin", strategies="data/depths", only=None):
        folder = full_path(strategies)
        files = {}
        for name in os.listdir(folder) if os.path.isdir(folder) else []:
            named = re.fullmatch(r"bot-(\d+)\.bin", name)
            if named and (only is None or int(named[1]) in only):
                files[int(named[1])] = os.path.join(folder, name)
        if not files:
            raise FileNotFoundError(f"there is no trained strategy in {folder}: run train_depths.py")
        self.depths, self.game, version = {}, None, hashlib.sha1()
        for stack in sorted(files):
            # The hand groups are loaded once, and every other stack size shares them.
            game = self.game.with_stack(stack) if self.game else holdem.Game(full_path(buckets), stack)
            self.game = self.game or game
            self.depths[stack] = Depth(game, holdem.Strategy(game, files[stack]))
            with open(files[stack], "rb") as file:
                version.update(file.read())
        self.version = version.hexdigest()[:12]
        self.equity = [self.game.equity(street) for street in range(4)]
        # A group's number in a `Reason` is its place from the weakest. After the flop that
        # is the bucket itself, but before the flop buckets are numbered by their cards.
        self.group = []
        for equity in self.equity:
            by_strength = sorted(range(len(equity)), key=lambda bucket: equity[bucket])
            group = [0] * len(equity)
            for place, bucket in enumerate(by_strength):
                group[bucket] = place
            self.group.append(group)

    def depth(self, stacks):
        """The `Depth` to play a hand with: the one trained nearest to the smaller stack.

        Nearest as a ratio, so 50 chips are nearer to 60 than to 40.
        """
        smaller = max(1, min(stacks))
        return min(self.depths.values(), key=lambda depth: abs(math.log(depth.stack / smaller)))

    def new_bot(self, seed=None):
        """A `TableBot` for one table. A seed makes its choices repeatable."""
        return TableBot(self, seed)


class TableBot:
    version = ""  # names the strategy file, and is saved with every hand

    def __init__(self, trained, seed=None):
        self.trained = trained
        self.version = trained.version
        self.rng = random.Random(seed)
        self.start_hand(0, [max(trained.depths)] * 2)

    def start_hand(self, seat, stacks):
        """A new hand begins. Seat 0 is the big blind and seat 1 the button.

        `stacks` holds the chips of both seats before the blinds.
        """
        self.seat = seat
        self.depth = self.trained.depth(stacks)
        self.path = ()
        self.read = None  # what the opponent's last action was read as, if it was off the menu
        self.committed = False  # the strategy called a bet read as all-in that was not all-in

    def saw(self, hand, action, amount=0):
        """The opponent is about to play this action on `hand`."""
        spot = self.catch_up(hand)
        self.read = None
        if not self.in_step(spot, hand):
            return
        if action == "fold" and spot.fold is not None:
            choice = spot.fold
        elif action in ("raise", "bet") and hand.legal_actions()[2] is not None:
            choice, self.read = self.read_bet(spot, hand, amount)
        else:
            choice = spot.call
        self.path += (choice,)

    def act(self, hand):
        """The bot's own action on `hand`: (action, amount, reason)."""
        spot = self.catch_up(hand)
        street = STREETS.index(hand.street)
        cards, board = hand.hole_cards(self.seat), hand.board
        bucket = self.trained.game.bucket(cards, board)
        strength = self.trained.equity[street][bucket]
        to_call = hand.legal_actions()[1]
        reason = {
            "street": hand.street,
            "cards": cards,
            "board": board,
            "group": self.trained.group[street][bucket],
            "groups": len(self.trained.equity[street]),
            "strength": round(strength, 3),
            "pot": shown(hand)[2],
            "to_call": to_call,
            "read": self.read,
            "note": None,
            "depth": self.depth.stack,
        }
        if self.in_step(spot, hand):
            chances = self.depth.strategy.probabilities(list(self.path), bucket)
            choice = self.rng.choices(range(len(chances)), weights=chances)[0]
            actions = [self.real_action(spot, i, hand) for i in range(len(spot.moves))]
            if self.read is not None and self.read["as_all_in"]:
                # The real bet leaves chips behind, so the real price is lower than all-in.
                if choice == spot.call:
                    self.committed = True
                elif self.worth_a_call(hand, strength, SHORT_ALL_IN_MARGIN):
                    choice = spot.call
                    reason["note"] = "off_tree"
            self.path += (choice,)
        else:
            actions = [("call", 0)]
            if to_call > 0:
                actions.insert(0, ("fold", 0))
            calls = to_call == 0 or self.committed or self.worth_a_call(hand, strength, MARGIN)
            pick = "call" if calls else "fold"
            chances = [1.0 if action == pick else 0.0 for action, _ in actions]
            choice = [action for action, _ in actions].index(pick)
            reason["note"] = "off_tree"
        reason["options"], reason["chosen"] = options(hand, actions, chances, choice)
        self.read = None
        action, amount = actions[choice]
        return action, amount, reason

    def catch_up(self, hand):
        """The bot's `Spot`, after moving a reduced game that is behind the real street on."""
        street = STREETS.index(hand.street)
        spot = self.depth.spot(self.path)
        while not spot.over and spot.street < street:
            self.path += (spot.call,)
            spot = self.depth.spot(self.path)
        return spot

    def in_step(self, spot, hand):
        """Whether the reduced game is at the same decision as the real hand."""
        if spot.over:
            return False
        to_call = hand.legal_actions()[1]
        return (
            spot.player == hand.player_to_act
            and spot.street == STREETS.index(hand.street)
            and (spot.to_call > 0) == (to_call > 0)
        )

    def read_bet(self, spot, hand, amount):
        """(the menu action that a real raise to `amount` is read as, the `Read` or None)."""
        seat = hand.player_to_act
        to_call = hand.legal_actions()[1]
        _, all_in = raise_range(hand)
        price = hand.bets[seat] + to_call
        pot = hand.pot + to_call
        sizes, choices = [0.0], [spot.call]
        if spot.all_in is not None:
            biggest = share(all_in, price, pot)
            for i, size in enumerate(spot.shares):
                if size is not None and i != spot.all_in and size < biggest:
                    sizes.append(size)
                    choices.append(i)
            sizes.append(biggest)
            choices.append(spot.all_in)
        bet = share(min(max(amount, price), all_in), price, pot)
        place = translate(bet, sizes, self.rng)
        choice = choices[place]
        if abs(bet - sizes[place]) < SAME:
            return choice, None
        as_share = spot.shares[choice] if choice != spot.call else 0.0
        return choice, {
            "share": round(bet, 3),
            "as_share": round(as_share, 3),
            "as_all_in": choice == spot.all_in,
            "menu": [
                round(size, 3)
                for i, size in enumerate(spot.shares)
                if size is not None and i != spot.all_in
            ],
        }

    def real_action(self, spot, choice, hand):
        """A menu action of the bot in real chips: ("fold" or "call", 0) or ("raise", total)."""
        kind, _ = spot.moves[choice]
        to_call = hand.legal_actions()[1]
        limits = raise_range(hand)
        if kind != "raise":
            return kind, 0
        if limits is None:
            return "call", 0
        smallest, all_in = limits
        if choice == spot.all_in:
            return "raise", all_in
        price = hand.bets[self.seat] + to_call
        size = self.resize(spot.shares[choice])
        total = price + int(size * (hand.pot + to_call) + 0.5)
        return "raise", min(max(total, smallest), all_in)

    def resize(self, size):
        """The part of the pot that the bot bets for a size on its menu: the same one.

        A test opponent changes this to bet other sizes than it learned.
        """
        return size

    def worth_a_call(self, hand, strength, margin):
        """Whether the hand's strength beats the price of the call by `margin`."""
        to_call = hand.legal_actions()[1]
        return strength >= to_call / (shown(hand)[2] + to_call) + margin


def options(hand, actions, chances, choice):
    """(the `options` of a `Reason`, the place of the chosen one).

    Menu actions that come out as the same real action are one option.
    """
    seat = hand.player_to_act
    to_call = hand.legal_actions()[1]
    street = STREETS.index(hand.street)
    stack, already_in = hand.stacks[seat], hand.bets[seat]
    total = sum(chances)
    merged, places = [], {}
    for i, (action, amount) in enumerate(actions):
        if action == "fold":
            option = {"action": "fold", "amount": 0, "all_in": False}
        elif action == "call":
            name = "call" if to_call > 0 else "check"
            option = {"action": name, "amount": to_call, "all_in": to_call > 0 and to_call == stack}
        else:
            name = "bet" if street > 0 and to_call == 0 else "raise"
            option = {"action": name, "amount": amount, "all_in": amount - already_in == stack}
        key = (option["action"], option["amount"])
        if key not in places:
            places[key] = len(merged)
            option["chance"] = 0.0
            merged.append(option)
        merged[places[key]]["chance"] += chances[i] / total
        if i == choice:
            chosen = places[key]
    return merged, chosen
