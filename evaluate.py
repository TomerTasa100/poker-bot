"""Exact measurements of a strategy. No sampling, and no code shared with the trainer.

A profile is {info set: [probability of each legal action]} for both players.
"""

from collections import Counter, defaultdict
from fractions import Fraction


def expected_value(game, profile):
    """Average chips per hand for the first player when both follow the profile."""

    def value(deal, history):
        if game.is_terminal(history):
            return game.payoff(deal, history)
        probabilities = profile[game.info_set(deal, history)]
        return sum(
            p * value(deal, history + a) for a, p in zip(game.actions(history), probabilities) if p
        )

    deals = Counter(game.deals())
    return Fraction(1, sum(deals.values())) * sum(n * value(deal, "") for deal, n in deals.items())


def best_response(game, profile, player):
    """The strategy that wins the most against the profile: {info set: probabilities}.

    The player cannot see the opponent's card, so one action has to be chosen for
    all the deals that look the same. Each deal counts by how likely the opponent
    is to have played this way with it, which is how betting gives away information.
    """
    sign = 1 if player == 0 else -1
    members = _info_set_members(game, profile, player)
    choice = {}

    def value(deal, history):
        """Chips for `player` from here on, choosing perfectly."""
        if game.is_terminal(history):
            return sign * game.payoff(deal, history)
        key = game.info_set(deal, history)
        actions = game.actions(history)
        if game.player_to_act(history) == player:
            return value(deal, history + actions[best_action(key, history)])
        return sum(p * value(deal, history + a) for a, p in zip(actions, profile[key]) if p)

    def best_action(key, history):
        if key not in choice:
            totals = [
                sum(weight * value(deal, history + action) for deal, weight in members[key])
                for action in game.actions(history)
            ]
            choice[key] = totals.index(max(totals))
        return choice[key]

    histories = {}
    for deal in set(game.deals()):
        _collect_histories(game, deal, "", player, histories)
    return {
        key: [int(i == best_action(key, history)) for i in range(len(game.actions(history)))]
        for key, history in histories.items()
    }


def best_response_value(game, profile, player):
    """Most chips per hand that `player` can win against the profile."""
    sign = 1 if player == 0 else -1
    return sign * expected_value(game, {**profile, **best_response(game, profile, player)})


def exploitability(game, profile):
    """Chips per hand a perfect opponent wins against the profile, averaged over
    both seats. Zero only at a Nash equilibrium.
    """
    return (best_response_value(game, profile, 0) + best_response_value(game, profile, 1)) / 2


def _info_set_members(game, profile, player):
    """For each of the player's info sets, the deals it could be, each weighted by
    how often it is dealt times how often the opponent's play leads there.
    """
    members = defaultdict(list)

    def visit(deal, history, weight):
        if game.is_terminal(history):
            return
        key = game.info_set(deal, history)
        actions = game.actions(history)
        if game.player_to_act(history) == player:
            members[key].append((deal, weight))
            for action in actions:
                visit(deal, history + action, weight)
        else:
            for action, p in zip(actions, profile[key]):
                visit(deal, history + action, weight * p)

    for deal, count in Counter(game.deals()).items():
        visit(deal, "", count)
    return members


def _collect_histories(game, deal, history, player, found):
    if game.is_terminal(history):
        return
    if game.player_to_act(history) == player:
        found[game.info_set(deal, history)] = history
    for action in game.actions(history):
        _collect_histories(game, deal, history + action, player, found)
