"""Reading a real bet as one of the few bet sizes the bot learned.

The bot learned a game where a bet is one of a short menu of pot fractions, or all-in.
A real opponent bets any amount. A bet that falls between two sizes on the menu is read
as the smaller or the larger one, at random, with the pseudo-harmonic mapping of
Ganzfried and Sandholm, "Action translation in extensive-form games with large action
spaces: axioms, paradoxes, and the pseudo-harmonic mapping" (IJCAI 2013).

Their conventions, which this module follows:

- Every size is a part of the pot. For a raise the pot is counted after the call that
  comes before the raise, and the size is what the raise adds on top of that call.
- A bet x between two sizes A < x < B is read as A with the chance

      f(A, B, x) = (B - x) * (1 + A) / ((B - A) * (1 + x))

  and as B otherwise. f(A) is 1, f(B) is 0, and f falls in between. It is the only
  rule under which an opponent who calls a bet of size y with chance 1 / (1 + y), as
  in the paper's small poker game, calls x as often as the read of x is called.
- No bet at all (a check, or a call when facing a raise) counts as size 0, so a bet
  smaller than the smallest size on the menu is sometimes read as no bet. All-in is the
  largest size, so a bet bigger than every other size is read as that size or all-in.
  A bet outside the menu's range is read as the nearest end.

The mapping only says where a bet lands. What the bot does when the real hand and its
reduced game then hold different pots is in `table/bot.py`.
"""

import bisect


def chance_of_smaller(smaller, larger, x):
    """The chance that a bet of size `x` is read as `smaller` rather than `larger`."""
    return (larger - x) * (1 + smaller) / ((larger - smaller) * (1 + x))


def translate(x, sizes, rng):
    """The place in `sizes` (rising, sizes as parts of the pot) that a bet of size `x` is read as.

    `rng` is a `random.Random`. A bet that equals a size is read as that size without a draw.
    """
    if x <= sizes[0]:
        return 0
    if x >= sizes[-1]:
        return len(sizes) - 1
    larger = bisect.bisect_left(sizes, x)
    if sizes[larger] == x:
        return larger
    smaller = larger - 1
    if rng.random() < chance_of_smaller(sizes[smaller], sizes[larger], x):
        return smaller
    return larger


def share(total, price, pot):
    """A bet or raise to `total` as a part of the pot.

    `price` is the bet to match before it, and `pot` the chips in the middle once that
    bet is matched.
    """
    return (total - price) / pot
