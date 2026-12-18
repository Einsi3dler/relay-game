/* SHORT FUSE — the pieces the phone and the shared screen both draw.
 *
 * Loaded between party-common.js and shortfuse.js / shortfusehost.js.
 * Draws the persistent circular bomb arena (`createArena`) shared by BOTH
 * the phone and the host screen: players sit around a circular track with
 * avatar badges, hearts, Spark progress and live typing bubbles, while the
 * bomb and its rotating arrow smoothly swing clockwise from seat to seat
 * (single center bomb + rotating pointer for 1 bomb; orbiting bombs along
 * the inner ring for 2+ bombs).
 *
 * Security rule (§6, §12): nothing here ever computes or animates a fuse
 * countdown. Spark animation rates are fixed per stage alone (CSS classes
 * sf-bomb--stage-0, sf-bomb--stage-1, sf-bomb--stage-2).
 *
 * Player text goes in through textContent only (Party.h's `text`).
 */
(function (global) {
  "use strict";

  var P = global.Party;
  var h = P.h;
  var NS = "http://www.w3.org/2000/svg";
  var AVATAR_COLORS = ["yellow", "cyan", "green", "orange", "pink"];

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

  function advanceClockwise(prevDeg, targetDeg) {
    if (prevDeg === null || prevDeg === undefined) return targetDeg;
    var delta = ((targetDeg - prevDeg) % 360 + 360) % 360;
    return prevDeg + delta;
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
      "class": "sf-bomb sf-bomb--stage-" + idx +
               (o.hero ? " sf-bomb--hero" : o.small ? " sf-bomb--sm" : "") +
               (o.paused ? " is-paused" : ""),
      viewBox: "0 0 88 88",
      "aria-hidden": "true",
      focusable: "false"
    });
    root.appendChild(svg("circle", { "class": "sf-bomb__shadow", cx: "42", cy: "54", r: "26" }));
    root.appendChild(svg("path", { "class": "sf-bomb__wick", d: "M44 26 C48 16 58 14 64 18" }));
    root.appendChild(svg("rect", { "class": "sf-bomb__cap", x: "31", y: "21", width: "16", height: "10", rx: "3" }));
    root.appendChild(svg("circle", { "class": "sf-bomb__body", cx: "38", cy: "50", r: "26" }));
    root.appendChild(svg("path", { "class": "sf-bomb__shine", d: "M24 44 A15 15 0 0 1 34 33" }));
    var spark = svg("g", { "class": "sf-bomb__spark" });
    spark.appendChild(svg("polygon", {
      "class": "sf-bomb__sparkfill",
      points: "66,6 69,14 78,13 71,19 76,27 67,23 63,31 61,22 53,23 59,17 56,9 63,14"
    }));
    root.appendChild(spark);
    return root;
  }

  /* Bold comic pointer arrow pointing RIGHT (0 deg), rotated around the center
     of the arena to point straight at whoever holds the bomb. */
  function pointerSvg() {
    var root = svg("svg", {
      "class": "sf-pointer__svg",
      viewBox: "0 0 220 64",
      "aria-hidden": "true",
      focusable: "false"
    });
    var d = "M110 24 L172 24 L172 10 L212 32 L172 54 L172 40 L110 40 Z";
    root.appendChild(svg("path", { "class": "sf-pointer__shadow", d: d, transform: "translate(3 4)" }));
    root.appendChild(svg("path", { "class": "sf-pointer__body", d: d }));
    return root;
  }

  /* Circular arena track with clockwise directional chevrons. */
  function arenaTrackSvg() {
    var root = svg("svg", {
      "class": "sf-arena__svg",
      viewBox: "0 0 500 500",
      "aria-hidden": "true",
      focusable: "false"
    });
    root.appendChild(svg("circle", { "class": "sf-arena__shadow", cx: "255", cy: "256", r: "194" }));
    root.appendChild(svg("circle", { "class": "sf-arena__track", cx: "250", cy: "250", r: "194" }));
    root.appendChild(svg("circle", { "class": "sf-arena__orbit", cx: "250", cy: "250", r: "112" }));
    // Four small clockwise chevrons on the circle (top, right, bottom, left)
    [0, 90, 180, 270].forEach(function (deg) {
      var g = svg("g", { transform: "rotate(" + deg + " 250 250)" });
      g.appendChild(svg("path", { "class": "sf-arena__chev", d: "M244 48 L258 56 L244 64" }));
      root.appendChild(g);
    });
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

  /* ----------------------------------------------------- circular arena -- */

  /* Persistent animated circular arena, shared by both phone and host screens.
     Call `arena.update(state, liveTyping)` on every state snapshot: the seats,
     center bomb, rotating arrow and orbiting bombs stay mounted in place so
     CSS transitions smoothly glide and rotate them clockwise round the ring! */
  function createArena(opts) {
    var o = opts || {};
    var compactMode = !!o.compact;

    var root = h("section", {
      "class": "bs-card sf-arenacard" + (compactMode ? " sf-arenacard--phone" : ""),
      "aria-label": "The bomb ring"
    });
    var arenaEl = h("div", { "class": "sf-arena" });
    var track = arenaTrackSvg();

    // Single-bomb center assembly: rotating pointer + hero cartoon bomb + giant letters
    var pointerWrap = h("div", { "class": "sf-pointer" }, pointerSvg());
    var hubBombSlot = h("div", { "class": "sf-hub__bomb" });
    var hubLetters = h("span", { "class": "bs-sticker sf-letters sf-hub__letters" });
    var hubBoom = h("div", { "class": "sf-hub__boom", hidden: true });
    var hubMeta = h("div", { "class": "sf-hub__meta" });
    var hub = h("div", { "class": "sf-hub" }, pointerWrap, hubBombSlot, hubLetters, hubBoom, hubMeta);

    // Corner alive/final badge so it never blocks the rotating 6 o'clock arrow
    var cornerMeta = h("div", { "class": "sf-arena__corner" });

    // Multi-bomb orbiters layer (7+ players)
    var orbitersEl = h("div", { "class": "sf-orbiters" });

    // Player seats around the circle
    var seatsEl = h("ul", { "class": "sf-seats" });

    arenaEl.appendChild(track);
    arenaEl.appendChild(hub);
    arenaEl.appendChild(orbitersEl);
    arenaEl.appendChild(seatsEl);

    // Compact recent words strip below the ring
    var recentBar = h("div", { "class": "sf-ticker", hidden: true });

    root.appendChild(cornerMeta);
    root.appendChild(arenaEl);
    root.appendChild(recentBar);

    var builtKey = null;
    var seatNodes = {};         // playerId -> { li, avatar, name, hearts, spark, away, typing, boom }
    var orbiterNodes = {};      // bombId -> { el, bombSlot, letters, boomEl, deg, stageIdx, paused }
    var pointerDeg = null;
    var hubBombState = { stageIdx: -1, paused: null, turn: null };

    function seatAngle(seatIndex, total, viewerIndex) {
      if (viewerIndex >= 0) {
        // Put the viewing player at 6 o'clock (90 deg), right above their input!
        return 90 + ((seatIndex - viewerIndex + total) % total) * (360 / total);
      }
      return -90 + seatIndex * (360 / total);
    }

    function buildSeats(s) {
      var ring = s.ring || [];
      var total = ring.length;
      var viewerIdx = s.you ? ring.indexOf(s.you) : -1;
      var radius = compactMode ? 36 : 37;
      var tiny = total > (compactMode ? 10 : 16);

      while (seatsEl.firstChild) seatsEl.removeChild(seatsEl.firstChild);
      seatNodes = {};
      pointerDeg = null;
      orbiterNodes = {};
      while (orbitersEl.firstChild) orbitersEl.removeChild(orbitersEl.firstChild);

      ring.forEach(function (pid, idx) {
        var deg = seatAngle(idx, total, viewerIdx);
        var rad = deg * Math.PI / 180;
        var leftPct = 50 + radius * Math.cos(rad);
        var topPct = 50 + radius * Math.sin(rad);
        var color = AVATAR_COLORS[idx % AVATAR_COLORS.length];

        var avatar = h("span", { "class": "sf-seat__avatar sf-avatar--" + color });
        var nameEl = h("span", { "class": "sf-seat__name" });
        var heartsSlot = h("span", { "class": "sf-seat__hearts" });
        var sparkEl = h("span", { "class": "sf-seat__spark" });
        var awayEl = h("span", { "class": "sf-seat__away", hidden: true, text: "away" });
        var metaRow = h("div", { "class": "sf-seat__meta" }, heartsSlot, sparkEl);
        var card = h("div", { "class": "sf-seat__card" }, avatar, nameEl, metaRow, awayEl);

        var typingEl = h("span", { "class": "sf-seat__typing", hidden: true });
        var boomEl = h("div", { "class": "sf-seat__boom", hidden: true });

        var li = h("li", {
          "class": "sf-seat" + (tiny ? " is-compact" : "") + (pid === s.you ? " is-you" : ""),
          style: "left:" + leftPct.toFixed(2) + "%;top:" + topPct.toFixed(2) + "%"
        }, card, typingEl, boomEl);

        seatsEl.appendChild(li);
        seatNodes[pid] = {
          index: idx, deg: deg, tiny: tiny,
          li: li, avatar: avatar, name: nameEl, heartsSlot: heartsSlot,
          spark: sparkEl, away: awayEl, typing: typingEl, boom: boomEl,
          lastLives: -1, lastMax: -1
        };
      });
    }

    function updateOrbiter(b, seatDeg, stageIdx, paused) {
      var entry = orbiterNodes[b.id];
      if (!entry) {
        var arrow = h("span", { "class": "sf-orbiter__arrow", "aria-hidden": "true" });
        var bombSlot = h("span", { "class": "sf-orbiter__bomb" });
        var letters = h("span", { "class": "bs-sticker sf-letters sf-orbiter__letters" });
        var el = h("div", { "class": "sf-orbiter" }, arrow, bombSlot, letters);
        orbitersEl.appendChild(el);
        entry = { el: el, arrow: arrow, bombSlot: bombSlot, letters: letters,
                  deg: null, stageIdx: -1, paused: null };
        orbiterNodes[b.id] = entry;
      }
      entry.deg = advanceClockwise(entry.deg, seatDeg);
      var rad = seatDeg * Math.PI / 180;
      var orbitR = compactMode ? 22 : 24;
      entry.el.style.left = (50 + orbitR * Math.cos(rad)).toFixed(2) + "%";
      entry.el.style.top = (50 + orbitR * Math.sin(rad)).toFixed(2) + "%";
      entry.arrow.style.transform = "rotate(" + (entry.deg + 90).toFixed(1) + "deg)";
      entry.el.classList.toggle("is-boom", b.state === "boom");
      entry.el.hidden = b.state === "waiting";
      if (entry.stageIdx !== stageIdx || entry.paused !== paused) {
        entry.stageIdx = stageIdx;
        entry.paused = paused;
        P.mount(entry.bombSlot, [bombSvg(stageIdx, { small: true, paused: paused })]);
      }
      entry.letters.textContent = b.state === "boom" ? "BOOM!" : (b.letters || "");
    }

    function update(s, liveTyping) {
      var ring = s.ring || [];
      var key = s.round + ":" + ring.join(",") + ":" + (s.you || "");
      if (key !== builtKey) {
        builtKey = key;
        buildSeats(s);
      }

      var stageIdx = s.stage ? s.stage.index : 0;
      var paused = !!s.paused;
      var bombs = s.bombs || [];
      var multi = bombs.length > 1;
      arenaEl.classList.toggle("is-multi", multi);
      arenaEl.classList.toggle("sf-arena--stage-0", stageIdx === 0);
      arenaEl.classList.toggle("sf-arena--stage-1", stageIdx === 1);
      arenaEl.classList.toggle("sf-arena--stage-2", stageIdx === 2);

      var map = {};
      (s.players || []).forEach(function (p) { map[p.id] = p; });
      var litByPlayer = {};
      var boomByPlayer = {};
      bombs.forEach(function (b) {
        if (b.state === "lit" && b.holder) litByPlayer[b.holder] = b;
        else if (b.state === "boom" && b.boom && b.boom.player) boomByPlayer[b.boom.player] = b.boom;
      });

      // Update each player seat in place
      ring.forEach(function (pid) {
        var node = seatNodes[pid];
        if (!node) return;
        var p = map[pid] || { id: pid, name: P.nameOf(s, pid), lives: 0, out: true };
        var b = litByPlayer[pid];
        var boom = boomByPlayer[pid];
        var isHolder = !!b;
        var isGhost = !!p.out;

        node.li.classList.toggle("is-holder", isHolder);
        node.li.classList.toggle("is-ghost", isGhost);
        node.li.classList.toggle("is-reconnecting", !!p.reconnecting && !isGhost);
        node.li.classList.toggle("is-boom", !!boom);

        node.avatar.textContent = isGhost ? "✕" : initials(p.name);
        var showFull = !node.tiny || isHolder || !!boom || pid === s.you;
        node.name.textContent = showFull
          ? (p.name + (pid === s.you && !compactMode ? " (you)" : ""))
          : initials(p.name);

        if (isGhost) {
          if (node.lastLives !== -2) {
            node.lastLives = -2;
            P.mount(node.heartsSlot, [h("span", { "class": "sf-seat__ghost", text: "Ghost" })]);
          }
          node.spark.textContent = "";
        } else {
          if (node.lastLives !== p.lives || node.lastMax !== s.hearts) {
            node.lastLives = p.lives;
            node.lastMax = s.hearts;
            P.mount(node.heartsSlot, [hearts(p.lives, s.hearts, true)]);
          }
          node.spark.textContent = p.spark ? (p.spark[0] + "/" + p.spark[1]) : "";
        }

        node.away.hidden = !(p.reconnecting && !isGhost);

        // Live typing pill on active holder
        if (isHolder) {
          var tEntry = liveTyping && liveTyping[b.id];
          var typed = (tEntry && tEntry.turn === b.turn) ? tEntry.text : "";
          node.typing.hidden = false;
          node.typing.setAttribute("data-sf-typing-bomb", String(b.id));
          node.typing.setAttribute("data-sf-typing-turn", String(b.turn));
          node.typing.textContent = typed || "…";
        } else {
          node.typing.hidden = true;
          node.typing.removeAttribute("data-sf-typing-bomb");
          node.typing.removeAttribute("data-sf-typing-turn");
        }

        // Boom callout on seat
        if (boom) {
          node.boom.hidden = false;
          P.mount(node.boom, [
            h("span", { "class": "sf-feed__boom", text: "BOOM!" }),
            h("span", { "class": "sf-seat__example",
                        text: boom.letters + ": " + (boom.example ? "try " + boom.example : "no words") })
          ]);
        } else {
          node.boom.hidden = true;
          P.mount(node.boom, []);
        }
      });

      // Center hub vs multi-bomb orbiters
      var activeIds = {};
      if (!multi) {
        orbitersEl.hidden = true;
        var single = bombs[0] || null;
        var isBoom = !!(single && single.state === "boom" && single.boom);
        var isLit = !!(single && single.state === "lit");

        if (isLit || isBoom) {
          var seatPid = ring[single.seat];
          var targetNode = seatNodes[seatPid];
          if (targetNode) {
            pointerDeg = advanceClockwise(pointerDeg, targetNode.deg);
            pointerWrap.hidden = false;
            pointerWrap.style.transform = "rotate(" + pointerDeg.toFixed(1) + "deg)";
          }
        } else {
          pointerWrap.hidden = true;
        }

        if (isBoom) {
          hubBombSlot.hidden = true;
          hubLetters.hidden = true;
          hubBoom.hidden = false;
          P.mount(hubBoom, [
            h("div", { "class": "bs-burst sf-burst sf-burst--hub", "aria-hidden": "true" },
              h("span", { text: "BOOM!" })),
            h("span", { "class": "sf-hub__boomword",
                        text: single.boom.letters + ": " + (single.boom.example || "—") })
          ]);
        } else {
          hubBoom.hidden = true;
          hubBombSlot.hidden = false;
          if (hubBombState.stageIdx !== stageIdx || hubBombState.paused !== paused) {
            hubBombState.stageIdx = stageIdx;
            hubBombState.paused = paused;
            P.mount(hubBombSlot, [bombSvg(stageIdx, { hero: true, paused: paused })]);
          }
          hubLetters.hidden = !isLit;
          if (isLit) {
            hubLetters.textContent = single.letters || "";
            if (hubBombState.turn !== single.turn) {
              hubBombState.turn = single.turn;
              hubLetters.classList.remove("is-fresh");
              setTimeout(function () { hubLetters.classList.add("is-fresh"); }, 10);
            }
          }
        }

        P.mount(hubMeta, []);
        P.mount(cornerMeta, [
          h("span", { "class": "sf-hub__alive", text: s.alive + " of " + s.seated + " in" }),
          s.final_two ? h("span", { "class": "bs-sticker sf-finaltwo sf-hub__final", text: "FINAL TWO!" }) : null
        ]);
      } else {
        // Multi-bomb mode (7+ players): orbiters glide along the inner circle!
        orbitersEl.hidden = false;
        pointerWrap.hidden = true;
        hubBombSlot.hidden = true;
        hubLetters.hidden = true;
        hubBoom.hidden = true;
        P.mount(cornerMeta, []);

        P.mount(hubMeta, [
          stageSticker(s.stage),
          roundClock(s.clock),
          h("span", { "class": "sf-hub__alive", text: s.alive + " of " + s.seated + " in" }),
          s.final_two ? h("span", { "class": "bs-sticker sf-finaltwo sf-hub__final", text: "FINAL TWO!" }) : null
        ]);

        bombs.forEach(function (b) {
          activeIds[b.id] = true;
          var pid = ring[b.seat];
          var target = seatNodes[pid];
          if (target) updateOrbiter(b, target.deg, stageIdx, paused);
        });
        Object.keys(orbiterNodes).forEach(function (id) {
          if (!activeIds[id]) {
            if (orbiterNodes[id].el.parentNode) orbiterNodes[id].el.parentNode.removeChild(orbiterNodes[id].el);
            delete orbiterNodes[id];
          }
        });
      }

      // Recent words ticker strip below the circle
      var recent = s.recent || [];
      if (recent.length) {
        recentBar.hidden = false;
        P.mount(recentBar, [
          h("span", { "class": "sf-ticker__label", text: "Played" }),
          h("ul", { "class": "sf-ticker__list" }, recent.slice(0, compactMode ? 4 : 8).map(function (item) {
            return h("li", { "class": "sf-ticker__item" },
              h("span", { "class": "sf-ticker__word", text: item.word }),
              h("span", { "class": "sf-ticker__who", text: P.nameOf(s, item.player) }));
          }))
        ]);
      } else {
        recentBar.hidden = true;
      }
    }

    return { node: root, update: update };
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
     lightweight `typing` event arrives, without touching any input focus
     or interrupting ring transitions. */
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
    stageSticker: stageSticker, createArena: createArena,
    sparkCard: sparkCard, roundOver: roundOver, finalScreen: finalScreen,
    paintTyping: paintTyping
  };
})(window);
