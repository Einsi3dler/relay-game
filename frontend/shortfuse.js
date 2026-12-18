/* SHORT FUSE — the player's phone, from the join code to the final score.
 *
 * The word field stays on screen and focused for the whole round (iOS opens
 * the keyboard only on a tap, docs/SHORT_FUSE.md §13.1), so #stage-play is
 * updated in place and never torn down while playing. While not holding a
 * bomb, typing goes nowhere and the field says "Wait for a bomb".
 *
 * Live typing events (`type: "typing"`) update only the matching bomb's
 * typing line in the feed, never the input or the whole stage.
 *
 * No build step. Needs party-common.js and shortfuse-common.js loaded first.
 */
(function () {
  "use strict";

  var P = window.Party;
  var SF = window.SF;
  var h = P.h;
  var SLUG = "shortfuse";

  var me = null;               // from /api/shortfuse/me
  var live = null;             // latest state snapshot
  var socket = null;
  var stage = null;
  var liveTyping = {};         // bombId -> { turn, text }
  var pickedBet = null;        // Ghost's selected survivor before Lock it in
  var lastTurn = null;         // bomb turn the field was last cleared for
  var flashNode = null;        // current DEFUSED! or BOOM! banner
  var flashTimer = null;
  var typeTimer = null;
  var lastTypeAt = 0;

  var el = {
    chip: document.getElementById("me-chip"),
    signinGo: document.getElementById("signin-go"),
    signupGo: document.getElementById("signup-go"),
    joinForm: document.getElementById("join-form"),
    joinSub: document.getElementById("join-sub"),
    hereSticker: document.getElementById("here-sticker"),
    lobbyMeta: document.getElementById("lobby-meta"),
    playStage: document.getElementById("stage-play"),
    playRound: document.getElementById("play-round"),
    playStageSlot: document.getElementById("play-stage"),
    playClock: document.getElementById("play-clock"),
    playHearts: document.getElementById("play-hearts"),
    playAlert: document.getElementById("play-alert"),
    playFlash: document.getElementById("play-flash"),
    playAction: document.getElementById("play-action"),
    playPrompt: document.getElementById("play-prompt"),
    wordForm: document.getElementById("word-form"),
    wordField: document.getElementById("word-field"),
    wordGo: document.getElementById("word-go"),
    wordError: document.getElementById("word-error"),
    playBet: document.getElementById("play-bet"),
    playSpark: document.getElementById("play-spark"),
    playFeed: document.getElementById("play-feed"),
    game: document.getElementById("stage-game")
  };

  document.getElementById("mute-slot").replaceWith(P.muteButton());

  /* ------------------------------------------------------------- helpers -- */

  function show(name) {
    stage = name;
    ["loading", "signin", "join", "late", "lobby", "play", "game"].forEach(function (s) {
      document.getElementById("stage-" + s).hidden = s !== name;
    });
    if (name !== "play") document.body.classList.remove("sf-holding");
  }

  function send(payload) {
    if (socket) socket.send(payload);
  }

  function setChip() {
    el.chip.hidden = !(me && me.name);
    if (me && me.name) el.chip.textContent = "Hi, " + me.name;
  }

  function isHolding(s) {
    return !!(s && s.phase === "playing" && s.me && s.me.holding != null);
  }

  function showFlash(node, ms) {
    clearTimeout(flashTimer);
    flashNode = node;
    P.mount(el.playFlash, node ? [node] : []);
    if (node && ms) {
      flashTimer = setTimeout(function () {
        flashNode = null;
        P.mount(el.playFlash, []);
      }, ms);
    }
  }

  function shakeForm() {
    el.wordForm.classList.remove("sf-word--shake");
    // Re-add on next tick so repeated refusals re-trigger the shake.
    setTimeout(function () { el.wordForm.classList.add("sf-word--shake"); }, 10);
  }

  /* ------------------------------------------------------- sign in + join -- */

  P.signinLinks(el.signinGo, el.signupGo);

  var joinForm = P.joinForm(SLUG, el.joinForm, function (data) {
    me = data;
    startLive();
  });

  function showJoin(note) {
    if (note) el.joinSub.textContent = note;
    show("join");
    joinForm.reset();
  }

  /* --------------------------------------------------------- word input -- */

  function emitTypingNow() {
    clearTimeout(typeTimer);
    typeTimer = null;
    if (!isHolding(live)) return;
    lastTypeAt = Date.now();
    send({ type: "typing", text: el.wordField.value });
  }

  function scheduleTyping() {
    var hz = (live && live.limits && live.limits.typing_hz) || 10;
    var gap = Math.ceil(1000 / hz);
    var wait = Math.max(0, lastTypeAt + gap - Date.now());
    if (wait === 0) {
      emitTypingNow();
    } else if (!typeTimer) {
      typeTimer = setTimeout(emitTypingNow, wait);
    }
  }

  el.wordField.addEventListener("input", function () {
    el.wordError.textContent = "";
    el.wordForm.classList.remove("sf-word--shake");
    if (!isHolding(live)) {
      el.wordField.value = "";
      return;
    }
    scheduleTyping();
  });

  el.wordForm.addEventListener("submit", function (event) {
    event.preventDefault();
    if (!isHolding(live)) {
      el.wordField.value = "";
      return;
    }
    var word = el.wordField.value.trim();
    if (!word) return;
    clearTimeout(typeTimer);
    typeTimer = null;
    send({ type: "word", text: word });
    // Keep focus on the field so iOS/Android never drop the keyboard.
    el.wordField.focus();
  });

  /* ---------------------------------------------------------- the lobby -- */

  function paintLobby() {
    var n = live ? (live.players || []).length : 0;
    el.hereSticker.textContent = SF.plural(n, "player", "players") + " in";
    if (live) {
      el.lobbyMeta.hidden = false;
      el.lobbyMeta.textContent = SF.plural(live.rounds, "round", "rounds") + " · " +
                                 SF.plural(live.hearts, "heart", "hearts");
    } else {
      el.lobbyMeta.hidden = true;
    }
  }

  /* -------------------------------------------------------- Ghost's bet -- */

  function betCard(s) {
    var mine = s.me || {};
    if (mine.status !== "ghost") return null;
    if (mine.bet) {
      return h("div", { "class": "bs-card sf-betcard" },
        h("span", { "class": "bs-label", text: "Your Ghost bet" }),
        h("p", { "class": "sf-betcard__picked",
                 text: "You bet on " + P.nameOf(s, mine.bet) + " to win the round." }));
    }
    if (!mine.can_bet) return null;
    var alive = (s.players || []).filter(function (p) { return p.in_round && !p.out; });
    if (pickedBet && !alive.some(function (p) { return p.id === pickedBet; })) pickedBet = null;
    var pts = (s.limits && s.limits.bet_points) || 3;
    return h("div", { "class": "bs-card sf-betcard" },
      h("span", { "class": "bs-label", text: "Bet on the survivor" }),
      h("p", { "class": "sf-betcard__hint",
               text: "Pick who wins this round for +" + pts + " points. Final once locked in." }),
      h("ul", { "class": "sf-betcard__list" }, alive.map(function (p) {
        var on = pickedBet === p.id;
        return h("li", null, h("button", {
          "class": "sf-betpick" + (on ? " is-picked" : ""),
          type: "button",
          "aria-pressed": on ? "true" : "false",
          text: p.name,
          onclick: function () { pickedBet = p.id; paintPlay(live); }
        }));
      })),
      h("button", {
        "class": "bs-btn bs-btn--go",
        type: "button",
        text: "Lock it in",
        disabled: !pickedBet || s.phase !== "playing",
        onclick: function () {
          if (!pickedBet) return;
          send({ type: "bet", player: pickedBet });
        }
      }));
  }

  /* ------------------------------------------------------------ playing -- */

  function paintPlay(s) {
    var mine = s.me || {};
    var stageIdx = s.stage ? s.stage.index : 0;
    var holding = mine.holding != null;
    var paused = !!s.paused;
    var inPlay = mine.status === "in";
    var nextUp = inPlay && !holding && mine.nearest === 1;

    document.body.classList.toggle("sf-holding", holding && !paused);
    el.playStage.classList.toggle("is-holding", holding && !paused);
    el.playStage.classList.toggle("is-next", nextUp && !paused);
    el.playAction.classList.toggle("is-holding", holding && !paused);
    el.playAction.classList.toggle("is-next", nextUp && !paused);

    el.playRound.textContent = "Round " + s.round + " of " + s.rounds;
    P.mount(el.playStageSlot, [SF.stageSticker(s.stage)]);
    P.mount(el.playClock, [SF.roundClock(s.clock)]);
    P.mount(el.playHearts, inPlay ? [SF.hearts(mine.lives, s.hearts, false)] : []);

    // Top alert: paused, SHORT FUSE!, or FINAL TWO!
    var alerts = [];
    if (paused) {
      alerts.push(h("div", { "class": "bs-card sf-banner sf-banner--paused" },
        h("span", { "class": "sf-banner__tag", text: "PAUSED" }),
        h("span", { "class": "sf-banner__text",
                    text: s.paused === "away" ? "Waiting for players to reconnect." : "The host paused the round. All fuses are frozen." })));
    } else if (stageIdx === 2) {
      alerts.push(h("div", { "class": "sf-banner sf-banner--short" },
        h("span", { "class": "bs-sticker sf-stage sf-stage--2", text: "SHORT FUSE!" }),
        s.final_two ? h("span", { "class": "bs-sticker sf-finaltwo", text: "FINAL TWO" }) : null));
    } else if (s.final_two) {
      alerts.push(h("div", { "class": "sf-banner" },
        h("span", { "class": "bs-sticker sf-finaltwo", text: "FINAL TWO" })));
    }
    P.mount(el.playAlert, alerts);

    // Action card prompt area + persistent word form
    el.wordField.maxLength = (s.limits && s.limits.word_max) || 30;
    if (inPlay) {
      el.wordForm.hidden = false;
      if (holding) {
        var turnKey = mine.holding + ":" + mine.turn;
        if (lastTurn !== turnKey) {
          lastTurn = turnKey;
          el.wordField.value = "";
          el.wordError.textContent = "";
          el.wordForm.classList.remove("sf-word--shake");
        }
        el.wordField.placeholder = paused ? "Paused" : "Type a word with " + mine.letters;
        el.wordGo.disabled = paused;
        P.mount(el.playPrompt, [
          h("div", { "class": "sf-hold" },
            SF.bombSvg(stageIdx, { paused: paused }),
            h("div", { "class": "sf-hold__letters" },
              h("span", { "class": "bs-label", text: "Your letters" }),
              h("span", { "class": "bs-sticker sf-letters sf-letters--giant", text: mine.letters || "" })))
        ]);
      } else {
        lastTurn = null;
        if (el.wordField.value) el.wordField.value = "";
        el.wordField.placeholder = "Wait for a bomb";
        el.wordGo.disabled = true;
        var waitNodes = [];
        if (nextUp) {
          waitNodes.push(h("div", { "class": "sf-next" },
            h("span", { "class": "bs-sticker sf-next__tag", text: "NEXT!" }),
            h("p", { "class": "sf-next__line", text: "A bomb is 1 seat away — keep the keyboard ready." })));
        } else {
          var awayText = mine.nearest
            ? "Nearest bomb: " + SF.plural(mine.nearest, "seat", "seats") + " away."
            : "Wait for a bomb.";
          waitNodes.push(h("p", { "class": "sf-waitline", text: awayText }));
        }
        P.mount(el.playPrompt, waitNodes);
      }
    } else {
      lastTurn = null;
      el.wordForm.hidden = true;
      P.mount(el.playPrompt, [
        h("div", { "class": "sf-ghosthead" },
          h("span", { "class": "bs-sticker sf-ghosthead__tag",
                      text: mine.status === "ghost" ? "GHOST" : "WATCHING" }),
          h("p", { "class": "sf-ghosthead__line",
                   text: mine.status === "ghost"
                     ? "You're out for this round. Watch live and bet on the survivor."
                     : "You're sitting this round out. You'll be in the next one." }))
      ]);
    }

    P.mount(el.playBet, [betCard(s)]);
    P.mount(el.playSpark, inPlay ? [SF.sparkCard(mine.spark)] : []);
    P.mount(el.playFeed, [SF.bombFeed(s, liveTyping)]);
  }

  /* -------------------------------------------------------------- render -- */

  function render() {
    if (me && live && live.phase === "lobby" && !live.you) {
      me = null;
      showJoin("The host took you out of the lobby. Join again with the code if that was a mistake.");
      return;
    }
    if (!me) return;
    setChip();
    if (!live) {
      if (me.locked) show("loading"); else { show("lobby"); paintLobby(); }
      return;
    }
    if (live.phase === "lobby") {
      pickedBet = null;
      liveTyping = {};
      lastTurn = null;
      showFlash(null);
      show("lobby");
      paintLobby();
      return;
    }
    if (!live.you) { show("late"); return; }
    if (live.phase === "playing" || live.phase === "paused") {
      var arriving = stage !== "play";
      show("play");
      paintPlay(live);
      if (arriving) window.scrollTo(0, 0);
      return;
    }
    showFlash(null);
    pickedBet = null;
    show("game");
    var nodes = live.phase === "over" ? SF.roundOver(live, false) : SF.finalScreen(live, false);
    P.mount(el.game, nodes);
  }

  /* Sound, vibration and brief DEFUSED! / BOOM! flashes on state transitions. */
  function cue(before, after) {
    if (!before || after.phase === "lobby") return;
    if (after.phase === "over" || after.phase === "final") {
      if (before.phase !== after.phase) {
        P.play("fanfare");
        if (after.phase === "final" && (after.winners || []).indexOf(after.you) !== -1) {
          P.buzz([80, 40, 80, 40, 80]);
        }
      }
      return;
    }
    if (after.phase !== "playing" && after.phase !== "paused") return;
    var bm = before.me || {};
    var am = after.me || {};

    if (am.booms > (bm.booms || 0) && am.last_boom) {
      P.play("stamp");
      P.buzz([120, 40, 120]);
      var b = am.last_boom;
      showFlash(h("div", { "class": "bs-card sf-flash sf-flash--boom" },
        h("div", { "class": "bs-burst sf-burst sf-burst--mini", "aria-hidden": "true" },
          h("span", { text: "BOOM!" })),
        h("p", { "class": "sf-flash__line",
                 text: b.letters + ": " + (b.example ? "you could have played " + b.example + "." : "no words left.") }),
        b.out ? h("p", { "class": "sf-flash__sub", text: "You're out — you're a Ghost now." }) : null), 4200);
      return;
    }
    if (am.defused > (bm.defused || 0)) {
      P.play("right");
      showFlash(h("div", { "class": "bs-card sf-flash sf-flash--defused" },
        h("span", { "class": "bs-sticker sf-flash__tag", text: "DEFUSED!" }),
        h("span", { "class": "sf-flash__word", text: am.last_word || "" })), 2000);
    }
    if (am.holding != null && (bm.holding !== am.holding || bm.turn !== am.turn)) {
      P.play("turn");
      P.buzz([60, 40, 60]);
    } else if (am.nearest === 1 && bm.nearest !== 1 && am.holding == null) {
      P.play("pop");
      P.buzz([50]);
    }
    if (after.stage && before.stage && after.stage.index > before.stage.index) {
      P.play("stamp");
    }
  }

  function startLive() {
    render();
    socket = P.connect(SLUG, "", {
      onState: function (state) {
        var moved = !live || live.phase !== state.phase || live.round !== state.round;
        // Clear stale typing entries for bombs whose turn moved on.
        (state.bombs || []).forEach(function (b) {
          var prev = liveTyping[b.id];
          if (prev && prev.turn !== b.turn) delete liveTyping[b.id];
        });
        cue(live, state);
        live = state;
        render();
        if (moved && stage === "game") window.scrollTo(0, 0);
      },
      onEvent: function (msg) {
        if (msg.type !== "typing") return;
        liveTyping[msg.bomb] = { turn: msg.turn, text: msg.text || "" };
        SF.paintTyping(msg);
      },
      onError: function (text) {
        if (stage === "play") {
          el.wordError.textContent = text;
          shakeForm();
          P.play("wrong");
          P.buzz([40, 30, 40]);
          el.wordField.focus();
          return;
        }
        P.toast(text);
      },
      onClosed: function (code) {
        if (code === P.CLOSE.KICKED) {
          socket = null;
          me = null;
          live = null;
          liveTyping = {};
          pickedBet = null;
          lastTurn = null;
          showJoin("You're not in the lobby any more. If that was a mistake, join again with the code.");
          return;
        }
        P.toast(code === P.CLOSE.SUPERSEDED ? "Your seat opened in another tab."
                                            : "Sign in again to rejoin.");
      }
    });
  }

  /* ---------------------------------------------------------------- boot -- */

  P.findSeat(SLUG, {
    seated: function (data) { me = data; startLive(); },
    signedOut: function () { show("signin"); },
    join: function () { showJoin(); },
    late: function () { show("late"); }
  });
})();
