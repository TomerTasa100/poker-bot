# poker-bot

Teaching a computer to play poker from self-play, one game size at a time.

![The table in the browser: the bot bets 9 on the turn and waits for an answer](docs/img/table.png)

*The bot at the table (the page is in Hebrew). It has just bet 9 into a pot of 14, and the
player has to fold, call or raise.*

Nobody told the bot how to play. It knows the rules, plays against itself, and learns from
what it regrets. The same idea is tried on three games, each far bigger than the last:

| Game | Situations the bot tells apart | How good it is |
|---|---|---|
| Kuhn Poker, 3 cards | 12 | A perfect opponent wins 0.0007 chips per hand |
| Leduc Poker, 6 cards | 288 | A perfect opponent wins 0.0031 chips per hand |
| No-limit Texas hold'em, 2 players, any stack size | 3,729,532 at 100 big blinds, after grouping similar hands | Beats every simple bot. An attacker that knows its strategy wins nothing up to 15 big blinds, and a lot at 100 ([step 6](#how-much-can-each-stack-size-be-beaten)) |

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/img/pipeline-dark.svg">
  <img alt="From the rules engine to a smaller game, self-play, a strategy for each stack size, and then the table and the attacker" src="docs/img/pipeline-light.svg" width="760">
</picture>

The charts are drawn by `docs/figures.py` from the result files in `data/` and from the
trained bot.

## Step 1: Kuhn Poker

Three cards (J, Q, K), two players, one bet. It is the smallest poker game that
still needs bluffing, and its solution has been known since 1950, so the trained
bot can be checked against the exact answer.

The bot learns with Counterfactual Regret Minimization (CFR). It starts from
random play, plays both sides, and shifts towards the actions it regrets not
having taken. The average of everything it played converges to a Nash equilibrium.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/img/learning-loop-dark.svg">
  <img alt="Deal a hand, play it, compare every other action, add up the regret, shift the play, and repeat" src="docs/img/learning-loop-light.svg" width="760">
</picture>

    python3 train.py                      # train and print the strategy
    python3 train.py --bet 0.5            # same game with a smaller bet
    python3 -m unittest discover tests    # run the checks

Needs Python 3.9 or later and nothing else.

### Result after 100,000 iterations (about 4 seconds on one CPU core)

| | Random play | Trained bot | Exact solution |
|---|---|---|---|
| First player's value, chips per hand | 0.12500 | -0.05555 | -1/18 = -0.05556 |
| Exploitability, chips per hand | 0.45833 | 0.00068 | 0 |

Exploitability is what a perfect opponent wins against the strategy, averaged over
both seats.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/img/kuhn-bluffing-dark.svg">
  <img alt="How often the trained Kuhn bot bets or calls with a jack, a queen and a king" src="docs/img/kuhn-bluffing-light.svg" width="760">
</picture>

The jack is the worst card and can never win a showdown, yet the bot bets it about one time
in five when it opens, and one time in three after a check. Nobody programmed that. If it
bet only with the king, an opponent would simply fold, so the bluffs are what gets the king
paid. It never bets the queen: worse cards fold to the bet and better ones call.

## Step 2: Leduc Poker

Six cards (two each of J, Q, K), two players, one private card each. After the
first betting round a shared card is turned over and a second round follows. Bets
are 2 chips, then 4, with one bet and one raise allowed per round. A pair with the
shared card wins, otherwise the higher card does.

The learning algorithm is the one from step 1, unchanged. What is new is the game:
raising, a card that appears halfway, and 288 different situations instead of 12.

    python3 train_leduc.py                        # about 25 seconds
    python3 train_leduc.py --iterations 100000    # about 4 minutes

### Result

| Iterations | Exploitability, chips per hand |
|---|---|
| Random play | 2.37361 |
| 100 | 0.17303 |
| 1,000 | 0.03981 |
| 10,000 | 0.01015 |
| 100,000 | 0.00314 |

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/img/convergence-dark.svg">
  <img alt="Exploitability falling with training in Kuhn and in Leduc" src="docs/img/convergence-light.svg" width="760">
</picture>

There is no simple fraction to compare with here, but the measurement gives its own
proof: after 100,000 iterations the first player's exact value must lie between
-0.0898 and -0.0835 chips per hand, and the bot gets -0.0863.

Averaged over both seats, the same bot wins 0.71 chips per hand against a random
player and 0.64 against one who always calls. It never trained against either.

## Step 3: No-limit Texas hold'em engine

The rules of the real game, for 2 to 9 players: blinds, betting, side pots, hand ranking
and payouts. Nothing here learns yet. The engine is what the bot will train on, and what
the app will run, so there is one set of rules for both.

It is written in Rust for speed and used from Python as the module `holdem`.

    brew install rustup && rustup toolchain install stable   # once
    ./setup.sh                                               # build it into .venv
    .venv/bin/python show_hand.py                            # watch a random hand
    .venv/bin/python compare_pokerkit.py                     # check the rules, 30 seconds
    .venv/bin/python -m unittest discover tests              # all the Python tests
    (cd engine && cargo test --release)                      # the Rust tests

Homebrew does not add `cargo` and `rustup` to the PATH. If they are not found, run
`export PATH="$(brew --prefix rustup)/bin:$PATH"` first. `setup.sh` does it by itself.

```python
import random, holdem

hand = holdem.Hand([200] * 6, random.sample(holdem.DECK, 52))  # blinds 1/2
hand.player_to_act    # 2
hand.legal_actions()  # (True, 2, (4, 200)): may fold, 2 to call, raise to 4-200
hand.raise_to(6)
```

Seats are numbered by the order of play after the flop, so the last seat is the button.

### Result

| Check | Result |
|---|---|
| All 133,784,560 seven-card hands, against the known count of each kind | exact |
| 100,000 random hands (1,044,717 decisions) against PokerKit 0.7.9 | 0 differences |

The random hands had 2 to 9 players, half of them with 200 chips each and half with uneven
stacks. 38,867 ended with side pots and 10,695 pots were split. The two programs are
compared at every decision, not only at the end. The one deliberate difference is that
our engine skips a check that decides nothing, when everyone else is all-in (374 times).
When a split pot leaves several odd chips, all go to the first winner left of the button,
as in PokerKit.

Speed on one core of an M5 Pro, random play including the shuffle:

| Players | Hands a second |
|---|---|
| 2 | 8.0 million |
| 6 | 2.8 million |
| 9 | 1.9 million |

## Step 4: A two-player hold'em bot

The first bot that plays the real game: two players, 200 chips each, blinds 1 and 2. It
learns by self-play with the regret method of steps 1 and 2. Hold'em is far too big for a
table with a row for every situation, so the bot learns a smaller game:

- **Hand buckets.** Hands with a similar future share one row. Before the flop there are
  169 buckets and nothing is lost. On the flop and the turn each hand is described by how
  its final strength is spread over every way the board can finish, and k-means groups
  those spreads into 200 buckets. On the river the 200 buckets are equal slices of the
  chance to beat a random hand (195 are in use, because that chance comes in steps).
- **A menu of bets.** A third of the pot, two thirds, the pot, or all-in. A raise over a
  bet is the pot or all-in. Before the flop the first raise is half the pot or the pot.

Why group by the spread and not by the average? These two hands win equally often against a
random hand, and should be played very differently. The pair is a fair hand now and mostly
stays one. The flush draw will be either very strong or nearly worthless:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/img/futures-dark.svg">
  <img alt="Final strength of a middle pair and of a flush draw with the same average" src="docs/img/futures-light.svg" width="760">
</picture>

That leaves 18,652 decision points (28 before the flop, 352 on the flop, 2,752 on the
turn, 15,520 on the river), 3,729,532 situations the bot tells apart, and 10,076,889
numbers to learn.

    .venv/bin/python build_buckets.py              # once, about a minute, writes 388 MB
    .venv/bin/python train_holdem.py --minutes 30  # train, and measure along the way
    .venv/bin/python show_bot.py                   # what the bot does before the flop

The trainer is external-sampling MCCFR: each iteration deals one random hand, the learning
player tries all its actions and the opponent plays one. Training runs in blocks, and
block t counts t times (Linear CFR), so the random play of the first minutes fades.
Threads share one table without locks. It is written in Rust (`engine/src/mccfr.rs`) and
works on any game given as a betting tree and a way to deal.

### Is the trainer right?

It also trains Leduc, where `evaluate.py` from step 2 measures a strategy exactly and
shares no code with it. Exploitability is the chips per hand that a perfect opponent
wins, zero at perfect play:

| Deals of Leduc, one thread | Exploitability |
|---|---|
| 100,000 | 0.0336 |
| 1 million | 0.0120 |
| 10 million | 0.0033 |
| 100 million | 0.0014 |

The first player's value comes out at -0.0858 chips a hand (known value: -0.0856). With 8
threads on this tiny game the threads collide all the time, and 100 million deals reach
0.0057. In hold'em two threads almost never touch the same row at once.

The hold'em betting tree is checked against the rules engine: 20,000 random walks down
the tree, replayed in the engine with real cards, give the same pot at every decision and
the same payoff at the end.

### Result

Thirty minutes on 14 threads of an M5 Pro: 1.22 billion deals, 675 thousand a
second. The table uses 160 MB while training and the saved strategy is 10 MB.

Results are big blinds won per 100 hands, with the range that holds the true number 19
times out of 20. Every deal is played twice with the seats swapped, so neither side wins
by being dealt better cards. The simple bots: `random` picks any action, `caller` always
calls, `shover` always goes all-in, `honest` bets strong hands and never bluffs. Each
match against them is 4 million hands, and the last column is 16 million.

| Block | Minutes | Deals | vs random | vs caller | vs shover | vs honest | Last version beats it by |
|---|---|---|---|---|---|---|---|
| 1 | 0.5 | 22 million | +237.5 ±2.4 | +247.2 ±1.6 | +168.6 ±2.6 | +84.6 ±1.5 | +14.0 ±0.5 |
| 2 | 0.9 | 41 million | +217.8 ±2.3 | +210.5 ±1.5 | +160.7 ±2.6 | +79.0 ±1.4 | +6.9 ±0.5 |
| 4 | 1.9 | 79 million | +201.4 ±2.3 | +191.7 ±1.5 | +158.1 ±2.6 | +70.8 ±1.4 | +3.7 ±0.5 |
| 8 | 3.8 | 154 million | +196.2 ±2.3 | +182.1 ±1.4 | +158.2 ±2.6 | +65.6 ±1.4 | +2.2 ±0.4 |
| 16 | 7.5 | 302 million | +187.6 ±2.3 | +175.1 ±1.4 | +156.9 ±2.6 | +61.7 ±1.3 | +1.0 ±0.4 |
| 32 | 15.0 | 606 million | +187.1 ±2.3 | +173.4 ±1.4 | +156.9 ±2.6 | +59.3 ±1.3 | +0.5 ±0.4 |
| 64 | 30.0 | 1,216 million | +188.5 ±2.3 | +166.8 ±1.4 | +165.9 ±2.6 | +59.7 ±1.3 |  |

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/img/training-dark.svg">
  <img alt="The bot's winnings against four simple bots during training" src="docs/img/training-light.svg" width="760">
</picture>

The last version beats every earlier one, and the gap halves each time the training
doubles, which is how a converging run looks. It wins less from the simple bots than the
first version did. That is expected: the first version learned against an opponent that
still played almost at random, so it bets every good hand hard, which is what exploits a
bot that calls everything. The last version learned against a good opponent and is built
to be hard to exploit, not to exploit.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/img/starting-hands-dark.svg">
  <img alt="How often the bot folds, calls and raises with each of the 169 starting hands" src="docs/img/starting-hands-light.svg" width="760">
</picture>

The bot bluffs, as in Kuhn. On the river, after the button raised before the flop and
both players checked every street, the button bets its weakest fifth of hands every time,
checks hands that beat 30% to 50% of random hands about 98% of the time, and bets again
from about 60% up. Before the flop the button folds 11% of its hands, calls 15% and
raises the rest.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/img/river-dark.svg">
  <img alt="How often the bot bets on the river by the strength of its hand" src="docs/img/river-light.svg" width="760">
</picture>

This is the shape of the Kuhn strategy again, now learned in a game with millions of
situations: bet the hands that want a call, bet the hands that can win only if the opponent
folds, and check the ones in between.

What this step leaves open: the bot knows only the bet sizes on its menu, every opponent
above plays from the same menu, and nothing here says how much a perfect opponent could
win from the bot. Step 5 takes on all three.

## Step 5: A table in the browser

Play the bot heads-up in a browser, and see why it chose each move. It needs the buckets
of step 4 and the strategies of step 6.

    .venv/bin/python play.py          # then open http://127.0.0.1:8777

A match starts with 200 chips each and blinds of 1 and 2, the stacks carry over from hand
to hand, and the match ends when one side holds all 400 chips (step 6). The button changes
sides each hand. The page is plain HTML, CSS and JavaScript in `table/web/`, in Hebrew,
laid out for a phone first. `table/api.md` is the contract between the page and the server.

Every finished hand is saved in `data/hands.db`: both players' cards, the whole board,
every action with the bot's thinking time, and the bot's reason for each of its decisions.
After a hand, "why did the bot play like that?" opens it street by street. For each
decision of the bot it shows the group its hand is in, how often that group beats a random
hand, the pot and the price of a call, the chance its strategy gave each action, and the
action that was drawn.

<img alt="The bot's reasons for a raise before the flop, with the chance of each action" src="docs/img/why.png" width="550">

*Why did the bot raise to 4 with J♠ 7♦? The bars are the chances its strategy gave to
folding, calling 1, raising to 4 (64%, the one that was drawn), raising to 6 (36%) and going
all-in.*

To let friends play from their own phones, run `./share.sh` beside the running table. It
prints a temporary link, made with `cloudflared`, that works until the script is stopped.
The table keeps at most 200 sessions at once.

`--host 0.0.0.0` lets other devices on the same network join. `--no-explain` hides the
bot's reasons and the cards it did not show, for a match that should be fair. `--stand-in`
plays a simple random bot that needs no data files.

### Bets that are not on the menu

The bot learned a short menu of bet sizes, and a person bets any amount. `table/bot.py`
follows the real hand and keeps the bot's place in the reduced game. A real bet between
two sizes on the menu is read as one of them at random, with the pseudo-harmonic mapping
of Ganzfried and Sandholm (2013) in `table/translate.py`: a bet of x pots between sizes A
and B is read as A with chance (B - x)(1 + A) / ((B - A)(1 + x)). No bet counts as size 0
and all-in is the largest size. Each bet is read once, and the reading holds for the rest
of the hand. A fixed rounding rule would be easier to exploit: bet just under the border
and get the answer meant for a much smaller bet.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/img/translation-dark.svg">
  <img alt="The chance that a real bet is read as each size on the bot's menu" src="docs/img/translation-light.svg" width="760">
</picture>

After a bet was read as another size, the real pot and the reduced pot differ, and the two
games can fall out of step. The rules for that are written out at the top of
`table/bot.py`. In short: the bot uses its strategy only when both games are at the same
decision, and otherwise it is "off the tree", where it never bets and calls only when its
hand is strong enough for the price.

    .venv/bin/python measure_translation.py --hands 8000000 --processes 8

The bot against opponents that bet off the menu, 8 million hands each, in big blinds per
100 hands that the bot wins. The `resize` opponents are the bot's own strategy with every
bet made bigger or smaller, so `resize 1.0` is the bot against itself. The others bet one
odd size: the first five at every chance without looking at their cards, the `honest` ones
only with strong hands.

| Opponent | What it does | The bot wins | Decisions off the tree |
|---|---|---|---|
| resize 0.5 | its own bets at 0.5 times the size | +3.0 ±0.6 | 3.9% |
| resize 0.75 | its own bets at 0.75 times the size | -1.2 ±0.6 | 2.2% |
| resize 1.0 | the bot itself, the baseline | +0.1 ±0.6 | 0.0% |
| resize 1.25 | its own bets at 1.25 times the size | -2.3 ±0.7 | 0.8% |
| resize 1.5 | its own bets at 1.5 times the size | -2.3 ±0.8 | 1.3% |
| resize min | its own bets, each the smallest allowed | +13.8 ±0.6 | 8.8% |
| min-raiser | the smallest bet or raise at every chance | +155.2 ±1.4 | 30.5% |
| tenth pot | a tenth of the pot at every chance | +183.7 ±1.6 | 29.3% |
| half pot | half the pot at every chance | +342.3 ±2.3 | 7.3% |
| pot and a half | one and a half pots at every chance | +155.5 ±2.4 | 7.8% |
| three pots | three pots at every chance | +63.7 ±2.2 | 9.2% |
| honest half | strong hands bet half the pot, no bluffs | +47.4 ±0.9 | 1.2% |
| honest 1.5 | strong hands bet 1.5 pots, no bluffs | +16.2 ±1.0 | 2.0% |
| honest 3 | strong hands bet three pots, no bluffs | +31.4 ±1.1 | 2.7% |

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/img/off-menu-dark.svg">
  <img alt="The bot's result against 14 opponents that bet sizes off its menu" src="docs/img/off-menu-light.svg" width="760">
</picture>

The measurement found a leak. A player who bets three pots at every chance, whatever his
cards, should lose a lot, and he won from the first version: the bot's result was -20.0
±18.5 over 100,000 hands. Between a pot-sized bet and all-in the menu has nothing, so a
bet of three pots is read as all-in more than half the time, and against a real all-in the
strategy folds most hands. The fix is one rule: when a bet that leaves chips behind is
read as all-in and the strategy folds, the bot still calls if its hand's strength beats
the real price of the call by a margin of 0.3. On the same deals the result became +61.9
±19.3.

What is left: `resize 1.0` must come out at zero, and shows how much noise the numbers
carry. Beyond that noise the bot loses a little to its own strategy with resized bets, at
worst 2.3 big blinds per 100 hands (`resize 1.25` and `resize 1.5`). That is the price of
the translation itself: a bet read as a neighbouring size gets the answer meant for that
size. The margin of 0.3 was chosen with these same opponents, so it may fit them better
than others. The real fix is a bet bigger than the pot on the menu, and a new training
run.

### How much can the bot be beaten?

`engine/src/lbr.rs` is an attacker that looks for weak spots: local best response, from
Lisý and Bowling, "Equilibrium approximation quality of current no-limit poker bots"
(2017). It holds the bot's whole strategy. It never sees the bot's cards, and keeps a
belief instead: a weight for each of the 1,326 hands the bot can hold, multiplied after
every action of the bot by the chance that the strategy takes that action with that hand.
At its own turn it plays the action that is worth the most if both players then only check
and call to the showdown, and it folds when nothing is worth more than folding. That is a
crude view of the rest of the hand, so what it wins is a lower bound on what a perfect
opponent could win.

    .venv/bin/python measure_exploit.py
    .venv/bin/python measure_exploit.py --after-flop

Big blinds per 100 hands that the attacker wins, 200,000 hands against each version, the
same deals for all, each played from both seats. In the last column the attacker only
checks or calls before the flop.

| Block | Minutes | The attacker wins | Calling before the flop |
|---|---|---|---|
| 1 | 0.5 | +85.6 ±8.6 | +99.8 ±7.8 |
| 2 | 0.9 | +86.3 ±8.8 | +107.2 ±7.7 |
| 4 | 1.9 | +89.8 ±8.9 | +111.8 ±7.9 |
| 8 | 3.8 | +90.9 ±9.0 | +120.7 ±7.9 |
| 16 | 7.5 | +93.4 ±8.9 | +121.2 ±7.8 |
| 32 | 15.0 | +94.3 ±9.0 | +123.6 ±7.9 |
| 64 | 30.0 | +95.5 ±9.0 | +133.0 ±7.9 |

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/img/attacker-dark.svg">
  <img alt="What the attacker wins from each version of the bot" src="docs/img/attacker-light.svg" width="760">
</picture>

Is the attacker right? Its parts are tested on cases worked out by hand. Two more tests
need the data files (`cargo test --release -- --ignored`): one checks that at every
decision the showdown and fold chances it predicts match what then happens, on 4,000
deals. Against the untrained strategy, which always calls, it wins +1675.2 ±15.2. A
separate calculation of what it should win there, going all-in in the first round where it
is ahead, gives +1664.1 ±35.4, and the true best response, waiting for the river, wins
+2527.7.

How to read the number:

- The attacker wins 95.5 big blinds per 100 hands from the final bot, and 133.0 when it
  waits for the flop. The higher number is the better estimate, since both are lower
  bounds. If the bot folded every hand it would lose 75. The paper found the same about
  the competition bots of its time, which were also built by solving a reduced game.
- It does not say the bot is weak against people. The attacker knows the bot's exact
  strategy, which no person does, and the bot still beats every simple bot by a wide
  margin.
- More training made it worse, not better. Against its own earlier versions the bot
  improves with every block, but the attacker wins more from the last version than from
  the first: +99.8 against +133.0 when it calls before the flop. When it attacks from the
  first move it is +85.6 against +95.5, a rise no bigger than the error ranges, though it
  shows in every block. This is a known effect. Johanson, Waugh, Bowling and Zinkevich,
  "Accelerating best response calculation in large extensive games" (2011), found that
  strategies trained by CFR in a reduced game first become less exploitable in the real
  game and then slowly more, while they keep improving inside the reduced game and against
  a fixed opponent. They call it overfitting: training polishes details that are true only
  for the 200 groups of hands, and the attacker tracks 1,326 separate hands. Whether that
  is the reason here was not tested. Which part of the number comes from the groups, the
  short menu or the training was not measured, and neither was how much of the rise comes
  from the attacker's own crude view.
- It is still a lower bound, and it stays on the bot's menu. Bets off the menu are not in
  it.

### Checked, and not yet

The tests play 2,000 random hands through the server and replay each
from the saved record, and play 20,000 hands of random bet sizes against the table bot
with no failure and no illegal action. One decision of the bot takes about 4 microseconds.

It runs on one computer only. Sessions live in memory, so stopping the server ends the
open matches, though the saved hands stay. Off
the tree the bot judges its hand against a random hand, which is crude against a player
who bets big only with strong hands.

## Step 6: Stacks of any size

Until here every hand started with 200 chips each, the only stack the bot had learned. At
a real table the stacks carry over from hand to hand, and a bot trained for 100 big blinds
plays a stack of 10 big blinds badly (measured below). In this step the bot gets a
strategy for every stack size, and the table plays whole matches.

### Only the smaller stack matters

With two players nobody can win or lose more than the smaller of the two stacks. With 350
chips against 50, the hand is exactly the hand of 50 against 50: the other 300 chips can
never be called. So a strategy for every pair of stacks is not needed. One for every size
of the smaller stack is enough.

The table follows the same rule (`table/stacks.py`). It never offers or shows a bet that
the other side cannot match, and all-in is the smaller stack. A match starts with 200
chips each, so the smaller stack is never more than 200.

### A ladder of 16 stack sizes

    .venv/bin/python train_depths.py       # 48 minutes on 14 threads

It trains the bot of step 4, with the same method, at 16 stack sizes from 1 to 100 big
blinds. Each size is at most 1.5 times the one before, so every real stack is close to
one of them. In each hand the bot plays the strategy of the size nearest to the smaller
stack, nearest by ratio: 50 chips are nearer to 60 than to 40. Loading all 16 takes less
than a tenth of a second.

A short stack is a much smaller game, since all the chips are in after fewer bets. Each
size gets 15 minutes of training times the size of its table compared with the table for
200 chips, and at least half a minute. The strategy for 200 chips is the one of step 4.

| Stack | Big blinds | Decisions in the betting tree | Situations the bot tells apart | Minutes of training |
|---|---|---|---|---|
| 2 | 1 | 1 | 169 | 0.5 |
| 3 | 1.5 | 16 | 3,076 | 0.5 |
| 4 | 2 | 16 | 3,076 | 0.5 |
| 6 | 3 | 80 | 15,752 | 0.5 |
| 8 | 4 | 152 | 30,152 | 0.5 |
| 12 | 6 | 556 | 110,828 | 0.5 |
| 16 | 8 | 820 | 163,628 | 0.6 |
| 20 | 10 | 1,132 | 225,904 | 0.8 |
| 30 | 15 | 2,392 | 477,780 | 1.8 |
| 40 | 20 | 3,408 | 680,980 | 2.6 |
| 60 | 30 | 5,624 | 1,124,056 | 4.4 |
| 80 | 40 | 7,416 | 1,482,456 | 5.8 |
| 100 | 50 | 9,628 | 1,924,732 | 7.6 |
| 120 | 60 | 11,932 | 2,385,532 | 9.5 |
| 160 | 80 | 15,028 | 3,004,732 | 12.0 |
| 200 | 100 | 18,652 | 3,729,532 | 30.0, in step 4 |

### What it learned with a short stack

Nobody told the bot how a short stack is played. From self-play alone it arrived at what
tournament players know: with a few big blinds left, go all-in or fold.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/img/short-stacks-dark.svg">
  <img alt="How often the button opens all-in with each starting hand, with 4, 10 and 20 big blinds" src="docs/img/short-stacks-light.svg" width="760">
</picture>

With 4 big blinds the button opens all-in with 73% of its hands, folds 26% and almost
never does anything else. With 10 big blinds it goes all-in with 27% and calls with 55%.
With 20 it goes all-in with 1%, and with 30 or more never. `show_bot.py --stack 8` prints
the chart for any of the 16 sizes.

### How much can each stack size be beaten?

The attacker of step 5 against each of the 16 strategies, with both players starting
every hand at that stack:

    .venv/bin/python measure_exploit.py --depths
    .venv/bin/python measure_exploit.py --depths --after-flop

Big blinds per 100 hands that the attacker wins, 200,000 hands against each. In the last
column the attacker only checks or calls before the flop.

| Stack | Big blinds | The attacker wins | Calling before the flop |
|---|---|---|---|
| 2 | 1 | +0.0 ±0.0 | +0.0 ±0.0 |
| 3 | 1.5 | +0.0 ±0.1 | +0.0 ±0.1 |
| 4 | 2 | -0.3 ±0.2 | -0.2 ±0.2 |
| 6 | 3 | -2.0 ±0.4 | -3.0 ±0.4 |
| 8 | 4 | -0.7 ±0.5 | -5.9 ±0.7 |
| 12 | 6 | -3.1 ±0.8 | -9.6 ±1.2 |
| 16 | 8 | -3.8 ±1.2 | -14.7 ±1.6 |
| 20 | 10 | -3.6 ±1.3 | -14.5 ±1.9 |
| 30 | 15 | -1.0 ±2.1 | -4.7 ±2.7 |
| 40 | 20 | +5.6 ±2.6 | +6.7 ±3.3 |
| 60 | 30 | +24.3 ±3.6 | +19.9 ±4.4 |
| 80 | 40 | +41.7 ±4.6 | +41.9 ±5.2 |
| 100 | 50 | +36.2 ±6.1 | +65.8 ±5.8 |
| 120 | 60 | +49.0 ±6.5 | +82.7 ±6.2 |
| 160 | 80 | +75.9 ±7.8 | +109.9 ±7.0 |
| 200 | 100 | +95.5 ±9.0 | +133.0 ±7.9 |

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/img/depth-attacker-dark.svg">
  <img alt="What the attacker wins from the strategy of each stack size" src="docs/img/depth-attacker-light.svg" width="760">
</picture>

How to read it:

- Up to 15 big blinds the attacker wins nothing, in either form, and at some sizes it loses.
  That does not prove the bot cannot be beaten there: the attacker plans the rest of the
  hand crudely, and what it wins is only a lower bound. It does say that a player who
  knows the whole strategy finds no plain weak spot.
- From 20 big blinds it wins, and as a rule more as the stack gets deeper: the weakness
  that step 5 found belongs to the deep game.
- A likely reason, which was not tested: with a short stack most of the chips go in before
  the flop, where the bot tells all 169 kinds of starting hand apart and loses nothing by
  grouping. The deeper the stack, the more of the hand is played after the flop, where
  hands are in 200 groups and the menu of bets is short.
- The last row is the bot of step 5 again, and the numbers are the same as there.

### What the ladder is worth, and what it costs

    .venv/bin/python measure_ladder.py     # 37 minutes, nearly all of it training

Two measurements in real hands at the table's rules. Each row is 1,999,984 hands, and
every deal is played twice with the seats swapped. The numbers are big blinds per 100 hands
that the bot with all 16 strategies wins.

**Against the bot of step 5.** Before this step the bot would have played its one strategy,
trained for 200 chips, with any stack. Here the bot with the 16 strategies plays that bot,
both holding the same shorter stack.

| Stack | Big blinds | The bot with 16 strategies wins |
|---|---|---|
| 4 | 2 | +40.8 ±0.2 |
| 8 | 4 | +60.1 ±0.2 |
| 12 | 6 | +53.4 ±0.3 |
| 20 | 10 | +39.4 ±0.4 |
| 40 | 20 | +24.2 ±0.6 |
| 60 | 30 | +16.0 ±0.7 |
| 100 | 50 | +6.4 ±0.9 |
| 160 | 80 | +0.6 ±1.1 |

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/img/ladder-dark.svg">
  <img alt="What the bot with a strategy for every stack size wins from the bot with one strategy" src="docs/img/ladder-light.svg" width="760">
</picture>

With 4 big blinds the bot with the 16 strategies wins 60.1 big blinds per 100 hands from the
bot of step 5. For comparison, folding every hand loses 75. The closer the stack is to the
200 chips that bot was trained for, the smaller the gap: 6.4 at 50 big blinds, and at 80
big blinds no difference that this many hands can show.

**Between two sizes.** With a stack that is not one of the 16, the bot plays the nearest
size. To see what that costs, a strategy was trained for exactly that stack, with the same
rule for the training time, and the bot with the 16 strategies played it. A minus is the
price of having 16 sizes and not one for every stack.

| Stack | Big blinds | Nearest of the 16 | The bot with 16 strategies wins |
|---|---|---|---|
| 5 | 2.5 | 6 | -0.4 ±0.1 |
| 10 | 5 | 12 | -0.2 ±0.1 |
| 25 | 12.5 | 30 | -0.4 ±0.4 |
| 50 | 25 | 60 | -0.2 ±0.6 |
| 70 | 35 | 80 | 0.0 ±0.8 |
| 140 | 70 | 160 | -0.5 ±1.1 |
| 180 | 90 | 200 | +0.4 ±1.2 |

In every row the difference is half a big blind per 100 hands at most. At 5 and 10 chips it
is real but tiny, and in the other rows it is no bigger than the range of the measurement.
So 16 sizes are enough, at least against this opponent: the match is against one strategy,
not against a player who looks for the weak spot of playing the nearest size.

### The table plays matches

A match starts with 200 chips each and ends when one side holds all 400. The page shows
the two stacks, who leads, the matches each side has won, and the rate in big blinds per
100 hands over all the hands of the session. "New match" deals 200 each again. In the
history every hand belongs to a match, and a hand's detail shows the stacks it started
with and the stack size whose strategy the bot played.

### Checked, and still open

`tests/` has 102 tests. The new ones check that the bot picks the strategy nearest to the
smaller stack, that a hand with unequal stacks stays on the tree of the smaller one, and
that 20,000 hands with any stacks against random bets play every one of the 16 strategies
with no failure and no illegal action. Twelve whole matches of random actions through the
real server kept 400 chips on the table after every hand and used every strategy.

The bot still plays one opponent only: with three players or more the smaller stack no
longer settles the hand. It plays the same way against everyone. The weak spot against
bets bigger than the pot is still there. Nobody has played this version yet.

## Files

- `kuhn.py`, `leduc.py`: the rules of each game
- `cfr.py`: the trainer, shared by both games
- `evaluate.py`: exact value and exploitability, independent of the trainer
- `train.py`, `train_leduc.py`: run the training and print the results
- `tests/`: check the rules and the evaluator, then the trainer
- `engine/`: Rust. The rules: `cards.rs` ranks hands, `game.rs` plays a hand. The bot:
  `buckets.rs` groups hands, `tree.rs` builds the betting tree, `mccfr.rs` trains,
  `play.rs` runs matches, `leduc.rs` is the small game that tests the trainer
- `show_hand.py`, `compare_pokerkit.py`: watch the engine play, and check it
- `build_buckets.py`, `train_holdem.py`, `show_bot.py`: build, train and look at the bot
- `train_depths.py`: train a strategy for every stack depth of step 6
- `play.py`: run the table in the browser. `share.sh`: open it to friends by a link
- `table/`: `server.py` and `session.py` play matches over HTTP, with the contract in
  `api.md`. `store.py` saves the hands. `bot.py` and `translate.py` put the trained bot at
  a real table, and `stacks.py` is what the table shows when the stacks are unequal.
  `stand_in.py` is a simple bot for trying the page. `web/` is the page
- `docs/figures.py`: draws the charts of this file into `docs/img/`
- `engine/src/lbr.rs`: the attacker
- `measure_translation.py`, `measure_exploit.py`: the two measurements of step 5
- `measure_ladder.py`: the measurement of step 6
- `data/`: the buckets, the trained strategies and the saved hands (not in git), and the
  results: `training.json`, `translation.json`, `exploit.json`, `exploit-after-flop.json`.
  `data/depths/` holds the same for the strategies of step 6, and `ladder.json`
