/* SHORT FUSE — the host's screen, which is the shared screen.
 *
 * Uses the same persistent circular bomb arena (`SF.createArena`) as the
 * phone, kept mounted across snapshots during `playing`/`paused` so the
 * center bomb arrow and orbiting bombs smoothly rotate and glide clockwise
 * around the circle whenever a word is defused.
 *
 * Live typing arrives as lightweight `typing` events and updates only the
 * matching holder's typing pill in place via SF.paintTyping.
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
  var mode = null;            // "play" when persistent playView is mounted in #host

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

  /* -------------------------------------------- persistent playing shell -- */

  var play = (function () {
    var undoSlot = h("div");
    var headSlot = h("div");
    var bannerSlot = h("div");
    var arena = SF.createArena({ compact: false });
    var toolsSlot = h("div");
    var rosterSlot = h("div");
    var footSlot = h("div");
    var wrap = h("div", { "class": "sf-hostplay" },
      undoSlot, headSlot, bannerSlot, arena.node, toolsSlot, rosterSlot, footSlot);
    return {
      wrap: wrap, undoSlot: undoSlot, headSlot: headSlot, bannerSlot: bannerSlot,
      arena: arena, toolsSlot: toolsSlot, rosterSlot: rosterSlot, footSlot: footSlot
    };
  })();

  function paintPlaying(s) {
    var paused = !!s.paused;
    var byHost = s.paused === "host";
    var stageIdx = s.stage ? s.stage.index : 0;
    var litBombs = (s.bombs || []).filter(function (b) { return b.state === "lit"; });
    var undoSecs = (s.limits && s.limits.undo_seconds) || 10;

    P.mount(play.undoSlot, [P.undoBar(s, host)]);
    P.mount(play.headSlot, [
      h("div", { "class": "bs-head sf-hosthead" },
        h("span", { "class": "bs-sticker", text: "Round " + s.round + " of " + s.rounds }),
        SF.stageSticker(s.stage),
        SF.roundClock(s.clock),
        paused ? h("span", { "class": "bs-sticker sf-pausedtag", text: "PAUSED" }) : null)
    ]);

    var banners = [];
    if (stageIdx === 2 && !paused) {
      banners.push(h("div", { "class": "bs-burst sf-burst sf-burst--mini", "aria-hidden": "true" },
        h("span", { text: "SHORT FUSE!" })));
    }
    if (paused) {
      banners.push(h("div", { "class": "bs-card sf-banner sf-banner--paused" },
        h("span", { "class": "sf-banner__tag", text: "PAUSED" }),
        h("span", { "class": "sf-banner__text",
                    text: s.paused === "away"
                      ? "Every living player is reconnecting. The round resumes as soon as someone is back."
                      : "Every fuse and the stage clock are frozen." })));
    }
    P.mount(play.bannerSlot, banners);

    // Update the circular arena IN PLACE so arrow/bombs rotate smoothly!
    play.arena.update(s, liveTyping);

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
    P.mount(play.toolsSlot, [h("div", { "class": "sf-hostbar" }, tools)]);
    P.mount(play.rosterSlot, [P.roster(s, {
      onGone: function (p) { host("drop", { player: p.id }); },
      tag: function (p) { return p.out ? "Ghost" : p.holding ? "holding" : ""; }
    })]);
    P.mount(play.footSlot, [P.hostFoot(s, host, { undoSeconds: undoSecs })]);
  }

  /* -------------------------------------------------------------- render -- */

  function render() {
    var s = live;
    if (!s) return;
    if (s.phase === "playing" || s.phase === "paused") {
      if (mode !== "play") {
        mode = "play";
        P.mount(root, [play.wrap]);
      }
      paintPlaying(s);
      return;
    }
    mode = s.phase;
    var undoSecs = (s.limits && s.limits.undo_seconds) || 10;
    var body = s.phase === "lobby" ? lobby(s)
      : s.phase === "over" ? SF.roundOver(s, true, function () { host("next"); })
      : SF.finalScreen(s, true);
    P.mount(root, [P.undoBar(s, host)].concat(body, [
      P.hostFoot(s, host, { undoSeconds: undoSecs })
    ]));
  }

  function cue(before, after) {
    if (!before) return;
    if (before.phase !== after.phase) {
      if (after.phase === "playing" && before.phase === "lobby") P.play("turn");
      else if (after.phase === "over" || after.phase === "final") {
        var finalBoom = after.phase === "over" && after.result &&
                        after.result.booms && after.result.booms.length > 0;
        if (finalBoom) {
          SF.sound.playBoom();
          setTimeout(function () { P.play("fanfare"); }, 650);
        } else {
          P.play("fanfare");
        }
      }
      return;
    }
    if (after.phase !== "playing") return;
    var newBoom = (after.bombs || []).some(function (b) {
      if (b.state !== "boom") return false;
      var old = (before.bombs || []).filter(function (ob) { return ob.id === b.id; })[0];
      return !old || old.state !== "boom";
    });
    if (newBoom) SF.sound.playBoom();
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
      SF.sound.sync(live, { isHost: true });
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
      SF.sound.stop();
      P.toast(code === P.CLOSE.SUPERSEDED ? "The host screen opened in another tab."
                                         : "Sign in with the host key again.");
    }
  });
})();
