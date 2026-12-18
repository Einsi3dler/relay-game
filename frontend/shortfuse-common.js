/* SHORT FUSE — the pieces the phone and the shared screen both draw.
 *
 * Loaded between party-common.js and shortfuse.js / shortfusehost.js.
 * Draws the inline SVG bomb (4px ink outline and offset shadow), hearts
 * (filled and hollow so colour is never the only sign), the Spark card,
 * the live bomb feed, the round clock (counting UP — public, never a fuse),
 * and the round-over / final screens (docs/SHORT_FUSE.md §13).
 *
 * Security rule (§6, §12): nothing here ever computes or animates a fuse
 * countdown. Spark animation rates are fixed per stage alone (CSS classes
 * sf-stage--0, sf-stage--1, sf-stage--2).
 *
 * Player text goes in through textContent only (Party.h's `text`).
 */
(function (global) {
  "use strict";

  var P = global.Party;
  var h = P.h;
  var NS = "http://www.w3.org/2000/svg";

  function svg(tag, attrs) {
    var node = document.createElementNS(NS, tag);
    Object.keys(attrs || {}).forEach(function (k) { node.setAttribute(k, attrs[k]); });
    return node;
  }

  function joinNames(names) {
    return names.length <= 2 ? names.join(" and ")
      : names.slice(0, -1).join(", ") + " and " + names[names.length - 1];
  }

  function plural(n, one, many) {
    return n + " " + (n === 1 ? one : many);
  }

  function initials(name) {
    var parts = String(name || "?").trim().split(/\s+/);
    if (parts.length >= 2) return (parts[0][0] + parts[1][0]).toUpperCase();
    return parts[0].slice(0, 2).toUpperCase();
  }

  /* ---------------------------------------------------------- round clock -- */

  function formatSeconds(secs) {
    var whole = Math.max(0, Math.floor(secs || 0));
    return Math.floor(whole / 60) + ":" + ("0" + (whole % 60)).slice(-2);
  }

  /* Public round clock, counting UP while running (never a fuse). */
  function roundClock(clockObj) {
    var secs = (clockObj && clockObj.seconds) || 0;
    var running = !!(clockObj && clockObj.running);
    var node = h("span", {
      "class": "bs-clock bs-clock--talk sf-clock",
      role: "timer",
      text: formatSeconds(secs)
    });
    if (running) {
      node.setAttribute("data-sf-started", String(Date.now() - secs * 1000));
    }
    return node;
  }

  function paintRoundClock(node) {
    var started = Number(node.getAttribute("data-sf-started"));
    if (!started) return;
    node.textContent = formatSeconds((Date.now() - started) / 1000);
  }

  setInterval(function () {
    Array.prototype.forEach.call(document.querySelectorAll("[data-sf-started]"), paintRoundClock);
  }, 500);

  /* ---------------------------------------------------------- inline SVGs -- */

  /* One heart: filled or hollow, 4px ink stroke, offset shadow. */
  function heartSvg(filled, small) {
    var root = svg("svg", {
      "class": "sf-heart" + (filled ? " is-full" : " is-empty") + (small ? " sf-heart--sm" : ""),
      viewBox: "0 0 40 38",
      "aria-hidden": "true",
      focusable: "false"
    });
    var d = "M18 30 C18 30 5 21 5 12 C5 7 9 4 13.5 4 C16 4 17.5 5.5 18 7 C18.5 5.5 20 4 22.5 4 C27 4 31 7 31 12 C31 21 18 30 18 30 Z";
    root.appendChild(svg("path", { "class": "sf-heart__shadow", d: d, transform: "translate(3 3)" }));
    root.appendChild(svg("path", { "class": "sf-heart__body", d: d }));
    return root;
  }

  function hearts(lives, maxLives, small) {
    var total = Math.max(maxLives || 2, lives || 0);
    var icons = [];
    for (var i = 0; i < total; i++) icons.push(heartSvg(i < lives, small));
    return h("span", {
      "class": "sf-hearts" + (small ? " sf-hearts--sm" : ""),
      "aria-label": lives + " of " + total + " hearts"
    }, icons);
  }

  /* Round ink bomb with an offset shadow, wick, and sparking star in the
     stage's colour. The spark animates at one fixed rate per stage alone. */
  function bombSvg(stageIndex, opts) {
    var o = opts || {};
    var idx = Math.max(0, Math.min(2, stageIndex || 0));
    var root = svg("svg", {
      "class": "sf-bomb sf-bomb--stage-" + idx + (o.small ? " sf-bomb--sm" : "") +
               (o.paused ? " is-paused" : ""),
      viewBox: "0 0 88 88",
      "aria-hidden": "true",
      focusable: "false"
    });
    // Offset shadow behind body and cap
    root.appendChild(svg("circle", { "class": "sf-bomb__shadow", cx: "42", cy: "54", r: "26" }));
    // Wick
    root.appendChild(svg("path", { "class": "sf-bomb__wick", d: "M44 26 C48 16 58 14 64 18" }));
    // Cap
    root.appendChild(svg("rect", { "class": "sf-bomb__cap", x: "31", y: "21", width: "16", height: "10", rx: "3" }));
    // Main round bomb body
    root.appendChild(svg("circle", { "class": "sf-bomb__body", cx: "38", cy: "50", r: "26" }));
    // Cartoon shine
    root.appendChild(svg("path", { "class": "sf-bomb__shine", d: "M24 44 A15 15 0 0 1 34 33" }));
    // Spark at the wick tip
    var spark = svg("g", { "class": "sf-bomb__spark" });
    spark.appendChild(svg("polygon", {
      "class": "sf-bomb__sparkfill",
      points: "66,6 69,14 78,13 71,19 76,27 67,23 63,31 61,22 53,23 59,17 56,9 63,14"
    }));
    root.appendChild(spark);
    return root;
  }

  /* ---------------------------------------------------------- stage info -- */

  function stageSticker(stage) {
    var idx = stage ? stage.index : 0;
    var name = stage ? stage.name : "Slow burn";
    return h("span", {
      "class": "bs-sticker sf-stage sf-stage--" + idx,
      text: name
    });
  }

  /* ---------------------------------------------------------- Spark card -- */

  function sparkCard(spark, heading) {
    if (!spark || !spark.letters) return null;
    var litSet = {};
    (spark.lit || []).forEach(function (ch) { litSet[ch] = true; });
    var count = (spark.lit || []).length;
    var total = spark.letters.length;
    return h("div", { "class": "bs-card sf-sparkcard" },
      h("div", { "class": "sf-sparkcard__top" },
        h("span", { "class": "bs-label", text: heading || "Spark card" }),
        h("span", { "class": "sf-sparkcard__num", text: count + " / " + total })),
      h("ul", { "class": "sf-spark", "aria-label": "Spark card: " + count + " of " + total + " letters lit" },
        spark.letters.map(function (letter) {
          var isLit = !!litSet[letter];
          return h("li", {
            "class": "sf-spark__tile" + (isLit ? " is-lit" : ""),
            "aria-label": letter + (isLit ? ", lit" : "")
          },
            h("span", { "class": "sf-spark__letter", text: letter }),
            isLit ? h("span", { "class": "sf-spark__tick", "aria-hidden": "true", text: "✓" }) : null);
        })),
      h("p", { "class": "sf-sparkcard__hint", text: "Light all " + total + " letters in your words to earn a heart back." }));
  }

  /* ----------------------------------------------------------- live feed -- */

  function typingTextFor(liveTyping, bomb) {
    var entry = liveTyping && liveTyping[bomb.id];
    if (!entry || entry.turn !== bomb.turn) return "";
    return entry.text || "";
  }

  /* Live feed of every bomb in play (used on every phone). */
  function bombFeed(s, liveTyping) {
    var bombs = s.bombs || [];
    var stageIdx = s.stage ? s.stage.index : 0;
    var paused = !!s.paused;
    return h("div", { "class": "bs-card sf-feed" },
      h("div", { "class": "sf-feed__top" },
        h("span", { "class": "bs-label", text: "Live bombs" }),
        h("span", { "class": "sf-feed__alive", text: s.alive + " of " + s.seated + " still in" })),
      bombs.length
        ? h("ul", { "class": "sf-feed__list" }, bombs.map(function (b) {
            if (b.state === "boom" && b.boom) {
              var victim = P.nameOf(s, b.boom.player) + (b.boom.player === s.you ? " (you)" : "");
              return h("li", { "class": "sf-feed__item is-boom" },
                h("span", { "class": "sf-feed__boom", text: "BOOM!" }),
                h("div", { "class": "sf-feed__body" },
                  h("span", { "class": "sf-feed__who", text: victim + (b.boom.out ? " is out!" : " lost a heart") }),
                  h("span", { "class": "sf-feed__example",
                              text: b.boom.letters + ": " + (b.boom.example ? "could have played " + b.boom.example : "no words left") })));
            }
            if (b.state !== "lit") {
              return h("li", { "class": "sf-feed__item is-wait" },
                h("span", { "class": "sf-feed__who", text: "Bomb #" + b.id + " waiting for a free seat..." }));
            }
            var mine = b.holder === s.you;
            var typed = typingTextFor(liveTyping, b);
            return h("li", { "class": "sf-feed__item" + (mine ? " is-you" : "") },
              bombSvg(stageIdx, { small: true, paused: paused }),
              h("div", { "class": "sf-feed__body" },
                h("span", { "class": "sf-feed__who",
                            text: P.nameOf(s, b.holder) + (mine ? " (you)" : "") }),
                h("span", { "class": "sf-feed__typing",
                            "data-sf-typing-bomb": String(b.id),
                            "data-sf-typing-turn": String(b.turn),
                            text: typed || "…" })),
              h("span", { "class": "bs-sticker sf-letters sf-letters--sm", text: b.letters || "" }));
          }))
        : h("p", { "class": "sf-feed__empty", text: "Relighting..." }));
  }

  function recentWords(s) {
    var list = s.recent || [];
    if (!list.length) return null;
    return h("div", { "class": "sf-recent" },
      h("span", { "class": "bs-label", text: "Recent words" }),
      h("ul", { "class": "sf-recent__list" }, list.map(function (item) {
        return h("li", { "class": "sf-recent__item" },
          h("span", { "class": "sf-recent__word", text: item.word }),
          h("span", { "class": "sf-recent__who", text: P.nameOf(s, item.player) }));
      })));
  }

  /* --------------------------------------------------- round over & final -- */

  function badgeTitle(name) {
    if (name === "longest") return "LONGEST WORD";
    if (name === "quickest") return "QUICKEST";
    if (name === "most") return "MOST DEFUSED";
    return String(name || "").toUpperCase();
  }

  function roundOver(s, isHost, onNext) {
    var r = s.result || { winners: [], scores: [], badges: [], bets: [], booms: [] };
    var winnerNames = (r.winners || []).map(function (id) { return P.nameOf(s, id); });
    var burstText = winnerNames.length === 1
      ? "LAST ONE STANDING: " + winnerNames[0].toUpperCase()
      : winnerNames.length > 1 ? "SHARED WIN!" : "ROUND OVER";

    var nodes = [
      h("div", { "class": "bs-head" },
        h("span", { "class": "bs-sticker", text: "Round " + s.round + " of " + s.rounds })),
      h("div", { "class": "bs-burst sf-burst" + (burstText.length > 18 ? " sf-burst--long" : ""),
                 "aria-hidden": "true" }, h("span", { text: burstText })),
      P.title(winnerNames.length > 1 ? "Shared round win" : "Last one standing", true),
      P.sub(winnerNames.length ? joinNames(winnerNames) : "Nobody survived.", true)
    ];

    if (r.booms && r.booms.length) {
      nodes.push(h("div", { "class": "bs-card sf-finalbooms" },
        h("span", { "class": "bs-label", text: "The last boom" }),
        h("ul", { "class": "sf-finalbooms__list" }, r.booms.map(function (b) {
          return h("li", null,
            h("b", { text: P.nameOf(s, b.player) }),
            h("span", { text: " — " + b.letters + ": " +
              (b.example ? "could have played " + b.example : "no words left") }));
        }))));
    }

    if (!isHost && s.you) {
      var myScore = (r.scores || []).filter(function (sc) { return sc.player === s.you; })[0];
      if (myScore) {
        var parts = [plural(myScore.before, "player", "players") + " out before you"];
        if (myScore.bet_on) {
          parts.push(myScore.bet_points > 0
            ? "Ghost bet on " + P.nameOf(s, myScore.bet_on) + " paid +" + myScore.bet_points
            : "Ghost bet on " + P.nameOf(s, myScore.bet_on) + " missed");
        }
        nodes.push(P.scoreLine(myScore.points, parts));
      }
    }

    if (r.badges && r.badges.length) {
      nodes.push(h("div", { "class": "bs-card sf-badges" },
        h("span", { "class": "bs-label", text: "Round badges" }),
        h("ul", { "class": "sf-badges__list" }, r.badges.map(function (b) {
          return h("li", { "class": "sf-badge" },
            h("span", { "class": "sf-badge__name", text: badgeTitle(b.name) }),
            h("span", { "class": "sf-badge__who", text: P.nameOf(s, b.player) }),
            h("span", { "class": "sf-badge__word",
                        text: b.word ? b.word + " (" + b.detail + ")" : b.detail }));
        }))));
    }

    if (r.bets && r.bets.length) {
      nodes.push(h("div", { "class": "bs-card sf-bets" },
        h("span", { "class": "bs-label", text: "Ghost bets" }),
        h("ul", { "class": "sf-bets__list" }, r.bets.map(function (bet) {
          return h("li", { "class": "sf-bets__item" + (bet.won ? " is-won" : "") },
            h("span", { "class": "sf-bets__who",
                        text: P.nameOf(s, bet.ghost) + " bet on " + P.nameOf(s, bet.pick) }),
            h("span", { "class": "sf-bets__outcome",
                        text: bet.won ? "+" + ((s.limits && s.limits.bet_points) || 3) : "Missed" }));
        }))));
    }

    nodes.push(P.leaderboard(s, "Scores"));
    if (isHost && onNext) {
      var label = s.round >= s.rounds ? "Final scores" : "Next round";
      nodes.push(h("button", { "class": "bs-btn bs-btn--go", type: "button", text: label,
                               onclick: onNext }));
    } else if (!isHost) {
      nodes.push(P.sub(s.round >= s.rounds
        ? "That was the last round. The host shows the final scores next."
        : "The host starts the next round.", true));
    }
    return nodes;
  }

  function finalScreen(s, isHost) {
    var winners = s.winners || [];
    var names = winners.map(function (id) { return P.nameOf(s, id); });
    var won = !isHost && winners.indexOf(s.you) !== -1;
    var best = (s.standings || [])[0];
    var pts = best ? plural(best.total, "point", "points") : "";
    return [
      P.burst(won ? "YOU WIN!" : "GAME OVER"),
      P.title(names.length > 1 ? "Joint winners" : "The winner", true),
      P.sub(!names.length ? "Nobody"
        : isHost ? (names.length > 1 ? joinNames(names) + ", on " + pts + " each." : names[0] + ", with " + pts + ".")
        : joinNames(names), true),
      won ? P.sub(names.length > 1 ? "You're one of them. Take a bow." : "That's you. Take a bow.", true) : null,
      P.leaderboard(s, "Final scores")
    ];
  }

  /* Update every `[data-sf-typing-bomb]` node on the page in place when a
     lightweight `typing` event arrives, without touching any input focus. */
  function paintTyping(msg) {
    var nodes = document.querySelectorAll('[data-sf-typing-bomb="' + msg.bomb + '"]');
    Array.prototype.forEach.call(nodes, function (node) {
      if (node.getAttribute("data-sf-typing-turn") !== String(msg.turn)) return;
      node.textContent = msg.text || "…";
    });
  }

  global.SF = {
    svg: svg, joinNames: joinNames, plural: plural, initials: initials,
    formatSeconds: formatSeconds, roundClock: roundClock,
    heartSvg: heartSvg, hearts: hearts, bombSvg: bombSvg,
    stageSticker: stageSticker, sparkCard: sparkCard,
    bombFeed: bombFeed, recentWords: recentWords,
    roundOver: roundOver, finalScreen: finalScreen,
    paintTyping: paintTyping
  };
})(window);
