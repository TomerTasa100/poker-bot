"""Exact measurements of a strategy. No sampling, and no code shared with the trainer.

A profile is {info set: [probability of each legal action]} for all players.

A game of two players gives `payoff`, the chips of the first one. A game of more gives
`payoffs`, a list with the chips of each.
"""

from collections import Counter, defaultdict
from fractions import Fraction


def _won(game, deal, history, player):
    """Chips that `player` wins in a finished hand."""
    if hasattr(game, "payoffs"):
        return game.payoffs(deal, history)[player]
    return game.payoff(deal, history) if player == 0 else -game.payoff(deal, history)


def expected_value(game, profile, player=0):
    """Average chips per hand for `player` when everyone follows the profile."""

    def value(deal, history):
        if game.is_terminal(history):
            return _won(game, deal, history, player)
        probabilities = profile[game.info_set(deal, history)]
        return sum(
            p * value(deal, history + a) for a, p in zip(game.actions(history), probabilities) if p
        )

    deals = Counter(game.deals())
    return Fraction(1, sum(deals.values())) * sum(n * value(deal, "") for deal, n in deals.items())


def best_response(game, profile, player):
    """The strategy that wins the most against the profile: {info set: probabilities}.

    The player cannot see the opponents' cards, so one action has to be chosen for
    all the deals that look the same. Each deal counts by how likely the opponents
    are to have played this way with it, which is how betting gives away information.
    """
    members = _info_set_members(game, profile, player)
    choice = {}

    def value(deal, history):
        """Chips for `player` from here on, choosing perfectly."""
        if game.is_terminal(history):
            return _won(game, deal, history, player)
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
    return expected_value(game, {**profile, **best_response(game, profile, player)}, player)


def deviation_gains(game, profile):
    """For each player of a game with `players`: the chips per hand that this player alone
    could gain by playing differently. All zero only at a Nash equilibrium.

    With more than two players this is the right question, and `exploitability` is not: a
    Nash equilibrium no longer promises a player anything if two others change their play.
    """
    return [
        best_response_value(game, profile, player) - expected_value(game, profile, player)
        for player in range(game.players)
    ]


def exploitability(game, profile):
    """Chips per hand a perfect opponent wins against the profile, averaged over
    both seats. Zero only at a Nash equilibrium.
    """
    return (best_response_value(game, profile, 0) + best_response_value(game, profile, 1)) / 2


def _info_set_members(game, profile, player):
    """For each of the player's info sets, the deals it could be, each weighted by
    how often it is dealt times how often the others' play leads there.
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
