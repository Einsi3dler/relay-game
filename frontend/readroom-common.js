/* READ THE ROOM — what the phone and the shared screen both draw.
 *
 * The game's signature is the split bar (docs/READ_THE_ROOM.md §10.1): one
 * cell per player in a toon outline, side A's cells yellow with an A, side
 * B's cyan with a B, and every guess a pin, a small tilted name sticker on a
 * stalk. The real split is the bar filling; a guess is a pin. They are never
 * the same shape, so nobody mistakes one for the other. A Scale is the same
 * idea on a number line: answers stack over their number, the average is a
 * tall ink marker with its value in a sticker, and the guesses hang below.
 *
 * Everything here draws from a snapshot and decides nothing. The server
 * sends a viewer only what they may see (backend/rrroom.py), so if a
 * snapshot has no `answers`, the bar is drawn from the counts alone, with no
 * names, and nothing here could put them back.
 *
 * Every reveal animates with the toon keyframes and ends in a still frame
 * that says everything: toon.css turns animation off under reduced motion,
 * and then the counts, pins and badges are simply there. Delays only stagger
 * the arrival; nothing starts hidden without its animation.
 *
 * Player strings go in through textContent (Party.h's `text`), never HTML.
 * Needs party-common.js loaded first. Exposes `RR`.
 */
(function (global) {
  "use strict";

  var P = global.Party;
  var h = P.h;

  var PIN_STEP = 34;        // px between stacked pin levels (readroom.css: --rr-pin-step)
  var PIN_BASE = 14;        // the lowest stalk
  var PIN_TAG = 52;         // a tag and its dot, roughly
  var PIN_WIDTH = 84;       // a tag at its widest (readroom.css: .rr-pin__tag max-width)
  var STAGGER = 0.06;       // s between cells arriving
  var COMPACT_STACK = 7;    // a taller Scale column drops the names

  function isSplit(state) { return state.prompt && state.prompt.kind === "split"; }

  /* "Ama", or "You" on your own phone. */
  function who(state, id) {
    return id === state.you ? "You" : P.nameOf(state, id);
  }

  function sideText(prompt, side) {
    return side === "A" ? prompt.a : prompt.b;
  }

  /* ------------------------------------------------------------ stickers -- */

  function kindSticker(state) {
    var split = isSplit(state);
    return h("span", { class: "bs-sticker rr-kind rr-kind--" + (split ? "split" : "scale"),
                       text: split ? "Split" : "Scale" });
  }

  /* Round, kind, and FINAL ×2 on the last round. */
  function head(state) {
    var mult = (state.rules && state.rules.final_multiplier) || 2;
    return h("div", { class: "bs-head rr-head" },
      h("span", { class: "bs-sticker rr-round", text: "Round " + state.round + " of " + state.rounds }),
      state.prompt ? kindSticker(state) : null,
      state.final ? h("span", { class: "bs-sticker rr-kind rr-kind--final", text: "Final ×" + mult }) : null);
  }

  /* -------------------------------------------------------------- prompt -- */

  /* The sides of a Split, lettered (colour is never the only carrier), or
     what 1 and 10 mean on a Scale. */
  function sides(prompt) {
    if (prompt.kind === "split") {
      return h("ul", { class: "rr-sides" },
        h("li", { class: "rr-side rr-side--a" },
          h("span", { class: "rr-side__letter", text: "A" }), h("span", { class: "rr-side__text", text: prompt.a })),
        h("li", { class: "rr-side rr-side--b" },
          h("span", { class: "rr-side__letter", text: "B" }), h("span", { class: "rr-side__text", text: prompt.b })));
    }
    return h("ul", { class: "rr-sides rr-sides--ends" },
      h("li", { class: "rr-side rr-side--low" },
        h("span", { class: "rr-side__letter", text: "1" }), h("span", { class: "rr-side__text", text: prompt.low })),
      h("li", { class: "rr-side rr-side--high" },
        h("span", { class: "rr-side__letter", text: "10" }), h("span", { class: "rr-side__text", text: prompt.high })));
  }

  /* The question and its sides, on the phone. opts.noSides: the answer
     stage, whose tiles already say them. opts.label: the card's label. (The
     shared screen makes the question its headline instead.) */
  function promptCard(state, opts) {
    var o = opts || {};
    var p = state.prompt;
    return h("div", { class: "bs-card rr-card--prompt" },
      h("span", { class: "bs-label", text: o.label || (isSplit(state) ? "Pick a side" : "From 1 to 10") }),
      h("p", { class: "rr-prompt", text: p.text }),
      o.noSides ? null : sides(p),
      p.hide_names ? h("p", { class: "rr-prompt__note", text: "Names hidden: the reveal shows the numbers, not who said what." }) : null);
  }

  /* ---------------------------------------------------------------- pins -- */

  /* Stacking levels for pins at `xs` (percent along the line), so close ones
     climb instead of overlapping: each takes the lowest level whose last pin
     is at least `gap` away. Ties climb too. */
  function levels(xs, gap) {
    var order = xs.map(function (_, i) { return i; }).sort(function (a, b) { return xs[a] - xs[b]; });
    var last = [];
    var out = [];
    order.forEach(function (i) {
      var level = 0;
      while (level < last.length && xs[i] - last[level] < gap) level++;
      last[level] = xs[i];
      out[i] = level;
    });
    return out;
  }

  /* How far apart two tags must be, in percent of the line, on this screen. */
  function pinGap() {
    var main = document.querySelector(".bs-main");
    var width = Math.max(200, (main ? main.clientWidth : 360) - 48);
    return Math.min(40, (PIN_WIDTH / width) * 100);
  }

  /* The guesses as pins. `place(guess)` gives a guess's x in percent.
     `below`: hanging under a number line instead of standing on a bar. */
  function pins(state, place, below) {
    var guesses = state.guesses || [];
    var xs = guesses.map(place);
    var lv = levels(xs, pinGap());
    var top = lv.reduce(function (a, b) { return Math.max(a, b); }, 0);
    var layer = h("div", { class: "rr-pins" + (below ? " rr-pins--below" : ""),
                           style: "height:" + (PIN_BASE + PIN_STEP * top + PIN_TAG) + "px",
                           role: "list", "aria-label": "Everybody's guesses" });
    guesses.forEach(function (g, i) {
      var cls = "rr-pin" + (g.player === state.you ? " is-you" : "") +
        (g.badges.indexOf("MIND READER") !== -1 ? " is-reader" : "") +
        (g.bullseye ? " is-bullseye" : "") + (i % 2 ? " is-tilt" : "");
      layer.appendChild(h("div", { class: cls, role: "listitem",
                                   style: "left:" + xs[i] + "%;--rr-level:" + lv[i] },
        h("span", { class: "rr-pin__body", style: "animation-delay:" + (0.15 + i * 0.1).toFixed(2) + "s" },
          h("span", { class: "rr-pin__tag" },
            h("span", { class: "rr-pin__name", text: who(state, g.player) }),
            h("span", { class: "rr-pin__value", text: g.prediction_text })),
          h("span", { class: "rr-pin__stalk", "aria-hidden": "true" }),
          h("span", { class: "rr-pin__dot", "aria-hidden": "true" }))));
    });
    return layer;
  }

  /* ----------------------------------------------------------- split bar -- */

  /* The real answers as cells: A from the left, B from the right, each
     named unless the prompt hides names. From `answers` when the snapshot
     has them, from the counts alone when it does not. */
  function splitCells(state) {
    var r = state.reveal;
    var lone = {};
    (state.guesses || []).forEach(function (g) {
      if (g.badges.indexOf("LONE VOICE") !== -1) lone[g.player] = true;
    });
    var cells = [];
    if (r.answers) {
      ["A", "B"].forEach(function (side) {
        r.answers.forEach(function (a) {
          if (a.answer === side) cells.push({ side: side, player: a.player, lone: !!lone[a.player] });
        });
      });
    } else {
      for (var i = 0; i < (r.counts.A || 0); i++) cells.push({ side: "A" });
      for (var j = 0; j < (r.counts.B || 0); j++) cells.push({ side: "B" });
    }
    return cells;
  }

  function splitReveal(state, opts) {
    var o = opts || {};
    var r = state.reveal;
    var cells = splitCells(state);
    var n = cells.length;
    var row = h("div", { class: "rr-bar__cells", style: "--rr-cells:" + Math.max(1, n) });
    cells.forEach(function (c, i) {
      // A arrives from the left, B from the right.
      var delay = (c.side === "A" ? i : n - 1 - i) * STAGGER;
      var named = c.player !== undefined;
      row.appendChild(h("span", {
        class: "rr-cell rr-cell--" + c.side.toLowerCase() + (named && c.player === state.you ? " is-you" : "") +
               (c.lone ? " is-lone" : "") + (named ? " is-named" : ""),
        style: "animation-delay:" + delay.toFixed(2) + "s",
        title: named ? P.nameOf(state, c.player) + ": " + c.side : null
      },
        h("span", { class: "rr-cell__letter", text: c.side }),
        named ? h("span", { class: "rr-cell__name", text: P.nameOf(state, c.player) }) : null));
    });
    var land = "animation-delay:" + (n * STAGGER + 0.1).toFixed(2) + "s";
    var m = state.m || n;
    return h("div", { class: "bs-card rr-split" + (o.pins ? " has-pins" : "") },
      o.pins ? pins(state, function (g) { return pct((g.prediction / m) * 100); }) : null,
      h("div", { class: "rr-bar" }, row),
      h("div", { class: "rr-tally" },
        h("p", { class: "rr-tally__side rr-tally__side--a" },
          h("span", { class: "rr-tally__num", style: land, text: String(r.counts.A || 0) }),
          h("span", { class: "rr-tally__label", text: "say A · " + state.prompt.a })),
        h("p", { class: "rr-tally__side rr-tally__side--b" },
          h("span", { class: "rr-tally__num", style: land, text: String(r.counts.B || 0) }),
          h("span", { class: "rr-tally__label", text: "say B · " + state.prompt.b }))),
      o.pins ? h("p", { class: "rr-split__note",
                        text: "Pins are guesses, as a share of the " + m + " in the room at the start." }) : null);
  }

  /* --------------------------------------------------------- number line -- */

  /* Where a value from 1 to 10 sits: the middle of its column. */
  /* A position along a bar or line, in percent, to two places: no float
     noise like 59.00000000000001 in the style. */
  function pct(x) { return Math.round(x * 100) / 100; }

  function scaleX(value) { return pct(((value - 0.5) / 10) * 100); }

  function scaleReveal(state, opts) {
    var o = opts || {};
    var r = state.reveal;
    var byNumber = {};
    for (var k = 1; k <= 10; k++) byNumber[k] = [];
    if (r.answers) {
      r.answers.forEach(function (a) { byNumber[a.answer].push(a.player); });
    } else {
      for (var c = 1; c <= 10; c++) {
        for (var i = 0; i < (r.counts[String(c)] || 0); i++) byNumber[c].push(null);
      }
    }
    var tallest = 0;
    for (var t = 1; t <= 10; t++) tallest = Math.max(tallest, byNumber[t].length);
    var compact = tallest > COMPACT_STACK;
    var lone = {};
    (state.guesses || []).forEach(function (g) {
      if (g.badges.indexOf("LONE VOICE") !== -1) lone[g.player] = true;
    });

    var cols = h("div", { class: "rr-scale__cols" + (compact ? " is-compact" : "") });
    var arrived = 0;
    for (var col = 1; col <= 10; col++) {
      var stack = h("div", { class: "rr-col" });
      byNumber[col].forEach(function (player) {
        stack.appendChild(h("span", {
          class: "rr-stack" + (player && player === state.you ? " is-you" : "") +
                 (player && lone[player] ? " is-lone" : ""),
          style: "animation-delay:" + (arrived++ * STAGGER).toFixed(2) + "s",
          title: player ? P.nameOf(state, player) : null
        }, player && !compact ? h("span", { class: "rr-stack__name", text: P.nameOf(state, player) }) : null));
      });
      var count = byNumber[col].length;
      stack.appendChild(h("span", { class: "rr-col__count" + (count ? "" : " is-zero"), text: String(count),
                                    style: "animation-delay:" + (r.n * STAGGER + 0.1).toFixed(2) + "s" }));
      cols.appendChild(stack);
    }
    var avg = r.average !== undefined
      ? h("div", { class: "rr-avg", style: "left:" + scaleX(r.average) + "%",
                   role: "img", "aria-label": "The room's average: " + r.average_text },
          h("span", { class: "rr-avg__value", text: r.average_text,
                      style: "animation-delay:" + (r.n * STAGGER + 0.3).toFixed(2) + "s" }))
      : null;
    var nums = h("ol", { class: "rr-scale__nums", "aria-hidden": "true" });
    for (var x = 1; x <= 10; x++) nums.appendChild(h("li", { text: String(x) }));
    return h("div", { class: "bs-card rr-scale" + (o.pins ? " has-pins" : "") },
      h("div", { class: "rr-scale__plot" }, cols, avg),
      nums,
      o.pins ? pins(state, function (g) { return scaleX(g.prediction); }, true) : null,
      h("div", { class: "rr-scale__ends" },
        h("span", { text: "1: " + state.prompt.low }),
        h("span", { text: "10: " + state.prompt.high })),
      h("p", { class: "rr-scale__avgline", text: "The room's average: " + r.average_text }));
  }

  /* The room as it answered, with the guesses on it from the guesses phase. */
  function reveal(state, opts) {
    if (!state.reveal || state.reveal.void) {
      return h("div", { class: "bs-card rr-void" },
        h("p", { text: "Nobody locked in, so this round doesn't count. Nobody spent a Double on it." }));
    }
    return isSplit(state) ? splitReveal(state, opts) : scaleReveal(state, opts);
  }

  /* -------------------------------------------------------------- results -- */

  /* Every guess, its points and its badges, as text: the still frame that
     says everything the pins and stamps do. Closest first. */
  function results(state) {
    var rows = (state.guesses || []).slice().sort(function (a, b) {
      return a.off - b.off || b.points - a.points ||
        who(state, a.player).localeCompare(who(state, b.player));
    });
    var split = isSplit(state);
    return h("div", { class: "bs-card rr-results" },
      h("span", { class: "bs-label", text: "The guesses" }),
      h("ol", { class: "rr-results__list" }, rows.map(function (g, i) {
        return h("li", { class: "rr-results__item" + (g.player === state.you ? " is-you" : "") },
          h("span", { class: "rr-results__name", text: who(state, g.player) }),
          h("span", { class: "rr-results__guess",
                      text: split ? "guessed " + g.prediction_text + " say A" : "guessed " + g.prediction_text }),
          h("span", { class: "rr-results__line", text: g.line }),
          g.badges.length ? h("span", { class: "rr-results__badges" }, g.badges.map(function (b, j) {
            return h("span", { class: "rr-badge rr-badge--" + b.toLowerCase().replace(/\s+/g, "-"),
                               style: "animation-delay:" + (0.4 + i * 0.05 + j * 0.1).toFixed(2) + "s",
                               text: b });
          })) : null);
      })));
  }

  global.RR = {
    isSplit: isSplit, who: who, sideText: sideText,
    kindSticker: kindSticker, head: head, sides: sides, promptCard: promptCard,
    levels: levels, pins: pins, reveal: reveal, results: results, scaleX: scaleX
  };
})(window);
