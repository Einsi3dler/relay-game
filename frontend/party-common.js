/* PARTY GAMES — the socket, the seat, and the pieces every party game draws.
 *
 * Hive Mind, Read the Room and Short Fuse each talk to a PartyServer
 * (backend/partyserver.py) the way Bullshit Quiz talks to its own, so the
 * game-agnostic half of bullshit-common.js lives here once, as `Party`. A
 * game's own script adds its screens on top and decides nothing either.
 *
 * Holds no game state. The server sends each socket its own snapshot; a page
 * keeps the latest one and draws from it. If a snapshot ever carries
 * something the viewer may not see, the bug is on the server, and hiding it
 * here would not fix it.
 *
 * Every string from a player goes in through textContent, never as HTML
 * (tests/test_party_guards.py checks this file never writes HTML at all).
 *
 * Markup matches Bullshit Quiz's (frontend/party.css copies its components
 * under the same names), so a party page is built like bullshit.html: the
 * fonts, toon.css, party.css, the game's stylesheet, then this script and
 * the game's.
 *
 * No build step: a plain script hanging `Party` off `window`.
 */
(function (global) {
  "use strict";

  // Socket close codes the server uses on purpose (backend/protocol.py).
  var CLOSE = { UNKNOWN: 4404, SUPERSEDED: 4001, KICKED: 4403 };

  /* ------------------------------------------------------------ building -- */

  /* Build an element. `attrs` keys starting with "on" become listeners;
     `text` sets textContent; everything else is an attribute. */
  function h(tag, attrs) {
    var node = document.createElement(tag);
    var a = attrs || {};
    Object.keys(a).forEach(function (key) {
      var value = a[key];
      if (value === null || value === undefined || value === false) return;
      if (key === "text") node.textContent = value;
      else if (key === "class") node.className = value;
      else if (key.slice(0, 2) === "on") node.addEventListener(key.slice(2), value);
      else node.setAttribute(key, value === true ? "" : value);
    });
    for (var i = 2; i < arguments.length; i++) {
      var child = arguments[i];
      if (child === null || child === undefined || child === false) continue;
      if (Array.isArray(child)) child.forEach(function (c) { if (c) node.appendChild(c); });
      else node.appendChild(typeof child === "string" ? document.createTextNode(child) : child);
    }
    return node;
  }

  /* Replace what `root` holds with `nodes`, skipping empty slots. */
  function mount(root, nodes) {
    while (root.firstChild) root.removeChild(root.firstChild);
    (nodes || []).forEach(function (n) { if (n) root.appendChild(n); });
  }

  function title(text, center) {
    return h("h1", { class: "bs-title" + (center ? " bs-title--center" : ""), text: text });
  }

  function sub(text, center) {
    return h("p", { class: "bs-sub" + (center ? " bs-sub--center" : ""), text: text });
  }

  function nameOf(state, id) {
    var p = (state.players || []).filter(function (x) { return x.id === id; })[0];
    return p ? p.name : "Someone";
  }

  function signed(n) {
    return (n > 0 ? "+" : n < 0 ? "−" : "") + Math.abs(n);
  }

  function cap(text) { return text.charAt(0).toUpperCase() + text.slice(1); }

  function ordinal(n) {
    var tail = n % 100 >= 11 && n % 100 <= 13 ? "th" : ["th", "st", "nd", "rd"][n % 10] || "th";
    return n + tail;
  }

  /* --------------------------------------------------------------- toast -- */

  /* A line at the foot of the screen for three seconds. Uses the page's
     #toast if it has one, and makes one if not. */
  var toastTimer = null;
  function toast(text) {
    var el = document.getElementById("toast");
    if (!el) {
      el = h("div", { class: "bs-toast", id: "toast", role: "status", "aria-live": "polite" });
      document.body.appendChild(el);
    }
    el.textContent = text;
    el.hidden = false;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(function () { el.hidden = true; }, 3200);
  }

  /* ---------------------------------------------------------------- REST -- */

  /* fetch, as JSON both ways. A refusal rejects with an Error whose message
     is for the player; refusals the page turns into a screen also carry
     `reason` ("signed_out", "not_joined"), `account` and `locked`. */
  function api(method, path, body) {
    return fetch(path, {
      method: method,
      headers: body ? { "Content-Type": "application/json" } : {},
      body: body ? JSON.stringify(body) : undefined
    }).then(function (res) {
      return res.json().catch(function () { return {}; }).then(function (data) {
        if (!res.ok) {
          var detail = data.detail || "Something went wrong.";
          var err = new Error(typeof detail === "string" ? detail : detail.message);
          err.status = res.status;
          err.reason = typeof detail === "object" ? detail.reason : null;
          err.account = typeof detail === "object" ? detail.account : null;
          err.locked = typeof detail === "object" ? !!detail.locked : false;
          throw err;
        }
        return data;
      });
    });
  }

  /* -------------------------------------------------------------- socket -- */

  /* Open /ws/<slug>, and reopen it after a drop, backing off. `query` is
     "as=host" for the host page, "" for a player. handlers.onState(state)
     gets every snapshot; onError(text) every refusal (a toast if absent);
     onClosed(code) a close that must not be retried (CLOSE.UNKNOWN: no seat,
     CLOSE.SUPERSEDED: opened somewhere newer, CLOSE.KICKED: the host took
     the seat away); onDrop() each drop before a retry; onEvent(msg) every
     lightweight event a game's server emits beside its snapshots (Short
     Fuse's live typing), ignored if absent.
     Returns { send(payload), host(action, fields), close() }. */
  function connect(slug, query, handlers) {
    var proto = location.protocol === "https:" ? "wss:" : "ws:";
    var url = proto + "//" + location.host + "/ws/" + slug + (query ? "?" + query : "");
    var socket = null;
    var retry = 0;
    var stopped = false;

    function open() {
      socket = new WebSocket(url);
      socket.onopen = function () { retry = 0; if (handlers.onOpen) handlers.onOpen(); };
      socket.onmessage = function (event) {
        var msg;
        try { msg = JSON.parse(event.data); } catch (e) { return; }
        if (msg.type === "state") handlers.onState(msg.state);
        else if (msg.type === "error") (handlers.onError || toast)(msg.error || "That did not work.");
        else if (handlers.onEvent && typeof msg.type === "string") handlers.onEvent(msg);
      };
      socket.onclose = function (event) {
        if (event.code === CLOSE.UNKNOWN || event.code === CLOSE.SUPERSEDED ||
            event.code === CLOSE.KICKED) {
          stopped = true;
          if (handlers.onClosed) handlers.onClosed(event.code);
          return;
        }
        if (stopped) return;
        if (handlers.onDrop) handlers.onDrop();
        retry = Math.min(retry + 1, 6);
        setTimeout(open, 400 * retry);
      };
    }

    function send(payload) {
      if (socket && socket.readyState === 1) socket.send(JSON.stringify(payload));
    }

    open();
    return {
      send: send,
      host: function (action, fields) {
        var msg = { type: "host", action: action };
        Object.keys(fields || {}).forEach(function (k) { msg[k] = fields[k]; });
        send(msg);
      },
      close: function () { stopped = true; if (socket) socket.close(); }
    };
  }

  /* ---------------------------------------------------- sign in and join -- */

  /* The code from a shared link (`/<slug>?code=K7QM`), tidied. */
  function codeFromLink() {
    return (new URLSearchParams(location.search).get("code") || "")
      .replace(/\s+/g, "").toUpperCase();
  }

  function me(slug) { return api("GET", "/api/" + slug + "/me"); }

  function join(slug, code) { return api("POST", "/api/" + slug + "/join", { code: code }); }

  /* The boot sequence every player page has: ask the server who this is,
     then call exactly one of on.seated(me), on.signedOut(), on.join() (not
     joined, lobby open) or on.late() (not joined, the game has started).
     Once seated the code has done its job, so it leaves the address bar. */
  function findSeat(slug, on) {
    me(slug).then(function (data) {
      if (codeFromLink()) history.replaceState(null, "", "/" + slug);
      on.seated(data);
    }, function (err) {
      if (err.reason === "signed_out") { on.signedOut(err); return; }
      if (err.reason === "not_joined") {
        if (err.locked) on.late(err); else on.join(err);
        return;
      }
      on.join(err);
      toast(err.message);
    });
  }

  /* Point the Sign in and Make an account links at the site's pages, with a
     way straight back here afterwards. */
  function signinLinks(signin, signup) {
    var back = "?next=" + encodeURIComponent(location.pathname + location.search);
    signin.href = "/login" + back;
    signup.href = "/signup" + back;
  }

  /* Wire a join form: an input named "code", a .bs-error and a submit
     button (bullshit.html's #join-form). onJoined(me) runs once the seat is
     made. Returns { reset() } to call each time the join screen is shown:
     it fills in the code from the link and clears the last error. */
  function joinForm(slug, form, onJoined) {
    var input = form.querySelector("[name=code]");
    var error = form.querySelector(".bs-error");
    var button = form.querySelector("button");
    form.addEventListener("submit", function (event) {
      event.preventDefault();
      button.disabled = true;
      error.textContent = "";
      var done = function () { button.disabled = false; };
      join(slug, input.value).then(function (data) {
        // Plain /<slug> finds the seat from now on.
        history.replaceState(null, "", "/" + slug);
        onJoined(data);
      }, function (err) {
        error.textContent = err.message;
      }).then(done, done);
    });
    return {
      reset: function () {
        var linked = codeFromLink();
        if (linked && !input.value) input.value = linked;
        error.textContent = "";
        if (!input.value) input.focus();
      }
    };
  }

  /* -------------------------------------------------------------- clocks -- */

  /* Countdowns arrive as seconds left when the snapshot was made. Each turns
     into an end time on this device's clock, and one timer repaints them
     all, so the seconds tick down without the server sending anything. The
     server still decides when time is up. `extra` adds a class:
     "bs-clock--big" on its own, "bs-clock--talk" in a card. */
  function clock(seconds, extra) {
    var node = h("span", { class: "bs-clock" + (extra ? " " + extra : ""), role: "timer" });
    node.setAttribute("data-ends", String(Date.now() + Math.max(0, seconds || 0) * 1000));
    paintClock(node);
    return node;
  }

  function paintClock(node) {
    var left = Math.max(0, Math.ceil((Number(node.getAttribute("data-ends")) - Date.now()) / 1000));
    node.textContent = Math.floor(left / 60) + ":" + ("0" + (left % 60)).slice(-2);
  }

  setInterval(function () {
    Array.prototype.forEach.call(document.querySelectorAll("[data-ends]"), paintClock);
  }, 250);

  /* -------------------------------------------------------------- pieces -- */

  /* "12 of 18 locked in", as a striped bar. */
  function meter(label, done, total) {
    var pct = total ? Math.round((done / total) * 100) : 0;
    return h("div", { class: "bs-card bs-card--meter" },
      h("div", { class: "bs-meter__row" },
        h("span", { class: "bs-label", text: label }),
        h("span", { class: "bs-meter__num", text: done + " of " + total })),
      h("div", { class: "bs-meter", role: "progressbar", "aria-label": label,
                 "aria-valuemin": "0", "aria-valuemax": String(total),
                 "aria-valuenow": String(done) },
        h("span", { class: "bs-meter__fill", style: "width:" + pct + "%" })));
  }

  /* Standings from state.players (each with a `total`), best first. */
  function leaderboard(state, heading) {
    var rows = (state.players || []).slice().sort(function (a, b) {
      return b.total - a.total || a.name.localeCompare(b.name);
    });
    return h("div", { class: "bs-card bs-board" },
      h("span", { class: "bs-label", text: heading || "Scores" }),
      h("ol", { class: "bs-board__list" }, rows.map(function (p) {
        return h("li", { class: p.id === state.you ? "is-you" : null },
          h("span", { class: "bs-board__name", text: p.name + (p.id === state.you ? " (you)" : "") }),
          h("span", { class: "bs-board__total", text: String(p.total) }));
      })));
  }

  /* Your points this round, big. `parts` are short phrases for the line
     under it ("Unique answer", "In the hive +6"). */
  function scoreLine(delta, parts) {
    return h("div", { class: "bs-card bs-card--line" + (delta > 0 ? " is-up" : delta < 0 ? " is-down" : "") },
      h("p", { class: "bs-line__delta", text: signed(delta) }),
      parts && parts.length ? h("p", { class: "bs-line__parts", text: parts.join(", ") }) : null);
  }

  /* The comic burst for a big moment ("YOU'RE IN!"). Decoration: it is
     hidden from screen readers, so the moment must also be said in text. */
  function burst(text) {
    return h("div", { class: "bs-burst", "aria-hidden": "true" }, h("span", { text: text }));
  }

  /* ------------------------------------------------------------ the host -- */

  /* The host's player chips. A solid dot when connected and a hollow one
     when away, with the word too, so colour is never the only sign.
     opts.tag(p): a short status ("locked", "thinking"); opts.done(p): fill
     the chip green; opts.onRemove(p) adds Remove (pass it in the lobby);
     opts.onGone(p) adds Mark gone (pass it mid-game). Both confirm first. */
  function roster(state, opts) {
    var o = opts || {};
    return h("ul", { class: "bs-roster" }, (state.players || []).map(function (p) {
      var away = !p.connected || p.reconnecting;
      var tag = p.reconnecting ? "reconnecting" : !p.connected ? "away" : o.tag ? o.tag(p) : "";
      var remove = o.onRemove
        ? h("button", {
            class: "bs-roster__gone", type: "button", text: "Remove",
            "aria-label": "Remove " + p.name + " from the lobby",
            onclick: function () {
              if (global.confirm("Remove " + p.name + " from the lobby?" +
                                 (o.removeNote ? " " + o.removeNote : "") +
                                 " They can join again with the code.")) o.onRemove(p);
            }
          })
        : null;
      var gone = o.onGone && (p.connected || p.reconnecting)
        ? h("button", {
            class: "bs-roster__gone", type: "button", text: "Mark gone",
            "aria-label": "Mark " + p.name + " as gone",
            onclick: function () {
              if (global.confirm("Mark " + p.name + " as gone? They keep their seat and their " +
                                 "score, and nobody waits for them. Use this if they've stopped " +
                                 "responding.")) o.onGone(p);
            }
          })
        : null;
      return h("li", { class: "bs-roster__item" + (o.done && o.done(p) ? " is-done" : "") +
                         (away ? " is-away" : "") },
        h("span", { class: "bs-roster__dot", "aria-hidden": "true" }),
        h("span", { class: "bs-roster__name", text: p.name }),
        tag ? h("span", { class: "bs-roster__tag", text: tag }) : null,
        gone, remove);
    }));
  }

  /* The code and link the host drops in the group chat, with Copy. The code
     only lets people in while the lobby is open. */
  function joinCard(slug, code, hint) {
    var link = location.origin + "/" + slug + "?code=" + encodeURIComponent(code || "");
    var linkBox = h("input", { class: "bs-field bs-joincard__link", type: "text", readonly: true,
                               "aria-label": "Join link" });
    linkBox.value = link;
    var copy = h("button", { class: "bs-btn bs-btn--inline", type: "button", text: "Copy link" });
    copy.addEventListener("click", function () {
      var done = function () { copy.textContent = "Copied"; };
      var fallback = function () { linkBox.select(); };
      if (navigator.clipboard) navigator.clipboard.writeText(link).then(done, fallback);
      else fallback();
    });
    return h("div", { class: "bs-card bs-joincard" },
      h("span", { class: "bs-label", text: "Join code" }),
      h("p", { class: "bs-joincard__code", text: code || "...." }),
      h("p", { class: "bs-joincard__hint",
               text: hint || "Share this in the group chat, a day early if you like: the code " +
                             "stays the same until you start a new game night. Players sign in " +
                             "to Game Night and enter the code." }),
      h("div", { class: "bs-joincard__row" }, linkBox, copy));
  }

  /* A folded, host-only panel (the prompt review). Build it once and put
     it outside the part of the page that redraws, so it does not snap shut
     whenever somebody joins; fill `body` on each snapshot. */
  function hostPanel(heading, warning) {
    var body = h("div", { class: "bs-roundlog__body" });
    var panel = h("details", { class: "bs-card bs-invites bs-roundlog" },
      h("summary", { class: "bs-invites__head" },
        h("span", { class: "bs-label", text: heading }),
        h("span", { class: "bs-invites__warn",
                    text: warning || "Host only. Don't open while screen-sharing." })),
      body);
    return { panel: panel, body: body };
  }

  /* "The room was reset. Undo", while the server still allows it. The
     server turns can_undo_reset off when the window closes, so there is no
     timer here. `host` is the socket's host(action) function. */
  function undoBar(state, host) {
    if (!state.can_undo_reset) return null;
    return h("div", { class: "bs-undo", role: "status" },
      h("span", { text: "The room was reset." }),
      h("button", { class: "bs-btn bs-btn--inline", type: "button", text: "Undo",
                    onclick: function () { host("undo_reset"); } }));
  }

  /* Reset the room (not in the lobby) and New game night, each confirmed.
     opts.undoSeconds: the window to promise (the game's *_UNDO_SECONDS);
     opts.clears: what else a new game night deletes ("every prompt"). */
  function hostFoot(state, host, opts) {
    var o = opts || {};
    var reset = state.phase === "lobby" ? null : h("button", {
      class: "bs-btn bs-btn--ghost bs-btn--small", type: "button", text: "Reset the room",
      onclick: function () {
        if (global.confirm("Reset the room? Scores are lost; the players stay. You'll have " +
                           (o.undoSeconds || 10) + " seconds to undo.")) host("reset");
      } });
    var fresh = h("button", {
      class: "bs-btn bs-btn--ghost bs-btn--small", type: "button", text: "New game night",
      onclick: function () {
        if (global.confirm("Start a new game night? Everyone is taken out" +
                           (o.clears ? ", " + o.clears + " is deleted," : "") +
                           " and there's a new join code. This can't be undone.")) host("new_game");
      } });
    return h("div", { class: "bs-hostfoot" }, reset, fresh);
  }

  /* --------------------------------------------------------- sound + buzz -- */

  /* Cartoon blips synthesised with Web Audio: no files to load, nothing to
     license. Browsers only allow sound after a tap, so the context is made
     lazily and resumed on the first interaction. Muting is remembered per
     browser for every party game, a convenience and nothing more, so
     storage failures are fine. */
  var MUTE_KEY = "party.muted";
  var audio = null;
  var muted = false;
  var muteListeners = [];
  try { muted = localStorage.getItem(MUTE_KEY) === "1"; } catch (e) { /* fine */ }

  function ctx() {
    if (muted) return null;
    if (!audio) {
      var Ctor = global.AudioContext || global.webkitAudioContext;
      if (!Ctor) return null;
      audio = new Ctor();
    }
    if (audio.state === "suspended") audio.resume();
    return audio;
  }

  function unlockAudio() { if (!muted) ctx(); }
  document.addEventListener("pointerdown", unlockAudio);
  document.addEventListener("keydown", unlockAudio);

  function isMuted() { return muted; }
  function onMute(fn) { if (typeof fn === "function") muteListeners.push(fn); }

  /* One note: a pitch slide with a quick decay. */
  function tone(freq, endFreq, start, length, type, volume) {
    var a = ctx();
    if (!a) return;
    var t = a.currentTime + start;
    var osc = a.createOscillator();
    var gain = a.createGain();
    osc.type = type || "square";
    osc.frequency.setValueAtTime(freq, t);
    osc.frequency.exponentialRampToValueAtTime(endFreq, t + length);
    gain.gain.setValueAtTime(volume || 0.08, t);
    gain.gain.exponentialRampToValueAtTime(0.0001, t + length);
    osc.connect(gain).connect(a.destination);
    osc.start(t);
    osc.stop(t + length + 0.02);
  }

  var SOUNDS = {
    pop: function () { tone(520, 880, 0, 0.09, "square", 0.07); },
    turn: function () { tone(660, 660, 0, 0.08, "triangle", 0.1); tone(990, 990, 0.1, 0.12, "triangle", 0.1); },
    stamp: function () { tone(140, 60, 0, 0.18, "sawtooth", 0.12); },
    right: function () { tone(784, 784, 0, 0.1, "triangle", 0.1); tone(1175, 1175, 0.11, 0.2, "triangle", 0.1); },
    wrong: function () { tone(220, 110, 0, 0.35, "sawtooth", 0.09); },
    fanfare: function () {
      [523, 659, 784, 1047].forEach(function (f, i) { tone(f, f, i * 0.12, 0.16, "square", 0.07); });
      tone(1047, 1568, 0.5, 0.4, "triangle", 0.09);
    }
  };

  /* "pop", "turn", "stamp", "right", "wrong" or "fanfare". */
  function play(name) {
    if (muted || !SOUNDS[name]) return;
    try { SOUNDS[name](); } catch (e) { /* audio is decoration */ }
  }

  function buzz(pattern) {
    if (muted || !navigator.vibrate) return;
    try { navigator.vibrate(pattern || [60, 40, 60]); } catch (e) { /* fine */ }
  }

  /* A small sticker button for the top bar. */
  function muteButton() {
    var button = h("button", { class: "bs-chip bs-mute", type: "button" });
    function paint() {
      button.textContent = muted ? "Sound off" : "Sound on";
      button.setAttribute("aria-pressed", muted ? "true" : "false");
    }
    button.addEventListener("click", function () {
      muted = !muted;
      try { localStorage.setItem(MUTE_KEY, muted ? "1" : "0"); } catch (e) { /* fine */ }
      paint();
      muteListeners.forEach(function (fn) { try { fn(muted); } catch (e) { /* fine */ } });
      if (!muted) play("pop");
    });
    paint();
    return button;
  }

  global.Party = {
    CLOSE: CLOSE,
    h: h, mount: mount, title: title, sub: sub, nameOf: nameOf, signed: signed,
    cap: cap, ordinal: ordinal, toast: toast,
    api: api, connect: connect,
    codeFromLink: codeFromLink, me: me, join: join, findSeat: findSeat,
    signinLinks: signinLinks, joinForm: joinForm,
    clock: clock, meter: meter, leaderboard: leaderboard, scoreLine: scoreLine, burst: burst,
    roster: roster, joinCard: joinCard, hostPanel: hostPanel, undoBar: undoBar, hostFoot: hostFoot,
    play: play, buzz: buzz, muteButton: muteButton,
    audioContext: ctx, isMuted: isMuted, onMute: onMute
  };
})(window);
