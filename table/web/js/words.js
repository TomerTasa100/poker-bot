// Hebrew words, numbers and cards, shared by the table and the history.
// Every number goes through num() or signed(), so it stays whole inside right-to-left text.

const RANK_NAMES = {
  A: "אס", K: "מלך", Q: "מלכה", J: "נסיך", T: "10",
  9: "9", 8: "8", 7: "7", 6: "6", 5: "5", 4: "4", 3: "3", 2: "2",
};
const SUITS = {
  s: { symbol: "♠", name: "עלה", red: false },
  h: { symbol: "♥", name: "לב", red: true },
  d: { symbol: "♦", name: "יהלום", red: true },
  c: { symbol: "♣", name: "תלתן", red: false },
};

const HAND_NAMES = {
  "high card": "קלף גבוה",
  "pair": "זוג",
  "one pair": "זוג",
  "two pair": "שני זוגות",
  "two pairs": "שני זוגות",
  "three of a kind": "שלישייה",
  "trips": "שלישייה",
  "straight": "סטרייט",
  "flush": "פלאש",
  "full house": "פול האוס",
  "four of a kind": "קארה",
  "quads": "קארה",
  "straight flush": "סטרייט פלאש",
  "royal flush": "רויאל פלאש",
};

/** "All-in", kept on one line. */
export const ALL_IN = `<span class="nw">אול-אין</span>`;

export const STREET_NAMES = { preflop: "לפני הפלופ", flop: "פלופ", turn: "טרן", river: "ריבר" };

export function esc(text) {
  return String(text ?? "").replace(/[&<>"']/g, (c) => (
    { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]
  ));
}

/** A number, isolated so it is never reordered by the Hebrew around it. */
export function num(n) {
  const text = typeof n === "number" ? n.toLocaleString("en-US", { maximumFractionDigits: 1 }) : String(n);
  return `<bdi class="n" dir="ltr">${esc(text)}</bdi>`;
}

/** +12, -6, 0 */
export function signed(n, digits = 0) {
  const value = Number(n) || 0;
  const body = Math.abs(value).toLocaleString("en-US", {
    minimumFractionDigits: digits, maximumFractionDigits: digits,
  });
  const sign = value > 0 ? "+" : value < 0 ? "-" : "";
  return `<bdi class="n" dir="ltr">${sign}${body}</bdi>`;
}

export function pct(share) {
  return num(`${Math.round((Number(share) || 0) * 100)}%`);
}

export function handName(name) {
  if (!name) return "";
  return HAND_NAMES[String(name).toLowerCase()] || String(name);
}

function parseCard(code) {
  const text = String(code || "");
  const rank = text.slice(0, -1).toUpperCase();
  const suit = SUITS[text.slice(-1).toLowerCase()];
  if (!suit || !RANK_NAMES[rank === "10" ? "T" : rank]) return null;
  const r = rank === "10" ? "T" : rank;
  return { rank: r === "T" ? "10" : r, rankName: RANK_NAMES[r], suit };
}

/** Spoken name of a card, for screen readers and plain text. */
export function cardWords(code) {
  const card = parseCard(code);
  return card ? `${card.rankName} ${card.suit.name}` : String(code);
}

/** One card drawn in CSS. size: "" (normal), "sm", "xs". */
export function card(code, size = "") {
  const c = parseCard(code);
  if (!c) return `<span class="card ${size}"><span class="sr">${esc(code)}</span></span>`;
  return `<span class="card face ${size}${c.suit.red ? " red" : ""}">`
    + `<span class="rk" aria-hidden="true">${c.rank}</span>`
    + `<span class="st" aria-hidden="true">${c.suit.symbol}</span>`
    + `<span class="sr">${esc(cardWords(code))}</span></span>`;
}

export function cardBack(size = "") {
  return `<span class="card back ${size}"><span class="sr">קלף סגור</span></span>`;
}

export function cardSlot(size = "") {
  return `<span class="card slot ${size}" aria-hidden="true"></span>`;
}

export function cards(list, size = "") {
  if (!list || !list.length) return "";
  return `<span class="cards" dir="ltr">${list.map((c) => card(c, size)).join("")}</span>`;
}

/** A pot share as words: a third, half, two thirds, the whole pot, or a percentage. */
export function shareWords(share) {
  const s = Number(share) || 0;
  const known = [
    [1 / 3, "שליש קופה"], [0.5, "חצי קופה"], [2 / 3, "שני שלישים מהקופה"],
    [0.75, "שלושה רבעים מהקופה"], [1, "קופה שלמה"], [1.5, "קופה וחצי"], [2, "פעמיים הקופה"],
  ];
  for (const [value, words] of known) {
    if (Math.abs(s - value) < 0.02) return words;
  }
  return `${pct(s)} מהקופה`;
}

/** The person's or the bot's action as a sentence, with the amounts of an action event. */
export function actionSentence(who, action, amount, allIn) {
  const a = Number(amount) || 0;
  const bot = who === "bot";
  switch (action) {
    case "fold":
      return bot ? "הבוט קיפל." : "קיפלת.";
    case "check":
      return bot ? "הבוט עשה צ'ק." : "עשית צ'ק.";
    case "call":
      if (a === 0) return bot ? "הבוט עשה צ'ק." : "עשית צ'ק.";
      if (allIn) return bot ? `הבוט השווה ${num(a)} והלך ${ALL_IN}.` : `השווית ${num(a)} והלכת ${ALL_IN}.`;
      return bot ? `הבוט השווה ${num(a)}.` : `השווית ${num(a)}.`;
    case "bet":
      if (allIn) return bot ? `הבוט הלך ${ALL_IN} עם ${num(a)}.` : `הלכת ${ALL_IN} עם ${num(a)}.`;
      return bot ? `הבוט הימר ${num(a)}.` : `הימרת ${num(a)}.`;
    case "raise":
      if (allIn) return bot ? `הבוט העלה <span class="nw">ל-${num(a)}</span>, ${ALL_IN}.` : `העלית <span class="nw">ל-${num(a)}</span>, ${ALL_IN}.`;
      return bot ? `הבוט העלה <span class="nw">ל-${num(a)}</span>.` : `העלית <span class="nw">ל-${num(a)}</span>.`;
    default:
      return bot ? `הבוט שיחק ${esc(action)}.` : `שיחקת ${esc(action)}.`;
  }
}

/** Short label of an option or an action: קיפול, צ'ק, השוואה 4, הימור 16, העלאה ל-16, אול-אין 198. */
export function actionLabel(action, amount, allIn) {
  const a = Number(amount) || 0;
  if (action === "fold") return "קיפול";
  if (action === "check" || (action === "call" && a === 0)) return "צ'ק";
  if (action === "call") return allIn ? `השוואה ${num(a)}, ${ALL_IN}` : `השוואה ${num(a)}`;
  if (allIn) return `${ALL_IN} ${num(a)}`;
  if (action === "bet") return `הימור ${num(a)}`;
  if (action === "raise") return `העלאה <span class="nw">ל-${num(a)}</span>`;
  return esc(action);
}

/** "12 צ'יפים", or "צ'יפ אחד". */
export function chips(n) {
  return Math.abs(Number(n)) === 1 ? "צ'יפ אחד" : `${num(Math.abs(Number(n) || 0))} צ'יפים`;
}

export function resultSentence(result) {
  if (!result) return "";
  const won = Number(result.won) || 0;
  if (result.winner === "split") {
    return won === 0 ? "הקופה התחלקה בשווה." : `הקופה התחלקה. ${won > 0 ? "הרווחת" : "הפסדת"} ${chips(won)}.`;
  }
  if (won > 0) return `ניצחת ביד והרווחת ${chips(won)}.`;
  if (won < 0) return `הבוט ניצח ביד. הפסדת ${chips(won)}.`;
  return result.winner === "you" ? "ניצחת ביד." : "הבוט ניצח ביד.";
}

export function dealSentence(street, list) {
  const names = { flop: "הפלופ", turn: "הטרן", river: "הריבר" };
  return `${names[street] || "קלפים חדשים"}: ${cards(list, "xs")}`;
}
