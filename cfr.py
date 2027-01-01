"""Counterfactual Regret Minimization (CFR), learning by self-play.

Every information set keeps two running totals:
    regret_sum    how much better each action would have been than what we played
    strategy_sum  how often we played each action, over all iterations

The strategy used in an iteration comes from the regrets. The strategy that
converges to the equilibrium is the average over all iterations.

The trainer knows nothing about any particular game. It only asks the game for its
deals, legal actions, information sets and payoffs, so the same code learns them all.
"""

from collections import Counter


class CFRTrainer:
    def __init__(self, game):
        self.game = game
        self.deals = Counter(game.deals())  # {deal: how many times it occurs}
        self.regret_sum = {}
        self.strategy_sum = {}
        self._strategy = {}  # strategies in use during the current iteration

    def train(self, iterations):
        for _ in range(iterations):
            self._strategy.clear()
            for deal, count in self.deals.items():
                self._walk(deal, "", (count, count))

    def average_strategy(self):
        """The learned bot: {info set: [probability of each legal action]}."""
        return {key: _normalize(total) for key, total in sorted(self.strategy_sum.items())}

    def _walk(self, deal, history, reach):
        """Visit one node of the game tree. Returns its value for the first player.

        reach[i] is the probability that player i's own choices lead to this node,
        times the number of times this deal occurs.
        """
        if self.game.is_terminal(history):
            return self.game.payoff(deal, history)

        player = self.game.player_to_act(history)
        key = self.game.info_set(deal, history)
        actions = self.game.actions(history)
        strategy = self._current_strategy(key, len(actions))

        action_values = []
        for action, probability in zip(actions, strategy):
            next_reach = list(reach)
            next_reach[player] *= probability
            action_values.append(self._walk(deal, history + action, next_reach))
        node_value = sum(p * v for p, v in zip(strategy, action_values))

        # The second player wants the first player's value to be low.
        sign = 1 if player == 0 else -1
        for i, action_value in enumerate(action_values):
            regret = sign * (action_value - node_value)
            # Weighted by the opponent's reach only: "how much would this have
            # mattered if I had tried to get here?" That is the counterfactual part.
            self.regret_sum[key][i] += reach[1 - player] * regret
            self.strategy_sum[key][i] += reach[player] * strategy[i]
        return node_value

    def _current_strategy(self, key, action_count):
        """Regret matching: play each action in proportion to its positive regret."""
        if key not in self._strategy:
            regrets = self.regret_sum.setdefault(key, [0.0] * action_count)
            self.strategy_sum.setdefault(key, [0.0] * action_count)
            self._strategy[key] = _normalize([max(r, 0.0) for r in regrets])
        return self._strategy[key]


def _normalize(weights):
    total = sum(weights)
    if total <= 0:
        return [1.0 / len(weights)] * len(weights)
    return [w / total for w in weights]
