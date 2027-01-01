"""A simple stand-in for the trained bot, so the table can be tried without it.

    .venv/bin/python play.py --stand-in

It checks or calls half the time and otherwise picks one of a few legal actions at random.
It learns nothing and reads nothing, but it answers exactly as `table/bot.py` does,
`Reason` included, so the page and the server work with it as with the real bot.
"""

import random

import holdem

from table.stacks import raise_range, shown


class StandIn:
    """Takes the place of `table.bot.Trained`."""

    def new_bot(self, seed=None):
        return StandInBot(seed)


class StandInBot:
    version = "stand-in"

    def __init__(self, seed=None):
        self.rng = random.Random(seed)
        self.seat = None

    def start_hand(self, seat, stacks):
        self.seat = seat

    def saw(self, hand, action, amount=0):
        pass

    def act(self, hand):
        may_fold, to_call, _ = hand.legal_actions()
        limits, pot = raise_range(hand), shown(hand)[2]
        options = []
        if may_fold:
            options.append({"action": "fold", "amount": 0, "all_in": False})
        stack, already_in, top_bet = hand.stacks[self.seat], hand.bets[self.seat], max(hand.bets)
        if to_call:
            call = {"action": "call", "amount": min(to_call, stack), "all_in": to_call >= stack}
        else:
            call = {"action": "check", "amount": 0, "all_in": False}
        options.append(call)
        if limits:
            smallest, largest = limits
            name = "bet" if hand.street != "preflop" and top_bet == 0 else "raise"
            pot_after_call = pot + to_call
            sizes = {smallest, top_bet + pot_after_call // 2, top_bet + pot_after_call, largest}
            for total in sorted(size for size in sizes if smallest <= size <= largest):
                options.append({"action": name, "amount": total, "all_in": total - already_in >= stack})

        # Half the time a check or a call; the other half is shared by every option.
        share = 0.5 / len(options)
        for option in options:
            option["chance"] = share + (0.5 if option is call else 0)
        chosen = self.rng.choices(range(len(options)), [option["chance"] for option in options])[0]

        cards = hand.hole_cards(self.seat)
        strength = self.strength(cards, hand.board)
        reason = {
            "street": hand.street,
            "cards": cards,
            "board": hand.board,
            "group": min(int(strength * 10), 9),
            "groups": 10,
            "strength": round(strength, 2),
            "pot": pot,
            "to_call": to_call,
            "read": None,
            "options": options,
            "chosen": chosen,
            "note": None,
        }
        picked = options[chosen]
        if picked["action"] in ("bet", "raise"):
            return "raise", picked["amount"], reason
        return ("fold" if picked["action"] == "fold" else "call"), 0, reason

    def strength(self, cards, board, deals=100):
        """The chance to beat a random hand once the board is complete, by dealing it out."""
        rest = [card for card in holdem.DECK if card not in cards and card not in board]
        score = 0.0
        for _ in range(deals):
            drawn = self.rng.sample(rest, 2 + 5 - len(board))
            other, full_board = drawn[:2], board + drawn[2:]
            mine = holdem.rank_hand(cards + full_board)[0]
            theirs = holdem.rank_hand(other + full_board)[0]
            score += 1.0 if mine > theirs else 0.5 if mine == theirs else 0.0
        return score / deals
