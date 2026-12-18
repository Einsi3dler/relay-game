/* SHORT FUSE — the host's screen, which is the shared screen.
 *
 * The host runs the game and never plays. They share this page on the call,
 * so the server gives it no secret a player wouldn't get: never a fuse time,
 * never a Spark card's letters, never a Ghost bet before the round ends
 * (backend/sfroom.py, docs/SHORT_FUSE.md §12, §13.2).
 *
 * Live typing arrives as lightweight `typing` events and updates only the
 * matching bomb's typing line in place via SF.paintTyping — never a full
 * redraw of the ring ten times a second.
 *
 * Player text only ever goes in through textContent. No build step. Needs
 * party-common.js and shortfuse-common.js loaded first.
 */
(function () {
  "use strict";

  var SLUG = "shortfuse";
  var P = window.Party;
  var SF = window.SF;
  var h = P.h;

  var root = document.getElementById("host");
  var socket = null;
  var live = null;
  var liveTyping = {};        // bombId -> { turn, text }

  document.getElementById("mute-slot").replaceWith(P.muteButton());

  function host(action, fields) { if (socket) socket.host(action, fields); }

  function bigButton(text, action, enabled) {
    return h("button", { "class": "bs-btn bs-btn--go", type: "button", disabled: !enabled,
                         text: text, onclick: function () { host(action); } });
  }

  function hint(text) { return h("p", { "class": "bs-missing", text: text }); }

  /* ----------------------------------------------------------- the lobby -- */

  function roundsCard(s) {
    var n = s.rounds || 3;
    var most = (s.limits && s.limits.rounds_max) || 10;
    function stepBy(delta) {
      var next = Math.max(1, Math.min(most, n + delta));
      return h("button", { "class": "bs-btn bs-btn--inline sf-rounds__step", type: "button",
                           text: (delta > 0 ? "+" : "−") + Math.abs(delta),
                           "aria-label": (delta > 0 ? "Add " : "Take away ") + Math.abs(delta),
                           disabled: next === n,
                           onclick: function () { host("rounds", { rounds: next }); } });
    }
    return h("div", { "class": "bs-card sf-rounds" },
      h("span", { "class": "bs-label", text: "Rounds tonight" }),
      h("div", { "class": "sf-rounds__row" },
        stepBy(-1),
        h("span", { "class": "sf-rounds__num", text: String(n), "aria-live": "polite" }),
        stepBy(1)),
      h("p", { "class": "bs-joincard__hint",
               text: "Everyone gets full hearts and a fresh Spark card each round. Points add up." }));
  }

  function heartsCard(s) {
    var current = s.hearts || 2;
    var low = (s.limits && s.limits.lives_min) || 2;
    var high = (s.limits && s.limits.lives_max) || 3;
    var choices = [];
    for (var n = low; n <= high; n++) {
      (function (val) {
        var on = current === val;
        choices.push(h("button", {
          "class": "sf-heartpick__btn",
          type: "button",
          "aria-pressed": on ? "true" : "false",
          text: SF.plural(val, "heart", "hearts"),
          onclick: function () { host("hearts", { hearts: val }); }
        }));
      })(n);
    }
    return h("div", { "class": "bs-card sf-heartpick" },
      h("div", { "class": "sf-heartpick__text" },
        h("span", { "class": "bs-label", text: "Hearts per round" }),
        h("p", { "class": "bs-joincard__hint",
                 text: "Lose them all and you become a Ghost and bet on the survivor." })),
      h("div", { "class": "sf-heartpick__row", role: "group", "aria-label": "Hearts per round" }, choices));
  }

  function lobby(s) {
    var joined = (s.players || []).length;
    var least = s.min_players || (s.limits && s.limits.min_players) || 2;
    var ready = !!s.can_start;
    var why = !ready ? "You need at least " + least + " players here to start."
      : "Ready. Everyone sits in a shuffled ring with " + SF.plural(s.hearts, "heart", "hearts") + " each.";
    return [
      P.title("The lobby"),
      P.joinCard(SLUG, s.code, "Share this in the group chat. Players sign in to Game Night and enter the code. Nothing to write before we start."),
      roundsCard(s),
      heartsCard(s),
      h("div", { "class": "bs-head" },
        h("span", { "class": "bs-sticker", text: SF.plural(joined, "player", "players") + " in" }),
        h("span", { "class": "sf-online", text: s.here + " online" })),
      P.roster(s, { onRemove: function (p) { host("remove", { player: p.id }); } }),
      bigButton("Start the round", "start", ready),
      hint(why)
    ];
  }

  /* ------------------------------------------------------------ the ring -- */

  function ringTrackSvg() {
    var rootSvg = SF.svg("svg", {
      "class": "sf-ring__svg",
      viewBox: "0 0 700 440",
      preserveAspectRatio: "none",
      "aria-hidden": "true",
      focusable: "false"
    });
    rootSvg.appendChild(SF.svg("ellipse", {
      "class": "sf-ring__shadow", cx: "355", cy: "225", rx: "285", ry: "165"
    }));
    rootSvg.appendChild(SF.svg("ellipse", {
      "class": "sf-ring__track", cx: "350", cy: "220", rx: "285", ry: "165"
    }));
    return rootSvg;
  }

  function playerMap(s) {
    var map = {};
    (s.players || []).forEach(function (p) { map[p.id] = p; });
    return map;
  }

  function seatChip(s, player, index, total, bomb, boom) {
    var angle = -Math.PI / 2 + (2 * Math.PI * index) / Math.max(1, total);
    var leftPct = 50 + 41 * Math.cos(angle);
    var topPct = 50 + 38 * Math.sin(angle);
    var compact = total > 16;
    var stageIdx = s.stage ? s.stage.index : 0;
    var paused = !!s.paused;
    var isHolder = !!bomb;
    var isGhost = !!player.out;
    var label = (compact && !isHolder && !boom) ? SF.initials(player.name) : player.name;

    var entry = bomb && liveTyping[bomb.id];
    var typed = (entry && entry.turn === bomb.turn) ? entry.text : "";

    return h("li", {
      "class": "sf-seat" + (isHolder ? " is-holder" : "") + (isGhost ? " is-ghost" : "") +
               (player.reconnecting ? " is-reconnecting" : "") + (boom ? " is-boom" : "") +
               (compact ? " is-compact" : ""),
      style: "left:" + leftPct.toFixed(2) + "%;top:" + topPct.toFixed(2) + "%"
    },
      h("div", { "class": "sf-seat__card" },
        h("span", { "class": "sf-seat__name", text: label }),
        isGhost
          ? h("span", { "class": "sf-seat__ghost", text: "Ghost" })
          : h("div", { "class": "sf-seat__meta" },
              SF.hearts(player.lives, s.hearts, true),
              h("span", { "class": "sf-seat__spark",
                          text: (player.spark ? player.spark[0] + "/" + player.spark[1] : "0/8") })),
        player.reconnecting && !isGhost
          ? h("span", { "class": "sf-seat__away", text: "reconnecting" }) : null),
      isHolder
        ? h("div", { "class": "sf-seat__bomb" },
            SF.bombSvg(stageIdx, { small: true, paused: paused }),
            h("span", { "class": "bs-sticker sf-letters sf-letters--sm", text: bomb.letters || "" }),
            h("span", { "class": "sf-seat__typing",
                        "data-sf-typing-bomb": String(bomb.id),
                        "data-sf-typing-turn": String(bomb.turn),
                        text: typed || "…" }))
        : null,
      boom
        ? h("div", { "class": "sf-seat__boom" },
            h("span", { "class": "sf-feed__boom", text: "BOOM!" }),
            h("span", { "class": "sf-seat__example",
                        text: boom.letters + ": " + (boom.example ? "try " + boom.example : "no words") }))
        : null);
  }

  function ringSection(s) {
    var ring = s.ring || [];
    var map = playerMap(s);
    var litBySeat = {};
    var boomBySeat = {};
    (s.bombs || []).forEach(function (b) {
      if (b.state === "lit") litBySeat[b.seat] = b;
      else if (b.state === "boom" && b.boom) boomBySeat[b.seat] = b.boom;
    });

    return h("section", { "class": "bs-card sf-ringcard", "aria-label": "The ring" },
      h("div", { "class": "sf-ring" },
        ringTrackSvg(),
        h("div", { "class": "sf-center" },
          SF.stageSticker(s.stage),
          SF.roundClock(s.clock),
          h("p", { "class": "sf-center__alive", text: s.alive + " of " + s.seated + " still in" }),
          s.final_two ? h("span", { "class": "bs-sticker sf-finaltwo", text: "FINAL TWO!" }) : null,
          SF.recentWords(s)),
        h("ul", { "class": "sf-ring__seats" }, ring.map(function (pid, idx) {
          var player = map[pid] || { id: pid, name: P.nameOf(s, pid), lives: 0, out: true };
          return seatChip(s, player, idx, ring.length, litBySeat[idx], boomBySeat[idx]);
        }))));
  }

  /* ------------------------------------------------------------ playing -- */

  function playingStage(s) {
    var paused = !!s.paused;
    var byHost = s.paused === "host";
    var stageIdx = s.stage ? s.stage.index : 0;
    var litBombs = (s.bombs || []).filter(function (b) { return b.state === "lit"; });

    var nodes = [
      h("div", { "class": "bs-head" },
        h("span", { "class": "bs-sticker", text: "Round " + s.round + " of " + s.rounds }),
        SF.stageSticker(s.stage),
        paused ? h("span", { "class": "bs-sticker sf-pausedtag", text: "PAUSED" }) : null)
    ];

    if (stageIdx === 2 && !paused) {
      nodes.push(h("div", { "class": "bs-burst sf-burst sf-burst--mini", "aria-hidden": "true" },
        h("span", { text: "SHORT FUSE!" })));
    }

    if (paused) {
      nodes.push(h("div", { "class": "bs-card sf-banner sf-banner--paused" },
        h("span", { "class": "sf-banner__tag", text: "PAUSED" }),
        h("span", { "class": "sf-banner__text",
                    text: s.paused === "away"
                      ? "Every living player is reconnecting. The round resumes as soon as someone is back."
                      : "Every fuse and the stage clock are frozen." })));
    }

    nodes.push(ringSection(s));

    // Host controls: Pause / Resume and New letters per lit bomb.
    var tools = [
      h("button", {
        "class": "bs-btn " + (byHost ? "bs-btn--go" : "bs-btn--ghost"),
        type: "button",
        text: byHost ? "Resume" : "Pause",
        onclick: function () { host(byHost ? "resume" : "pause"); }
      })
    ];
    if (litBombs.length) {
      tools.push(h("div", { "class": "sf-newletters" }, litBombs.map(function (b) {
        return h("button", {
          "class": "bs-btn bs-btn--inline sf-newletters__btn",
          type: "button",
          text: "New letters (" + P.nameOf(s, b.holder) + ": " + b.letters + ")",
          onclick: function () { host("letters", { bomb: b.id }); }
        });
      })));
    }
    nodes.push(h("div", { "class": "sf-hostbar" }, tools));
    nodes.push(P.roster(s, {
      onGone: function (p) { host("drop", { player: p.id }); },
      tag: function (p) { return p.out ? "Ghost" : p.holding ? "holding" : ""; }
    }));
    return nodes;
  }

  /* -------------------------------------------------------------- render -- */

  function screen(s) {
    if (s.phase === "lobby") return lobby(s);
    if (s.phase === "playing" || s.phase === "paused") return playingStage(s);
    if (s.phase === "over") return SF.roundOver(s, true, function () { host("next"); });
    return SF.finalScreen(s, true);
  }

  function render() {
    var s = live;
    if (!s) return;
    var undoSecs = (s.limits && s.limits.undo_seconds) || 10;
    P.mount(root, [P.undoBar(s, host)].concat(screen(s), [
      P.hostFoot(s, host, { undoSeconds: undoSecs })
    ]));
  }

  function cue(before, after) {
    if (!before) return;
    if (before.phase !== after.phase) {
      if (after.phase === "playing" && before.phase === "lobby") P.play("turn");
      else if (after.phase === "over" || after.phase === "final") P.play("fanfare");
      return;
    }
    if (after.phase !== "playing") return;
    var newBoom = (after.bombs || []).some(function (b) {
      if (b.state !== "boom") return false;
      var old = (before.bombs || []).filter(function (ob) { return ob.id === b.id; })[0];
      return !old || old.state !== "boom";
    });
    if (newBoom) P.play("stamp");
    else if ((after.recent || []).length && (!before.recent || !before.recent.length ||
             after.recent[0].word !== before.recent[0].word)) {
      P.play("pop");
    }
  }

  socket = P.connect(SLUG, "as=host", {
    onState: function (state) {
      var moved = !live || live.phase !== state.phase || live.round !== state.round;
      (state.bombs || []).forEach(function (b) {
        var prev = liveTyping[b.id];
        if (prev && prev.turn !== b.turn) delete liveTyping[b.id];
      });
      cue(live, state);
      live = state;
      render();
      if (moved) window.scrollTo(0, 0);
    },
    onEvent: function (msg) {
      if (msg.type !== "typing") return;
      liveTyping[msg.bomb] = { turn: msg.turn, text: msg.text || "" };
      SF.paintTyping(msg);
    },
    onError: P.toast,
    onClosed: function (code) {
      P.toast(code === P.CLOSE.SUPERSEDED ? "The host screen opened in another tab."
                                         : "Sign in with the host key again.");
    }
  });
})();
