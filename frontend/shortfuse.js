/* SHORT FUSE — the player's phone, from the join code to the final score.
 *
 * The circular bomb arena sits right at the top (with you at 6 o'clock, right
 * above your typing bar) and stays mounted in place so the bomb and its
 * rotating arrow glide smoothly clockwise toward you. The word field stays on
 * screen and focused all round so iOS/Android never drop the keyboard
 * (docs/SHORT_FUSE.md §13.1).
 *
 * Live typing events (`type: "typing"`) update only the matching holder's
 * typing pill on the ring via SF.paintTyping — never rebuilding the arena or
 * touching input focus.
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
    playHearts: document.getElementById("play-hearts"),
    playAlert: document.getElementById("play-alert"),
    playArena: document.getElementById("play-arena"),
    playFlash: document.getElementById("play-flash"),
    playAction: document.getElementById("play-action"),
    playPrompt: document.getElementById("play-prompt"),
    wordForm: document.getElementById("word-form"),
    wordField: document.getElementById("word-field"),
    wordGo: document.getElementById("word-go"),
    wordError: document.getElementById("word-error"),
    playBet: document.getElementById("play-bet"),
    playSpark: document.getElementById("play-spark"),
    game: document.getElementById("stage-game")
  };

  document.getElementById("mute-slot").replaceWith(P.muteButton());

  // Persistent circular bomb arena, mounted once inside #play-arena.
  var arena = SF.createArena({ compact: true });
  el.playArena.appendChild(arena.node);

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
    P.mount(el.playFlash, node ? [node] : []);
    if (node && ms) {
      flashTimer = setTimeout(function () { P.mount(el.playFlash, []); }, ms);
    }
  }

  function shakeForm() {
    el.wordForm.classList.remove("sf-word--shake");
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
    if (wait === 0) emitTypingNow();
    else if (!typeTimer) typeTimer = setTimeout(emitTypingNow, wait);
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
    P.mount(el.playHearts, inPlay ? [SF.hearts(mine.lives, s.hearts, false)] : []);

    var alerts = [];
    if (paused) {
      alerts.push(h("div", { "class": "bs-card sf-banner sf-banner--paused" },
        h("span", { "class": "sf-banner__tag", text: "PAUSED" }),
        h("span", { "class": "sf-banner__text",
                    text: s.paused === "away" ? "Waiting for players to reconnect."
                                              : "The host paused the round. All fuses are frozen." })));
    } else if (stageIdx === 2) {
      alerts.push(h("div", { "class": "sf-banner sf-banner--short" },
        h("span", { "class": "bs-sticker sf-stage sf-stage--2", text: "SHORT FUSE!" })));
    }
    P.mount(el.playAlert, alerts);

    // Update the circular bomb arena in place!
    arena.update(s, liveTyping);

    // Action bar right below the circle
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
          h("div", { "class": "sf-turnbar" },
            h("span", { "class": "bs-sticker sf-turnbar__tag", text: "YOUR TURN!" }),
            h("span", { "class": "bs-sticker sf-letters sf-turnbar__letters", text: mine.letters || "" }))
        ]);
      } else {
        lastTurn = null;
        if (el.wordField.value) el.wordField.value = "";
        el.wordField.placeholder = "Wait for a bomb";
        el.wordGo.disabled = true;
        if (nextUp) {
          P.mount(el.playPrompt, [
            h("div", { "class": "sf-next" },
              h("span", { "class": "bs-sticker sf-next__tag", text: "NEXT!" }),
              h("p", { "class": "sf-next__line", text: "1 seat away — keep the keyboard ready." }))
          ]);
        } else {
          var awayText = mine.nearest
            ? "Nearest bomb: " + SF.plural(mine.nearest, "seat", "seats") + " away."
            : "Wait for a bomb.";
          P.mount(el.playPrompt, [h("p", { "class": "sf-waitline", text: awayText })]);
        }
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
                     ? "You're out for this round. Watch the ring live and bet on the survivor."
                     : "You're sitting this round out. You'll be in the next one." }))
      ]);
    }

    P.mount(el.playBet, [betCard(s)]);
    P.mount(el.playSpark, inPlay ? [SF.sparkCard(mine.spark)] : []);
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

  function cue(before, after) {
    if (!before || after.phase === "lobby") return;
    if (after.phase === "over" || after.phase === "final") {
      if (before.phase !== after.phase) {
        var finalBoom = after.phase === "over" && after.result &&
                        after.result.booms && after.result.booms.length > 0;
        if (finalBoom) {
          SF.sound.playBoom();
          var myBoom = (after.me && after.me.booms > ((before.me && before.me.booms) || 0));
          if (myBoom) P.buzz([160, 50, 200]);
          setTimeout(function () { P.play("fanfare"); }, 650);
        } else {
          P.play("fanfare");
        }
        if (after.phase === "final" && (after.winners || []).indexOf(after.you) !== -1) {
          P.buzz([80, 40, 80, 40, 80]);
        }
      }
      return;
    }
    if (after.phase !== "playing" && after.phase !== "paused") return;
    var bm = before.me || {};
    var am = after.me || {};

    var anyNewBoom = (after.bombs || []).some(function (b) {
      if (b.state !== "boom") return false;
      var old = (before.bombs || []).filter(function (ob) { return ob.id === b.id; })[0];
      return !old || old.state !== "boom";
    });
    if (anyNewBoom || am.booms > (bm.booms || 0)) {
      SF.sound.playBoom();
    }

    if (am.booms > (bm.booms || 0) && am.last_boom) {
      P.buzz([160, 50, 200]);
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
        (state.bombs || []).forEach(function (b) {
          var prev = liveTyping[b.id];
          if (prev && prev.turn !== b.turn) delete liveTyping[b.id];
        });
        cue(live, state);
        live = state;
        SF.sound.sync(live, { isHost: false });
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
        SF.sound.stop();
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
