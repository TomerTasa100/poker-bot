// The table: one person plays the bot heads-up. See table/api.md for the server.

import { api, ApiError } from "./api.js";
import {
  ALL_IN, actionSentence, card, cardBack, cardSlot, dealSentence, esc, handName, num, resultSentence, signed,
} from "./words.js";
import { handDetailHTML, handListHTML } from "./history.js";

const $ = (id) => document.getElementById(id);
const STORE = "pokerTable.v1";
const BLINDS = { small: 1, big: 2 };
const SLOW = 600;
const FAST = 150;
const GATHER = 320; // the bets slide into the pot
const QUICK = [[1 / 3, "שליש"], [1 / 2, "חצי"], [2 / 3, "שני שלישים"], [1, "קופה"]];

const app = {
  name: null,
  session: null,
  fast: false,
  state: null, // the last State from the server
  view: null, // what the table shows now; it runs ahead of `state` during playback
  info: null, // {hand, folded, showdown} of the hand on the table, learnt from events
  phase: "boot", // boot | busy | playing | idle
  hands: [],
  amount: null,
  openHand: null,
};

/* ---------- storage ---------- */

function load() {
  try {
    const saved = JSON.parse(localStorage.getItem(STORE) || "{}");
    if (typeof saved.name === "string" && saved.name.trim()) app.name = saved.name.trim().slice(0, 40);
    if (typeof saved.session === "string" && saved.session) app.session = saved.session;
    app.fast = saved.fast === true;
  } catch {
    /* a broken entry is the same as none */
  }
}

function save() {
  try {
    localStorage.setItem(STORE, JSON.stringify({ name: app.name, session: app.session, fast: app.fast }));
  } catch {
    /* private mode: the page still works, it just forgets on reload */
  }
}

/* ---------- errors ---------- */

let retryAction = null;

function showError(error, retry) {
  let text;
  if (error instanceof ApiError) {
    if (error.status === 0) {
      text = "אין חיבור לשרת. בדקו שהשרת רץ ושהכתובת נכונה, ואז נסו שוב.";
    } else if (error.status === 503) {
      text = "השולחן מלא כרגע, כי יותר מדי משחקים פתוחים. נסו שוב בעוד כמה דקות.";
    } else if (error.detail) {
      text = `השרת לא ביצע את הבקשה, וזה ההסבר שהוא נתן: <bdi dir="auto" class="detail">${esc(error.detail)}</bdi>`;
    } else {
      text = `השרת החזיר שגיאה בלי הסבר (קוד ${num(error.status)}).`;
    }
  } else {
    console.error(error);
    text = "משהו השתבש בדף עצמו. נסו לטעון אותו מחדש.";
  }
  $("errorText").innerHTML = text;
  retryAction = retry || null;
  $("errorRetry").hidden = !retry;
  $("error").hidden = false;
}

function hideError() {
  $("error").hidden = true;
  retryAction = null;
}

function fail(error, retry) {
  app.phase = app.state ? "idle" : "boot";
  renderBar();
  showError(error, retry);
}

/* ---------- talking to the server ---------- */

async function start(name, notice) {
  app.phase = "busy";
  renderBar();
  try {
    const answer = await api.start(name);
    app.session = answer.session;
    app.name = name;
    app.view = null;
    app.info = null;
    app.hands = [];
    save();
    renderNames();
    renderHands();
    hideError();
    await show(answer.state);
    if (notice) setStatus(notice);
  } catch (error) {
    fail(error, () => start(name, notice));
  }
}

async function restore() {
  app.phase = "busy";
  renderBar();
  try {
    const state = await api.state(app.session);
    hideError();
    if (state.over) await recoverInfo(state.hand);
    await show(state);
    refreshHands();
  } catch (error) {
    if (error instanceof ApiError && error.status === 404) {
      await start(app.name, "המשחק הקודם כבר לא קיים בשרת, אז התחיל משחק חדש.");
    } else {
      fail(error, restore);
    }
  }
}

async function recoverInfo(hand) {
  try {
    const record = await api.hand(app.session, hand);
    const info = { hand, folded: null, showdown: null };
    for (const ev of record.events || []) {
      if (ev && ev.type === "action" && ev.action === "fold") info.folded = ev.who;
      if (ev && ev.type === "showdown") info.showdown = { you: ev.you && ev.you.hand, bot: ev.bot && ev.bot.hand };
    }
    app.info = info;
  } catch {
    /* only the hand names are lost */
  }
}

async function act(action, amount) {
  if (app.phase !== "idle") return;
  app.phase = "busy";
  renderBar();
  try {
    const state = await api.act(app.session, action, amount);
    hideError();
    await show(state);
  } catch (error) {
    if (error instanceof ApiError && error.status === 404) {
      await start(app.name, "המשחק הקודם כבר לא קיים בשרת, אז התחיל משחק חדש.");
      return;
    }
    fail(error, error instanceof ApiError && error.status === 0 ? () => act(action, amount) : null);
    if (error instanceof ApiError && error.status !== 0) quietRefresh();
  }
}

async function next() {
  if (app.phase !== "idle" || !app.state || !app.state.over) return;
  app.phase = "busy";
  renderBar();
  try {
    const state = await api.next(app.session);
    hideError();
    await show(state);
  } catch (error) {
    if (error instanceof ApiError && error.status === 404) {
      await start(app.name, "המשחק הקודם כבר לא קיים בשרת, אז התחיל משחק חדש.");
      return;
    }
    fail(error, next);
    if (error instanceof ApiError && error.status !== 0) quietRefresh();
  }
}

/** After a refused request, make sure the table shows what the server has. */
async function quietRefresh() {
  try {
    const state = await api.state(app.session);
    if (app.phase === "idle") await show(state);
  } catch {
    /* the error is already on the screen */
  }
}

async function refreshHands() {
  if (!app.session) return;
  try {
    const answer = await api.hands(app.session);
    app.hands = Array.isArray(answer.hands) ? answer.hands : [];
    renderHands();
  } catch (error) {
    if (!(error instanceof ApiError && error.status === 404)) {
      $("sideList").innerHTML = `<p class="dim">לא הצלחנו לטעון את הידיים הקודמות.</p>`;
    }
  }
}

/* ---------- playback ---------- */

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

function stepDelay(ev) {
  const base = app.fast ? FAST : SLOW;
  if (ev.type === "deal") return base * 1.2;
  if (ev.type === "result") return base * 1.4;
  return base;
}

async function show(state) {
  app.state = state;
  const events = Array.isArray(state.events) ? state.events.filter((e) => e && typeof e === "object") : [];
  if (events.length) {
    app.phase = "playing";
    renderBar();
    let view = app.view ? structuredClone(app.view) : viewFromState(state);
    for (let i = 0; i < events.length; i += 1) {
      const ev = events[i];
      const immediate = i === 0 && (ev.type === "blinds" || (ev.type === "action" && ev.who === "you"));
      if (!immediate) {
        if (ev.type === "action" && ev.who === "bot" && view.toAct !== "bot") {
          view = { ...view, toAct: "bot" };
          app.view = view;
          renderTable(view);
        }
        await sleep(stepDelay(ev));
      }
      if (ENDS_ROUND.has(ev.type) && (view.you.bet > 0 || view.bot.bet > 0)) {
        view = await gather(view);
        app.view = view;
        renderTable(view);
      }
      const step = applyEvent(view, ev, state);
      if (!step) continue;
      view = step;
      app.view = view;
      renderTable(view);
    }
  }
  app.view = viewFromState(state, app.view);
  app.phase = "idle";
  renderTable(app.view);
  renderBar();
  renderMatch(state);
  if (state.over) refreshHands();
}

const ENDS_ROUND = new Set(["deal", "showdown", "result"]);

/** The bets of a finished betting round slide to the middle and join the pot. */
async function gather(view) {
  $("felt").classList.add("gather");
  await sleep(app.fast ? FAST : GATHER);
  $("felt").classList.remove("gather");
  const v = structuredClone(view);
  v.you.bet = 0;
  v.bot.bet = 0;
  return v;
}

function seatFromState(side, info, who, before) {
  return {
    cards: Array.isArray(side && side.cards) ? side.cards : null,
    stack: Number(side && side.stack) || 0,
    bet: Number(side && side.bet) || 0,
    folded: Boolean(info && info.folded === who),
    hand: info && info.showdown ? info.showdown[who] : null,
    last: before ? before.last : null, // the last move in this betting round, for the label beside the chips
  };
}

/** Once a hand is over, show the stacks after the pot was paid. */
function settle(you, bot, result) {
  const stacks = result.stacks;
  if (!stacks || !Number.isFinite(Number(stacks.you)) || !Number.isFinite(Number(stacks.bot))) return;
  you.stack = Number(stacks.you);
  bot.stack = Number(stacks.bot);
  you.bet = 0;
  bot.bet = 0;
}

function viewFromState(state, previous) {
  if (!app.info || app.info.hand !== state.hand) app.info = { hand: state.hand, folded: null, showdown: null };
  const info = app.info;
  let status = previous && previous.hand === state.hand ? previous.status : "";
  if (state.over && state.result) status = resultSentence(state.result);
  else if (!status) status = `יד ${num(state.hand)}.`;
  const same = previous && previous.hand === state.hand;
  const you = seatFromState(state.you, info, "you", same ? previous.you : null);
  const bot = seatFromState(state.bot, info, "bot", same ? previous.bot : null);
  if (state.over && state.result) settle(you, bot, state.result);
  if (!same && !state.over && state.street === "preflop") {
    // The page was loaded in the middle of the first betting round. A blind that is still
    // the size it was posted at belongs to a player who has not moved yet.
    for (const [seat, who] of [[you, "you"], [bot, "bot"]]) {
      const small = state.button === who;
      if (seat.bet === (small ? BLINDS.small : BLINDS.big)) seat.last = { kind: small ? "small" : "big", allIn: false };
    }
  }
  return {
    hand: state.hand,
    button: state.button,
    street: state.street,
    board: Array.isArray(state.board) ? [...state.board] : [],
    // once over, keep the pot that was played for, whatever the server counts afterwards
    pot: state.over && previous && previous.hand === state.hand ? previous.pot : Number(state.pot) || 0,
    you,
    bot,
    over: Boolean(state.over),
    result: state.result || null,
    toAct: state.to_act,
    status,
  };
}

function applyEvent(view, ev, state) {
  const v = structuredClone(view);
  switch (ev.type) {
    case "blinds": {
      if (!ev.small || !ev.big) return null;
      const small = Number(ev.small.amount) || 0;
      const big = Number(ev.big.amount) || 0;
      const held = ev.stacks || {};
      app.info = { hand: state.hand, folded: null, showdown: null };
      const seat = (who) => {
        const isSmall = who === ev.small.who;
        const blind = isSmall ? small : big;
        const stack = (Number(held[who]) || 0) - blind;
        return {
          cards: who === "you" ? state.you.cards : null, stack, bet: blind,
          folded: false, hand: null, last: { kind: isSmall ? "small" : "big", allIn: stack === 0 },
        };
      };
      // The first hand of a later match: the chips were just handed out again.
      const match = state.match || {};
      const opens = Number(match.number) > 1 && (Number(match.hands) || 0) === (state.over ? 1 : 0);
      return {
        hand: state.hand, button: ev.small.who, street: "preflop", board: [], pot: small + big,
        you: seat("you"), bot: seat("bot"), over: false, result: null, toAct: null,
        status: `${opens ? `משחק ${num(match.number)} מתחיל, ולכל צד שוב ${num(held.you)} צ'יפים. ` : ""}יד ${num(state.hand)}. ${ev.small.who === "you"
          ? "הכפתור אצלך, ולכן הדיבור הראשון אצלך."
          : "הכפתור אצל הבוט, ולכן הוא מדבר ראשון."}`,
      };
    }
    case "action": {
      const who = ev.who === "bot" ? "bot" : "you";
      const p = v[who];
      const amount = Number(ev.amount) || 0;
      if (ev.action === "call") {
        p.bet += amount;
        p.stack -= amount;
      } else if (ev.action === "bet" || ev.action === "raise") {
        p.stack -= amount - p.bet;
        p.bet = amount;
      } else if (ev.action === "fold") {
        p.folded = true;
        app.info.folded = who;
      }
      if (ev.all_in) p.stack = 0;
      p.last = { kind: ev.action === "call" && amount === 0 ? "check" : ev.action, allIn: Boolean(ev.all_in) };
      if (ev.pot != null) v.pot = Number(ev.pot) || v.pot;
      v.toAct = null;
      v.status = actionSentence(who, ev.action, amount, ev.all_in);
      return v;
    }
    case "deal": {
      const list = Array.isArray(ev.cards) ? ev.cards : [];
      v.board = [...v.board, ...list];
      v.street = ev.street || v.street;
      v.you.bet = 0;
      v.bot.bet = 0;
      v.you.last = null;
      v.bot.last = null;
      v.toAct = null;
      const opener = firstToSpeak(v);
      v.status = dealSentence(ev.street, list)
        + (opener ? `. ${opener === "you" ? "הדיבור הראשון אצלך." : "הבוט מדבר ראשון."}` : "");
      return v;
    }
    case "showdown": {
      const you = ev.you || {};
      const bot = ev.bot || {};
      if (Array.isArray(bot.cards)) v.bot.cards = bot.cards;
      if (Array.isArray(you.cards)) v.you.cards = you.cards;
      v.you.hand = you.hand || null;
      v.bot.hand = bot.hand || null;
      app.info.showdown = { you: you.hand || null, bot: bot.hand || null };
      v.status = `חושפים קלפים. אצלך ${esc(handName(you.hand))}, ואצל הבוט ${esc(handName(bot.hand))}.`;
      return v;
    }
    case "result": {
      v.over = true;
      v.result = ev;
      settle(v.you, v.bot, ev);
      v.status = resultSentence(ev);
      return v;
    }
    default:
      return null; // an event this page does not know
  }
}

/* ---------- drawing the table ---------- */

let drawn = { hand: null };

/** Who opens the betting on this street: the button before the flop, the other player after it. */
function firstToSpeak(v) {
  if (v.over || v.you.folded || v.bot.folded) return null;
  if (v.button !== "you" && v.button !== "bot") return null;
  // Before the flop the button still has to answer a big blind that took the other side's last chips.
  if (v.street === "preflop") return v[v.button].stack === 0 ? null : v.button;
  if (v.you.stack === 0 || v.bot.stack === 0) return null; // someone is all-in, so nobody has a move left
  return v.button === "you" ? "bot" : "you";
}

const CHIPS = [[100, "k"], [25, "g"], [5, "r"], [1, "w"]];

/** A pile of chips worth `amount`: as few chips as possible, in columns of up to five. */
function chipStack(amount) {
  let rest = Math.max(0, Math.round(Number(amount) || 0));
  const all = [];
  for (const [value, colour] of CHIPS) {
    while (rest >= value && all.length < 15) {
      all.push(colour);
      rest -= value;
    }
  }
  const columns = [];
  for (let i = 0; i < all.length; i += 5) {
    columns.push(`<span class="col">${all.slice(i, i + 5).map((c) => `<i class="chip ${c}"></i>`).join("")}</span>`);
  }
  return `<span class="chips" aria-hidden="true">${columns.join("")}</span>`;
}

function wagerHTML(amount, extra = "") {
  return `<span class="wager${extra}">${chipStack(amount)}<b class="amt">${num(amount)}</b></span>`;
}

const LABELS = {
  small: ["blind", "בליינד קטן"], big: ["blind", "ביג בליינד"],
  check: ["check", "צ'ק"], call: ["call", "השוואה"], bet: ["bet", "הימור"], raise: ["raise", "העלאה"],
};

/** The label of a player's last move, in the colour of that move. */
function labelHTML(last) {
  const known = LABELS[last.kind];
  if (!known) return "";
  const allIn = `<span class="lab allin">אול-אין</span>`;
  if (last.allIn && (last.kind === "bet" || last.kind === "raise")) return allIn;
  return `<span class="lab ${known[0]}">${known[1]}</span>${last.allIn ? allIn : ""}`;
}

/** What lies in front of a player: the label of the move, then the chips and their number. */
function spotHTML(p, who, v, fresh) {
  if (v.over) {
    const wins = v.result && v.result.winner === who && v.pot > 0;
    const label = p.hand ? `<span class="lab hand">${esc(handName(p.hand))}</span>`
      : p.folded ? `<span class="lab fold">קיפול</span>` : "";
    return label + (wins ? `<span class="lab win">הקופה</span>${wagerHTML(v.pot, ` win${fresh ? " new" : ""}`)}` : "");
  }
  let label = "";
  if (p.hand) label = `<span class="lab hand">${esc(handName(p.hand))}</span>`;
  else if (p.folded) label = `<span class="lab fold">קיפול</span>`;
  else if (p.last) label = labelHTML(p.last);
  return label + (p.bet > 0 ? wagerHTML(p.bet, fresh ? " new" : "") : "");
}

function renderTable(v) {
  const first = drawn.hand === null; // the first picture after loading the page is not animated
  if (drawn.hand !== v.hand) {
    drawn = {
      hand: v.hand, board: first ? v.board.length : 0, botFaces: first && Array.isArray(v.bot.cards),
      bet: { you: first ? v.you.bet : 0, bot: first ? v.bot.bet : 0 }, spot: { you: null, bot: null },
      pot: null, pile: 0,
    };
  }
  const opener = firstToSpeak(v);
  const turn = v.over ? null : v.toAct;
  const winner = v.over && v.result ? v.result.winner : null;

  for (const who of ["you", "bot"]) {
    const p = v[who];
    $(`${who}Dealer`).hidden = v.button !== who;
    $(`${who}Role`).textContent = v.button === who ? "בליינד קטן" : "ביג בליינד";
    $(`${who}Stack`).innerHTML = num(p.stack);
    $(`${who}First`).hidden = opener !== who;
    $(`${who}Turn`).hidden = turn !== who;
    $(`${who}AllIn`).hidden = !(p.stack === 0 && !v.over && !p.folded);
    const seat = $(`${who}Seat`);
    seat.classList.toggle("folded", p.folded);
    seat.classList.toggle("won", winner === who);
    seat.classList.toggle("turn", turn === who);

    // the chips are redrawn only when something changed, so a move's animation is never cut short
    const key = spotHTML(p, who, v, false);
    if (key !== drawn.spot[who]) {
      const grew = v.over ? winner === who : p.bet > drawn.bet[who];
      $(`${who}Spot`).innerHTML = grew && !first ? spotHTML(p, who, v, true) : key;
      drawn.spot[who] = key;
    }
    drawn.bet[who] = p.bet;
  }

  $("youCards").innerHTML = v.you.cards ? v.you.cards.map((c) => card(c)).join("") : cardBack() + cardBack();
  const faces = Array.isArray(v.bot.cards);
  $("botCards").innerHTML = faces
    ? v.bot.cards.map((c) => card(c, "sm")).join("") : cardBack("sm") + cardBack("sm");
  $("botCards").classList.toggle("reveal", faces && !drawn.botFaces);
  drawn.botFaces = faces;

  const slots = [];
  for (let i = 0; i < 5; i += 1) {
    if (i < v.board.length) {
      const html = card(v.board[i]);
      slots.push(i >= drawn.board ? html.replace('class="card', 'class="card new') : html);
    } else {
      slots.push(cardSlot());
    }
  }
  $("board").innerHTML = slots.join("");
  drawn.board = v.board.length;

  // The pot shows one number, every chip in the middle. The chips drawn beside it are the ones
  // already gathered from earlier betting rounds; the bets of this round still lie in front of
  // the players. After the hand the chips move to the winner, and stay here only for a split pot.
  const paidOut = v.over && (winner === "you" || winner === "bot");
  const pile = paidOut ? 0 : Math.max(0, v.pot - v.you.bet - v.bot.bet);
  const potKey = v.over && (!v.pot || paidOut) ? "" : `${pile}|${v.pot}`;
  if (potKey !== drawn.pot) {
    const grew = !first && pile > 0 && pile !== drawn.pile;
    $("pot").innerHTML = potKey === "" ? ""
      : `${pile > 0 ? chipStack(pile).replace('class="chips"', `class="chips${grew ? " new" : ""}"`) : ""}<span>קופה</span><b>${num(v.pot)}</b>`;
    drawn.pot = potKey;
    drawn.pile = pile;
  }
  const yours = turn === "you" && app.phase === "idle";
  $("status").innerHTML = (v.status || "") + (yours ? `${v.status ? " " : ""}<b>תורך.</b>` : "");
}

function renderNames() {
  $("youName").textContent = app.name || "את/ה";
  $("sYouName").textContent = app.name || "את/ה";
  $("youAvatar").textContent = app.name ? [...app.name.trim()][0].toUpperCase() : "";
}

/** The chips that are on the scoreboard, to bump a number only when it changes. */
let scoreShown = null;

function handsWords(hands) {
  return hands === 1 ? "יד אחת" : `${num(hands)} ידיים`;
}

/** The scoreboard: the chips each side holds in this match, who is ahead, and the matches that ended. */
function renderMatch(state) {
  const match = state && state.match;
  if (!match || typeof match !== "object" || !match.stacks) return;
  const you = Number(match.stacks.you) || 0;
  const bot = Number(match.stacks.bot) || 0;
  const hands = Number(match.hands) || 0;
  const number = Number(match.number) || 1;
  $("mYou").innerHTML = num(you);
  $("mBot").innerHTML = num(bot);
  if (match.winner) {
    $("mLead").textContent = match.winner === "you" ? "ניצחת במשחק" : "הבוט ניצח במשחק";
    $("mHands").innerHTML = `משחק ${num(number)} נגמר אחרי ${handsWords(hands)}`;
  } else {
    $("mLead").textContent = !hands ? (number > 1 ? "משחק חדש מתחיל" : "המשחק מתחיל")
      : you > bot ? "היתרון אצלך" : you < bot ? "היתרון אצל הבוט" : "שוויון";
    $("mHands").innerHTML = `משחק ${num(number)}, ${!hands ? "יד ראשונה" : `אחרי ${handsWords(hands)}`}`;
  }
  $("match").classList.toggle("ahead", you > bot);
  $("match").classList.toggle("behind", you < bot);
  const share = $("mShare");
  share.querySelector(".you").style.flexGrow = String(you);
  share.querySelector(".bot").style.flexGrow = String(bot);
  share.setAttribute("aria-label", `אצלך ${you} צ'יפים ואצל הבוט ${bot}, מתוך ${you + bot}`);

  const wins = match.wins || {};
  const yours = Number(wins.you) || 0;
  const bots = Number(wins.bot) || 0;
  // Once a match has ended the person knows the rule, and its place goes to the matches won.
  $("mRule").innerHTML = yours + bots === 0
    ? `הערימות ממשיכות מיד ליד, והמשחק נגמר כשכל ${num(you + bot)} הצ'יפים אצל צד אחד.`
    : `משחקים שנגמרו: ${num(yours)} לך, ${num(bots)} לבוט.`;
  if (state.total) $("mPer").innerHTML = signed(state.total.per_100, 1);

  if (scoreShown !== null && scoreShown !== you) {
    for (const id of ["mYou", "mBot"]) {
      const el = $(id);
      el.classList.remove("bump");
      void el.offsetWidth; // start the animation again
      el.classList.add("bump");
    }
  }
  scoreShown = you;
}

/* ---------- the action bar ---------- */

function biggestBet(s) {
  return Math.max(Number(s.you.bet) || 0, Number(s.bot.bet) || 0);
}

function sizeFor(s, fraction) {
  const call = Number(s.legal.call) || 0;
  return Math.round(biggestBet(s) + fraction * ((Number(s.pot) || 0) + call));
}

function clampAmount(s, amount) {
  const { min, max } = s.legal.raise;
  return Math.min(max, Math.max(min, Math.round(amount)));
}

function raiseLabel(s, amount) {
  const { max } = s.legal.raise;
  if (amount === max) return `${ALL_IN} ${num(amount)}`;
  return biggestBet(s) === 0 ? `הימור ${num(amount)}` : `העלאה <span class="nw">ל-${num(amount)}</span>`;
}

function controlsHTML(s) {
  const legal = s.legal;
  const call = Number(legal.call) || 0;
  const raise = legal.raise && Number.isFinite(legal.raise.min) && Number.isFinite(legal.raise.max) ? legal.raise : null;
  let sizer = "";
  if (raise && raise.max > raise.min) {
    const quick = QUICK
      .map(([fraction, word]) => [sizeFor(s, fraction), word])
      .filter(([amount]) => amount >= raise.min && amount < raise.max)
      .map(([amount, word]) => `<button type="button" class="q" data-amount="${amount}">${word}<small>${num(amount)}</small></button>`)
      .join("");
    sizer = `<div class="sizer">
      <div class="quick" role="group" aria-label="גודל מהיר">${quick}
        <button type="button" class="q" data-amount="${raise.max}">אול-אין<small>${num(raise.max)}</small></button></div>
      <div class="slide">
        <input type="range" id="amountRange" min="${raise.min}" max="${raise.max}" step="1" aria-label="גודל ההימור">
        <input type="number" id="amountField" inputmode="numeric" min="${raise.min}" max="${raise.max}" step="1"
          aria-label="גודל ההימור בצ'יפים" aria-describedby="amountHint">
      </div>
      <p class="hint" id="amountHint">בין ${num(raise.min)} ל-${num(raise.max)} צ'יפים</p>
    </div>`;
  }
  const allInCall = call > 0 && call >= (Number(s.you.stack) || 0);
  const callText = call === 0 ? "צ'ק" : `<span>השוואה ${num(call)}</span>${allInCall ? "<small>אול-אין</small>" : ""}`;
  return `${sizer}<div class="acts">
    ${legal.fold ? `<button type="button" class="act fold" id="foldBtn">קיפול</button>` : ""}
    <button type="button" class="act call" id="callBtn">${callText}</button>
    ${raise ? `<button type="button" class="act raise" id="raiseBtn"></button>` : ""}
  </div>`;
}

function setAmount(amount, from) {
  const s = app.state;
  const raise = s.legal.raise;
  const button = $("raiseBtn");
  const field = $("amountField");
  const range = $("amountRange");
  const valid = Number.isInteger(amount) && amount >= raise.min && amount <= raise.max;
  if (valid) {
    app.amount = amount;
    if (range && from !== "range") range.value = String(amount);
    if (field && from !== "field") field.value = String(amount);
    button.innerHTML = `<span>${raiseLabel(s, amount)}</span>`;
    for (const q of document.querySelectorAll(".quick .q")) {
      q.setAttribute("aria-pressed", String(Number(q.dataset.amount) === amount));
    }
  }
  button.disabled = !valid;
  if (field) field.setAttribute("aria-invalid", String(!valid));
  const hint = $("amountHint");
  if (hint) hint.classList.toggle("bad", !valid);
}

function renderBar() {
  const bar = $("bar");
  const s = app.state;
  bar.dataset.mode = app.phase;
  if (!s || app.phase === "boot" || (app.phase === "busy" && !s)) {
    bar.innerHTML = `<p class="wait">רגע, מתחברים לשולחן…</p>`;
    return;
  }
  if (app.phase === "busy") {
    bar.innerHTML = `<p class="wait"><span class="dots" aria-hidden="true"></span>רגע…</p>`;
    return;
  }
  if (app.phase === "playing") {
    bar.innerHTML = `<p class="wait"><span class="dots" aria-hidden="true"></span>המהלכים מוצגים אחד אחרי השני…</p>`;
    return;
  }
  if (s.over) {
    const info = app.info && app.info.hand === s.hand ? app.info : null;
    let detail = "";
    if (info && info.showdown) {
      detail = `<p>היד שלך: ${esc(handName(info.showdown.you))}. היד של הבוט: ${esc(handName(info.showdown.bot))}.</p>`;
    } else if (info && info.folded) {
      detail = `<p>${info.folded === "bot" ? "הבוט קיפל, והקופה שלך." : "קיפלת, והקופה של הבוט."}</p>`;
    }
    const won = Number(s.result && s.result.won) || 0;
    const ended = s.match && s.match.winner;
    const endLine = !ended ? ""
      : `<p class="ended ${ended === "you" ? "up" : "down"}">${ended === "you"
        ? "כל הצ'יפים אצלך, והמשחק הזה שלך."
        : "כל הצ'יפים אצל הבוט, והמשחק הזה שלו."}</p>`;
    bar.dataset.mode = "over";
    bar.innerHTML = `<div class="over">
      <p class="res ${won > 0 ? "up" : won < 0 ? "down" : ""}">${resultSentence(s.result)}</p>
      ${detail}
      ${endLine}
      <div class="row">
        <button type="button" class="primary big" id="nextBtn">${ended ? "משחק חדש" : "יד הבאה"}</button>
        ${s.explain ? `<button type="button" id="whyBtn">למה הבוט שיחק ככה?</button>` : ""}
      </div>
      <p class="dim small">אפשר גם ללחוץ <kbd>Enter</kbd>.</p>
    </div>`;
    $("nextBtn").addEventListener("click", next);
    const why = $("whyBtn");
    if (why) why.addEventListener("click", () => openHand(s.hand));
    if (!anyDialogOpen()) $("nextBtn").focus({ preventScroll: true });
    return;
  }
  if (s.to_act === "you" && s.legal) {
    const hadFocus = bar.contains(document.activeElement) || document.activeElement === document.body;
    bar.dataset.mode = "act";
    bar.innerHTML = controlsHTML(s);
    if ($("foldBtn")) $("foldBtn").addEventListener("click", () => act("fold"));
    $("callBtn").addEventListener("click", () => act((Number(s.legal.call) || 0) === 0 ? "check" : "call"));
    const raiseButton = $("raiseBtn");
    if (raiseButton) {
      const raise = s.legal.raise;
      const start = raise.max > raise.min ? clampAmount(s, sizeFor(s, 0.5)) : raise.max;
      setAmount(start);
      raiseButton.addEventListener("click", () => {
        if (!Number.isInteger(app.amount)) return;
        act(biggestBet(s) === 0 ? "bet" : "raise", app.amount);
      });
      const range = $("amountRange");
      const field = $("amountField");
      if (range) range.addEventListener("input", () => setAmount(Number(range.value), "range"));
      if (field) {
        field.addEventListener("input", () => {
          const value = field.value.trim() === "" ? NaN : Number(field.value);
          setAmount(value, "field");
        });
        field.addEventListener("change", () => {
          const value = Number(field.value);
          setAmount(Number.isFinite(value) ? clampAmount(s, value) : app.amount);
        });
        field.addEventListener("keydown", (e) => {
          if (e.key === "Enter") {
            e.preventDefault();
            if (!raiseButton.disabled) raiseButton.click();
          }
        });
      }
      for (const q of bar.querySelectorAll(".quick .q")) {
        q.addEventListener("click", () => setAmount(Number(q.dataset.amount)));
      }
    }
    if (hadFocus && !anyDialogOpen()) $("callBtn").focus({ preventScroll: true });
    return;
  }
  bar.innerHTML = `<p class="wait">מחכים לשרת. <button type="button" id="reloadBtn">רענון</button></p>`;
  $("reloadBtn").addEventListener("click", restore);
}

/* ---------- history ---------- */

function renderHands() {
  const html = handListHTML(app.hands);
  $("sideList").innerHTML = html;
  for (const row of $("sideList").querySelectorAll(".hrow")) {
    row.classList.toggle("current", Number(row.dataset.hand) === app.openHand);
  }
  const dialog = $("handDialog");
  if (dialog.open && dialog.dataset.view === "list") $("dialogBody").innerHTML = html;
}

function anyDialogOpen() {
  return Boolean(document.querySelector("dialog[open]"));
}

function openDialog(dialog) {
  if (!dialog.open) dialog.showModal();
}

function openList() {
  const dialog = $("handDialog");
  dialog.dataset.view = "list";
  app.openHand = null;
  $("dialogTitle").textContent = "ידיים קודמות";
  $("backBtn").hidden = true;
  $("dialogBody").innerHTML = handListHTML(app.hands);
  openDialog(dialog);
  refreshHands();
}

async function openHand(number) {
  const dialog = $("handDialog");
  dialog.dataset.view = "hand";
  app.openHand = Number(number);
  $("dialogTitle").innerHTML = `יד ${num(number)}`;
  $("backBtn").hidden = false;
  $("dialogBody").innerHTML = `<p class="dim">טוענים את היד…</p>`;
  openDialog(dialog);
  $("dialogBody").scrollTop = 0;
  renderHands();
  try {
    const record = await api.hand(app.session, number);
    if (app.openHand !== Number(number)) return;
    const explain = app.state ? app.state.explain !== false : true;
    $("dialogBody").innerHTML = handDetailHTML(record, explain);
    $("dialogBody").scrollTop = 0;
  } catch (error) {
    let text = "לא הצלחנו לטעון את היד.";
    if (error instanceof ApiError && error.status === 404) text = "השרת לא מכיר את היד הזאת.";
    if (error instanceof ApiError && error.status === 0) text = "אין חיבור לשרת, ולכן אי אפשר לטעון את היד.";
    if (error instanceof ApiError && error.detail && error.status !== 404) {
      text += ` זה ההסבר שהשרת נתן: <bdi dir="auto">${esc(error.detail)}</bdi>`;
    }
    $("dialogBody").innerHTML = `<p class="error-inline">${text}</p>`;
  }
}

/* ---------- name and settings ---------- */

function askName() {
  const dialog = $("nameDialog");
  $("nameInput").value = app.name || "";
  openDialog(dialog);
  $("nameInput").focus();
}

function wire() {
  $("errorClose").addEventListener("click", hideError);
  $("errorRetry").addEventListener("click", () => {
    const retry = retryAction;
    hideError();
    if (retry) retry();
  });

  $("historyBtn").addEventListener("click", openList);
  $("backBtn").addEventListener("click", openList);
  for (const list of [$("sideList"), $("dialogBody")]) {
    list.addEventListener("click", (e) => {
      const row = e.target.closest(".hrow");
      if (row) openHand(row.dataset.hand);
    });
  }

  for (const dialog of document.querySelectorAll("dialog")) {
    dialog.addEventListener("click", (e) => {
      if (e.target.closest("[data-close]")) dialog.close();
      else if (e.target === dialog && dialog.id !== "nameDialog") dialog.close();
    });
  }
  $("handDialog").addEventListener("close", () => {
    app.openHand = null;
    renderHands();
    if (app.state && app.state.over && app.phase === "idle" && $("nextBtn")) $("nextBtn").focus({ preventScroll: true });
  });

  const nameDialog = $("nameDialog");
  nameDialog.addEventListener("cancel", (e) => e.preventDefault());
  $("nameForm").addEventListener("submit", (e) => {
    e.preventDefault();
    const name = $("nameInput").value.trim();
    if (!name || name.length > 40) {
      $("nameError").hidden = false;
      $("nameInput").focus();
      return;
    }
    $("nameError").hidden = true;
    nameDialog.close();
    app.name = name;
    save();
    renderNames();
    start(name);
  });

  $("settingsBtn").addEventListener("click", () => {
    for (const radio of document.querySelectorAll('input[name="speed"]')) {
      radio.checked = radio.value === (app.fast ? "fast" : "normal");
    }
    $("newName").value = app.name || "";
    openDialog($("settingsDialog"));
  });
  for (const radio of document.querySelectorAll('input[name="speed"]')) {
    radio.addEventListener("change", () => {
      app.fast = radio.value === "fast" && radio.checked;
      save();
    });
  }
  $("newForm").addEventListener("submit", (e) => {
    e.preventDefault();
    const name = $("newName").value.trim();
    if (!name || name.length > 40) return;
    if (app.phase === "playing" || app.phase === "busy") return;
    $("settingsDialog").close();
    app.state = null;
    start(name);
  });

  document.addEventListener("keydown", (e) => {
    if (e.key !== "Enter" || e.repeat || anyDialogOpen()) return;
    if (e.target.closest && e.target.closest("button, input, textarea, select, a, summary")) return;
    if (app.phase === "idle" && app.state && app.state.over) {
      e.preventDefault();
      next();
    }
  });
}

function setStatus(html) {
  if (app.view) {
    app.view.status = html;
    renderTable(app.view);
  } else {
    $("status").innerHTML = html;
  }
}

/* ---------- start ---------- */

load();
wire();
renderNames();
renderBar();
if (!app.name) askName();
else if (app.session) restore();
else start(app.name);
