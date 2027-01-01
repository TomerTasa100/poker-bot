// The finished hands: a list, and one hand told street by street with the bot's reasons.

import {
  ALL_IN, STREET_NAMES, actionLabel, actionSentence, cards, dealSentence, esc, handName, num, pct,
  resultSentence, shareWords, signed,
} from "./words.js";

export function handListHTML(hands) {
  if (!hands.length) {
    return `<p class="empty">עוד לא נגמרה אף יד. כל יד שנגמרת מופיעה כאן, והחדשה ביותר למעלה.</p>`;
  }
  // With more than one match in the list, a line names the match above its hands.
  const several = new Set(hands.map((h) => h.match)).size > 1;
  let match = null;
  const rows = hands.map((h) => {
    const head = several && h.match !== match ? `<li class="hsep">משחק ${num(h.match)}</li>` : "";
    match = h.match;
    const won = Number(h.won) || 0;
    const board = Array.isArray(h.board) && h.board.length ? cards(h.board, "xs") : `<span class="dim">בלי לוח</span>`;
    const how = h.showdown ? "חשיפה" : "קיפול";
    return `${head}<li><button type="button" class="hrow" data-hand="${esc(h.hand)}">`
      + `<span class="hn">יד ${num(h.hand)}</span>`
      + `<span class="hy">${cards(h.you || [], "xs")}</span>`
      + `<span class="hb">${board}</span>`
      + `<span class="hw ${won > 0 ? "up" : won < 0 ? "down" : ""}">${signed(won)}<small>${how}</small></span>`
      + `</button></li>`;
  });
  return `<ol class="hlist">${rows.join("")}</ol>`;
}

const INTRO = `
<div class="intro">
  <h3>איך לקרוא את השיקולים של הבוט</h3>
  <p>לפני כל מהלך הבוט מסתכל על הקלפים שלו ועל הלוח, ומוצא את <b>הקבוצה</b> של ידיים דומות שהיד שלו שייכת אליה.
  הקבוצות ממוספרות מהחלשה ביותר, קבוצה ${num(1)}, ועד החזקה ביותר.
  לכל קבוצה הוא למד באימון <b>סיכוי</b> לכל מהלך אפשרי, והפסים מראים את הסיכויים האלה.</p>
  <p>הבוט לא בוחר את המהלך הכי טוב. הוא <b>מגריל</b> מהלך לפי הסיכויים, והמהלך שיצא מסומן במילה „נבחר”.
  ההגרלה הזאת היא מה ששומר אותו בלתי צפוי: עם אותה יד הוא לא תמיד עושה אותו דבר, ולכן קשה לקרוא אותו.</p>
</div>`;

const MENUS = {
  open: "חצי קופה או קופה שלמה",
  bet: "שליש קופה, שני שלישים או קופה שלמה",
  raise: "קופה שלמה",
};

/** The sizes of `Read.menu` in words: "שליש קופה, שני שלישים מהקופה או קופה שלמה". */
function menuWords(menu) {
  const names = menu.map((size) => shareWords(size));
  if (names.length < 2) return names.join("");
  return `${names.slice(0, -1).join(", ")} או ${names[names.length - 1]}`;
}

function readSentence(read, kind) {
  if (!read || typeof read !== "object") return "";
  const share = Number(read.share) || 0;
  let text = `ההימור שלך היה ${pct(share)} מהקופה.`;
  // The server says which sizes the bot trained on here. Without that, go by the kind of bet.
  const told = Array.isArray(read.menu);
  const menu = told ? menuWords(read.menu) : MENUS[kind];
  if (menu) {
    text += ` באימון הבוט הכיר כאן רק הימורים של ${menu}, ומעבר לזה רק ${ALL_IN}.`;
  } else if (told) {
    text += ` באימון של הבוט, במצב כזה כבר אי אפשר להעלות בגודל רגיל.`;
  } else {
    text += " הבוט מכיר רק כמה גדלים קבועים של הימור.";
  }
  if (read.as_all_in) {
    text += ` לכן הוא התייחס להימור שלך כאילו היה ${ALL_IN}.`;
  } else if (!Number(read.as_share)) {
    text += " הבוט התייחס אליו כאילו לא היה הימור בכלל.";
  } else {
    text += ` לכן הוא התייחס להימור שלך כאילו היה ${shareWords(read.as_share)}, אחד משני הגדלים הסמוכים שהוא מכיר.`;
  }
  text += " כשהימור נופל בין שני גדלים, הגרלה קובעת לאיזה מהם הוא ייחשב, כדי שלא יהיה עיגול קבוע שאפשר לנצל.";
  text += " הסיכויים כאן הם מה שהבוט למד מול הימור בגודל ההוא.";
  return `<p class="read">${text}</p>`;
}

function noteSentence(note) {
  if (!note) return "";
  if (note === "off_tree") {
    return `<p class="note"><b>שימו לב:</b> היד הגיעה למצב שלא קיים במשחק המוקטן שהבוט התאמן עליו.
      במקום מה שלמד, הבוט השתמש כאן בכלל פשוט, ולכן הסיכויים האלה לא באים מהאימון.</p>`;
  }
  return `<p class="note"><b>הערה:</b> <bdi dir="auto">${esc(note)}</bdi></p>`;
}

function groupBlock(r) {
  const groups = Number(r.groups);
  const group = Number(r.group);
  if (!Number.isFinite(groups) || !Number.isFinite(group) || groups <= 0) return "";
  const place = Math.min(groups, Math.max(1, group + 1));
  const where = Math.round((place / groups) * 100);
  let text = `קבוצה ${num(place)} מתוך ${num(groups)}`;
  if (r.strength != null && Number.isFinite(Number(r.strength))) {
    text += `: ידיים שמנצחות יד אקראית ב-${pct(r.strength)} מהמקרים, בממוצע.`;
  } else {
    text += ".";
  }
  const preflop = r.street === "preflop"
    ? `<p class="dim small">לפני הפלופ כל קבוצה היא סוג אחד של יד פותחת, כך שלא הולך לאיבוד שום מידע.</p>`
    : "";
  return `<div class="group">
    <p>${text}</p>
    <div class="meter" role="img" aria-label="המקום של הקבוצה: ${place} מתוך ${groups}">
      <i style="inset-inline-start:${where}%"></i></div>
    <div class="meter-ends dim small"><span>חלשה</span><span>חזקה</span></div>
    ${preflop}
  </div>`;
}

function optionsBlock(r, ctx) {
  const options = Array.isArray(r.options) ? r.options : [];
  if (!options.length) return "";
  const chosen = Number.isInteger(r.chosen) ? r.chosen : -1;
  const pot = Number(r.pot);
  const toCall = Number(r.to_call) || 0;
  // The pot share of a bet or raise needs the biggest bet of the round, taken from the events.
  const sharesKnown = ctx && Number.isFinite(pot) && ctx.maxBet - ctx.botBet === toCall;
  let best = 0;
  options.forEach((o, i) => { if ((Number(o.chance) || 0) > (Number(options[best].chance) || 0)) best = i; });
  const rows = options.map((o, i) => {
    const chance = Math.max(0, Math.min(1, Number(o.chance) || 0));
    const isChosen = i === chosen;
    let extra = "";
    if (sharesKnown && (o.action === "bet" || o.action === "raise") && !o.all_in && pot + toCall > 0) {
      extra = ` <span class="dim">(${shareWords((Number(o.amount) - ctx.maxBet) / (pot + toCall))})</span>`;
    }
    const shown = chance > 0 && chance < 0.005 ? num("<1%") : pct(chance);
    return `<li class="opt${isChosen ? " chosen" : ""}">
      <div class="opt-top"><span class="lab">${actionLabel(o.action, o.amount, o.all_in)}${extra}</span>
      ${isChosen ? `<span class="tag">נבחר</span>` : ""}<span class="pc">${shown}</span></div>
      <div class="track" aria-hidden="true"><i style="width:${(chance * 100).toFixed(1)}%"></i></div>
    </li>`;
  });
  let after = "";
  const c = options[chosen];
  if (c && chosen !== best && (Number(options[best].chance) || 0) > (Number(c.chance) || 0)) {
    after = `<p class="dim small">המהלך הסביר ביותר היה ${actionLabel(options[best].action, options[best].amount, options[best].all_in)}
      (${pct(options[best].chance)}), אבל בהגרלה יצא דווקא ${actionLabel(c.action, c.amount, c.all_in)}.</p>`;
  }
  return `<p class="opts-h">מה הבוט יכול היה לעשות, ומה הסיכוי שנתן לכל מהלך:</p>
    <ul class="opts">${rows.join("")}</ul>${after}`;
}

function reasonHTML(r, ctx, ms) {
  if (r === null) {
    return `<div class="why"><p class="note">כאן הבוט לא הצליח להחליט, והשרת שיחק במקומו צ'ק או קיפול. לכן אין למהלך הזה הסבר.</p></div>`;
  }
  if (!r || typeof r !== "object") {
    return `<div class="why"><p class="dim">אין הסבר למהלך הזה.</p></div>`;
  }
  const board = Array.isArray(r.board) && r.board.length
    ? `על לוח ${cards(r.board, "xs")}` : "לפני שנפתח לוח";
  const pot = Number(r.pot);
  const toCall = Number(r.to_call) || 0;
  let situation = "";
  if (Number.isFinite(pot)) {
    situation = toCall > 0
      ? `בקופה היו ${num(pot)} צ'יפים, וכדי להשוות הבוט היה צריך להוסיף ${num(toCall)}.`
      : `בקופה היו ${num(pot)} צ'יפים, ולא היה צריך להוסיף כלום כדי להמשיך.`;
  }
  const time = Number.isFinite(Number(ms)) ? `<p class="dim small">זמן החשיבה: ${num(Number(ms))} אלפיות שנייה.</p>` : "";
  return `<div class="why">
    <p class="why-cards">הקלפים של הבוט ${cards(r.cards || [], "xs")} ${board}</p>
    ${groupBlock(r)}
    ${situation ? `<p>${situation}</p>` : ""}
    ${readSentence(r.read, ctx && ctx.kind)}
    ${optionsBlock(r, ctx)}
    ${noteSentence(r.note)}
    ${time}
  </div>`;
}

function whoName(who) {
  return who === "bot" ? "אצל הבוט" : "אצלך";
}

export function handDetailHTML(record, explain) {
  const reasons = Array.isArray(record.reasons) ? record.reasons : null;
  const showWhy = Boolean(explain) && reasons !== null;
  const events = Array.isArray(record.events) ? record.events : [];
  const sections = [{ title: STREET_NAMES.preflop, cards: null, lines: [] }];
  let section = sections[0];
  let street = "preflop";
  const bets = { you: 0, bot: 0 };
  let raises = 0;
  let personKind = null;
  let k = 0;

  for (const ev of events) {
    if (!ev || typeof ev !== "object") continue;
    if (ev.type === "blinds" && ev.small && ev.big) {
      bets[ev.small.who] = Number(ev.small.amount) || 0;
      bets[ev.big.who] = Number(ev.big.amount) || 0;
      section.lines.push(`<li class="line">הבליינד הקטן (${num(ev.small.amount)}) ${whoName(ev.small.who)}, `
        + `והביג בליינד (${num(ev.big.amount)}) ${whoName(ev.big.who)}.</li>`);
    } else if (ev.type === "action") {
      const who = ev.who === "bot" ? "bot" : "you";
      const amount = Number(ev.amount) || 0;
      const ctx = { maxBet: Math.max(bets.you, bets.bot), botBet: bets.bot, kind: personKind };
      let why = "";
      if (who === "bot" && reasons) {
        const reason = reasons[k++];
        if (showWhy) {
          why = `<details class="whybox" open><summary>למה?</summary>${reasonHTML(reason, ctx, ev.ms)}</details>`;
        }
      }
      const pot = ev.pot != null ? ` <span class="dim small">בקופה ${num(ev.pot)}.</span>` : "";
      section.lines.push(`<li class="line ${who}"><p>${actionSentence(who, ev.action, amount, ev.all_in)}${pot}</p>${why}</li>`);
      if (ev.action === "call") bets[who] += amount;
      if (ev.action === "bet" || ev.action === "raise") {
        if (who === "you") personKind = street === "preflop" && raises === 0 ? "open" : ev.action === "bet" ? "bet" : "raise";
        raises += 1;
        bets[who] = amount;
      }
    } else if (ev.type === "deal") {
      street = ev.street || street;
      bets.you = 0;
      bets.bot = 0;
      raises = 0;
      personKind = null;
      section = { title: STREET_NAMES[street] || "קלפים חדשים", cards: ev.cards || [], lines: [] };
      sections.push(section);
    } else if (ev.type === "showdown") {
      section = { title: "חשיפת הקלפים", cards: null, lines: [] };
      sections.push(section);
      const you = ev.you || {};
      const bot = ev.bot || {};
      section.lines.push(`<li class="line">הקלפים שלך ${cards(you.cards || [], "xs")} ${you.hand ? `עשו ${esc(handName(you.hand))}` : ""}.</li>`);
      section.lines.push(`<li class="line">הקלפים של הבוט ${cards(bot.cards || [], "xs")} ${bot.hand ? `עשו ${esc(handName(bot.hand))}` : ""}.</li>`);
    } else if (ev.type === "result") {
      section.lines.push(`<li class="line result">${resultSentence(ev)}</li>`);
    }
  }
  if (reasons && k !== reasons.length) {
    sections[sections.length - 1].lines.push(
      `<li class="line dim small">יש כאן ${num(reasons.length)} הסברים ל-${num(k)} מהלכים של הבוט, אז ייתכן שהם לא מתאימים זה לזה.</li>`,
    );
  }

  const when = record.played_at ? new Date(record.played_at) : null;
  const time = when && !Number.isNaN(when.getTime())
    ? ` שוחקה בשעה ${num(when.toLocaleTimeString("he-IL", { hour: "2-digit", minute: "2-digit" }))}.` : "";
  const botCards = Array.isArray(record.bot) && record.bot.length
    ? cards(record.bot, "sm") : `<span class="dim">לא נחשפו</span>`;
  const board = Array.isArray(record.board) && record.board.length
    ? cards(record.board, "sm") : `<span class="dim">היד נגמרה לפני הפלופ</span>`;

  const body = sections
    .filter((s) => s.lines.length || (s.cards && s.cards.length))
    .map((s) => `<section class="street">
      <h3>${esc(s.title)} ${s.cards && s.cards.length ? cards(s.cards, "xs") : ""}</h3>
      <ul class="lines">${s.lines.join("")}</ul></section>`)
    .join("");

  const held = record.stacks || {};
  const stacks = Number.isFinite(Number(held.you)) && Number.isFinite(Number(held.bot))
    ? ` בתחילת היד היו אצלך ${num(held.you)} צ'יפים ואצל הבוט ${num(held.bot)}.` : "";
  // Every reason of a hand names the same trained stack, the one nearest to the smaller stack.
  const trained = (reasons || []).find((r) => r && Number.isFinite(Number(r.depth)));
  const depth = showWhy && trained
    ? `<p class="dim">ביד הזאת הבוט שיחק לפי האסטרטגיה שלמד לערימה של ${num(trained.depth)} צ'יפים,
      הקרובה ביותר לערימה הקטנה מבין השתיים. ביד של שני שחקנים רק הערימה הקטנה קובעת, כי יותר ממנה אי אפשר להפסיד.</p>` : "";

  return `
    <p class="dim">הכפתור היה ${record.button === "bot" ? "אצל הבוט" : "אצלך"}.${stacks}${time}</p>
    ${depth}
    <div class="hsum">
      <div><span class="dim">הקלפים שלך</span>${cards(record.you || [], "sm")}</div>
      <div><span class="dim">הקלפים של הבוט</span>${botCards}</div>
      <div><span class="dim">הלוח</span>${board}</div>
    </div>
    <p class="res-line">${resultSentence(record.result)}</p>
    ${showWhy ? INTRO : `<p class="dim">השרת הזה לא מציג את השיקולים של הבוט, ולכן כאן מופיע רק מהלך היד.</p>`}
    ${body}`;
}
