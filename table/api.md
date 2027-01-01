# The table's HTTP API

The page in `table/web/` talks to the server in `table/server.py` with JSON over HTTP.
One person plays the bot heads-up. The blinds are 1 and 2, and the button changes sides
after every hand. The button posts the small blind and acts first before the flop. After
the flop the big blind acts first.

A **session** is one person at the table. It is made of **matches**: both sides start a
match with 200 chips, the stacks carry over from hand to hand, and the match ends when
one side holds all 400. Then the next hand starts a new match. Hands are numbered over
the whole session, and the button keeps changing sides across matches.

With unequal stacks only the smaller one can be won or lost. The table never shows or
offers chips that the other side cannot match: a bet, a blind and the pot are counted
up to what the other side can call, and the chips above that never leave their stack.

Amounts are whole chips. A card is two characters, rank then suit: `As`, `Td`, `7h`, `2c`.

## Requests

| Request | Body or query | Answer |
|---|---|---|
| `POST /api/session` | `{"name": "Dana"}` | `{"session": "k3j...", "state": State}` |
| `POST /api/action` | `{"session": "...", "action": "raise", "amount": 12}` | `State` |
| `POST /api/next` | `{"session": "..."}` | `State` |
| `GET /api/state` | `?session=...` | `State`, with no events |
| `GET /api/hands` | `?session=...` | `{"hands": [HandSummary]}`, newest first |
| `GET /api/hands/{hand}` | `?session=...` | `HandRecord` |
| `GET /` | | the page, and the other files of `table/web/` beside it |

- `POST /api/session` starts a session, its first match and the first hand. `name` is 1
  to 40 characters and is saved with every hand. The server keeps at most 200 sessions.
  When it is full it first drops the sessions that had no request for 12 hours, and if
  there is still no place it answers 503.
- `POST /api/action` plays the person's action. `action` is `fold`, `check`, `call`,
  `bet` or `raise`. The server treats `check` like `call` and `bet` like `raise`.
  `amount` goes only with `bet` and `raise`: the total that the person's bet reaches in
  this betting round, as in "raise to 12". The server then lets the bot act until it is
  the person's turn again or the hand is over, and answers with the new state.
- `POST /api/next` deals the next hand. Only once a hand is over. After the hand that
  ended a match it starts the next match, with 200 chips each.
- `GET /api/state` is for a page that was reloaded.
- A request the server cannot carry out gets status 400, or 404 for a session or a hand
  it does not know, or 503 for a new session when the table is full, with
  `{"detail": "what was wrong"}`.

## State

```json
{
  "hand": 3,
  "button": "you",
  "street": "flop",
  "board": ["Ks", "8s", "3d"],
  "pot": 12,
  "you": {"cards": ["As", "5s"], "stack": 194, "bet": 0},
  "bot": {"cards": null, "stack": 194, "bet": 0},
  "to_act": "you",
  "legal": {"fold": false, "call": 0, "raise": {"min": 2, "max": 194}},
  "events": [],
  "over": false,
  "result": null,
  "match": {"number": 1, "hands": 2, "stacks": {"you": 194, "bot": 206}, "winner": null,
            "wins": {"you": 0, "bot": 0}},
  "total": {"hands": 2, "won": -6, "per_100": -150.0},
  "explain": true
}
```

- `hand`: the number of the hand in this session, from 1.
- `button`: `"you"` or `"bot"`, whoever has the button in this hand. The person has it
  in the first hand.
- `street`: `preflop`, `flop`, `turn` or `river`. It stays on the last one once the hand is over.
- `pot`: every chip in the middle, the bets of this betting round included.
- `you.stack`, `bot.stack`: the chips behind, not counting the bets.
- `you.bet`, `bot.bet`: chips put in during this betting round.
- `bot.cards`: `null` until a showdown. After a hand that ended in a fold it stays `null`.
- `to_act`: `"you"`, or `null` once the hand is over. It is never the bot, because the
  bot has already acted when the server answers.
- `legal`: `null` when `to_act` is `null`. `fold` is false when there is nothing to call.
  `call` is the chips to add, and 0 means a check. `raise` holds the smallest and the
  largest `amount` for a bet or a raise, or is `null` when the person can only call or
  fold. `max` is the most that the bot can match: all-in for whoever has the smaller
  stack. When the only raise left is smaller than a full raise, `min` equals `max`.
- `events`: everything that happened since the last answer to this session, in order.
  The page shows them one at a time.
- `result`: a `Result` once `over` is true. By then the pot has been paid out: `pot`
  and both bets are 0, and each stack holds the hand's winnings or loss.
- `match`: the match being played. `number` counts the matches of the session from 1,
  and `hands` the finished hands of this match. `stacks` are the chips each side started
  the current hand with, or holds after it once `over` is true. `winner` is `null`, or
  `"you"` or `"bot"` once this hand ended the match. `wins` counts the matches each side
  has won in this session, this one included once it has a winner.
- `total`: over the whole session: finished hands, the chips the person won in them, and
  big blinds won per 100 hands (0.0 before the first hand ends).
- `explain`: whether this server shows the bot's reasons after a hand (`HandRecord.reasons`).

## Event

```json
{"type": "blinds", "small": {"who": "you", "amount": 1}, "big": {"who": "bot", "amount": 2}, "stacks": {"you": 194, "bot": 206}}
{"type": "action", "who": "bot", "action": "raise", "amount": 6, "all_in": false, "pot": 8}
{"type": "deal", "street": "flop", "cards": ["Ks", "8s", "3d"]}
{"type": "showdown", "you": {"cards": ["As", "5s"], "hand": "flush"}, "bot": {"cards": ["8h", "7h"], "hand": "pair"}}
{"type": "result", "winner": "you", "won": 12, "showdown": true}
```

- `blinds`: `stacks` are the chips each side had before the blinds were posted. A blind
  is smaller than 1 or 2 when one side cannot cover it. When a blind took a side's last
  chip and nothing is left to decide, the rest of the hand's events follow at once.
- `action`: `who` is `"you"` or `"bot"`. `action` is `fold`, `check`, `call`, `bet` or
  `raise`: a `call` of nothing is a `check`, and the first chips put in on the flop, turn
  or river are a `bet`. `amount` is the chips added for a `call`, the total of the betting
  round for a `bet` or a `raise`, and 0 otherwise. `all_in` says the action took the
  player's last chips. `pot` is the pot after the action.
- `deal`: only the new cards.
- `showdown`: `hand` is the name of the best five cards, as `holdem.rank_hand` gives it:
  `high card`, `pair`, `two pair`, `three of a kind`, `straight`, `flush`, `full house`,
  `four of a kind` or `straight flush`.
- `result`: the same fields as `Result`.

## Result

`{"winner": "you", "won": 12, "showdown": true, "stacks": {"you": 206, "bot": 194}}`.
`winner` is `"you"`, `"bot"` or `"split"`. `won` is the chips the person won in this
hand, negative for a loss. `stacks` are the chips each side holds after the hand.

## HandSummary

`{"hand": 3, "match": 1, "button": "you", "you": ["As", "5s"], "board": ["Ks", "8s", "3d"], "won": 12, "showdown": false}`

`match` is the number of the match that the hand belongs to.

## HandRecord

```json
{
  "hand": 3,
  "match": 1,
  "stacks": {"you": 194, "bot": 206},
  "button": "you",
  "played_at": "2026-12-31T22:10:05Z",
  "you": ["As", "5s"],
  "bot": ["8h", "7h"],
  "board": ["Ks", "8s", "3d"],
  "events": [],
  "result": {"winner": "you", "won": 12, "showdown": false},
  "reasons": []
}
```

- `stacks`: the chips each side started the hand with.
- `board`: the cards that came out before the hand ended.
- `events`: every event of the hand, in order. In a record, an action of the bot also
  carries `"ms"`, the time it took to decide, in milliseconds.
- `reasons`: one `Reason` for each action of the bot, in order. An entry is `null` when
  the bot failed and the server played a check or a fold in its place. With `explain`
  off the whole list is `null`, and `bot` is `null` unless there was a showdown.

## Reason

Made by `TableBot.act` in `table/bot.py`, and passed on by the server as it is.

```json
{
  "street": "flop",
  "cards": ["8h", "7h"],
  "board": ["Ks", "8s", "3d"],
  "group": 156,
  "groups": 200,
  "strength": 0.68,
  "depth": 200,
  "pot": 12,
  "to_call": 4,
  "read": null,
  "options": [
    {"action": "fold", "amount": 0, "all_in": false, "chance": 0.05},
    {"action": "call", "amount": 4, "all_in": false, "chance": 0.7},
    {"action": "raise", "amount": 16, "all_in": false, "chance": 0.25},
    {"action": "raise", "amount": 198, "all_in": true, "chance": 0.0}
  ],
  "chosen": 1,
  "note": null
}
```

- `group`, `groups`: the group of similar hands that the bot's hand is in on this street.
  Group 0 is the weakest and `groups - 1` the strongest.
- `strength`: the average chance of the hands in that group to beat a random hand.
- `depth`: the stack, in chips, of the strategy that the bot played this hand by. The bot
  has one strategy for each of a ladder of stacks, and takes the one nearest to the
  smaller of the two stacks at the start of the hand.
- `pot`, `to_call`: the real pot before the bot acted, and the chips it had to add to call.
- `read`: `null`, or a `Read` when the person's last bet was not a size on the bot's menu.
- `options`: what the bot could do, in the order of its menu, in real chips. `action`,
  `amount` and `all_in` mean what they mean in an action event. `chance` is the
  probability that its strategy gives the action, and the chances add up to 1.
- `chosen`: the place in `options` of the action it played.
- `note`: `null`, or `"off_tree"` when the real hand reached a spot that the bot's reduced
  game does not have and the bot fell back on a simple rule.

A `Read` is `{"share": 0.58, "as_share": 0.67, "as_all_in": false, "menu": [0.33, 0.67, 1.0]}`.
`share` is the person's bet as a part of the pot, where the pot is counted after the
call that came before the raise. `as_share` is the size on the bot's menu that the bet
was treated as, and 0 means it was treated as no bet at all. `as_all_in` says it was
treated as all-in. `menu` holds the sized bets that the bot trained on at that point, as
parts of the pot, without all-in.

A program that reads these objects must ignore keys it does not know.
