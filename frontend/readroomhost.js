/* READ THE ROOM — the host's screen, which is the shared screen.
 *
 * The host runs the game and never plays. They are on the group call and
 * probably sharing this page, so the server gives it no more than a player
 * who hasn't locked (backend/rrroom.py): while the clock runs, only who has
 * locked in, never which way anyone went. This page adds the buttons that
 * move the game on, one big one per step (docs/READ_THE_ROOM.md §0.1, §10.3):
 *
 *   lobby      Rounds tonight, Spicy prompts, the join card, Start the game
 *   prompt     Open: fixes the room, starts the clock
 *   answering  +15 s and Close now; Reveal the room once it has closed
 *   room       Show the guesses (the points land here)
 *   guesses    Next round, or Final scores after the last
 *   waiting    Try again, once enough players are back
 *
 * and the safety valves every party game has: Remove (lobby), Mark gone
 * (mid-game), Reset the room with Undo, New game night.
 *
 * The prompt review lives in a folded panel outside the part of the page
 * that redraws, so an edit in progress survives somebody joining, and it is
 * labelled as unsafe while screen-sharing: it shows tonight's prompts before
 * they are played. It carries no names: the server never says who wrote
 * which. Hide names is ticked there.
 *
 * The page has three parts, as on the phone: the middle one (the prompt, or
 * a reveal mid-animation) is kept while its key stands, so a reconnecting
 * phone never replays the reveal on the shared screen.
 *
 * Player strings only ever go in through textContent. No build step. Needs
 * party-common.js and readroom-common.js loaded first.
 */
(function () {
  "use strict";

  var SLUG = "readroom";
  var P = window.Party;
  var RR = window.RR;
  var h = P.h;
  var TAGS = [                // PARTY_TAGS, best first; "out" is never played
    { id: "fascinating", label: "Fascinating" },
    { id: "mid", label: "Mid ground" },
    { id: "bland", label: "Bland" },
    { id: "out", label: "Leave out" }
  ];
  var PLAYED = { fascinating: true, mid: true, bland: true };

  var part = {
    top: document.getElementById("host-top"),
    middle: document.getElementById("host-middle"),
    bottom: document.getElementById("host-bottom")
  };
  var panelsEl = document.getElementById("panels");
  var socket = null;
  var live = null;
  var middleKey = null;

  document.getElementById("mute-slot").replaceWith(P.muteButton());

  function host(action, fields) { if (socket) socket.host(action, fields); }

  function rules(s) { return s.rules || {}; }

  function plural(n, one, many) { return n + " " + (n === 1 ? one : many); }

  function bigButton(text, action, enabled) {
    return h("button", { class: "bs-btn bs-btn--go", type: "button", disabled: !enabled,
                         text: text, onclick: function () { host(action); } });
  }

  function hint(text) { return h("p", { class: "bs-missing", text: text }); }

  function clean(text) { return String(text || "").replace(/\s+/g, " ").trim(); }

  /* ----------------------------------------------------------- the lobby -- */

  /* Rounds tonight. Buttons, not a text box: the lobby redraws on every
     join, and a box would lose the cursor mid-number. */
  function roundsCard(s) {
    var r = rules(s);
    var n = (s.settings && s.settings.rounds) || r.rounds_default;
    function stepBy(delta) {
      var next = Math.max(1, Math.min(r.rounds_max, n + delta));
      return h("button", { class: "bs-btn bs-btn--inline rr-rounds__step", type: "button",
                           text: (delta > 0 ? "+" : "−") + Math.abs(delta),
                           "aria-label": (delta > 0 ? "Add " : "Take away ") + Math.abs(delta),
                           disabled: next === n,
                           onclick: function () { host("rounds", { rounds: next }); } });
    }
    return h("div", { class: "bs-card rr-rounds" },
      h("span", { class: "bs-label", text: "Rounds tonight" }),
      h("div", { class: "rr-rounds__row" },
        stepBy(-5), stepBy(-1),
        h("span", { class: "rr-rounds__num", text: String(n), "aria-live": "polite" }),
        stepBy(1), stepBy(5)),
      h("p", { class: "bs-joincard__hint",
               text: "About 90 seconds a round. The last one counts double." }));
  }

  function spicyCard(s) {
    var on = !!s.spicy;
    return h("div", { class: "bs-card rr-toggle" },
      h("div", { class: "rr-toggle__text" },
        h("span", { class: "bs-label", text: "Spicy prompts" }),
        h("p", { class: "bs-joincard__hint",
                 text: on ? "In: the built-in spicy ones can come up tonight."
                          : "Out: only the family-friendly built-in ones. Your own and the players' always count." })),
      h("button", { class: "rr-toggle__btn", type: "button", "aria-pressed": on ? "true" : "false",
                    text: on ? "In" : "Out", "aria-label": "Spicy prompts: " + (on ? "in" : "out"),
                    onclick: function () { host("spicy", { on: !on }); } }));
  }

  function needsTag(item) { return item.source !== "deck" && !item.tag; }

  function playable(s, item) {
    return !!PLAYED[item.tag] && !(item.source === "deck" && item.spicy && !s.spicy);
  }

  function lobby(s) {
    var r = rules(s);
    var bank = s.review || [];
    var toReview = bank.filter(needsTag).length;
    var canPlay = bank.filter(function (item) { return playable(s, item); }).length;
    var rounds = (s.settings && s.settings.rounds) || r.rounds_default;
    var least = r.min_players;
    var ready = s.joined >= least && s.here >= least && canPlay > 0;
    var why = s.joined < least ? "You need at least " + least + " players."
      : s.here < least ? "At least " + least + " players need to be online to start."
      : !canPlay ? "Every prompt is marked Leave out. Tag some to play them."
      : "Ready. Tonight plays " + Math.min(rounds, canPlay) + " rounds" +
        (toReview ? ". " + plural(toReview, "player prompt is", "player prompts are") +
                    " still to review, and won't be played until tagged." : ".");
    return {
      top: [P.undoBar(s, host), P.title("The lobby")],
      bottom: [
        P.joinCard(SLUG, s.code, "Share this in the group chat, a day early if you like: the code " +
          "stays the same until you start a new game night. Players sign in to Game Night, enter " +
          "the code, and can write up to " + r.prompts_per_player + " prompts each."),
        roundsCard(s),
        spicyCard(s),
        h("p", { class: "bs-hint", text: plural(s.joined, "player", "players") + " in, " + s.here + " online." }),
        P.roster(s, { onRemove: function (p) { host("remove", { player: p.id }); },
                      removeNote: "Their prompts go too." }),
        bigButton("Start the game", "start", ready),
        hint(why)
      ]
    };
  }

  /* ------------------------------------------------------------- a round -- */

  /* The prompt as the headline, with its sides or ends. */
  function headline(s) {
    return [h("h1", { class: "bs-title rr-headline", text: s.prompt.text }),
            h("div", { class: "bs-card rr-card--sides" }, RR.sides(s.prompt),
              s.prompt.hide_names ? h("p", { class: "rr-prompt__note",
                text: "Names hidden: the reveal shows the numbers, not who said what." }) : null)];
  }

  function rosterIn(s) {
    var inRound = s.phase === "answering" || s.phase === "room" || s.phase === "guesses";
    return P.roster(s, {
      tag: inRound ? function (p) { return p.locked ? "locked" : s.phase === "answering" && !s.clock.closed ? "thinking" : ""; } : null,
      done: inRound ? function (p) { return p.locked; } : null,
      onGone: function (p) { host("drop", { player: p.id }); }
    });
  }

  function nextLabel(s) { return s.round >= s.rounds ? "Final scores" : "Next round"; }

  function round(s) {
    var top = [P.undoBar(s, host), RR.head(s)];
    var bottom = [];
    if (s.phase === "prompt") {
      bottom.push(bigButton("Open", "open", true),
                  hint("Read it out first. Everyone online when you open is in the round."),
                  rosterIn(s));
      if (s.round > 1) bottom.push(P.leaderboard(s, "Scores"));
    } else if (s.phase === "answering" && !s.clock.closed) {
      bottom.push(P.clock(s.clock.left, "bs-clock--big"),
                  P.meter("Locked in", s.locked, s.awaited),
                  rosterIn(s),
                  h("div", { class: "rr-hostclock" },
                    h("button", { class: "bs-btn bs-btn--ghost", type: "button", text: "+" + rules(s).extend_seconds + " s",
                                  onclick: function () { host("extend"); } }),
                    h("button", { class: "bs-btn bs-btn--go", type: "button", text: "Close now",
                                  onclick: function () {
                                    var waiting = s.awaited - s.locked;
                                    if (!waiting || window.confirm("Close the clock now? " +
                                        plural(waiting, "player hasn't", "players haven't") +
                                        " locked in. They sit this round out and lose nothing.")) host("close");
                                  } })),
                  hint("Nothing about which way anyone went shows until you reveal the room."));
    } else if (s.phase === "answering") {
      bottom.push(P.sub(s.locked === s.awaited ? "Everyone's in."
                        : s.locked ? "Time's up. " + plural(s.locked, "player", "players") + " locked in."
                        : "Time's up. Nobody locked in.", true),
                  bigButton("Reveal the room", "reveal", true),
                  P.meter("Locked in", s.locked, s.awaited),
                  rosterIn(s));
    } else if (s.phase === "room") {
      var isVoid = s.reveal && s.reveal.void;
      bottom.push(isVoid ? bigButton(nextLabel(s), "next", true) : bigButton("Show the guesses", "guesses", true),
                  hint(isVoid ? "Nobody locked in. On to the next one."
                              : "Let the room react. The guesses and the points come next."),
                  rosterIn(s));
    } else if (s.phase === "guesses") {
      bottom.push(P.leaderboard(s, "Scores"), bigButton(nextLabel(s), "next", true), rosterIn(s));
    }
    return { top: top, bottom: bottom };
  }

  function middle(s) {
    if (s.phase === "prompt" || s.phase === "answering") return headline(s);
    if (s.phase === "room") {
      return [h("p", { class: "rr-question rr-question--big", text: s.prompt.text }), RR.reveal(s, { pins: false })];
    }
    if (s.phase === "guesses") {
      return [h("p", { class: "rr-question rr-question--big", text: s.prompt.text }),
              RR.reveal(s, { pins: true }), RR.results(s)];
    }
    if (s.phase === "final") {
      var names = (s.winners || []).map(function (id) { return P.nameOf(s, id); });
      var best = (s.standings || [])[0];
      var points = best ? plural(best.total, "point", "points") : "";
      return [P.burst("GAME OVER"),
              P.title(names.length > 1 ? "Joint winners" : "The winner", true),
              P.sub(!names.length ? "Nobody" : names.length > 1 ? names.join(" and ") + ", on " + points + " each."
                                             : names[0] + ", with " + points + ".", true)];
    }
    return [];
  }

  function screen(s) {
    if (s.phase === "lobby") return lobby(s);
    if (s.phase === "final") {
      return { top: [P.undoBar(s, host)], bottom: [P.leaderboard(s, "Final scores")] };
    }
    if (s.phase === "waiting") {
      return {
        top: [P.undoBar(s, host), P.title("Waiting for players"),
              P.sub(s.here >= rules(s).min_players
                ? plural(s.here, "player is", "players are") + " online again. Try again to carry on."
                : "Fewer than " + rules(s).min_players + " players are online. Ask people to open the " +
                  "game again, then press Try again.")],
        bottom: [rosterIn(s), bigButton("Try again", "next", true), P.leaderboard(s, "Scores")]
      };
    }
    return round(s);
  }

  function render() {
    var s = live;
    var key = s.phase + ":" + s.round;
    if (key !== middleKey) {
      middleKey = key;
      P.mount(part.middle, middle(s));
      window.scrollTo(0, 0);
    }
    var view = screen(s);
    P.mount(part.top, view.top);
    P.mount(part.bottom, view.bottom.concat([
      P.hostFoot(s, host, { undoSeconds: rules(s).undo_seconds, clears: "every prompt" })
    ]));
  }

  /* -------------------------------------------------------------- review -- */

  var editing = null;       // id of the prompt with its edit form open
  var pendingAdd = null;    // the question of a prompt just added, until it shows up

  function checkbox(label, onChange) {
    var input = h("input", { type: "checkbox" });
    input.addEventListener("change", function () { onChange(input.checked); });
    return { input: input, node: h("label", { class: "rr-review__filter" }, input, h("span", { text: label })) };
  }

  /* Split or Scale, the question, the two sides or ends: the same fields a
     player fills in. `start` is a payload; returns the fields and a reader. */
  function promptFields(start, opts) {
    var o = opts || {};
    var kind = start.kind || "split";
    var split = function () { return kind === "split"; };
    var q = h("textarea", { class: "bs-field", rows: "2", "aria-label": "Question" });
    var one = h("input", { class: "bs-field", type: "text" });
    var two = h("input", { class: "bs-field", type: "text" });
    var oneLabel = h("span", { class: "bs-label" });
    var twoLabel = h("span", { class: "bs-label" });
    q.value = start.text || "";
    one.value = (split() ? start.a : start.low) || "";
    two.value = (split() ? start.b : start.high) || "";
    var kinds = {};
    function paint() {
      oneLabel.textContent = split() ? "Side A" : "What 1 means";
      twoLabel.textContent = split() ? "Side B" : "What 10 means";
      one.setAttribute("aria-label", oneLabel.textContent);
      two.setAttribute("aria-label", twoLabel.textContent);
      Object.keys(kinds).forEach(function (k) {
        kinds[k].setAttribute("aria-pressed", k === kind ? "true" : "false");
      });
    }
    ["split", "scale"].forEach(function (k) {
      kinds[k] = h("button", { class: "rr-kindpick__btn rr-kindpick__btn--" + k, type: "button",
                               text: k === "split" ? "Split" : "Scale",
                               onclick: function () { kind = k; paint(); } });
    });
    paint();
    return {
      nodes: [
        o.kindFixed ? null : h("div", { class: "rr-kindpick", role: "group", "aria-label": "Kind of prompt" },
                                kinds.split, kinds.scale),
        h("span", { class: "bs-label", text: "Question" }), q, oneLabel, one, twoLabel, two
      ],
      read: function (hide) {
        var out = { kind: kind, text: clean(q.value), hide_names: !!hide };
        if (split()) { out.a = clean(one.value); out.b = clean(two.value); }
        else { out.low = clean(one.value); out.high = clean(two.value); }
        return out;
      },
      clear: function () { q.value = ""; one.value = ""; two.value = ""; }
    };
  }

  function buildReview() {
    var count = h("span", { class: "rr-review__count" });
    var list = h("div", { class: "rr-review__list" });
    var onlyTodo = checkbox("Only the ones still to review", function () { if (live) paintReview(live, true); });
    var withDeck = checkbox("Show the built-in prompts", function () { if (live) paintReview(live, true); });

    var fields = promptFields({ kind: "split" });
    var hide = h("input", { type: "checkbox" });
    var add = h("button", { class: "bs-btn bs-btn--inline bs-btn--go", type: "button", text: "Add it",
      onclick: function () {
        var payload = fields.read(hide.checked);
        pendingAdd = payload.text;
        host("add_prompt", { payload: payload });
      } });
    var adder = h("details", { class: "rr-review__add" },
      h("summary", { class: "rr-review__addhead", text: "Write your own" }),
      h("div", { class: "rr-review__item rr-review__form" },
        fields.nodes,
        h("label", { class: "rr-review__hide" }, hide, h("span", { text: "Hide names" })),
        h("div", { class: "rr-review__foot" }, h("span"), add)));

    var panel = h("details", { class: "bs-card bs-invites rr-review" },
      h("summary", { class: "bs-invites__head" },
        h("span", { class: "bs-label", text: "Review the prompts" }),
        count,
        h("span", { class: "bs-invites__warn", text: "Shows tonight's prompts. Don't open while screen-sharing." })),
      h("p", { class: "bs-invites__hint",
               text: "Nobody's name is on these. Tag the players' prompts: Fascinating ones get played " +
                     "most, Bland ones only to fill the rounds, Leave out never. Built-in prompts count " +
                     "as Mid ground. Tick Hide names on anything too personal: its reveal shows the " +
                     "numbers, never who said what. Tidy the wording if it needs it; the author sees your version." }),
      onlyTodo.node, withDeck.node, adder, list);
    panelsEl.appendChild(panel);
    return { panel: panel, list: list, count: count, onlyTodo: onlyTodo.input, withDeck: withDeck.input,
             clearAdd: function () { fields.clear(); hide.checked = false; } };
  }

  var review = buildReview();

  function tagButtons(item) {
    return h("div", { class: "rr-review__tags", role: "group", "aria-label": "Tag" },
      TAGS.map(function (tag) {
        var on = item.tag === tag.id;
        return h("button", {
          class: "rr-tagbtn rr-tagbtn--" + tag.id, type: "button", text: tag.label,
          "aria-pressed": on ? "true" : "false",
          onclick: function () { host("tag", { prompt: item.id, tag: on ? null : tag.id }); }
        });
      }));
  }

  function sourceText(item) {
    return item.source === "player" ? "A player's" : item.source === "host" ? "Yours"
      : item.spicy ? "Built-in, spicy" : "Built-in";
  }

  function reviewItem(item) {
    var p = item.payload;
    var hide = h("input", { type: "checkbox" });
    hide.checked = !!p.hide_names;
    hide.addEventListener("change", function () {
      var next = {};
      Object.keys(p).forEach(function (k) { next[k] = p[k]; });
      next.hide_names = hide.checked;
      host("edit", { prompt: item.id, payload: next });
    });
    return h("div", { class: "rr-review__item" + (needsTag(item) ? " is-todo" : "") },
      h("div", { class: "rr-review__meta" },
        h("span", { class: "bs-sticker rr-kind rr-kind--" + p.kind, text: p.kind === "split" ? "Split" : "Scale" }),
        h("span", { class: "rr-review__source", text: sourceText(item) })),
      h("p", { class: "rr-review__q", text: p.text }),
      RR.sides(p),
      tagButtons(item),
      h("div", { class: "rr-review__foot" },
        h("label", { class: "rr-review__hide" }, hide, h("span", { text: "Hide names" })),
        item.edited ? h("span", { class: "rr-review__edited", text: "You changed this" }) : null,
        h("span", { class: "rr-review__actions" },
          item.source === "host" ? h("button", { class: "bs-btn bs-btn--inline rr-btn--quiet", type: "button",
            text: "Delete", onclick: function () {
              if (window.confirm("Delete this prompt of yours?")) host("delete_prompt", { prompt: item.id });
            } }) : null,
          h("button", { class: "bs-btn bs-btn--inline", type: "button", text: "Edit",
                        onclick: function () { editing = item.id; paintReview(live, true); } }))));
  }

  function editForm(item) {
    var p = item.payload;
    var fields = promptFields(p, { kindFixed: true });
    function close() { editing = null; paintReview(live, true); }
    return h("div", { class: "rr-review__item rr-review__form" },
      fields.nodes,
      h("div", { class: "rr-review__foot" },
        h("button", { class: "bs-btn bs-btn--inline", type: "button", text: "Cancel", onclick: close }),
        h("button", { class: "bs-btn bs-btn--inline bs-btn--go", type: "button", text: "Save",
                      onclick: function () {
                        host("edit", { prompt: item.id, payload: fields.read(p.hide_names) });
                        close();
                      } })));
  }

  function paintReview(s, force) {
    review.panel.hidden = s.phase !== "lobby";
    if (s.phase !== "lobby") { editing = null; return; }
    var bank = s.review || [];
    if (pendingAdd && bank.some(function (i) { return i.source === "host" && i.payload.text === pendingAdd; })) {
      pendingAdd = null;
      review.clearAdd();
    }
    var todo = bank.filter(needsTag).length;
    var players = bank.filter(function (i) { return i.source === "player"; }).length;
    review.count.textContent = todo ? todo + " of " + players + " to review"
      : players ? "all " + players + " reviewed" : "no player prompts yet";
    if (!force && editing && bank.some(function (i) { return i.id === editing; })) return;
    var shown = bank.filter(function (i) {
      if (i.id === editing) return true;
      if (review.onlyTodo.checked && !needsTag(i)) return false;
      return review.withDeck.checked || i.source !== "deck";
    });
    P.mount(review.list, shown.length ? shown.map(function (i) {
      return i.id === editing ? editForm(i) : reviewItem(i);
    }) : [h("p", { class: "bs-invites__hint",
                   text: bank.length ? "Nothing to show with these filters." : "Prompts appear here as players write them." })]);
  }

  /* ---------------------------------------------------------------- live -- */

  /* The room's beats, for the call: the clock starting, each lock, the
     clock closing, each reveal, the end. */
  function cue(before, after) {
    if (!before) return;
    if (before.phase !== after.phase || before.round !== after.round) {
      var sound = { answering: "turn", room: "pop", guesses: "stamp", final: "fanfare" }[after.phase];
      if (sound) P.play(sound);
      return;
    }
    if (after.phase !== "answering") return;
    if (after.clock.closed && !before.clock.closed) P.play("stamp");
    else if (after.locked > before.locked) P.play("pop");
  }

  socket = P.connect(SLUG, "as=host", {
    onState: function (state) {
      cue(live, state);
      live = state;
      render();
      paintReview(state, false);
    },
    onError: P.toast,
    onClosed: function (code) {
      P.toast(code === P.CLOSE.SUPERSEDED ? "The host screen opened in another tab."
                                         : "Sign in with the host key again.");
    }
  });
})();
