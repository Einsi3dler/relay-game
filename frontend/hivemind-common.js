/* HIVE MIND — the pieces the phone and the shared screen both draw.
 *
 * The honeycomb is the game's signature (docs/PARTY_GAMES.md §3.4): the
 * lock-in meter is a hexagon per player, and the reveal stacks the room's
 * answers into combs. Both are built here once, as `Hive`, on top of
 * `Party` (party-common.js), and both pages load this file between the two.
 *
 * Hexagons are inline SVG: a hexagon of ink offset behind for the hard
 * shadow, then the face with its 4px ink outline (docs/HIVE_MIND.md §10).
 * Not clip-path, which would cut off the outline and the shadow. Fills come
 * from classes, so the colours stay in hivemind.css as toon tokens.
 *
 * The reveal plays itself on each screen from the snapshot's schedule
 * (`reveal.at`, seconds after the host pressed Reveal, and `reveal.since`),
 * so the phones and the shared screen land each comb together, and a phone
 * that reconnects mid-reveal picks it up where the room is. Every step that
 * has landed stays on screen: the last frame says everything, with or
 * without animation.
 *
 * Holds no game state and decides nothing. Player strings go in through
 * textContent only (Party.h's `text`).
 */
(function (global) {
  "use strict";

  var P = global.Party;
  var h = P.h;
  var NS = "http://www.w3.org/2000/svg";

  /* ------------------------------------------------------------ hexagons -- */

  // A pointy-top hexagon of radius R, with room for half the outline (PAD)
  // and the shadow's offset (OFF), in the SVG's own pixels.
  var R = 30;
  var ROOT3 = Math.sqrt(3);
  var W = ROOT3 * R;
  var PAD = 3;
  var OFF = 5;
  var CX = PAD + W / 2;
  var CY = PAD + R;
  var BOX = "0 0 " + (W + 2 * PAD + OFF).toFixed(2) + " " + (2 * R + 2 * PAD + OFF).toFixed(2);

  function svg(tag, attrs) {
    var node = document.createElementNS(NS, tag);
    Object.keys(attrs || {}).forEach(function (k) { node.setAttribute(k, attrs[k]); });
    return node;
  }

  function corners(cx, cy) {
    var dx = R * ROOT3 / 2;
    return [[cx, cy - R], [cx + dx, cy - R / 2], [cx + dx, cy + R / 2],
            [cx, cy + R], [cx - dx, cy + R / 2], [cx - dx, cy - R / 2]];
  }

  function pts(list) {
    return list.map(function (p) { return p[0].toFixed(2) + "," + p[1].toFixed(2); }).join(" ");
  }

  /* One hexagon. `kind`: "empty", "half" or "full" on the meter; "lone",
     "group" or "hive" at the reveal. `tick` adds the done tick. */
  function hex(kind, tick) {
    var dx = R * ROOT3 / 2;
    var root = svg("svg", { "class": "hm-hex hm-hex--" + kind, viewBox: BOX,
                            "aria-hidden": "true", focusable: "false" });
    root.appendChild(svg("polygon", { "class": "hm-hex__shadow", points: pts(corners(CX + OFF, CY + OFF)) }));
    var face = svg("g", { "class": "hm-hex__face" });
    face.appendChild(svg("polygon", { "class": "hm-hex__fill", points: pts(corners(CX, CY)) }));
    if (kind === "half") {
      // The lower half filled, with an ink line at the level, so "half" is a
      // shape and not only a colour.
      face.appendChild(svg("polygon", { "class": "hm-hex__honey", points: pts([
        [CX + dx, CY], [CX + dx, CY + R / 2], [CX, CY + R], [CX - dx, CY + R / 2], [CX - dx, CY]]) }));
      face.appendChild(svg("line", { "class": "hm-hex__level", x1: (CX - dx).toFixed(2), y1: CY,
                                     x2: (CX + dx).toFixed(2), y2: CY }));
    }
    face.appendChild(svg("polygon", { "class": "hm-hex__line", points: pts(corners(CX, CY)) }));
    if (tick) {
      face.appendChild(svg("path", { "class": "hm-hex__tick",
                                     d: "M" + (CX - 11) + " " + (CY + 1) + " l8 8 l15 -17" }));
    }
    root.appendChild(face);
    return root;
  }

  /* One cell: a hexagon with a name under it. o.text goes above (a lone
     answer); o.typed under the name (how they typed it, at the reveal);
     o.state is said in words for screen readers. */
  function cell(o) {
    return h("li", { "class": "hm-cell" + (o.you ? " is-you" : "") + (o.away ? " is-away" : "") },
      o.text ? h("span", { "class": "hm-cell__text", text: o.text }) : null,
      hex(o.kind, o.tick),
      h("span", { "class": "hm-cell__name",
                  text: o.name + (o.you ? " (you)" : "") + (o.away ? " (away)" : "") }),
      o.typed ? h("span", { "class": "hm-cell__typed", text: o.typed }) : null,
      o.state ? h("span", { "class": "hm-sr", text: ": " + o.state }) : null);
  }

  /* ------------------------------------------------------- shared bits -- */

  /* "Round 3 of 12", and FINAL ×2 in the last round. */
  function head(s, extra) {
    return h("div", { "class": "bs-head" },
      h("span", { "class": "bs-sticker", text: "Round " + s.round + " of " + s.rounds }),
      s.final_round
        ? h("span", { "class": "bs-sticker hm-final", text: "Final ×" + s.limits.multiplier })
        : null,
      extra || null);
  }

  function promptCard(s, clockNode) {
    return h("div", { "class": "bs-card bs-card--prompt hm-promptcard" },
      h("div", { "class": "hm-promptcard__top" },
        h("span", { "class": "bs-label", text: s.final_round ? "The final prompt" : "The prompt" }),
        clockNode || null),
      h("p", { "class": "hm-prompt", text: s.prompt || "" }));
  }

  /* The lock-in meter: a hexagon per player, hollow while they think, half
     full once an answer is saved, full with a tick once they press Done. */
  function honeycomb(s) {
    var players = s.players || [];
    var here = players.filter(function (p) { return p.connected; });
    var done = here.filter(function (p) { return p.done; }).length;
    return h("div", { "class": "bs-card hm-meter" },
      h("div", { "class": "bs-meter__row" },
        h("span", { "class": "bs-label", text: "Locked in" }),
        h("span", { "class": "bs-meter__num", text: done + " of " + here.length + " done" })),
      h("ul", { "class": "hm-comb hm-honeycomb" }, players.map(function (p) {
        return cell({
          kind: p.done ? "full" : p.saved ? "half" : "empty", tick: p.done,
          name: p.name, you: p.id === s.you, away: !p.connected || p.reconnecting,
          state: p.done ? "done" : p.saved ? "answer saved" : "still thinking"
        });
      })),
      h("p", { "class": "hm-legend",
               text: "Hollow: still thinking. Half full: answer saved. Full with a tick: done." }));
  }

  /* ---------------------------------------------------------- the reveal -- */

  var timers = [];
  // This screen's reveal: the round, the client time it began, and which
  // steps it has already shown (so a redraw draws those still).
  var started = null;
  var FRESH_MS = 2000;       // a step that landed this recently still gets its entrance

  /* Clear the reveal's pending landings. Called before every redraw. */
  function stop() {
    timers.forEach(clearTimeout);
    timers = [];
  }

  /* Forget the reveal entirely: the room has moved on. */
  function idle() {
    stop();
    started = null;
  }

  /* The reveal's bookkeeping, begun at the first snapshot of it, so later
     snapshots (somebody reconnecting) never shift the schedule. */
  function track(s) {
    if (!started || started.round !== s.round) {
      started = { round: s.round, at: Date.now() - (s.reveal.since || 0) * 1000, shown: {} };
    }
    return started;
  }

  function byId(s) {
    var out = {};
    s.result.groups.forEach(function (g) { out[g.id] = g; });
    return out;
  }

  function pointsEach(s, g) {
    var first = g.answers[0] && s.result.scores[g.answers[0].player];
    if (!first) return "";
    return P.signed(first.points) + (g.size > 1 ? " each" : "");
  }

  function comb(s, g, kind) {
    return h("ul", { "class": "hm-comb" }, g.answers.map(function (a) {
      return cell({ kind: kind, name: P.nameOf(s, a.player), you: a.player === s.you,
                    typed: a.text !== g.label ? a.text : null });
    }));
  }

  function groupCard(s, g) {
    return h("section", { "class": "hm-group" + (g.hive ? " is-hive" : "") },
      h("div", { "class": "hm-group__head" },
        h("span", { "class": "bs-sticker hm-group__label", text: g.label }),
        g.hive ? h("span", { "class": "hm-group__tag", text: "The hive" }) : null,
        h("span", { "class": "hm-group__count", text: g.size + " of you" }),
        h("span", { "class": "hm-group__pts", text: pointsEach(s, g) })),
      comb(s, g, g.hive ? "hive" : "group"));
  }

  /* The lone answers land together, as a scatter of single cells. */
  function scatter(s, groups) {
    return h("section", { "class": "hm-group hm-group--lone" },
      h("div", { "class": "hm-group__head" },
        h("span", { "class": "hm-group__count",
                    text: groups.length === 1 ? "Nobody else said this" : "Nobody else said these" }),
        h("span", { "class": "hm-group__pts",
                    text: pointsEach(s, groups[0]) + (groups.length > 1 ? " each" : "") })),
      h("ul", { "class": "hm-comb hm-scatter" }, groups.map(function (g) {
        var a = g.answers[0];
        return cell({ kind: "lone", text: a.text, name: P.nameOf(s, a.player), you: a.player === s.you });
      })));
  }

  function hiveLine(groups) {
    if (groups.length > 1) {
      return "The hive is split: " + groups.map(function (g) { return g.label; }).join(", ") +
             ", " + groups[0].size + " of you each.";
    }
    return "The hive says " + groups[0].label + ", " + groups[0].size + " of you.";
  }

  function step(s, groups) {
    var hive = groups.some(function (g) { return g.hive; });
    if (hive) {
      var text = groups.length > 1 ? "THE HIVE IS SPLIT" : "THE HIVE SAYS: " + groups[0].label.toUpperCase();
      return h("div", { "class": "hm-step hm-step--hive" },
        h("div", { "class": "bs-burst hm-burst" + (text.length > 22 ? " hm-burst--long" : ""),
                   "aria-hidden": "true" }, h("span", { text: text })),
        h("p", { "class": "bs-sub bs-sub--center hm-hiveline", text: hiveLine(groups) }),
        groups.map(function (g) { return groupCard(s, g); }));
    }
    if (groups.every(function (g) { return g.size === 1; })) {
      return h("div", { "class": "hm-step" }, scatter(s, groups));
    }
    return h("div", { "class": "hm-step" }, groups.map(function (g) { return groupCard(s, g); }));
  }

  /* What the round came to in one line, once everything has landed. */
  function summary(s) {
    var r = s.result;
    if (!r.groups.length) {
      return r.struck.length ? "Every answer was struck. Nobody scores this round."
                             : "Nobody answered this one. Nobody scores.";
    }
    if (!r.hive.length) return "Nobody shared an answer, so there's no hive.";
    return null;
  }

  function struckCard(s) {
    var struck = s.result.struck || [];
    if (!struck.length) return null;
    return h("div", { "class": "bs-card hm-struck" },
      h("span", { "class": "bs-label", text: "Struck by the host" }),
      h("ul", { "class": "hm-struck__list" }, struck.map(function (a) {
        return h("li", null,
          h("s", { "class": "hm-struck__text", text: a.text }),
          h("span", { "class": "hm-struck__who", text: P.nameOf(s, a.player) + (a.player === s.you ? " (you)" : "") }),
          h("span", { "class": "hm-struck__pts", text: "0" }));
      })));
  }

  /* The reveal as it stands now. A step lands with its entrance once; a
     redraw draws it still (`is-still`), and so does a screen arriving long
     after it landed. Later steps are hidden and land on their own.
     hooks.onLand(groups, index) runs as each lands in front of the viewer,
     hooks.onFinish() once the last has had its moment. Returns
     { node, finished }: draw the scores under it only once finished. */
  function reveal(s, hooks) {
    stop();
    var o = hooks || {};
    var seen = track(s);
    var now = Date.now();
    var groups = byId(s);
    var at = s.reveal.at || [];
    var steps = s.result.steps.map(function (ids, i) {
      var landing = ids.map(function (id) { return groups[id]; });
      var node = step(s, landing);
      var lands = seen.at + (at[i] || 0) * 1000;
      if (lands > now) {
        node.hidden = true;
        timers.push(setTimeout(function () {
          node.hidden = false;
          seen.shown[i] = true;
          if (o.onLand) o.onLand(landing, i);
        }, lands - now));
      } else if (seen.shown[i] || now - lands > FRESH_MS) {
        seen.shown[i] = true;
        node.classList.add("is-still");
      } else {
        seen.shown[i] = true;
        if (o.onLand) o.onLand(landing, i);
      }
      return node;
    });
    var end = seen.at + (at.length ? at[at.length - 1] + (s.reveal.step || 0) : 0) * 1000;
    var finished = end <= now;
    if (!finished && o.onFinish) timers.push(setTimeout(o.onFinish, end - now));
    var line = summary(s);
    return {
      node: h("div", { "class": "hm-reveal" }, steps,
                line && finished ? P.sub(line, true) : null),
      finished: finished
    };
  }

  global.Hive = {
    hex: hex, cell: cell, head: head, promptCard: promptCard, honeycomb: honeycomb,
    reveal: reveal, struckCard: struckCard, stop: stop, idle: idle
  };
})(window);
