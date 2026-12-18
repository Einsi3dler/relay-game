/* HIVE MIND — the host's screen, which is the shared screen.
 *
 * The host runs the game and never plays. They are on the group call and
 * probably sharing this page, so the server gives it no more than a player
 * (backend/hmroom.py): while the clock runs, only who has saved and who is
 * done; while sorting, each distinct spelling once, with no names and no
 * counts. This page adds the buttons that move the game on
 * (docs/HIVE_MIND.md §0.1, §10.2):
 *
 *   lobby      Rounds tonight, Spicy prompts, the join card, Start the game
 *   prompt     Skip, Open answers
 *   answering  the honeycomb meter, +15 s, Close now
 *   sorting    the board: tap one answer, then another, to merge; tap a
 *              spelling to split it out; Strike, Unstrike, Split all, Undo;
 *              one-tap Merge on a suggestion; Reveal
 *   reveal     the combs land by themselves; then the scores and Next round
 *   waiting    Try again, once enough players are back
 *
 * and the safety valves every party game has: Remove (lobby), Mark gone
 * (mid-game), Reset the room with Undo, New game night.
 *
 * The prompt review lives in a folded panel outside the part of the page
 * that redraws, so an edit in progress survives somebody joining, and it is
 * labelled as unsafe while screen-sharing: the players' prompts are in it.
 * It carries no names: the server never says who wrote which.
 *
 * Player strings only ever go in through textContent. No build step. Needs
 * party-common.js and hivemind-common.js loaded first.
 */
(function () {
  "use strict";

  var SLUG = "hivemind";
  var P = window.Party;
  var Hive = window.Hive;
  var h = P.h;
  var TAGS = [                // PARTY_TAGS, best first; "out" is never played
    { id: "fascinating", label: "Fascinating" },
    { id: "mid", label: "Mid ground" },
    { id: "bland", label: "Bland" },
    { id: "out", label: "Leave out" }
  ];
  var PLAYED = { fascinating: true, mid: true, bland: true };

  var root = document.getElementById("host");
  var panelsEl = document.getElementById("panels");
  var socket = null;
  var live = null;
  var picked = null;          // the chip tapped first, waiting for a second tap to merge

  document.getElementById("mute-slot").replaceWith(P.muteButton());

  function host(action, fields) { if (socket) socket.host(action, fields); }

  function plural(n, one, many) { return n + " " + (n === 1 ? one : many); }

  function clean(text) { return String(text || "").replace(/\s+/g, " ").trim(); }

  function bigButton(text, action, enabled) {
    return h("button", { "class": "bs-btn bs-btn--go", type: "button", disabled: !enabled,
                         text: text, onclick: function () { host(action); } });
  }

  function hint(text) { return h("p", { "class": "bs-missing", text: text }); }

  /* ----------------------------------------------------------- the lobby -- */

  function roundsSetting(s) {
    return (s.settings && s.settings.rounds) || s.limits.rounds_default;
  }

  /* Rounds tonight. Buttons, not a text box: the lobby redraws on every
     join, and a box would lose the cursor mid-number. */
  function roundsCard(s) {
    var n = roundsSetting(s);
    var most = s.limits.rounds_max;
    function stepBy(delta) {
      var next = Math.max(1, Math.min(most, n + delta));
      return h("button", { "class": "bs-btn bs-btn--inline hm-rounds__step", type: "button",
                           text: (delta > 0 ? "+" : "−") + Math.abs(delta),
                           "aria-label": (delta > 0 ? "Add " : "Take away ") + Math.abs(delta),
                           disabled: next === n,
                           onclick: function () { host("rounds", { rounds: next }); } });
    }
    return h("div", { "class": "bs-card hm-rounds" },
      h("span", { "class": "bs-label", text: "Rounds tonight" }),
      h("div", { "class": "hm-rounds__row" },
        stepBy(-5), stepBy(-1),
        h("span", { "class": "hm-rounds__num", text: String(n), "aria-live": "polite" }),
        stepBy(1), stepBy(5)),
      h("p", { "class": "bs-joincard__hint",
               text: "About a minute and a half a round. The last one counts double." }));
  }

  function spicyCard(s) {
    var on = !!s.spicy;
    return h("div", { "class": "bs-card hm-toggle" },
      h("div", { "class": "hm-toggle__text" },
        h("span", { "class": "bs-label", text: "Spicy prompts" }),
        h("p", { "class": "bs-joincard__hint",
                 text: on ? "In: the cheeky built-in ones can come up tonight."
                          : "Out: only the family-friendly built-in ones. Yours and the players' always count." })),
      h("button", { "class": "hm-toggle__btn", type: "button", "aria-pressed": on ? "true" : "false",
                    text: on ? "In" : "Out", "aria-label": "Spicy prompts: " + (on ? "in" : "out"),
                    onclick: function () { host("spicy", { on: !on }); } }));
  }

  function needsTag(item) { return item.source !== "deck" && !item.tag; }

  function playable(s, item) {
    return !!PLAYED[item.tag] && !(item.source === "deck" && item.spicy && !s.spicy);
  }

  function lobby(s) {
    var bank = s.review || [];
    var toReview = bank.filter(needsTag).length;
    var canPlay = bank.filter(function (item) { return playable(s, item); }).length;
    var joined = (s.players || []).length;
    var least = s.limits.min_players;
    var ready = joined >= least && s.here >= least && canPlay > 0;
    var why = joined < least ? "You need at least " + least + " players."
      : s.here < least ? "At least " + least + " players need to be online to start."
      : !canPlay ? "Every prompt is marked Leave out. Tag some to play them."
      : "Ready. Tonight plays " + Math.min(roundsSetting(s), canPlay) + " rounds" +
        (toReview ? ". " + plural(toReview, "player prompt is", "player prompts are") +
                    " still to review, and won't be played until tagged." : ".");
    return [
      P.title("The lobby"),
      P.joinCard(SLUG, s.code, "Share this in the group chat, a day early if you like: the code " +
        "stays the same until you start a new game night. Players sign in to Game Night, enter " +
        "the code, and can write up to " + s.limits.prompts_per_player + " prompts each."),
      roundsCard(s),
      spicyCard(s),
      h("div", { "class": "bs-head" },
        h("span", { "class": "bs-sticker", text: plural(joined, "player", "players") + " in" }),
        h("span", { "class": "hm-online", text: s.here + " online" })),
      P.roster(s, { onRemove: function (p) { host("remove", { player: p.id }); },
                    removeNote: "Their prompts go too." }),
      bigButton("Start the game", "start", ready),
      hint(why)
    ];
  }

  /* ------------------------------------------------------------- a round -- */

  function headline(s) {
    return h("h1", { "class": "bs-title hm-headline", text: s.prompt || "" });
  }

  function rosterIn(s) {
    return P.roster(s, { onGone: function (p) { host("drop", { player: p.id }); } });
  }

  function promptStage(s) {
    return [
      Hive.head(s),
      headline(s),
      P.sub(s.final_round ? "The last round. Every point in it counts double." :
            "Read it out, then open answers. Everyone gets " + s.limits.answer_seconds + " seconds."),
      h("div", { "class": "hm-hostrow" },
        h("button", { "class": "bs-btn bs-btn--ghost", type: "button", text: "Skip",
                      disabled: !s.can_skip,
                      onclick: function () { host("skip"); } }),
        bigButton("Open answers", "open", true)),
      s.can_skip ? null : hint("No other prompt is left to swap in, so this one plays."),
      s.round > 1 ? P.leaderboard(s, "Scores") : null,
      rosterIn(s)
    ];
  }

  function answering(s) {
    var here = (s.players || []).filter(function (p) { return p.connected; });
    var waiting = here.filter(function (p) { return !p.done; }).length;
    return [
      Hive.head(s),
      headline(s),
      P.clock(s.clock.left, "bs-clock--big"),
      Hive.honeycomb(s),
      h("div", { "class": "hm-hostrow" },
        h("button", { "class": "bs-btn bs-btn--ghost", type: "button",
                      text: "+" + s.limits.extend_seconds + " s",
                      onclick: function () { host("extend"); } }),
        h("button", { "class": "bs-btn bs-btn--go", type: "button", text: "Close now",
                      onclick: function () {
                        if (!waiting || window.confirm("Close the answers now? " +
                            plural(waiting, "player isn't", "players aren't") +
                            " done. Whatever they've saved so far still counts.")) host("close");
                      } })),
      hint("The clock closes by itself once everyone online is done. Nobody's answer shows until the sort."),
      rosterIn(s)
    ];
  }

  /* ------------------------------------------------------------ the sort -- */

  function chipById(sort, id) {
    return (sort.chips || []).filter(function (c) { return c.id === id; })[0] || null;
  }

  /* Tap one answer, then another, to merge them. Tap the same one again to
     let go. */
  function tap(chip) {
    if (picked === null) { picked = chip.id; render(); return; }
    if (picked === chip.id) { picked = null; render(); return; }
    var first = picked;
    picked = null;
    host("merge", { a: first, b: chip.id });
    render();
  }

  function chipNode(chip) {
    var isPicked = picked === chip.id;
    var states = [chip.struck ? "struck" : null, chip.marked ? "worth a look" : null,
                  isPicked ? "picked" : null].filter(Boolean);
    return h("li", { "class": "hm-chip" + (isPicked ? " is-picked" : "") +
                              (chip.struck ? " is-struck" : "") + (chip.marked ? " is-marked" : "") },
      h("button", { "class": "hm-chip__pick", type: "button",
                    "aria-pressed": isPicked ? "true" : "false",
                    "aria-label": chip.label + (states.length ? ", " + states.join(", ") : ""),
                    onclick: function () { tap(chip); } },
        h("span", { "class": "hm-chip__label", text: chip.label })),
      chip.struck ? h("span", { "class": "hm-chip__struck", text: "Struck" }) : null,
      chip.marked ? h("span", { "class": "bs-sticker hm-chip__look", text: "Worth a look" }) : null,
      chip.spellings.length > 1
        ? h("ul", { "class": "hm-chip__spellings", "aria-label": "Spellings in " + chip.label },
            chip.spellings.map(function (sp) {
              return h("li", null, h("button", {
                "class": "hm-spelling", type: "button", text: sp,
                "aria-label": "Split " + sp + " out of " + chip.label,
                onclick: function () { picked = null; host("split", { chip: chip.id, spelling: sp }); }
              }));
            }))
        : null);
  }

  /* What the picked answer can do besides merging. */
  function pickBar(sort) {
    var chip = picked && chipById(sort, picked);
    if (!chip) return null;
    return h("div", { "class": "hm-pickbar", role: "status" },
      h("p", { "class": "hm-pickbar__text" },
        h("span", { text: "Picked: " }),
        h("b", { text: chip.label }),
        h("span", { text: chip.struck ? ". Unstrike it to merge it with anything."
                                       : ". Tap another answer to merge them." })),
      h("div", { "class": "hm-pickbar__tools" },
        h("button", { "class": "bs-btn bs-btn--inline", type: "button",
                      text: chip.struck ? "Unstrike" : "Strike",
                      onclick: function () { picked = null; host(chip.struck ? "unstrike" : "strike", { chip: chip.id }); } }),
        chip.spellings.length > 1
          ? h("button", { "class": "bs-btn bs-btn--inline", type: "button", text: "Split all",
                          onclick: function () { picked = null; host("split", { chip: chip.id }); } })
          : null,
        h("button", { "class": "bs-btn bs-btn--inline hm-btn--quiet", type: "button", text: "Let go",
                      onclick: function () { picked = null; render(); } })));
  }

  function suggestions(sort) {
    var list = sort.suggestions || [];
    if (!list.length) return null;
    return h("div", { "class": "bs-card hm-suggest" },
      h("span", { "class": "bs-label", text: "Same answer?" }),
      h("ul", { "class": "hm-suggest__list" }, list.map(function (sg) {
        return h("li", { "class": "hm-suggest__item" },
          h("span", { "class": "hm-suggest__pair", text: sg.spellings[0] + " + " + sg.spellings[1] + "?" }),
          h("button", { "class": "bs-btn bs-btn--inline bs-btn--go", type: "button", text: "Merge",
                        "aria-label": "Merge " + sg.spellings[0] + " and " + sg.spellings[1],
                        onclick: function () { picked = null; host("merge", { a: sg.a, b: sg.b }); } }));
      })));
  }

  function sorting(s) {
    var sort = s.sort || { chips: [], suggestions: [] };
    if (picked && !chipById(sort, picked)) picked = null;
    var chips = sort.chips || [];
    var marked = chips.filter(function (c) { return c.marked && !c.struck; }).length;
    return [
      Hive.head(s),
      Hive.promptCard(s),
      P.title("The sort"),
      P.sub(chips.length
        ? "Every answer once, no names, no counts. Tap one, then another, to merge them. Tap a spelling to split it out." +
          (marked ? " " + plural(marked, "answer is", "answers are") + " worth a look." : "")
        : "Nobody answered this round. Reveal it and move on."),
      suggestions(sort),
      pickBar(sort),
      chips.length ? h("ul", { "class": "hm-board" }, chips.map(chipNode)) : null,
      h("div", { "class": "hm-hostrow" },
        h("button", { "class": "bs-btn bs-btn--ghost", type: "button", text: "Undo",
                      disabled: !sort.can_undo,
                      onclick: function () { picked = null; host("undo"); } }),
        bigButton("Reveal", "reveal", true)),
      hint("Every answer counts unless you strike it. Worth a look means the dictionary doesn't know it, not that it's wrong."),
      rosterIn(s)
    ];
  }

  /* ---------------------------------------------------------- the reveal -- */

  function landed(groups) {
    P.play(groups.some(function (g) { return g.hive; }) ? "stamp" : "pop");
  }

  function revealStage(s) {
    var shown = Hive.reveal(s, { onLand: landed, onFinish: render });
    var nodes = [Hive.head(s), headline(s), shown.node];
    if (shown.finished) {
      nodes.push(Hive.struckCard(s));
      nodes.push(P.leaderboard(s, "Scores"));
      nodes.push(bigButton(s.final_round ? "Final scores" : "Next round", "next", true));
    } else {
      nodes.push(hint("The answers are landing..."));
    }
    nodes.push(rosterIn(s));
    return nodes;
  }

  /* ------------------------------------------------------- waiting, final -- */

  function waitingStage(s) {
    var least = s.limits.min_players;
    return [
      P.title("Waiting for players"),
      P.sub(s.here >= least
        ? plural(s.here, "player is", "players are") + " online again. Try again to carry on."
        : "Fewer than " + least + " players are online. Ask people to open the game again, then press Try again."),
      rosterIn(s),
      bigButton("Try again", "next", true),
      P.leaderboard(s, "Scores")
    ];
  }

  function joinNames(names) {
    return names.length <= 2 ? names.join(" and ")
      : names.slice(0, -1).join(", ") + " and " + names[names.length - 1];
  }

  function finalStage(s) {
    var names = (s.winners || []).map(function (id) { return P.nameOf(s, id); });
    var best = (s.standings || [])[0];
    var points = best ? plural(best.total, "point", "points") : "";
    return [
      P.burst("GAME OVER"),
      P.title(names.length > 1 ? "Joint winners" : "The winner", true),
      P.sub(!names.length ? "Nobody" : names.length > 1 ? joinNames(names) + ", on " + points + " each."
                                     : names[0] + ", with " + points + ".", true),
      P.leaderboard(s, "Final scores")
    ];
  }

  /* -------------------------------------------------------------- render -- */

  function screen(s) {
    if (s.phase === "lobby") return lobby(s);
    if (s.phase === "prompt") return promptStage(s);
    if (s.phase === "answering") return answering(s);
    if (s.phase === "sorting") return sorting(s);
    if (s.phase === "reveal") return revealStage(s);
    if (s.phase === "final") return finalStage(s);
    return waitingStage(s);
  }

  function render() {
    var s = live;
    if (!s) return;
    if (s.phase !== "sorting") picked = null;
    if (s.phase !== "reveal") Hive.idle();
    P.mount(root, [P.undoBar(s, host)].concat(screen(s), [
      P.hostFoot(s, host, { undoSeconds: s.limits.undo_seconds, clears: "every prompt" })
    ]));
  }

  /* -------------------------------------------------------------- review -- */

  var editing = null;       // id of the prompt with its edit form open
  var pendingAdd = null;    // the text of a prompt just added, until it shows up
  var reviewShown = null;   // what the list was last drawn from, to skip identical redraws

  function checkbox(label, onChange) {
    var input = h("input", { type: "checkbox" });
    input.addEventListener("change", function () { onChange(input.checked); });
    return { input: input, node: h("label", { "class": "hm-review__filter" }, input, h("span", { text: label })) };
  }

  function promptField(value, label) {
    var field = h("textarea", { "class": "bs-field hm-review__field", rows: "2",
                                maxlength: String(live ? live.limits.prompt : 100),
                                placeholder: "Name something…", "aria-label": label });
    field.value = value || "";
    field.addEventListener("keydown", function (event) {
      if (event.key === "Enter") event.preventDefault();       // one line
    });
    return field;
  }

  function buildReview() {
    var count = h("span", { "class": "hm-review__count" });
    var list = h("div", { "class": "hm-review__list" });
    var onlyTodo = checkbox("Only the ones still to review", function () { if (live) paintReview(live, true); });
    var withDeck = checkbox("Show the built-in prompts", function () { if (live) paintReview(live, true); });

    var field = promptField("", "Your own prompt");
    var add = h("button", { "class": "bs-btn bs-btn--inline bs-btn--go", type: "button", text: "Add it",
      onclick: function () {
        var text = clean(field.value);
        if (!text) { P.toast("Write the prompt first."); return; }
        pendingAdd = text;
        host("add_prompt", { payload: { text: text } });
      } });
    var adder = h("details", { "class": "hm-review__add" },
      h("summary", { "class": "hm-review__addhead", text: "Write your own" }),
      h("div", { "class": "hm-review__item hm-review__form" },
        h("span", { "class": "bs-label", text: "Prompt" }), field,
        h("div", { "class": "hm-review__foot" }, h("span"), add)));

    var panel = h("details", { "class": "bs-card bs-invites hm-review" },
      h("summary", { "class": "bs-invites__head" },
        h("span", { "class": "bs-label", text: "Review the prompts" }),
        count,
        h("span", { "class": "bs-invites__warn", text: "The players' prompts are in here. Don't open while screen-sharing." })),
      h("p", { "class": "bs-invites__hint",
               text: "Nobody's name is on these. Tag the players' prompts: Fascinating ones get played " +
                     "most, Bland ones only to fill the rounds, Leave out never. Built-in prompts count " +
                     "as Mid ground. Tidy the wording if it needs it; the author sees your version." }),
      onlyTodo.node, withDeck.node, adder, list);
    panelsEl.appendChild(panel);
    return { panel: panel, list: list, count: count, onlyTodo: onlyTodo.input, withDeck: withDeck.input,
             field: field, clearAdd: function () { field.value = ""; } };
  }

  var review = buildReview();

  function tagButtons(item) {
    return h("div", { "class": "hm-review__tags", role: "group", "aria-label": "Tag" },
      TAGS.map(function (tag) {
        var on = item.tag === tag.id;
        return h("button", {
          "class": "hm-tagbtn hm-tagbtn--" + tag.id, type: "button", text: tag.label,
          "aria-pressed": on ? "true" : "false",
          onclick: function () { host("tag", { prompt: item.id, tag: on ? null : tag.id }); }
        });
      }));
  }

  function sourceText(s, item) {
    return item.source === "player" ? "A player's" : item.source === "host" ? "Yours"
      : item.spicy ? (s.spicy ? "Built-in, spicy" : "Built-in, spicy: out tonight") : "Built-in";
  }

  function reviewItem(s, item) {
    return h("div", { "class": "hm-review__item" + (needsTag(item) ? " is-todo" : "") },
      h("span", { "class": "hm-review__source", text: sourceText(s, item) }),
      h("p", { "class": "hm-review__q", text: item.payload.text }),
      tagButtons(item),
      h("div", { "class": "hm-review__foot" },
        item.edited ? h("span", { "class": "hm-review__edited", text: "You tidied this" }) : h("span"),
        h("span", { "class": "hm-review__actions" },
          item.source === "host" ? h("button", { "class": "bs-btn bs-btn--inline hm-btn--quiet", type: "button",
            text: "Delete", onclick: function () {
              if (window.confirm("Delete this prompt of yours?")) host("delete_prompt", { prompt: item.id });
            } }) : null,
          h("button", { "class": "bs-btn bs-btn--inline", type: "button", text: "Edit",
                        onclick: function () { editing = item.id; paintReview(live, true); } }))));
  }

  function editForm(item) {
    var field = promptField(item.payload.text, "Prompt");
    function close() { editing = null; paintReview(live, true); }
    return h("div", { "class": "hm-review__item hm-review__form" },
      h("span", { "class": "bs-label", text: "Prompt" }), field,
      h("div", { "class": "hm-review__foot" },
        h("button", { "class": "bs-btn bs-btn--inline", type: "button", text: "Cancel", onclick: close }),
        h("button", { "class": "bs-btn bs-btn--inline bs-btn--go", type: "button", text: "Save",
                      onclick: function () {
                        var text = clean(field.value);
                        if (!text) { P.toast("Write the prompt first."); return; }
                        host("edit", { prompt: item.id, payload: { text: text } });
                        close();
                      } })));
  }

  function paintReview(s, force) {
    review.panel.hidden = s.phase !== "lobby";
    if (s.phase !== "lobby") { editing = null; reviewShown = null; return; }
    review.field.maxLength = s.limits.prompt;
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
    // The deck alone is 150 prompts: skip a redraw that would change nothing
    // (somebody joining, a clock tick).
    var key = JSON.stringify([bank, s.spicy, editing, review.onlyTodo.checked, review.withDeck.checked]);
    if (!force && key === reviewShown) return;
    reviewShown = key;
    var shown = bank.filter(function (i) {
      if (i.id === editing) return true;
      if (review.onlyTodo.checked && !needsTag(i)) return false;
      return review.withDeck.checked || i.source !== "deck";
    });
    P.mount(review.list, shown.length ? shown.map(function (i) {
      return i.id === editing ? editForm(i) : reviewItem(s, i);
    }) : [h("p", { "class": "bs-invites__hint",
                   text: bank.length ? "Nothing to show with these filters." : "Prompts appear here as players write them." })]);
  }

  /* ---------------------------------------------------------------- live -- */

  /* The room's beats, for the call: answers opening, each Done, the sort,
     the end. The reveal's combs sound as they land (above). */
  function cue(before, after) {
    if (!before) return;
    if (before.phase !== after.phase || before.round !== after.round) {
      var sound = { answering: "turn", sorting: "stamp", final: "fanfare" }[after.phase];
      if (sound) P.play(sound);
      return;
    }
    if (after.phase !== "answering") return;
    var done = function (s) { return (s.players || []).filter(function (p) { return p.done; }).length; };
    if (done(after) > done(before)) P.play("pop");
  }

  socket = P.connect(SLUG, "as=host", {
    onState: function (state) {
      var moved = !live || live.phase !== state.phase || live.round !== state.round;
      cue(live, state);
      live = state;
      render();
      if (moved) window.scrollTo(0, 0);
      paintReview(state, false);
    },
    onError: P.toast,
    onClosed: function (code) {
      P.toast(code === P.CLOSE.SUPERSEDED ? "The host screen opened in another tab."
                                         : "Sign in with the host key again.");
    }
  });
})();
