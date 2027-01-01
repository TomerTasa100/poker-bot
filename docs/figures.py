"""Draw the charts and diagrams of README.md, each in a light and a dark version, into docs/img.

    .venv/bin/python docs/figures.py

The numbers come from the result files in data/, from a short Kuhn training that runs
here, and from the trained bot itself (data/buckets.bin, data/bot.bin and the strategies in data/depths).
Without those files the charts that show the bot's play are left as they are.
"""

import json
import math
import os
import sys
from html import escape

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data")
OUT = os.path.join(ROOT, "docs", "img")
sys.path.insert(0, ROOT)

THEMES = {
    "light": dict(surface="#ffffff", ink="#191919", soft="#666666", grid="#e7e7e7", axis="#c2c2c2",
                  series=["#257de0", "#f47230", "#00b894", "#f2a600"],
                  steps=["#84b9f3", "#519ced", "#2370cd", "#1757ac", "#0e3d7e"],
                  on_steps=["#0b0b0b", "#0b0b0b", "#ffffff", "#ffffff", "#ffffff"],
                  heat=["#f4f8fd", "#cce3fd", "#9dc8f7", "#6aabf1", "#338ced", "#2370cd", "#1757ac", "#0e3d7e"]),
    "dark": dict(surface="#0d1117", ink="#efefef", soft="#9c9c9c", grid="#262c36", axis="#474747",
                 series=["#338ced", "#e76624", "#00a888", "#d28e05"],
                 steps=["#1757ac", "#2370cd", "#338ced", "#6aabf1", "#b6d5f8"],
                 on_steps=["#ffffff", "#ffffff", "#0b0b0b", "#0b0b0b", "#0b0b0b"],
                 heat=["#161b24", "#0f2f5e", "#0f4a96", "#1b64be", "#257de0", "#519ced", "#84b9f3", "#cce3fd"]),
}
WIDTH = 760


class Chart:
    """A small SVG canvas: shapes and text in the colours of one theme."""

    def __init__(self, theme, height, title, subtitle, describe):
        self.t, self.height = THEMES[theme], height
        self.parts = []
        self.describe = describe
        self.text(24, 34, title, size=18, weight=600)
        self.text(24, 57, subtitle, colour="soft")

    def colour(self, name):
        return self.t.get(name, name) if isinstance(name, str) else self.t["series"][name]

    def text(self, x, y, words, colour="ink", size=14, anchor="start", weight=400, turn=None):
        turned = f' transform="rotate({turn} {x:.1f} {y:.1f})"' if turn else ""
        self.parts.append(f'<text x="{x:.1f}" y="{y:.1f}" fill="{self.colour(colour)}" font-size="{size}" '
                          f'text-anchor="{anchor}" font-weight="{weight}"{turned}>{escape(str(words))}</text>')

    def line(self, points, colour, width=2, dash=None):
        path = "M" + "L".join(f"{x:.1f} {y:.1f}" for x, y in points)
        dashed = f' stroke-dasharray="{dash}"' if dash else ""
        self.parts.append(f'<path d="{path}" fill="none" stroke="{self.colour(colour)}" stroke-width="{width}" '
                          f'stroke-linejoin="round" stroke-linecap="round"{dashed}/>')

    def area(self, points, colour, opacity=1.0, gap=0):
        path = "M" + "L".join(f"{x:.1f} {y:.1f}" for x, y in points) + "Z"
        ring = f' stroke="{self.t["surface"]}" stroke-width="{gap}"' if gap else ""
        self.parts.append(f'<path d="{path}" fill="{self.colour(colour)}" fill-opacity="{opacity}"{ring}/>')

    def dot(self, x, y, colour):
        self.parts.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="5" fill="{self.colour(colour)}" '
                          f'stroke="{self.t["surface"]}" stroke-width="2"/>')

    def rect(self, x, y, width, height, colour, radius=0):
        self.parts.append(f'<rect x="{x:.1f}" y="{y:.1f}" width="{width:.1f}" height="{height:.1f}" '
                          f'rx="{radius}" fill="{self.colour(colour)}"/>')

    def column(self, x, base, width, height, colour):
        """A bar that grows up from `base`, rounded at the top only."""
        if height < 0.5:
            return
        r = min(4, height, width / 2)
        self.parts.append(f'<path d="M{x:.1f} {base:.1f}v{-(height - r):.1f}q0 {-r:.1f} {r:.1f} {-r:.1f}'
                          f'h{width - 2 * r:.1f}q{r:.1f} 0 {r:.1f} {r:.1f}v{height - r:.1f}z" '
                          f'fill="{self.colour(colour)}"/>')

    def bar(self, base, y, length, thick, colour):
        """A bar that grows sideways from `base`, rounded at its end only."""
        r, way = min(4, abs(length)), 1 if length >= 0 else -1
        self.parts.append(f'<path d="M{base:.1f} {y:.1f}h{length - way * r:.1f}q{way * r:.1f} 0 {way * r:.1f} {r:.1f}'
                          f'v{thick - 2 * r:.1f}q0 {r:.1f} {-way * r:.1f} {r:.1f}H{base:.1f}z" '
                          f'fill="{self.colour(colour)}"/>')

    def legend(self, x, y, names):
        for colour, name in names:
            self.rect(x, y - 10, 12, 12, colour, 3)
            self.text(x + 18, y, name, "soft")
            x += 18 + 7.3 * len(name) + 24

    def svg(self):
        return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {WIDTH} {self.height}" width="{WIDTH}" '
                f'height="{self.height}" role="img" font-family="system-ui, -apple-system, \'Segoe UI\', sans-serif">'
                f'<title>{escape(self.describe)}</title>'
                f'<rect width="{WIDTH}" height="{self.height}" fill="{self.t["surface"]}"/>'
                + "".join(self.parts) + "</svg>\n")


def log_scale(low, high, start, end):
    return lambda v: start + (math.log10(v) - math.log10(low)) / (math.log10(high) - math.log10(low)) * (end - start)


def scale(low, high, start, end):
    return lambda v: start + (v - low) / (high - low) * (end - start)


def load(name):
    with open(os.path.join(DATA, name)) as file:
        return json.load(file)


def kuhn_numbers():
    """Train Kuhn for a few seconds: (the strategy, [(iterations, exploitability)])."""
    from cfr import CFRTrainer
    from evaluate import exploitability
    from kuhn import KuhnPoker
    game, points, done = KuhnPoker(), [], 0
    trainer = CFRTrainer(game)
    for target in (1, 10, 100, 1_000, 10_000, 100_000):
        trainer.train(target - done)
        done = target
        points.append((done, float(exploitability(game, trainer.average_strategy()))))
    return trainer.average_strategy(), points


def bluffing(theme, profile):
    """Kuhn: how often each card puts chips in, in the four situations."""
    c = Chart(theme, 330, "The bot taught itself to bluff",
              "Kuhn Poker: how often it puts chips in with each card, after 100,000 iterations",
              "Bar chart of how often the trained Kuhn bot bets or calls with a jack, a queen and a king")
    panels = [("Opening", "bets", ""), ("After a check", "bets", "p"),
              ("Facing a bet, first", "calls", "pb"), ("Facing a bet, second", "calls", "b")]
    top, base = 128, 272
    for i, (title, verb, history) in enumerate(panels):
        left = 24 + i * 182
        c.text(left, 92, title, weight=600)
        c.text(left, 110, f"how often it {verb}", "soft", 13)
        c.line([(left, base), (left + 164, base)], "axis", 1)
        for j, card in enumerate("JQK"):
            chance, x = profile[card + history][1], left + 18 + j * 52
            bluff = verb == "bets" and card == "J"
            c.column(x, base, 24, chance * (base - top - 18), 1 if bluff else 0)
            c.text(x + 12, base - chance * (base - top - 18) - 7, f"{chance:.0%}", size=13, anchor="middle")
            c.text(x + 12, base + 19, card, "soft", anchor="middle")
    c.legend(24, 316, [(1, "A bluff: betting the worst card"), (0, "Every other bet or call")])
    return c.svg()


# Exploitability of Leduc as train_leduc.py --iterations 100000 prints it (4 minutes to run).
LEDUC = [(100, 0.17303), (1_000, 0.03981), (10_000, 0.01015), (100_000, 0.00314)]


def convergence(theme, kuhn):
    """Kuhn and Leduc: exploitability against the number of iterations."""
    c = Chart(theme, 400, "The more it plays itself, the less it can be beaten",
              "Chips per hand that a perfect opponent wins from the bot. Zero is perfect play",
              "Line chart of exploitability falling with training in Kuhn and in Leduc")
    left, right, top, base = 78, 640, 84, 340
    x, y = log_scale(1, 100_000, left, right), log_scale(0.0003, 1, base, top)
    for v, name in ((0.001, "0.001"), (0.01, "0.01"), (0.1, "0.1"), (1, "1")):
        c.line([(left, y(v)), (right, y(v))], "grid", 1)
        c.text(left - 10, y(v) + 5, name, "soft", 13, "end")
    c.line([(left, base), (right, base)], "axis", 1)
    for v in (1, 10, 100, 1_000, 10_000, 100_000):
        c.text(x(v), base + 21, f"{v:,}", "soft", 13, "middle")
    c.text((left + right) / 2, base + 46, "Training iterations (both scales are logarithmic)", "soft", 13, "middle")
    for colour, points, name in ((0, kuhn, "Kuhn"), (1, LEDUC, "Leduc")):
        c.line([(x(a), y(b)) for a, b in points], colour)
        for a, b in points:
            c.dot(x(a), y(b), colour)
        a, b = points[-1]
        c.text(x(a) + 14, y(b) + 1, name, weight=600)
        c.text(x(a) + 14, y(b) + 18, f"{b:.4f}", "soft", 13)
    return c.svg()


def futures(theme, holdem):
    """Two hands with the same average strength and a different spread of endings."""
    board = ["Ks", "6s", "2d"]
    c = Chart(theme, 372, "Same average, different hands",
              "Two hands on the flop K♠ 6♠ 2♦: how strong each is once all five cards are out",
              "Two histograms of final hand strength, for a pair of sevens and for a flush draw")
    top, base = 142, 302
    for i, (hole, title, note) in enumerate((
            (["7h", "7c"], "7♥ 7♣, a middle pair", "Mostly ends in the middle"),
            (["Qs", "Js"], "Q♠ J♠, a flush draw", "Ends very strong or weak"))):
        spread, average = holdem.hand_future(hole, board)
        left = 24 + i * 372
        c.text(left, 92, title, weight=600)
        c.text(left, 112, f"{note}. Average {average:.0%}", "soft", 13)
        c.line([(left, base), (left + 340, base)], "axis", 1)
        for j, part in enumerate(spread):
            x, height = left + 5 + j * 34, part / 0.45 * (base - top)
            c.column(x, base, 24, height, i)
            if part >= 0.2:
                c.text(x + 12, base - height - 6, f"{part:.0%}", size=13, anchor="middle")
        for v in (0, 50, 100):
            c.text(left + v * 3.4, base + 20, f"{v}%", "soft", 13, ("start", "middle", "end")[v // 50])
        c.text(left + 170, base + 44, "Chance to beat a random hand at the end", "soft", 13, "middle")
    return c.svg()


def training(theme, results):
    """The result against each simple bot as the training went on."""
    c = Chart(theme, 420, "Thirty minutes of training against four simple bots",
              "Big blinds the bot wins per 100 hands, 4 million hands for each point",
              "Line chart of the bot's winnings against four simple opponents during training")
    left, right, top, base = 62, 560, 84, 350
    versions = results["versions"]
    x, y = log_scale(0.4, 30.01, left, right), scale(0, 250, base, top)
    for v in (0, 50, 100, 150, 200, 250):
        c.line([(left, y(v)), (right, y(v))], "axis" if v == 0 else "grid", 1)
        c.text(left - 10, y(v) + 5, v, "soft", 13, "end")
    for v in (0.5, 1, 2, 4, 8, 15, 30):
        c.text(x(v), base + 21, f"{v:g}", "soft", 13, "middle")
    c.text((left + right) / 2, base + 46, "Minutes of training (logarithmic)", "soft", 13, "middle")
    names = [("random", "random: any action", 0), ("caller", "caller: always calls", 1),
             ("shover", "shover: always all-in", 2), ("honest", "honest: never bluffs", 3)]
    ends = sorted((y(versions[-1]["against"][key][0]), key) for key, _, _ in names)
    places = {}
    for spot, key in ends:  # keep the labels apart where two lines end together
        places[key] = max([spot] + [p + 24 for p in places.values()])
    for key, name, colour in names:
        points = [(x(v["minutes"]), y(v["against"][key][0])) for v in versions]
        c.line(points, colour)
        for point in points:
            c.dot(*point, colour)
        end, place = points[-1], places[key]
        c.line([(end[0] + 8, end[1]), (end[0] + 22, place)], "axis", 1)
        c.rect(end[0] + 26, place - 6, 12, 12, colour, 3)
        c.text(end[0] + 44, place + 5, name, size=13)
    return c.svg()


RANKS = "AKQJT98765432"


def starting_hands(theme, game):
    """The button's first decision for all 169 kinds of starting hand."""
    c = Chart(theme, 382, "What the bot does with each starting hand",
              "First decision on the button with 100 big blinds. Darker is more often",
              "Three grids of the 169 starting hands, showing how often the bot folds, calls and raises")
    if theme == "dark":
        c.parts[1] = c.parts[1].replace("Darker", "Brighter")
    actions = game.decision([])["actions"]
    strategy, share = game.strategy(os.path.join(DATA, "bot.bin"), []), game.share(0)
    groups = [("Folds", [0]), ("Calls", [1]), ("Raises", list(range(2, len(actions))))]
    cell, heat = 16.4, c.t["heat"]
    for i, (title, numbers) in enumerate(groups):
        left, top = 42 + i * 242, 108
        overall = sum(share[b] * strategy[b][n] for b in range(169) for n in numbers)
        c.text(left, 90, f"{title} {overall:.0%}", weight=600)
        for row in range(13):
            c.text(left - 8, top + row * cell + 12, RANKS[row], "soft", 11, "middle")
            c.text(left + row * cell + 8, top + 13 * cell + 13, RANKS[row], "soft", 11, "middle")
            for column in range(13):
                chance = sum(strategy[(12 - row) * 13 + (12 - column)][n] for n in numbers)
                c.rect(left + column * cell, top + row * cell, cell - 1.5, cell - 1.5,
                       heat[min(7, int(chance * 7 + 0.5))], 2)
    c.text(24, 366, "Pairs on the diagonal, suited hands above it, unsuited hands below it", "soft", 13)
    for j, step in enumerate(heat):
        c.rect(590 + j * 14, 355, 13, 13, step, 2)
    c.text(583, 366, "0%", "soft", 12, "end")
    c.text(706, 366, "100%", "soft", 12)
    return c.svg()


def river(theme, game):
    """Everyone checked to the button on the river: how often it bets, by hand strength."""
    path = [2, 1, 0, 0, 0, 0, 0]
    strategy = game.strategy(os.path.join(DATA, "bot.bin"), path)
    equity, share = game.equity(3), game.share(3)
    weight, bets = [0.0] * 20, [0.0] * 20
    for b, part in enumerate(share):
        if part > 0:
            slot = min(19, int(equity[b] * 20))
            weight[slot] += part
            bets[slot] += part * (1 - strategy[b][0])
    c = Chart(theme, 372, "It bets its worst hands and its best ones, and checks the middle",
              "The button on the river, after a raise before the flop and checks ever since",
              "Column chart of how often the bot bets on the river by hand strength")
    left, right, top, base = 66, 730, 92, 290
    y = scale(0, 1, base, top)
    for v in (0, 0.5, 1):
        c.line([(left, y(v)), (right, y(v))], "axis" if v == 0 else "grid", 1)
        c.text(left - 10, y(v) + 5, f"{v:.0%}", "soft", 13, "end")
    step = (right - left) / 20
    for slot in range(20):
        c.column(left + slot * step + (step - 24) / 2, base, 24, bets[slot] / weight[slot] * (base - top),
                 1 if slot < 10 else 0)
    for v in (0, 25, 50, 75, 100):
        c.text(left + v / 100 * (right - left), base + 20, f"{v}%", "soft", 13, "middle")
    c.text((left + right) / 2, base + 42, "Chance to beat a random hand", "soft", 13, "middle")
    c.legend(left, 356, [(1, "Loses to most hands: a bluff"), (0, "Beats most hands: a bet for value")])
    return c.svg()


def translation(theme):
    """How a real bet size is read as one of the sizes on the menu."""
    from table.translate import chance_of_smaller
    sizes, names = [0, 1 / 3, 2 / 3, 1, 24.5], ["no bet", "1/3 pot", "2/3 pot", "pot", "all-in"]
    c = Chart(theme, 392, "How the bot reads a bet it never learned",
              "Chance that a real bet is taken for each size on the menu. All-in here is 24.5 pots",
              "Stacked area chart of how bet sizes are translated to the sizes the bot knows")
    left, right, top, base = 66, 736, 84, 324
    low, high = 0.05, 24.5
    x, y = log_scale(low, high, left, right), scale(0, 1, base, top)

    def chances(size):
        result = [0.0] * 5
        for k in range(4):
            if sizes[k] <= size <= sizes[k + 1]:
                result[k] = chance_of_smaller(sizes[k], sizes[k + 1], size)
                result[k + 1] = 1 - result[k]
                break
        return result

    grid = sorted({low * (high / low) ** (i / 240) for i in range(241)} | set(sizes[1:4]))
    grid = [min(high, g) for g in grid]
    table = [chances(g) for g in grid]
    for k in range(5):
        # Lower sizes sit at the bottom. Each band runs only where its chance is above zero.
        span = [i for i in range(len(grid)) if table[i][k] > 0]
        first, last = max(0, span[0] - 1), min(len(grid) - 1, span[-1] + 1)
        rows = range(first, last + 1)
        below = [sum(table[i][:k]) for i in rows]
        above = [sum(table[i][:k + 1]) for i in rows]
        c.area([(x(grid[i]), y(v)) for i, v in zip(rows, above)]
               + [(x(grid[i]), y(v)) for i, v in reversed(list(zip(rows, below)))], c.t["steps"][k], gap=2)
    for k, (size, height) in enumerate(((0.083, 0.35), (1 / 3, 0.35), (0.655, 0.35), (1.75, 0.3), (9.5, 0.68))):
        words = names[k].split(" ") if k in (1, 2) else [names[k]]
        for n, word in enumerate(words):
            c.text(x(size), y(height) + n * 16, word, c.t["on_steps"][k], 13, "middle", 600)
    for v in (0, 0.5, 1):
        c.text(left - 10, y(v) + 5, f"{v:.0%}", "soft", 13, "end")
    c.line([(x(3), top), (x(3), base)], c.t["on_steps"][3], 1.5, "6 4")
    c.text(x(3) + 8, base - 12, "3 pots", c.t["on_steps"][3], 13, weight=600)
    for v, name in ((0.05, "0.05"), (0.1, "0.1"), (1 / 3, "1/3"), (2 / 3, "2/3"), (1, "1"), (3, "3"), (10, "10"), (24.5, "24.5")):
        c.text(x(v), base + 20, name, "soft", 13, "middle")
    c.text((left + right) / 2, base + 46, "The real bet, in pots (logarithmic)", "soft", 13, "middle")
    return c.svg()


def off_menu(theme, results):
    """The result against every opponent that bets sizes off the menu."""
    opponents = sorted(results["opponents"].items(), key=lambda item: -item[1]["bb_per_100"])
    c = Chart(theme, 100 + 28 * len(opponents) + 44, "Against bet sizes it never trained on",
              "Big blinds the bot wins per 100 hands, 8 million hands against each opponent",
              "Bar chart of the bot's result against 14 opponents that bet sizes off its menu")
    left, right, top = 150, 690, 84
    x = scale(0, 350, left, right)
    base = top + 28 * len(opponents)
    for v in (0, 100, 200, 300):
        c.line([(x(v), top), (x(v), base)], "axis" if v == 0 else "grid", 1)
        c.text(x(v), base + 20, v, "soft", 13, "middle")
    for i, (name, result) in enumerate(opponents):
        value, y = result["bb_per_100"], top + 5 + i * 28
        c.text(left - 16, y + 14, name, size=13, anchor="end")
        c.bar(x(0), y, x(value) - x(0), 18, 0 if value > 0 else 1)
        c.text(max(x(value), x(0)) + 8, y + 14, f"{value:+.1f}", "soft", 13)
    c.legend(left, base + 46, [(0, "The bot wins"), (1, "The bot loses")])
    return c.svg()


def attacker(theme, early, late):
    """What the attacker wins from each version of the bot."""
    c = Chart(theme, 430, "More training made the bot easier to attack",
              "Big blinds per 100 hands that an attacker who knows the strategy wins. Lower is better",
              "Line chart of what the local best response attacker wins from each version of the bot")
    left, right, top, base = 62, 560, 84, 340
    x, y = log_scale(0.4, 30.01, left, right), scale(0, 150, base, top)
    for v in (0, 50, 100, 150):
        c.line([(left, y(v)), (right, y(v))], "axis" if v == 0 else "grid", 1)
        c.text(left - 10, y(v) + 5, v, "soft", 13, "end")
    for v in (0.5, 1, 2, 4, 8, 15, 30):
        c.text(x(v), base + 21, f"{v:g}", "soft", 13, "middle")
    c.text((left + right) / 2, base + 46, "Minutes of training (logarithmic)", "soft", 13, "middle")
    c.line([(left, y(75)), (right, y(75))], "soft", 1.5, "6 4")
    c.text(right + 14, y(75) + 9, "Folding every hand: 75", "soft", 13)
    for colour, results, name in ((1, late, "Calls before the flop"), (0, early, "Attacks from the start")):
        rows = [(x(v["minutes"]), *v["exploit"]) for v in results["versions"]]
        c.area([(a, y(b + r)) for a, b, r in rows] + [(a, y(b - r)) for a, b, r in reversed(rows)], colour, 0.14)
        c.line([(a, y(b)) for a, b, _ in rows], colour)
        for a, b, _ in rows:
            c.dot(a, y(b), colour)
        c.text(right + 14, y(rows[-1][1]) - 2, name, size=13, weight=600)
        c.text(right + 14, y(rows[-1][1]) + 15, rows[-1][1], "soft", 13)
    c.text(left, 418, "The bands hold the true number 19 times out of 20.", "soft", 13)
    return c.svg()


def depth_attacker(theme, early, late):
    """What the attacker wins from the strategy of each stack depth."""
    c = Chart(theme, 430, "Up to 15 big blinds the attacker wins nothing",
              "Big blinds per 100 hands that the attacker wins, with both players at that stack. Lower is better",
              "Line chart of what the local best response attacker wins from the strategy of each stack depth")
    left, right, top, base = 62, 560, 84, 340
    rows = {name: [(d["big_blinds"], *d["exploit"]) for d in results["depths"]]
            for name, results in (("early", early), ("late", late))}
    high = max(150, math.ceil(max(b + r for points in rows.values() for _, b, r in points) / 50) * 50)
    low = min(0, math.floor(min(b - r for points in rows.values() for _, b, r in points) / 50) * 50)
    x, y = log_scale(1, 100, left, right), scale(low, high, base, top)
    for v in range(low, high + 1, 50):
        c.line([(left, y(v)), (right, y(v))], "axis" if v == 0 else "grid", 1)
        c.text(left - 10, y(v) + 5, v, "soft", 13, "end")
    for v in (1, 2, 4, 10, 20, 50, 100):
        c.text(x(v), base + 21, f"{v:g}", "soft", 13, "middle")
    c.text((left + right) / 2, base + 46, "Stack of each player in big blinds (logarithmic)", "soft", 13, "middle")
    c.line([(left, y(75)), (right, y(75))], "soft", 1.5, "6 4")
    c.text(left + 8, y(75) - 7, "Folding every hand: 75", "soft", 13)
    ends = sorted((y(points[-1][1]), name) for name, points in rows.items())
    places = {}
    for spot, name in ends:  # keep the two labels apart where the lines end together
        places[name] = max([spot] + [p + 38 for p in places.values()])
    for colour, key, name in ((1, "late", "Calls before the flop"), (0, "early", "Attacks from the start")):
        points = [(x(a), b, r) for a, b, r in rows[key]]
        c.area([(a, y(b + r)) for a, b, r in points] + [(a, y(b - r)) for a, b, r in reversed(points)], colour, 0.14)
        c.line([(a, y(b)) for a, b, _ in points], colour)
        for a, b, _ in points:
            c.dot(a, y(b), colour)
        c.text(right + 14, places[key] - 2, name, size=13, weight=600)
        c.text(right + 14, places[key] + 15, points[-1][1], "soft", 13)
    c.text(left, 418, "The bands hold the true number 19 times out of 20.", "soft", 13)
    return c.svg()


def ladder(theme, results):
    """The bot with a strategy for every depth against the bot that only knows 100 big blinds."""
    rows = results["against_one"]
    c = Chart(theme, 100 + 30 * len(rows) + 30, "What a strategy for every stack is worth",
              "Big blinds per 100 hands that it wins from the bot that only knows 100 big blinds, both at that stack",
              "Bar chart of what the bot with a strategy for every stack depth wins from the bot with one strategy")
    left, right, top = 150, 660, 84
    values = [row["bb_per_100"] for row in rows]
    step = 20 if max(values) - min(0, min(values)) <= 100 else 50 if max(values) - min(0, min(values)) <= 300 else 100
    high = max(step, math.ceil(max(values) / step) * step)
    low = min(0, math.floor(min(values) / step) * step)
    x = scale(low, high, left, right)
    base = top + 30 * len(rows)
    for v in range(low, high + 1, step):
        c.line([(x(v), top), (x(v), base)], "axis" if v == 0 else "grid", 1)
        c.text(x(v), base + 20, v, "soft", 13, "middle")
    for i, row in enumerate(rows):
        value, y = row["bb_per_100"], top + 6 + i * 30
        c.text(left - 16, y + 14, f"{row['big_blinds']:g} big blinds", size=13, anchor="end")
        c.bar(x(0), y, x(value) - x(0), 18, 0 if value > 0 else 1)
        c.text(max(x(value), x(0)) + 8, y + 14, f"{value:+.1f}", "soft", 13)
    return c.svg()


def short_stacks(theme, holdem, training):
    """How often the button opens all-in with each starting hand, at three short stacks."""
    c = Chart(theme, 382, "With a short stack it learned to go all-in or fold",
              "How often the button opens all-in with each starting hand. Darker is more often",
              "Three grids of the 169 starting hands, showing how often the bot opens all-in at three stack depths")
    if theme == "dark":
        c.parts[1] = c.parts[1].replace("Darker", "Brighter")
    shared = holdem.Game(os.path.join(DATA, "buckets.bin"))
    share, files = shared.share(0), {d["stack"]: d["file"] for d in training["depths"]}
    cell, heat = 16.4, c.t["heat"]
    for i, stack in enumerate((8, 20, 40)):
        game = shared.with_stack(stack)
        moves = game.decision([])["moves"]
        strategy = game.strategy(os.path.join(DATA, "depths", files[stack]), [])
        numbers = [n for n, (action, amount) in enumerate(moves) if action == "raise" and amount == stack]
        left, top = 42 + i * 242, 108
        overall = sum(share[b] * strategy[b][n] for b in range(169) for n in numbers)
        c.text(left, 90, f"{stack // 2} big blinds: {overall:.0%}", weight=600)
        for row in range(13):
            c.text(left - 8, top + row * cell + 12, RANKS[row], "soft", 11, "middle")
            c.text(left + row * cell + 8, top + 13 * cell + 13, RANKS[row], "soft", 11, "middle")
            for column in range(13):
                chance = sum(strategy[(12 - row) * 13 + (12 - column)][n] for n in numbers)
                c.rect(left + column * cell, top + row * cell, cell - 1.5, cell - 1.5,
                       heat[min(7, int(chance * 7 + 0.5))], 2)
    c.text(24, 366, "Pairs on the diagonal, suited hands above it, unsuited hands below it", "soft", 13)
    for j, step in enumerate(heat):
        c.rect(590 + j * 14, 355, 13, 13, step, 2)
    c.text(583, 366, "0%", "soft", 12, "end")
    c.text(706, 366, "100%", "soft", 12)
    return c.svg()


def boxes(c, places, width, height):
    """Rounded boxes with a bold first line: [(left, top, [lines])]."""
    for left, top, lines in places:
        c.parts.append(f'<rect x="{left}" y="{top}" width="{width}" height="{height}" rx="8" '
                       f'fill="{c.t["heat"][0]}" stroke="{c.t["axis"]}"/>')
        first = top + height / 2 - (len(lines) - 1) * 9 + 5
        for n, words in enumerate(lines):
            c.text(left + width / 2, first + n * 18, words, "soft" if n else "ink", 13 if n else 14,
                   "middle", 400 if n else 600)


def arrow(c, points):
    """A line that ends in an arrowhead."""
    (ax, ay), (bx, by) = points[-2:]
    length = math.hypot(bx - ax, by - ay)
    ux, uy = (bx - ax) / length, (by - ay) / length
    tail = (bx - 8 * ux, by - 8 * uy)
    c.line(points[:-1] + [tail], "soft", 1.5)
    c.area([(bx, by), (tail[0] - 4.5 * uy, tail[1] + 4.5 * ux), (tail[0] + 4.5 * uy, tail[1] - 4.5 * ux)], "soft")


def pipeline(theme):
    """From the rules to a bot at the table."""
    c = Chart(theme, 262, "From the rules to a bot you can play", "The path of the hold'em bot, steps 3 to 6",
              "Diagram: the rules engine, a smaller game, self-play, a strategy for each stack size, and then the table and the attacker")
    places = [(24, 124, ["Rules", "the engine,", "in Rust"]),
              (174, 124, ["Smaller game", "similar hands", "share a group"]),
              (324, 124, ["Self-play", "1.2 billion deals", "in 30 minutes"]),
              (474, 124, ["16 strategies", "one for each", "stack size"]),
              (624, 84, ["Table", "play the bot", "in a browser"]),
              (624, 166, ["Attacker", "looks for", "weak spots"])]
    boxes(c, places, 120, 72)
    for left in (144, 294, 444):
        arrow(c, [(left + 3, 160), (left + 27, 160)])
    arrow(c, [(597, 152), (621, 128)])
    arrow(c, [(597, 168), (621, 192)])
    return c.svg()


def learning_loop(theme):
    """One round of regret learning."""
    c = Chart(theme, 230, "How it learns: regret", "One round of training. The bot plays both sides, thousands of times over",
              "Diagram: deal a hand, play it, compare every other action, add up the regret, shift the play, repeat")
    places = [(24, 88, ["Deal", "a random hand"]), (171, 88, ["Play", "against itself"]),
              (318, 88, ["Compare", "what would the", "others have won?"]),
              (465, 88, ["Regret", "add up what", "was missed"]),
              (612, 88, ["Shift", "play the regretted", "actions more"])]
    boxes(c, places, 124, 78)
    for left in (148, 295, 442, 589):
        arrow(c, [(left + 2, 127), (left + 21, 127)])
    arrow(c, [(674, 169), (674, 198), (86, 198), (86, 169)])
    return c.svg()


def main():
    os.makedirs(OUT, exist_ok=True)
    profile, kuhn = kuhn_numbers()
    figures = {
        "pipeline": pipeline,
        "learning-loop": learning_loop,
        "kuhn-bluffing": lambda theme: bluffing(theme, profile),
        "convergence": lambda theme: convergence(theme, kuhn),
        "training": lambda theme: training(theme, load("training.json")),
        "translation": translation,
        "off-menu": lambda theme: off_menu(theme, load("translation.json")),
        "attacker": lambda theme: attacker(theme, load("exploit.json"), load("exploit-after-flop.json")),
    }
    try:
        import holdem
        game = holdem.Game(os.path.join(DATA, "buckets.bin"))
        game.strategy(os.path.join(DATA, "bot.bin"), [])
        figures["futures"] = lambda theme: futures(theme, holdem)
        figures["starting-hands"] = lambda theme: starting_hands(theme, game)
        figures["river"] = lambda theme: river(theme, game)
    except (ImportError, OSError, ValueError) as error:
        print(f"Skipping the charts of the trained bot: {error}")
    depths = os.path.join(DATA, "depths")
    if all(os.path.exists(os.path.join(depths, name)) for name in ("exploit.json", "exploit-after-flop.json")):
        figures["depth-attacker"] = lambda theme: depth_attacker(
            theme, load("depths/exploit.json"), load("depths/exploit-after-flop.json"))
    if os.path.exists(os.path.join(depths, "ladder.json")):
        figures["ladder"] = lambda theme: ladder(theme, load("depths/ladder.json"))
    try:
        import holdem
        stacks = load("depths/training.json")
        short_stacks("light", holdem, stacks)
        figures["short-stacks"] = lambda theme: short_stacks(theme, holdem, stacks)
    except (ImportError, OSError, ValueError, KeyError) as error:
        print(f"Skipping the chart of the short stacks: {error}")
    for name, draw in figures.items():
        for theme in THEMES:
            with open(os.path.join(OUT, f"{name}-{theme}.svg"), "w") as file:
                file.write(draw(theme))
        print(f"docs/img/{name}")


if __name__ == "__main__":
    main()
