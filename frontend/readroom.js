/* READ THE ROOM — the player's phone, from the join code to the final score.
 *
 * The seat lives on the player's Game Night account, exactly as in Bullshit
 * Quiz: sign in, open /readroom with the host's code, Join, and from then on
 * plain /readroom finds the seat from any device. In the lobby the player
 * may write up to two prompts about the group (optional). In the game, each
 * round they answer, predict the room and lock it in, then watch the room
 * and the guesses land.
 *
 * It decides nothing. Every lock goes to the server, which refuses anything
 * the rules don't allow; the page only draws the snapshot it is sent
 * (backend/rrroom.py decides what that may hold).
 *
 * The answer form is built once per round and changed in place, never
 * redrawn from a snapshot: somebody else locking in broadcasts to everyone,
 * and a redraw would snatch the divider from under a dragging finger. The
 * same goes for a reveal, which would replay its animation. So the game
 * screen has three parts: the middle one is kept while its key stands, the
 * top and bottom redraw on every snapshot. The lobby's prompt form is built
 * once per prompt for the same reason, with its draft kept in localStorage.
 *
 * The split bar works with − and + alone; dragging is a shortcut, and the
 * divider is a keyboard slider too.
 *
 * Player strings only ever go in through textContent. No build step. Needs
 * party-common.js and readroom-common.js loaded first.
 */
(function () {
  "use strict";

  var SLUG = "readroom";
  var P = window.Party;
  var h = P.h;
  var STORE_KEY = "readroom.draft.";

  var me = null;          // from /api/readroom/me; me.prompts is one entry per slot
  var live = null;        // the latest snapshot
  var socket = null;
  var stage = null;
  var editSlot = null;    // the prompt being written or changed; null: none
  var formSlot = null;    // the slot the form on screen was built for
  var draft = null;
  var middleKey = null;   // what the game screen's kept part was built for
  var form = null;        // this round's answer form, while it is on screen

  var el = {
    chip: document.getElementById("me-chip"),
    joinForm: document.getElementById("join-form"),
    joinSub: document.getElementById("join-sub"),
    lobbyCount: document.getElementById("lobby-count"),
    promptList: document.getElementById("prompt-list"),
    promptForm: document.getElementById("prompt-form"),
    top: document.getElementById("game-top"),
    middle: document.getElementById("game-middle"),
    bottom: document.getElementById("game-bottom")
  };

  document.getElementById("mute-slot").replaceWith(P.muteButton());
  P.signinLinks(document.getElementById("signin-go"), document.getElementById("signup-go"));

  function rules() { return (live && live.rules) || { prompt_max: 100, side_max: 30, min_players: 3 }; }

  function show(name) {
    stage = name;
    ["loading", "signin", "join", "lobby", "late", "game"].forEach(function (s) {
      document.getElementById("stage-" + s).hidden = s !== name;
    });
  }

  function setChip() {
    el.chip.hidden = !(me && me.name);
    if (me && me.name) el.chip.textContent = "Hi, " + me.name;
  }

  function clean(text) { return String(text || "").replace(/\s+/g, " ").trim(); }

  function plural(n, one, many) { return n + " " + (n === 1 ? one : many); }

  /* ------------------------------------------------------- sign in + join -- */

  var joiner = P.joinForm(SLUG, el.joinForm, function (data) {
    me = data;
    startLive();
  });

  function showJoin(note) {
    if (note) el.joinSub.textContent = note;
    show("join");
    joiner.reset();
  }

  /* --------------------------------------------------- your prompts (lobby) -- */

  function emptyDraft() { return { kind: "split", text: "", one: "", two: "", hide: false }; }

  function draftFrom(payload) {
    var split = payload.kind === "split";
    return { kind: payload.kind, text: payload.text || "",
             one: (split ? payload.a : payload.low) || "", two: (split ? payload.b : payload.high) || "",
             hide: !!payload.hide_names };
  }

  /* What goes to the bank. Hide names is the host's to tick, but a prompt
     the host marked keeps it when its author tidies it. */
  function payloadOf(d) {
    var out = { kind: d.kind, text: clean(d.text), hide_names: !!d.hide };
    if (d.kind === "split") { out.a = clean(d.one); out.b = clean(d.two); }
    else { out.low = clean(d.one); out.high = clean(d.two); }
    return out;
  }

  function loadDraft(slot) {
    var saved = me.prompts[slot];
    if (saved && saved.written) return draftFrom(saved.payload);
    try {
      var kept = JSON.parse(localStorage.getItem(STORE_KEY + slot));
      if (kept && (kept.kind === "split" || kept.kind === "scale")) return kept;
    } catch (e) { /* storage blocked: start fresh */ }
    return emptyDraft();
  }

  function saveDraft() {
    try { localStorage.setItem(STORE_KEY + formSlot, JSON.stringify(draft)); } catch (e) { /* fine */ }
  }

  function clearDraft(slot) {
    try { localStorage.removeItem(STORE_KEY + slot); } catch (e) { /* fine */ }
  }

  /* The rules' own checks (rrrules.prompt_problem), so the button says why
     before the server would. The server still has the last word. */
  function whatsMissing(d) {
    var r = rules();
    var split = d.kind === "split";
    if (!clean(d.text)) return "Write the question first.";
    if (clean(d.text).length > r.prompt_max) return "Keep the question to " + r.prompt_max + " characters.";
    if (!clean(d.one) || !clean(d.two)) return split ? "Fill in both sides." : "Label both ends of the scale.";
    if (clean(d.one).toLowerCase() === clean(d.two).toLowerCase()) {
      return split ? "The two sides say the same thing." : "The two ends say the same thing.";
    }
    return "";
  }

  /* The write form, built once per prompt and kept while the lobby redraws
     round it. */
  function buildForm(slot) {
    formSlot = slot;
    draft = loadDraft(slot);
    var r = rules();
    var kinds = {};
    var hint = h("p", { class: "rr-kindpick__hint" });
    var q = h("textarea", { class: "bs-field rr-write__q", id: "rr-q", rows: "2",
                                maxlength: String(r.prompt_max),
                                placeholder: "Have you ever pretended to be on the phone to avoid someone?" });
    var qCount = h("span", { class: "bs-count" });
    var oneLabel = h("label", { class: "bs-label", for: "rr-one" });
    var twoLabel = h("label", { class: "bs-label", for: "rr-two" });
    var oneTag = h("span", { class: "rr-side__letter" });
    var twoTag = h("span", { class: "rr-side__letter" });
    var one = h("input", { class: "bs-field rr-write__side", id: "rr-one", type: "text",
                               maxlength: String(r.side_max), autocomplete: "off" });
    var two = h("input", { class: "bs-field rr-write__side", id: "rr-two", type: "text",
                               maxlength: String(r.side_max), autocomplete: "off" });
    var save = h("button", { class: "bs-btn bs-btn--go", type: "button", text: "Put it in the bank" });
    var missing = h("p", { class: "bs-missing", "aria-live": "polite" });
    q.value = draft.text;
    one.value = draft.one;
    two.value = draft.two;

    function paint() {
      var split = draft.kind === "split";
      Object.keys(kinds).forEach(function (k) {
        kinds[k].setAttribute("aria-pressed", k === draft.kind ? "true" : "false");
      });
      hint.textContent = split ? "Two sides. Everyone picks one, then guesses how the room split."
                               : "1 to 10. Everyone picks a number, then guesses the room's average.";
      oneLabel.textContent = split ? "Side A" : "What 1 means";
      twoLabel.textContent = split ? "Side B" : "What 10 means";
      oneTag.textContent = split ? "A" : "1";
      twoTag.textContent = split ? "B" : "10";
      oneTag.className = "rr-side__letter rr-side__letter--" + (split ? "a" : "low");
      twoTag.className = "rr-side__letter rr-side__letter--" + (split ? "b" : "high");
      one.placeholder = split ? "Yes" : "Not at all";
      two.placeholder = split ? "Never" : "Terrifying";
      qCount.textContent = q.value.length + " / " + r.prompt_max;
      var why = whatsMissing(draft);
      save.disabled = why !== "";
      missing.textContent = why;
    }

    ["split", "scale"].forEach(function (k) {
      kinds[k] = h("button", { class: "rr-kindpick__btn rr-kindpick__btn--" + k, type: "button",
                               text: k === "split" ? "Split" : "Scale",
                               onclick: function () { draft.kind = k; saveDraft(); paint(); } });
    });
    q.addEventListener("input", function () {
      q.value = q.value.replace(/[\r\n]+/g, " ");
      draft.text = q.value; saveDraft(); paint();
    });
    one.addEventListener("input", function () { draft.one = one.value; saveDraft(); paint(); });
    two.addEventListener("input", function () { draft.two = two.value; saveDraft(); paint(); });
    save.addEventListener("click", function () {
      if (whatsMissing(draft)) return;
      save.disabled = true;
      P.api("POST", "/api/" + SLUG + "/prompt", { slot: slot, payload: payloadOf(draft) })
        .then(function (data) {
          me = data;
          clearDraft(slot);
          editSlot = null;
          P.toast("In the bank.");
          render();
        }, function (err) {
          P.toast(err.message);
          paint();
        });
    });

    var written = me.prompts[slot] && me.prompts[slot].written;
    P.mount(el.promptForm, [
      h("div", { class: "bs-card rr-write" },
        h("span", { class: "bs-label", text: "Prompt " + (slot + 1) + " of " + me.prompts.length }),
        h("div", { class: "rr-kindpick", role: "group", "aria-label": "Kind of prompt" },
          kinds.split, kinds.scale),
        hint,
        h("label", { class: "bs-label", for: "rr-q", text: "Your question" }), q, qCount,
        oneLabel, h("div", { class: "rr-write__row" }, oneTag, one),
        twoLabel, h("div", { class: "rr-write__row" }, twoTag, two)),
      save, missing,
      h("button", { class: "bs-btn bs-btn--ghost", type: "button",
                    text: written ? "Keep it as it was" : "Not now",
                    onclick: function () { editSlot = null; render(); } })
    ]);
    paint();
  }

  function preview(slot, saved) {
    var p = saved.payload;
    return h("div", { class: "bs-card rr-mine" },
      h("div", { class: "rr-mine__head" },
        h("span", { class: "bs-label", text: "Your prompt " + (slot + 1) }),
        h("span", { class: "bs-sticker rr-kind rr-kind--" + p.kind, text: p.kind === "split" ? "Split" : "Scale" })),
      h("p", { class: "rr-prompt rr-prompt--small", text: p.text }),
      window.RR.sides(p),
      saved.edited ? h("p", { class: "rr-mine__note", text: "The host tidied this one. This is the version that gets played." }) : null,
      h("div", { class: "rr-mine__foot" },
        h("button", { class: "bs-btn bs-btn--inline", type: "button", text: "Change it",
                      onclick: function () { editSlot = slot; render(); } }),
        h("button", { class: "bs-btn bs-btn--inline rr-btn--quiet", type: "button", text: "Take it back",
                      onclick: function () {
                        P.api("POST", "/api/" + SLUG + "/prompt", { slot: slot, payload: null })
                          .then(function (data) { me = data; render(); }, function (err) { P.toast(err.message); });
                      } })));
  }

  function paintLobby() {
    var joined = live ? live.joined : 0;
    var least = rules().min_players;
    P.mount(el.lobbyCount, [
      h("span", { class: "bs-sticker rr-lobbycount__num", text: plural(joined, "player", "players") + " in" }),
      joined < least ? h("p", { class: "bs-sub bs-sub--center",
                                text: "The game needs at least " + least + ". Send the code round." }) : null
    ]);
    var nodes = [];
    var free = null;
    (me.prompts || []).forEach(function (saved, slot) {
      if (saved.written && slot !== editSlot) nodes.push(preview(slot, saved));
      if (!saved.written && free === null) free = slot;
    });
    if (editSlot === null && free !== null) {
      nodes.push(h("button", { class: "bs-btn bs-btn--ghost", type: "button",
                               text: nodes.length ? "Write another prompt" : "Write a prompt",
                               onclick: function () { editSlot = free; render(); } }));
    }
    P.mount(el.promptList, nodes);
    if (editSlot === null) {
      formSlot = null;
      P.mount(el.promptForm, []);
    } else if (formSlot !== editSlot) {
      buildForm(editSlot);
    }
  }

  /* ----------------------------------------------------- the answer form -- */

  /* Two big lettered tiles, as Bullshit Quiz's options are. */
  function splitTiles(prompt, onPick) {
    var list = h("ol", { class: "bs-options bs-options--game rr-answer" });
    var parts = {};
    ["A", "B"].forEach(function (side) {
      var hit = h("button", { class: "bs-option__hit", type: "button", "aria-pressed": "false",
                              onclick: function () { onPick(side); } },
        h("span", { class: "bs-option__letter", text: side }),
        h("span", { class: "bs-option__body" },
          h("span", { class: "bs-option__text", text: window.RR.sideText(prompt, side) })));
      parts[side] = { li: h("li", { class: "bs-option bs-option--" + (side === "A" ? "yellow" : "cyan") }, hit),
                      hit: hit };
      list.appendChild(parts[side].li);
    });
    return {
      node: list,
      paint: function (chosen) {
        Object.keys(parts).forEach(function (side) {
          parts[side].li.classList.toggle("is-picked", chosen === side);
          parts[side].hit.setAttribute("aria-pressed", chosen === side ? "true" : "false");
        });
      }
    };
  }

  /* 1 to 10, two rows of five. */
  function numberGrid(prompt, onPick) {
    var buttons = [];
    var grid = h("div", { class: "rr-grid", role: "group", "aria-label": "Your answer, 1 to 10" });
    for (var k = 1; k <= 10; k++) {
      (function (n) {
        var b = h("button", { class: "rr-num", type: "button", "aria-pressed": "false", text: String(n),
                              "aria-label": String(n) + (n === 1 ? ": " + prompt.low : n === 10 ? ": " + prompt.high : ""),
                              onclick: function () { onPick(n); } });
        buttons.push(b);
        grid.appendChild(b);
      })(k);
    }
    return {
      node: h("div", { class: "rr-numbers" }, grid,
        h("div", { class: "rr-ends" },
          h("span", { text: "1: " + prompt.low }), h("span", { text: "10: " + prompt.high }))),
      paint: function (chosen) {
        buttons.forEach(function (b, i) {
          var on = chosen === i + 1;
          b.classList.toggle("is-picked", on);
          b.setAttribute("aria-pressed", on ? "true" : "false");
        });
      }
    };
  }

  /* The split bar as an input: m cells, a divider between the A cells and
     the B cells. Drag it, tap the bar, use − and +, or the arrow keys on the
     handle. Until the player has touched it the cells stay blank, so a guess
     is never made for them. */
  function splitPicker(m, prompt, start, onChange) {
    var value = start.value;
    var touched = start.set;
    var cells = [];
    var row = h("div", { class: "rr-bar__cells", style: "--rr-cells:" + m });
    for (var i = 0; i < m; i++) {
      var cell = h("span", { class: "rr-cell" }, h("span", { class: "rr-cell__letter" }));
      cells.push(cell);
      row.appendChild(cell);
    }
    var handle = h("span", { class: "rr-divider__handle", tabindex: "0", role: "slider",
                             "aria-label": "How many of the " + m + " say A",
                             "aria-valuemin": "0", "aria-valuemax": String(m) });
    var divider = h("span", { class: "rr-divider" }, handle);
    var bar = h("div", { class: "rr-bar rr-bar--input" }, row, divider);
    var minus = h("button", { class: "rr-nudge", type: "button", text: "−",
                              "aria-label": "One fewer says A" });
    var plus = h("button", { class: "rr-nudge", type: "button", text: "+",
                             "aria-label": "One more says A" });
    var tallyA = h("span", { class: "rr-pick__a" });
    var tallyB = h("span", { class: "rr-pick__b" });
    var card = h("div", { class: "bs-card rr-split rr-split--input" },
      bar,
      h("div", { class: "rr-pick" }, minus, h("p", { class: "rr-pick__tally" }, tallyA, tallyB), plus));

    function paint() {
      cells.forEach(function (c, j) {
        var side = j < value ? "a" : "b";
        c.className = "rr-cell " + (touched ? "rr-cell--" + side : "rr-cell--blank");
        c.firstChild.textContent = touched ? side.toUpperCase() : "";
      });
      divider.style.left = Math.round((value / m) * 10000) / 100 + "%";
      handle.setAttribute("aria-valuenow", String(value));
      handle.setAttribute("aria-valuetext", value + " say A, " + (m - value) + " say B");
      card.classList.toggle("is-set", touched);
      if (touched) {
        tallyA.textContent = value + " say " + prompt.a;
        tallyB.textContent = (m - value) + " say " + prompt.b;
      } else {
        tallyA.textContent = "Drag the divider,";
        tallyB.textContent = "or use − and +";
      }
      minus.disabled = touched && value <= 0;
      plus.disabled = touched && value >= m;
    }

    function set(v) {
      value = Math.max(0, Math.min(m, v));
      touched = true;
      paint();
      onChange(value);
    }

    var dragging = false;
    function follow(event) {
      var box = row.getBoundingClientRect();
      if (!box.width) return;
      set(Math.round(((event.clientX - box.left) / box.width) * m));
    }
    bar.addEventListener("pointerdown", function (event) {
      dragging = true;
      if (bar.setPointerCapture) bar.setPointerCapture(event.pointerId);
      follow(event);
      event.preventDefault();
    });
    bar.addEventListener("pointermove", function (event) { if (dragging) follow(event); });
    ["pointerup", "pointercancel", "lostpointercapture"].forEach(function (type) {
      bar.addEventListener(type, function () { dragging = false; });
    });
    handle.addEventListener("keydown", function (event) {
      var step = { ArrowLeft: -1, ArrowDown: -1, ArrowRight: 1, ArrowUp: 1 }[event.key];
      if (step) set(value + step);
      else if (event.key === "Home") set(0);
      else if (event.key === "End") set(m);
      else if (event.key === "Enter" || event.key === " ") set(value);
      else return;
      event.preventDefault();
    });
    minus.addEventListener("click", function () { set(value - 1); });
    plus.addEventListener("click", function () { set(value + 1); });
    paint();
    return { node: card };
  }

  /* A Scale's guess: 1.0 to 10.0 in tenths, a slider with − and +. Kept in
     whole tenths here, so no float ever drifts; sent as "6.3". */
  function scalePicker(start, onChange) {
    var tenths = start.value;
    var touched = start.set;
    var slider = h("input", { class: "rr-slider", type: "range", min: "10", max: "100", step: "1",
                              "aria-label": "Where the room's average lands" });
    slider.value = String(tenths);
    var shown = h("span", { class: "bs-sticker rr-guess", "aria-live": "polite" });
    var minus = h("button", { class: "rr-nudge", type: "button", text: "−", "aria-label": "Down a tenth" });
    var plus = h("button", { class: "rr-nudge", type: "button", text: "+", "aria-label": "Up a tenth" });
    var card = h("div", { class: "bs-card rr-slide" },
      h("div", { class: "rr-slide__value" }, shown),
      h("div", { class: "rr-pick" }, minus, slider, plus),
      h("div", { class: "rr-ends" }, h("span", { text: "1.0" }), h("span", { text: "10.0" })));

    function paint() {
      slider.value = String(tenths);
      slider.setAttribute("aria-valuetext", (tenths / 10).toFixed(1));
      shown.textContent = touched ? (tenths / 10).toFixed(1) : "?";
      card.classList.toggle("is-set", touched);
      minus.disabled = touched && tenths <= 10;
      plus.disabled = touched && tenths >= 100;
    }
    function set(v) {
      tenths = Math.max(10, Math.min(100, Math.round(v)));
      touched = true;
      paint();
      onChange(tenths);
    }
    slider.addEventListener("input", function () { set(Number(slider.value)); });
    minus.addEventListener("click", function () { set(tenths - 1); });
    plus.addEventListener("click", function () { set(tenths + 1); });
    paint();
    return { node: card };
  }

  /* This round's whole form: answer, guess, Double, Lock it in. Built once;
     every change repaints only its own pieces. */
  function answerForm(s) {
    var split = window.RR.isSplit(s);
    var m = s.m;
    var left = s.doubles_left || 0;
    var mult = (s.rules && s.rules.final_multiplier) || 2;
    var pick = { answer: null, guess: split ? Math.floor(m / 2) : 55, guessed: false, doubled: false };
    var sent = false;

    var tiles = split ? splitTiles(s.prompt, choose) : numberGrid(s.prompt, choose);
    var guess = split
      ? splitPicker(m, s.prompt, { value: pick.guess, set: false }, guessed)
      : scalePicker({ value: pick.guess, set: false }, guessed);
    var dbl = h("button", { class: "rr-double", type: "button", "aria-pressed": "false",
                            disabled: left < 1 ? true : null,
                            onclick: function () { pick.doubled = !pick.doubled; paint(); } },
      h("span", { class: "rr-double__text", text: left < 1 ? "No Doubles left" : "Double this round" }),
      h("span", { class: "rr-double__left", text: left + " left" }));
    var lockBtn = h("button", { class: "bs-btn bs-btn--go", type: "button", text: "Lock it in",
                                onclick: lockIn });
    var missing = h("p", { class: "bs-missing", "aria-live": "polite" });

    function choose(answer) { pick.answer = answer; paint(); }
    function guessed(value) { pick.guess = value; pick.guessed = true; paint(); }

    function paint() {
      tiles.paint(pick.answer);
      dbl.setAttribute("aria-pressed", pick.doubled ? "true" : "false");
      var why = pick.answer === null ? (split ? "Pick A or B first." : "Pick a number first.")
        : !pick.guessed ? "Now guess the room."
        : "";
      lockBtn.disabled = sent || why !== "";
      missing.textContent = sent ? "Locking in..." : why ||
        (pick.doubled ? (s.final ? "Doubled, in the final: ×4 this round." : "Doubled: this round counts twice.")
                      : "A lock is final.");
    }

    function lockIn() {
      if (sent || pick.answer === null || !pick.guessed) return;
      sent = true;
      paint();
      socket.send({ type: "lock", answer: pick.answer,
                    prediction: split ? pick.guess : (pick.guess / 10).toFixed(1),
                    doubled: pick.doubled });
    }

    paint();
    return {
      nodes: [
        h("p", { class: "bs-hint rr-step", text: "1. Your answer" }),
        tiles.node,
        h("p", { class: "bs-hint rr-step",
                 text: split ? "2. How many of the " + m + " of us say A? You count too."
                             : "2. Where will the room's average land? You count too." }),
        guess.node,
        h("p", { class: "bs-hint rr-step",
                 text: "3. Spend a Double? It doubles this round's points" +
                       (s.final ? ", on top of the final's ×" + mult + "." : ".") }),
        dbl,
        lockBtn,
        missing
      ],
      refused: function () { sent = false; paint(); }
    };
  }

  /* ------------------------------------------------------------ the game -- */

  function answerText(s, answer) {
    return window.RR.isSplit(s) ? answer + ": " + window.RR.sideText(s.prompt, answer) : String(answer);
  }

  function lockedCard(s) {
    var e = s.your_entry;
    var split = window.RR.isSplit(s);
    return h("div", { class: "bs-card rr-lockcard" },
      h("span", { class: "bs-label", text: "Your lock" }),
      h("p", { class: "rr-lockcard__row" },
        h("span", { class: "rr-lockcard__what", text: "You said" }),
        h("span", { class: "rr-lockcard__val", text: answerText(s, e.answer) })),
      h("p", { class: "rr-lockcard__row" },
        h("span", { class: "rr-lockcard__what", text: "You guessed" }),
        h("span", { class: "rr-lockcard__val",
                    text: split ? e.prediction_text + " of " + s.m + " say A" : "the average lands on " + e.prediction_text })),
      e.doubled ? h("p", { class: "rr-lockcard__double", text: "Doubled" }) : null);
  }

  function scoreCard(s) {
    var sc = s.your_score;
    if (!sc) {
      return h("div", { class: "bs-card rr-void" },
        h("p", { text: "You sat this one out. No points, nothing lost." }));
    }
    var detail = sc.line.replace(/^[^:]*:\s*/, "");
    return h("div", { class: "bs-card bs-card--line" + (sc.points > 0 ? " is-up" : "") },
      h("span", { class: "bs-label", text: "Your round" }),
      h("p", { class: "bs-line__delta", text: P.signed(sc.points) }),
      h("p", { class: "bs-line__parts", text: detail }),
      sc.badges.length ? h("p", { class: "rr-results__badges rr-results__badges--center" },
        sc.badges.map(function (b, i) {
          return h("span", { class: "rr-badge rr-badge--" + b.toLowerCase().replace(/\s+/g, "-"),
                             style: "animation-delay:" + (0.3 + i * 0.12).toFixed(2) + "s", text: b });
        })) : null);
  }

  /* The end: who won, and with how many points. Joint winners share it. */
  function finalCard(s) {
    var winners = s.winners || [];
    var won = winners.indexOf(s.you) !== -1;
    var best = (s.standings || [])[0];
    var points = best ? plural(best.total, "point", "points") : "";
    var names = winners.map(function (id) { return window.RR.who(s, id); });
    var title = winners.length > 1 ? "Joint winners" : won ? "You read the room best" : "The winner";
    var line = winners.length > 1 ? names.join(" and ") + ", on " + points + " each."
      : won ? "You won with " + points + "."
      : winners.length ? names[0] + ", with " + points + "."
      : "Nobody scored tonight.";
    return [P.burst(won ? "YOU WIN!" : "GAME OVER"), P.title(title, true), P.sub(line, true)];
  }

  /* The key the kept middle part is built for: it changes when the round,
     the phase, or this player's lock does. */
  function keyOf(s) {
    var key = s.phase + ":" + s.round;
    if (s.phase === "answering") key += s.your_entry ? ":locked" : s.clock.closed ? ":closed" : ":open";
    return key;
  }

  function middle(s) {
    form = null;
    if (s.phase === "prompt") return [window.RR.promptCard(s)];
    if (s.phase === "answering") {
      if (s.your_entry) return [window.RR.promptCard(s, { label: "The question" }), lockedCard(s)];
      if (s.clock.closed) return [window.RR.promptCard(s)];
      form = answerForm(s);
      return [window.RR.promptCard(s, { noSides: true, label: "The question" })].concat(form.nodes);
    }
    if (s.phase === "room") return [window.RR.reveal(s, { pins: false })];
    if (s.phase === "guesses") return [window.RR.reveal(s, { pins: true }), scoreCard(s), window.RR.results(s)];
    if (s.phase === "final") return finalCard(s);
    return [];
  }

  function top(s) {
    var head = window.RR.head(s);
    if (s.phase === "prompt") {
      return [head, P.title("Get ready..."), P.sub("The host reads it out, then the clock starts.")];
    }
    if (s.phase === "answering") {
      if (s.your_entry) {
        return [head, P.title("Locked in."),
                P.sub(s.clock.closed ? "Everyone's in. The host reveals the room next."
                                     : "Nobody sees your answer or your guess until the reveal.")];
      }
      if (s.clock.closed) {
        return [head, P.title("Time's up"),
                P.sub("The clock closed before you locked in. You sit this one out and lose nothing.")];
      }
      return [head, h("div", { class: "bs-card rr-clockcard" },
        h("span", { class: "bs-label", text: "Time left" }), P.clock(s.clock.left, "bs-clock--talk"))];
    }
    if (s.phase === "room") {
      return [head, P.title("The room"),
              P.sub(s.reveal.void ? "Nobody locked in. The host moves on."
                : s.prompt.hide_names ? "Names are hidden on this one: just the numbers. The guesses come next."
                : "That's how everyone answered. The guesses come next."),
              h("p", { class: "rr-question", text: s.prompt.text })];
    }
    if (s.phase === "guesses") {
      return [head, P.title("The guesses"), h("p", { class: "rr-question", text: s.prompt.text })];
    }
    if (s.phase === "waiting") {
      return [P.title("Hang tight"),
              P.sub(s.here >= rules().min_players
                ? "Enough of you are back. The host carries on in a moment."
                : "Not enough players are online for the next round. The host carries on once a few more are back.")];
    }
    return [];
  }

  function bottom(s) {
    var nodes = [];
    if (s.phase === "prompt") {
      var left = s.doubles_left || 0;
      nodes.push(h("p", { class: "rr-note",
        text: left ? "You have " + plural(left, "Double", "Doubles") + " left this game. Spend one on a prompt you can read."
                   : "You've spent both your Doubles." }));
    }
    if (s.phase === "answering") nodes.push(P.meter("Locked in", s.locked, s.awaited));
    if (s.phase === "room" && s.your_entry) {
      nodes.push(h("p", { class: "rr-note", text: "You said " + answerText(s, s.your_entry.answer) + "." }));
    }
    if ((s.phase === "prompt" && s.round > 1) || s.phase === "guesses" || s.phase === "waiting") {
      nodes.push(P.leaderboard(s, "Scores"));
    }
    if (s.phase === "final") nodes.push(P.leaderboard(s, "Final scores"));
    return nodes;
  }

  function renderGame(s) {
    var key = keyOf(s);
    if (key !== middleKey) {
      middleKey = key;
      P.mount(el.middle, middle(s));
      window.scrollTo(0, 0);
    }
    P.mount(el.top, top(s));
    P.mount(el.bottom, bottom(s));
  }

  /* --------------------------------------------------------------- render -- */

  function render() {
    if (me && live && live.phase === "lobby" && !live.you) {
      // The host took this seat out of the lobby. Joining again is allowed.
      me = null;
      showJoin("The host took you out of the lobby. Join again with the code if that was a mistake.");
      return;
    }
    if (!me) return;
    setChip();
    if (!live || live.phase === "lobby") {
      middleKey = null;
      show("lobby");
      paintLobby();
      return;
    }
    if (!live.you) { show("late"); return; }
    show("game");
    renderGame(live);
  }

  /* Sound and buzz for the moments that are this player's: the clock
     starting, their own lock, the reveals, their points, the end. Compared
     with the last snapshot, so a broadcast caused by somebody else never
     replays anything. */
  function cue(before, after) {
    if (!before || after.phase === "lobby") return;
    var moved = before.phase !== after.phase || before.round !== after.round;
    if (moved) {
      if (after.phase === "answering" && !after.your_entry) { P.play("turn"); P.buzz(); }
      else if (after.phase === "room") P.play("pop");
      else if (after.phase === "guesses") {
        P.play("stamp");
        var sc = after.your_score;
        if (sc) setTimeout(function () { P.play(sc.points > 0 ? "right" : "wrong"); }, 350);
      } else if (after.phase === "final") {
        P.play("fanfare");
        if ((after.winners || []).indexOf(after.you) !== -1) P.buzz([80, 40, 80, 40, 80]);
      }
      return;
    }
    if (!before.your_entry && after.your_entry) P.play("pop");
    var closed = before.clock && after.clock && !before.clock.closed && after.clock.closed;
    if (closed && !after.your_entry) { P.play("wrong"); P.buzz(); }
  }

  function startLive() {
    if (socket) socket.close();
    render();
    socket = P.connect(SLUG, "", {
      onState: function (state) {
        if (live && live.phase === "lobby" && state.phase !== "lobby") {
          editSlot = null;
          me.locked = true;
        }
        // The host may have tidied one of their prompts.
        if (state.phase === "lobby" && state.mine) me.prompts = state.mine;
        cue(live, state);
        live = state;
        render();
      },
      onError: function (text) {
        P.toast(text);
        if (form) form.refused();
      },
      onClosed: function (code) {
        if (code === P.CLOSE.KICKED) {
          // Removed from the lobby, or a new game night began. Joining again
          // opens a fresh socket for the new seat.
          socket = null;
          me = null;
          live = null;
          middleKey = null;
          showJoin("You're not in the lobby any more. If that was a mistake, join again with the code.");
          return;
        }
        P.toast(code === P.CLOSE.SUPERSEDED ? "Your seat opened in another tab." : "Sign in again to rejoin.");
      }
    });
  }

  /* ----------------------------------------------------------------- boot -- */

  P.findSeat(SLUG, {
    seated: function (data) { me = data; startLive(); },
    signedOut: function () { show("signin"); },
    join: function () { showJoin(); },
    late: function () { show("late"); }
  });
})();
