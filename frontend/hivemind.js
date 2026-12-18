/* HIVE MIND — the player's phone, from the join code to the final score.
 *
 * The seat lives on the player's Game Night account, exactly as in
 * Bullshit Quiz: sign in, open /hivemind with the host's code (the shared
 * link fills it in), Join, and from then on plain /hivemind finds the seat
 * from any device (Party.findSeat).
 *
 * In the lobby a player may write up to two prompts of their own. During
 * the game the snapshot says which phase the room is in and this page draws
 * it (docs/HIVE_MIND.md §10.1). It decides nothing: every answer goes to the
 * server, which refuses what the rules do not allow, and the page only ever
 * knows the player's own answer until the reveal.
 *
 * The answer saves as it is typed: after a short pause, on Enter and on
 * leaving the field. There is no submit; whatever the server holds when the
 * clock runs out counts. The answer form and the prompt fields are built
 * once and updated in place, because other people's saves arrive every few
 * seconds and a redraw would close the keyboard mid-word.
 *
 * No build step. Needs party-common.js and hivemind-common.js loaded first.
 */
(function () {
  "use strict";

  var P = window.Party;
  var Hive = window.Hive;
  var h = P.h;
  var SLUG = "hivemind";
  var SAVE_PAUSE_MS = 700;     // autosave once typing stops for this long

  var me = null;               // from /api/hivemind/me
  var live = null;             // the latest snapshot
  var socket = null;
  var stage = null;

  var el = {
    chip: document.getElementById("me-chip"),
    signinGo: document.getElementById("signin-go"),
    signupGo: document.getElementById("signup-go"),
    joinForm: document.getElementById("join-form"),
    joinSub: document.getElementById("join-sub"),
    hereSticker: document.getElementById("here-sticker"),
    slots: document.getElementById("prompt-slots"),
    answerRound: document.getElementById("answer-round"),
    answerFinal: document.getElementById("answer-final"),
    answerPromptLabel: document.getElementById("answer-prompt-label"),
    answerPrompt: document.getElementById("answer-prompt"),
    answerClock: document.getElementById("answer-clock"),
    answerField: document.getElementById("answer-field"),
    answerSaved: document.getElementById("answer-saved"),
    answerError: document.getElementById("answer-error"),
    answerDone: document.getElementById("answer-done"),
    answerMeter: document.getElementById("answer-meter"),
    game: document.getElementById("stage-game")
  };

  document.getElementById("mute-slot").replaceWith(P.muteButton());

  /* ------------------------------------------------------------- helpers -- */

  function show(name) {
    stage = name;
    ["loading", "signin", "join", "late", "lobby", "answer", "game"].forEach(function (s) {
      document.getElementById("stage-" + s).hidden = s !== name;
    });
  }

  /* As the server keeps typed text (hmrules.tidy, near enough to compare). */
  function tidy(text) {
    return String(text || "").replace(/\s+/g, " ").trim();
  }

  function send(payload) {
    if (socket) socket.send(payload);
  }

  function setChip() {
    el.chip.hidden = !(me && me.name);
    if (me && me.name) el.chip.textContent = "Hi, " + me.name;
  }

  function plural(n, one, many) {
    return n + " " + (n === 1 ? one : many);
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

  /* --------------------------------------------------------- the lobby -- */

  // One entry per prompt slot: its field, buttons, and the text the server
  // holds for it (null: not written).
  var slots = [];

  function promptMax() {
    return live && live.limits ? live.limits.prompt : 100;
  }

  function makeSlot(index) {
    var slot = { index: index, saved: null, edited: false };
    slot.field = h("textarea", { "class": "bs-field hm-promptfield", rows: "2",
                                 maxlength: String(promptMax()), placeholder: "Name something…",
                                 "aria-label": "Prompt " + (index + 1) });
    slot.status = h("span", { "class": "hm-slot__status", "aria-live": "polite" });
    slot.error = h("p", { "class": "bs-error", "aria-live": "polite" });
    slot.save = h("button", { "class": "bs-btn bs-btn--inline bs-btn--go", type: "button",
                              text: "Save it", onclick: function () { saveSlot(slot); } });
    slot.back = h("button", { "class": "bs-btn bs-btn--inline", type: "button",
                              text: "Take it back", onclick: function () { withdrawSlot(slot); } });
    slot.field.addEventListener("input", function () {
      slot.field.value = slot.field.value.replace(/[\r\n]+/g, " ");
      slot.error.textContent = "";
      paintSlot(slot);
    });
    slot.field.addEventListener("keydown", function (event) {
      if (event.key !== "Enter") return;
      event.preventDefault();
      saveSlot(slot);
    });
    slot.node = h("div", { "class": "hm-slot" },
      h("span", { "class": "hm-slot__label", text: "Prompt " + (index + 1) }),
      slot.field, slot.error,
      h("div", { "class": "hm-slot__row" }, slot.status, slot.back, slot.save));
    return slot;
  }

  function paintSlot(slot) {
    var typed = tidy(slot.field.value);
    slot.save.disabled = !typed || typed === (slot.saved || "");
    slot.back.hidden = slot.saved === null;
    slot.status.textContent = slot.saved === null ? "Not written"
      : typed !== slot.saved ? "Not saved yet"
      : slot.edited ? "Saved. The host tidied it." : "Saved";
  }

  /* Take the server's version of each prompt (the host may have tidied
     one), without overwriting anything typed and not yet saved. */
  function syncSlots(mine) {
    if (!mine) return;
    if (!slots.length) {
      for (var i = 0; i < mine.length; i++) slots.push(makeSlot(i));
      P.mount(el.slots, slots.map(function (s) { return s.node; }));
    }
    mine.forEach(function (entry) {
      var slot = slots[entry.slot];
      if (!slot) return;
      var text = entry.written ? entry.payload.text : null;
      var untouched = tidy(slot.field.value) === (slot.saved || "");
      slot.saved = text;
      slot.edited = !!entry.edited;
      if (untouched && document.activeElement !== slot.field) slot.field.value = text || "";
      paintSlot(slot);
    });
  }

  function postSlot(slot, payload) {
    slot.save.disabled = true;
    slot.error.textContent = "";
    P.api("POST", "/api/" + SLUG + "/prompt", { slot: slot.index, payload: payload })
      .then(function (data) {
        me = data;
        // Show the prompt as the server keeps it (tidied), or empty once
        // taken back; the sync below then has nothing unsaved to protect.
        var entry = (me.prompts || []).filter(function (e) { return e.slot === slot.index; })[0];
        slot.field.value = entry && entry.written ? entry.payload.text : "";
        syncSlots(me.prompts);
      }, function (err) {
        slot.error.textContent = err.message;
        paintSlot(slot);
      });
  }

  function saveSlot(slot) {
    var text = tidy(slot.field.value);
    if (!text || text === slot.saved) return;
    postSlot(slot, { text: slot.field.value });
  }

  function withdrawSlot(slot) {
    if (slot.saved === null) return;
    postSlot(slot, null);
  }

  function paintLobby() {
    var n = live ? (live.players || []).length : 0;
    el.hereSticker.textContent = plural(n, "player", "players") + " in";
    syncSlots((live && live.mine) || me.prompts);
  }

  /* -------------------------------------------------------- answering -- */

  var lastSent = null;         // the last answer text sent, so a blur does not resend it
  var saveTimer = null;
  var answerRound = null;      // the round the answer field was set up for

  function saveAnswer() {
    clearTimeout(saveTimer);
    var text = tidy(el.answerField.value);
    if (!text || text === lastSent) return;
    lastSent = text;
    send({ type: "answer", text: el.answerField.value });
  }

  el.answerField.addEventListener("input", function () {
    el.answerError.textContent = "";
    paintSaved();
    clearTimeout(saveTimer);
    saveTimer = setTimeout(saveAnswer, SAVE_PAUSE_MS);
  });
  el.answerField.addEventListener("blur", saveAnswer);
  el.answerField.addEventListener("keydown", function (event) {
    if (event.key !== "Enter") return;
    event.preventDefault();
    saveAnswer();
    el.answerField.blur();
  });

  el.answerDone.addEventListener("click", function () {
    clearTimeout(saveTimer);
    var text = tidy(el.answerField.value);
    var msg = { type: "done" };
    if (text) {
      msg.text = el.answerField.value;
      lastSent = text;
    }
    send(msg);
  });

  /* The tick beside the field: the server holds exactly what is in it. */
  function paintSaved() {
    var s = live;
    var held = s && s.your_answer;
    el.answerSaved.hidden = !held || held !== tidy(el.answerField.value);
    var typed = tidy(el.answerField.value);
    var done = s && s.your_done && held === typed;
    el.answerDone.disabled = !!done;
    el.answerDone.textContent = done ? "Done. Waiting on the rest" : "Done";
  }

  function paintAnswer(s) {
    if (answerRound !== s.round) {
      // A new round, or this phone just arrived: start from what the server
      // holds (a player coming back mid-round carries on from there).
      answerRound = s.round;
      el.answerField.value = s.your_answer || "";
      lastSent = s.your_answer || null;
      el.answerError.textContent = "";
    }
    el.answerField.maxLength = s.limits.answer;
    el.answerRound.textContent = "Round " + s.round + " of " + s.rounds;
    el.answerFinal.hidden = !s.final_round;
    el.answerFinal.textContent = "Final ×" + s.limits.multiplier;
    el.answerPromptLabel.textContent = s.final_round ? "The final prompt" : "The prompt";
    el.answerPrompt.textContent = s.prompt || "";
    P.mount(el.answerClock, [P.clock(s.clock.left, "bs-clock--talk")]);
    paintSaved();
    var here = (s.players || []).filter(function (p) { return p.connected; });
    var done = here.filter(function (p) { return p.done; }).length;
    P.mount(el.answerMeter, [P.meter("Done", done, here.length)]);
  }

  /* ---------------------------------------------------------- the game -- */

  function waitScreen(s) {
    return [
      Hive.head(s),
      Hive.promptCard(s),
      P.sub("Get ready…"),
      s.round > 1 ? P.leaderboard(s, "Scores") : null
    ];
  }

  /* Your answer as a chip, so you can shout when it is merged or struck. */
  function myChip(s) {
    var card = [h("span", { "class": "bs-label", text: "Your answer" })];
    if (!s.your_answer) {
      card.push(h("p", { "class": "hm-mychip__text", text: "You didn't answer this one." }));
      return h("div", { "class": "bs-card hm-mychip" }, card);
    }
    card.push(h("p", { "class": "hm-mychip__text", text: s.your_answer }));
    var chip = ((s.sort && s.sort.chips) || []).filter(function (c) { return c.id === s.your_chip; })[0];
    if (chip) {
      var others = chip.spellings.filter(function (sp) { return sp !== chip.label; });
      card.push(h("p", { "class": "hm-mychip__on", text: "On the board as" }));
      card.push(h("div", { "class": "hm-chip hm-chip--mine" + (chip.struck ? " is-struck" : "") +
                                   (chip.marked ? " is-marked" : "") },
        h("span", { "class": "hm-chip__label", text: chip.label }),
        chip.struck ? h("span", { "class": "hm-chip__struck", text: "Struck" }) : null,
        chip.marked ? h("span", { "class": "bs-sticker hm-chip__look", text: "Worth a look" }) : null,
        chip.spellings.length > 1
          ? h("ul", { "class": "hm-chip__spellings" }, chip.spellings.map(function (sp) {
              return h("li", null, h("span", { "class": "hm-spelling hm-spelling--still", text: sp }));
            }))
          : null));
      var why = chip.struck ? "Struck: it scores nothing unless the host takes the strike back. Shout now if that's wrong."
        : others.length ? "Merged with " + others.join(", ") + ". Shout if that's wrong."
        : chip.marked ? "Marked worth a look: the dictionary doesn't know it. That's no verdict; names never are in it."
        : null;
      if (why) card.push(h("p", { "class": "hm-mychip__why", text: why }));
    }
    return h("div", { "class": "bs-card hm-mychip" }, card);
  }

  function sorting(s) {
    return [
      Hive.head(s),
      Hive.promptCard(s),
      P.title("The host is sorting."),
      P.sub("Every answer is on the shared screen once, with no names and no counts. Shout if yours gets merged or struck wrongly."),
      myChip(s)
    ];
  }

  function landed(groups) {
    var s = live;
    var mine = groups.some(function (g) {
      return g.answers.some(function (a) { return a.player === s.you; });
    });
    if (groups.some(function (g) { return g.hive; })) P.play("stamp");
    if (mine) {
      var score = s.your_score;
      P.play(score && score.points > 0 ? "right" : "pop");
      P.buzz([50]);
    } else {
      P.play("pop");
    }
  }

  function reveal(s) {
    var shown = Hive.reveal(s, { onLand: landed, onFinish: render });
    var nodes = [Hive.head(s), Hive.promptCard(s), shown.node];
    if (shown.finished) {
      var score = s.your_score;
      if (score) nodes.push(P.scoreLine(score.points, [score.line]));
      nodes.push(Hive.struckCard(s));
      nodes.push(P.leaderboard(s, "Scores"));
      nodes.push(P.sub(s.final_round ? "That was the last round. The host shows the final scores next."
                                     : "The host starts the next round.", true));
    }
    return nodes;
  }

  function joinNames(names) {
    return names.length <= 2 ? names.join(" and ")
      : names.slice(0, -1).join(", ") + " and " + names[names.length - 1];
  }

  function final(s) {
    var winners = s.winners || [];
    var names = winners.map(function (id) { return P.nameOf(s, id); });
    var won = winners.indexOf(s.you) !== -1;
    return [
      P.burst(won ? "YOU WIN!" : "GAME OVER"),
      P.title(names.length > 1 ? "Joint winners" : "The winner", true),
      P.sub(joinNames(names) || "Nobody", true),
      won ? P.sub(names.length > 1 ? "You're one of them. Take a bow." : "That's you. Take a bow.", true) : null,
      P.leaderboard(s, "Final scores")
    ];
  }

  function waiting(s) {
    return [
      P.title("Hang tight"),
      P.sub("Fewer than " + s.limits.min_players + " players are online for the next round. " +
            "The host carries on once a few more are back."),
      P.leaderboard(s, "Scores")
    ];
  }

  function screen(s) {
    if (s.phase === "prompt") return waitScreen(s);
    if (s.phase === "sorting") return sorting(s);
    if (s.phase === "reveal") return reveal(s);
    if (s.phase === "final") return final(s);
    return waiting(s);
  }

  /* -------------------------------------------------------------- render -- */

  function render() {
    if (me && live && live.phase === "lobby" && !live.you) {
      // The host took this seat out of the lobby. Joining again is allowed.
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
      clearTimeout(saveTimer);
      answerRound = null;
      lastSent = null;
      Hive.idle();
      show("lobby");
      paintLobby();
      return;
    }
    if (!live.you) { show("late"); return; }
    if (live.phase === "answering") {
      Hive.idle();
      var arriving = stage !== "answer";
      show("answer");
      paintAnswer(live);
      if (arriving) window.scrollTo(0, 0);
      return;
    }
    clearTimeout(saveTimer);
    if (live.phase !== "reveal") Hive.idle();
    show("game");
    P.mount(el.game, screen(live));
  }

  /* Sound and buzz for this player's moments: answers opening (your turn),
     your own Done, the sort starting, the end. The reveal's own landings
     sound as they land (above). Compared against the previous snapshot, so a
     rebroadcast caused by somebody else never replays anything. */
  function cue(before, after) {
    if (!before || after.phase === "lobby") return;
    var moved = before.phase !== after.phase || before.round !== after.round;
    if (moved) {
      if (after.phase === "answering") { P.play("turn"); P.buzz(); }
      else if (after.phase === "sorting") P.play("pop");
      else if (after.phase === "final") {
        P.play("fanfare");
        if ((after.winners || []).indexOf(after.you) !== -1) P.buzz([80, 40, 80, 40, 80]);
      }
      return;
    }
    if (after.phase === "answering" && !before.your_done && after.your_done) P.play("pop");
  }

  function startLive() {
    render();
    socket = P.connect(SLUG, "", {
      onState: function (state) {
        var moved = !live || live.phase !== state.phase || live.round !== state.round;
        cue(live, state);
        live = state;
        render();
        if (moved && stage === "game") window.scrollTo(0, 0);
      },
      onError: function (text) {
        // While answering, the only thing this phone sends is its answer:
        // say why it was refused right under the field.
        if (stage === "answer") {
          el.answerError.textContent = text;
          lastSent = null;
          return;
        }
        P.toast(text);
      },
      onClosed: function (code) {
        if (code === P.CLOSE.KICKED) {
          // Removed from the lobby, or a new game night began. Joining again
          // opens a fresh socket for the new seat.
          socket = null;
          me = null;
          live = null;
          slots = [];
          answerRound = null;
          lastSent = null;
          clearTimeout(saveTimer);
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
