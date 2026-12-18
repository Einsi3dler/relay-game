"""PARTY GAMES over HTTP and one WebSocket: what each game's server is made of.

Hive Mind, Read the Room and Short Fuse run the way Bullshit Quiz does
(backend/bsserver.py, docs/PARTY_GAMES.md §2), and everything that is the
same in all three lives here once: the host door, joining with an account
and a code, the socket, a snapshot per viewer, the grace period for dropped
phones, the clocks, Reset with Undo and New game night. A game's server
module supplies its room and its own messages, and is a page long.

**Wiring a game.** A sketch of `backend/hmserver.py`:

    from backend import config, hmroom, hmrules, partybank, partyseats
    from backend.partyserver import PartyServer

    def clean_prompt(payload: dict) -> dict:      # the bank's validator
        problem = hmrules.prompt_problem(payload.get("text"))
        if problem:
            raise partyseats.Refused(problem)
        return {"text": hmrules.tidy(payload["text"])}

    store = partyseats.SeatStore("hivemind", code_length=config.HM_CODE_LENGTH)
    bank = partybank.PromptBank(store, per_seat=config.HM_PROMPTS_PER_PLAYER,
                                validate=clean_prompt,
                                deck=partybank.DATA_DIR / "hivemind_deck.json")

    def on_player(server, seat_id, msg):          # msg["type"] in player_moves
        if msg["type"] == "answer":
            server.room.answer(seat_id, msg.get("text"), server.now())
        else:
            server.room.done(seat_id, server.now())

    def on_host(server, action, msg):             # action in host_actions
        if action == "rounds":
            server.store.set_setting("rounds", partyseats.checked_int(
                msg.get("rounds"), 1, config.HM_ROUNDS_MAX,
                f"Pick between 1 and {config.HM_ROUNDS_MAX} rounds."))
        elif action == "start":
            rounds = server.store.setting("rounds", config.HM_ROUNDS_DEFAULT)
            server.room.start(server.bank.draw(rounds, server.room.rng), server.now())
        else:
            ...

    server = PartyServer(
        "hivemind", title="Hive Mind", store=store, bank=bank,
        make_room=hmroom.HiveRoom, host_key_env="RELAY_HIVEMIND_HOST_KEY",
        grace_seconds=config.HM_GRACE_SECONDS, tick_seconds=config.HM_TICK_SECONDS,
        undo_seconds=config.HM_UNDO_SECONDS, max_players=config.HM_MAX_PLAYERS,
        player_moves=("answer", "done"),
        host_actions=("rounds", "start", "open", "extend", "close", "reveal", "next"),
        on_player=on_player, on_host=on_host, refusals=(hmrules.SortRefused,))
    router = server.router            # main.py: app.include_router(hmserver.router)

    @router.get("/api/hivemind/deck-size")     # a game's own REST, if it needs any
    async def deck_size() -> dict: ...

main.py calls `server.startup()` from its lifespan (it opens the store) and
`server.shutdown()` on the way out (it stops the clock task).

**What a `PartyServer` serves**, with `<slug>` the game's slug:

    GET  /<slug>              the player page, `frontend/<slug>.html`. `?code=`
                              from the host's link pre-fills the join box.
    GET  /<slug>host          the host page, `frontend/<slug>host.html`, behind
                              the host key: `?key=` once, then a cookie. Without
                              either, a login form.
    POST /<slug>host          the login form: trades the key for the cookie.
    GET  /api/<slug>/me       this account's seat, or why not (below).
    POST /api/<slug>/join     {code}: seat this account. Lobby only.
    POST /api/<slug>/prompt   {slot, payload}: write one of your prompts, or
                              take it back with payload null. Lobby only; only
                              when the game has a bank.
    WS   /ws/<slug>           players by their Game Night session cookie; the
                              host with `?as=host` and the key (`&host_key=`)
                              or the cookie. One socket per viewer: a newer one
                              closes the older with CLOSE_SUPERSEDED.

`/me` and `/join` answer with the player's own view: `{id, name, joined,
account: {first_name, username}, locked}`, plus `prompts` (one entry per
slot: `{slot, written, payload?, edited?}`) and `prompts_max` when the game
has a bank. A refusal the page turns into a screen is an HTTP error whose
`detail` is `{message, reason, account, locked}`, reason "signed_out" (401)
or "not_joined" (404; `locked` says whether the lobby has closed, so the
page can say "The game has started"). A wrong code, a full room or a closed
lobby is a 400 with a plain `detail` string.

**The room** is the game's state machine, deliberately not a Match
(PARTY_GAMES.md §2.1), and it must satisfy `PartyRoom` below:

    phase: str
        "lobby" while people may join, be removed and write prompts. Every
        other value means the game has started; the server never reads more
        into it than that.
    refresh(seats: list[partyseats.Seat]) -> None
        Who holds a seat now. Called after a join or a removal and whenever a
        socket opens. In the lobby, add and drop seats to match; outside it,
        change nothing (the roster froze at the start).
    on_connect(seat_id) -> None
        Their socket opened (or they acted after the host marked them gone).
    on_drop(seat_id) -> None
        Their socket closed. Display only: phones drop the socket whenever
        the screen locks. Mark them reconnecting; change nothing else.
    on_disconnect(seat_id) -> None
        The leaving rule: the grace period ran out, or the host pressed Mark
        gone. They keep their seat and their score, and nobody waits on them
        from now on (each spec says what that means for its rounds).
    tick(now: float) -> bool
        Let the clocks run out. True if anything changed, so the server
        broadcasts.
    public(viewer: str | None, now: float) -> dict
        Everything `viewer` (a seat id, or None for the host's shared
        screen) may see right now, and nothing else: this is the security
        boundary (PARTY_GAMES.md §2.5). For the shared helpers in
        frontend/party-common.js, list people as `players`, each with `id`,
        `name`, `connected`, `reconnecting` and `total`.

All five calls take seat ids the room may not know (a seat that joined after
the start, one removed a moment ago) and must ignore them; each must be safe
to repeat. The room keeps no clock: everything time-based takes `now` from
the server (`server.now()`), whose clock a test may replace. `make_room`
builds one from the current seats: at first, on Reset, and on New game
night (with no seats).

**Messages on /ws/<slug>.** Every message is a JSON object with a "type".

    server -> client   {"type": "state", "state": {...}}   after every change
                       {"type": "error", "error": "..."}  to the sender only
                       {"type": <a game's event>, ...}    a hook's `emit`, below
    client -> server   {"type": "request_state"}, {"type": "heartbeat"}
                       {"type": "host", "action": "...", ...}  the host only
                       {"type": <one of player_moves>, ...}    players only

The state is `room.public(viewer, now)` with the server's keys added:
`you` (the seat id, or null for the host, unless the room set it), `is_host`;
for the host also `code`, `can_undo_reset` and `settings` (the saved
settings dict); in the lobby, with a bank, the host also gets `review` (the
blind list, partybank.PromptBank.review) and `spicy`, and each player gets
`mine` (their prompts, as in `/me`). Keep those names out of `public()`.

**Host actions handled here**, before the game's own:

    reset           back to the lobby with the same seats and code. The old
                    room is kept `undo_seconds` for "undo_reset", if it had
                    left the lobby; the host's `can_undo_reset` says so, and
                    a broadcast turns it off when the window closes.
    undo_reset      put it back.
    new_game        every seat and prompt cleared and a new code; every
                    player socket is closed with CLOSE_KICKED. Not undoable.
    remove          {player}: lobby only. Their socket is closed with
                    CLOSE_KICKED; they may join again with the code.
    drop            {player}: Mark gone, the leaving rule now. If they act
                    again from the page they are back (on_connect).
    with a bank, lobby only:
    tag             {prompt, tag}: one of PARTY_TAGS, or null.
    edit            {prompt, payload}: the host tidies a prompt.
    add_prompt      {payload}: one of the host's own, starting at Mid ground.
    delete_prompt   {prompt}: one of the host's own.
    spicy           {on}: spicy built-in prompts in or out tonight.

Anything else in `host_actions` goes to `on_host(server, action, msg)`, and
anything in `player_moves` to `on_player(server, seat_id, msg)`. Hooks
change the room (or the store) and return nothing; the server broadcasts
afterwards. A hook refuses with `partyseats.Refused`, or with any exception
type the game lists in `refusals` (a rules module's own, such as
`rrrules.Refused`): its message goes back to the sender as an error (or a
400 from `/prompt`) and nothing is broadcast. A bank's `validate` raises
`partyseats.Refused` itself, because the bank also reports it when loading
the deck. "host", "request_state" and "heartbeat" may not be player moves.
Hooks run under the server's lock, one message at a time.

**Lightweight events**, for news too small and too frequent for a snapshot
(Short Fuse's live typing: up to ten updates a second from each bomb holder,
docs/SHORT_FUSE.md §11). A hook calls `server.emit({"type": "typing", ...})`
and the event goes, as it is, to every socket (players and the host) once
the message is handled, after the state broadcast if there is one. So it
must hold only what every viewer may see. A player hook that returns
`False` says nothing anybody's snapshot shows has changed: the server then
sends no state at all, not even to the sender, and only the events go out.
Any other return value (None, as before) broadcasts as usual, and a player
the host had marked gone is back and broadcast either way. A refused hook's
events are dropped with it. "state" and "error" are not event types.

**Leaving never stalls the game** (PARTY_GAMES.md §2.4). A closed player
socket calls `room.on_drop`; if no new socket has opened `grace_seconds`
later, the ticker calls `room.on_disconnect`. The same ticker calls
`room.tick(now)` every `tick_seconds`, so one task runs every clock.

**Testing a game's server** (tests/test_partyserver.py is the model): set
`RELAY_<SLUG>_DB` to ":memory:" and `store.close()` then `store.connect()`
for clean seats; call `server.reset_state()` between tests; pass a `clock`
the test moves by hand (or set `server.clock`), so the grace period, the
undo window and the room's clocks run in no time; and open every socket
through one `with TestClient(app)` client, telling players apart by the
session cookie header each sends, so all sockets share one event loop as
they do in production.

**The default host key is "dev", in a public repository.** Set the game's
`host_key_env` variable before running a session with real people.

This module does not import `backend/mailer.py`
(tests/test_party_guards.py checks).
"""

from __future__ import annotations

import asyncio
import contextlib
import html
import logging
import os
import time
from pathlib import Path
from typing import Any, Callable, Iterable, Protocol
from urllib.parse import parse_qs

from fastapi import APIRouter, Cookie, HTTPException, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse
from pydantic import BaseModel

from backend import accounts, config, devgate, protocol
from backend.partybank import PromptBank
from backend.partyseats import Refused, Seat, SeatStore, normalise_code

log = logging.getLogger(__name__)

FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend"

HOST_VIEWER = "host"       # the host's key in the socket table; never a seat id
STATE = "state"
HOST = "host"
RESERVED = (HOST, protocol.REQUEST_STATE, protocol.HEARTBEAT)
SERVER_ACTIONS = ("reset", "undo_reset", "new_game", "remove", "drop")
BANK_ACTIONS = ("tag", "edit", "add_prompt", "delete_prompt", "spicy")


class PartyRoom(Protocol):
    """What the server needs from a game's room. The module docstring says
    what each member must do."""

    phase: str

    def refresh(self, seats: list[Seat]) -> None: ...

    def on_connect(self, seat_id: str) -> None: ...

    def on_drop(self, seat_id: str) -> None: ...

    def on_disconnect(self, seat_id: str) -> None: ...

    def tick(self, now: float) -> bool: ...

    def public(self, viewer: str | None, now: float) -> dict[str, Any]: ...


PlayerHook = Callable[["PartyServer", str, dict[str, Any]], None]
HostHook = Callable[["PartyServer", str, dict[str, Any]], None]


class JoinBody(BaseModel):
    code: str


class PromptBody(BaseModel):
    slot: Any = 0
    payload: Any = None


LOGIN_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex, nofollow">
<meta name="theme-color" content="#6a3cf5">
<title>{title} host</title>
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Lilita+One&family=Nunito:wght@700;800;900&display=swap">
<link rel="stylesheet" href="/static/toon.css">
<link rel="stylesheet" href="/static/party.css">
</head>
<body class="bs">
<main class="bs-main">
  <h1 class="bs-title">Host the game</h1>
  <p class="bs-sub">Players join from their own links. This door is for the host.</p>
  <form class="bs-card" method="post" action="{path}">
    <label class="bs-label" for="key">Host key</label>
    <input class="bs-field" id="key" type="password" name="key" autofocus
           autocomplete="current-password">
    {error}
    <button class="bs-btn bs-btn--go" type="submit">Open the room</button>
  </form>
</main>
</body>
</html>
"""

SESSION = Cookie(default=None, alias=config.SESSION_COOKIE)


def _account(user: accounts.User | None) -> dict[str, Any] | None:
    return None if user is None else {"first_name": user.first_name, "username": user.username}


class PartyServer:
    """One party game's pages, REST and socket, around one room at a time."""

    def __init__(self, slug: str, *, title: str, store: SeatStore,
                 make_room: Callable[[list[Seat]], PartyRoom], host_key_env: str,
                 grace_seconds: float, tick_seconds: float, undo_seconds: float,
                 max_players: int, bank: PromptBank | None = None,
                 player_page: str | None = None, host_page: str | None = None,
                 player_moves: Iterable[str] = (), host_actions: Iterable[str] = (),
                 on_player: PlayerHook | None = None, on_host: HostHook | None = None,
                 refusals: Iterable[type[Exception]] = (),
                 clock: Callable[[], float] = time.monotonic) -> None:
        self.slug = slug
        self.title = title
        self.store = store
        self.bank = bank
        self.make_room = make_room
        self.host_key = os.environ.get(host_key_env, "dev")
        self.grace_seconds = grace_seconds
        self.tick_seconds = tick_seconds
        self.undo_seconds = undo_seconds
        self.max_players = max_players
        self.player_page = player_page or f"{slug}.html"
        self.host_page = host_page or f"{slug}host.html"
        self.player_moves = tuple(player_moves)
        self.host_actions = tuple(host_actions)
        clash = [m for m in self.player_moves if m in RESERVED]
        if clash:
            raise ValueError(f"reserved message types can't be player moves: {clash}")
        self.on_player = on_player
        self.on_host = on_host
        self.refusals: tuple[type[Exception], ...] = (Refused, *refusals)
        self.clock = clock

        self.host_path = f"/{slug}host"
        self.cookie_name = f"relay_{slug}host"
        self.scope = f"{slug}host"

        self.reset_state()
        self.router = APIRouter()
        self._routes()

    # --- lifecycle --------------------------------------------------------

    def startup(self) -> None:
        """Open the store. Everybody in it joined through the site."""
        self.store.connect()

    def shutdown(self) -> None:
        """Stop the clock task. Call it on the loop that serves the sockets."""
        if self._ticker is not None and not self._ticker.done():
            self._ticker.cancel()
        self._ticker = None

    def reset_state(self) -> None:
        """Forget every socket, timer and room, as a restart would; the store
        is untouched. Tests call it between cases: each test client runs on
        an event loop of its own, and an asyncio.Lock belongs to the first
        loop that waits on it."""
        self._room: PartyRoom | None = None
        self._lock = asyncio.Lock()
        self._sockets: dict[str, WebSocket] = {}
        self._dropped: dict[str, float] = {}        # seat -> when its socket closed
        self._marked_gone: set[str] = set()          # marked gone while still on the page
        self._undo: tuple[PartyRoom, float] | None = None
        self._ticker: asyncio.Task | None = None
        self._events: list[dict[str, Any]] = []     # emitted, not yet sent

    def now(self) -> float:
        return self.clock()

    @property
    def room(self) -> PartyRoom:
        if self._room is None:
            self._room = self.make_room(self.store.all_seats())
        return self._room

    @property
    def lobby_open(self) -> bool:
        return self.room.phase == "lobby"

    def _need_lobby(self, why: str) -> None:
        if not self.lobby_open:
            raise Refused(why)

    # --- the clock: grace periods and the room's own clocks ----------------

    def tick(self) -> bool:
        """One beat of the clock: grace periods run out, the undo window
        closes (so the host page drops its Undo bar without a timer of its
        own), and the room's clocks run. True if anything changed."""
        now = self.now()
        changed = False
        for seat_id, since in list(self._dropped.items()):
            if now - since >= self.grace_seconds and seat_id not in self._sockets:
                del self._dropped[seat_id]
                self.room.on_disconnect(seat_id)
                changed = True
        if self._undo is not None and not self.can_undo_reset():
            self._undo = None
            changed = True
        return self.room.tick(now) or changed

    async def _tick_forever(self) -> None:
        while True:
            await asyncio.sleep(self.tick_seconds)
            try:
                async with self._lock:
                    if self.tick():
                        await self.broadcast()
            except Exception:       # a clock that dies stops every game clock tonight
                log.exception("%s: the clock hit an error and carries on", self.slug)

    def _ensure_ticker(self) -> None:
        """Started by the first socket, on whichever event loop serves it."""
        loop = asyncio.get_running_loop()
        if self._ticker is None or self._ticker.done() or self._ticker.get_loop() is not loop:
            self._ticker = loop.create_task(self._tick_forever())

    # --- reset, undo, a new game night ------------------------------------

    def reset_room(self) -> PartyRoom:
        """Back to the lobby, same seats, same code (people already have it
        in the group chat). The old room is kept for `undo_seconds`, so a
        misclick mid-game is not the end of the evening."""
        if self._room is not None and self._room.phase != "lobby":
            self._undo = (self._room, self.now())
        self._room = self.make_room(self.store.all_seats())
        for viewer in self._sockets:
            if viewer != HOST_VIEWER:
                self._room.on_connect(viewer)
        self._marked_gone.clear()
        return self._room

    def can_undo_reset(self) -> bool:
        return self._undo is not None and self.now() - self._undo[1] <= self.undo_seconds

    def undo_reset(self) -> PartyRoom:
        """Put back the room the last reset replaced, with who is here now."""
        if not self.can_undo_reset():
            self._undo = None
            raise Refused("Too late to undo the reset.")
        self._room, self._undo = self._undo[0], None
        for seat in self.store.all_seats():
            if seat.id in self._sockets:
                self._room.on_connect(seat.id)
            else:
                self._room.on_drop(seat.id)
        return self._room

    def new_game_night(self) -> PartyRoom:
        """Every seat and prompt cleared, and a new code so last week's link
        stops letting people in. Not undoable."""
        self.store.new_game_night()
        self._undo = None
        self._dropped.clear()
        self._marked_gone.clear()
        self._room = self.make_room([])
        return self._room

    # --- snapshots --------------------------------------------------------

    def _slots(self, seat_id: str) -> list[dict[str, Any]]:
        """Their prompts, one entry per slot, written or not. Never the tag."""
        written = self.bank.mine(seat_id) if self.bank else {}
        slots = []
        for slot in range(self.bank.per_seat if self.bank else 0):
            mine = written.get(slot)
            entry: dict[str, Any] = {"slot": slot, "written": mine is not None}
            if mine is not None:
                entry.update({"payload": mine.payload, "edited": mine.edited})
            slots.append(entry)
        return slots

    def snapshot(self, viewer: str) -> dict[str, Any]:
        """One viewer's state message: the room's view for them, plus what
        the server adds (the module docstring lists it)."""
        is_host = viewer == HOST_VIEWER
        state = dict(self.room.public(None if is_host else viewer, self.now()))
        state.setdefault("you", None if is_host else viewer)
        state["is_host"] = is_host
        if is_host:
            state["code"] = self.store.code()
            state["can_undo_reset"] = self.can_undo_reset()
            state["settings"] = self.store.settings()
        if self.bank is not None and self.lobby_open:
            if is_host:
                state["review"] = self.bank.review()
                state["spicy"] = self.bank.spicy()
            else:
                state["mine"] = self._slots(viewer)
        return {"type": STATE, "state": state}

    async def _send(self, socket: WebSocket, payload: dict[str, Any]) -> None:
        with contextlib.suppress(Exception):
            await socket.send_json(payload)

    async def broadcast(self) -> None:
        """One personalised snapshot per socket, never one shared payload."""
        for viewer, socket in list(self._sockets.items()):
            await self._send(socket, self.snapshot(viewer))

    def emit(self, event: dict[str, Any]) -> None:
        """Queue a lightweight event for every socket, sent once the message
        a hook is handling is done (the module docstring). One payload for
        everybody, not a snapshot per viewer, which is the point: it must
        carry only what anybody may see."""
        kind = event.get("type") if isinstance(event, dict) else None
        if not isinstance(kind, str) or not kind or kind in (STATE, protocol.ERROR):
            raise ValueError(f"an event needs its own type, not {kind!r}")
        self._events.append(event)

    async def _send_events(self) -> None:
        events, self._events = self._events, []
        for event in events:
            for socket in list(self._sockets.values()):
                await self._send(socket, event)

    async def _kick_seatless(self) -> None:
        """Close the socket of every player whose seat no longer exists
        (removed from the lobby, or a new game night). A socket is tied to
        the seat it opened with, so a player who joins again needs a fresh
        one; the page sees CLOSE_KICKED and shows the join screen."""
        seats = {seat.id for seat in self.store.all_seats()}
        for viewer in [v for v in self._sockets if v != HOST_VIEWER and v not in seats]:
            socket = self._sockets.pop(viewer)
            self._dropped.pop(viewer, None)
            self._marked_gone.discard(viewer)
            with contextlib.suppress(Exception):
                await socket.close(code=protocol.CLOSE_KICKED)

    # --- the host's steps -------------------------------------------------

    def _seat_arg(self, player: object) -> str:
        if self.store.by_id(player) is None:
            raise Refused("That player is not in this game.")
        return player

    def host_step(self, action: object, msg: dict[str, Any]) -> None:
        """One host action: the shared ones here, the game's own in `on_host`."""
        if action == "reset":
            self.reset_room()
        elif action == "undo_reset":
            self.undo_reset()
        elif action == "new_game":
            self.new_game_night()
        elif action == "remove":
            self._need_lobby("Players can only be removed in the lobby. Use Mark gone during a game.")
            player = self._seat_arg(msg.get("player"))
            self.store.remove(player)
            self._dropped.pop(player, None)
            self.room.refresh(self.store.all_seats())
        elif action == "drop":
            player = self._seat_arg(msg.get("player"))
            self._dropped.pop(player, None)
            self.room.on_disconnect(player)
            if player in self._sockets:
                self._marked_gone.add(player)
        elif self.bank is not None and action in BANK_ACTIONS:
            self._bank_step(action, msg)
        elif action in self.host_actions and self.on_host is not None:
            self.on_host(self, action, msg)
        else:
            raise Refused("Unknown host action.")

    def _bank_step(self, action: str, msg: dict[str, Any]) -> None:
        self._need_lobby("The game has started. The prompts are locked.")
        if action == "tag":
            self.bank.set_tag(msg.get("prompt"), msg.get("tag"))
        elif action == "edit":
            self.bank.host_edit(msg.get("prompt"), msg.get("payload"))
        elif action == "add_prompt":
            self.bank.add(msg.get("payload"))
        elif action == "delete_prompt":
            self.bank.delete(msg.get("prompt"))
        else:
            self.bank.set_spicy(msg.get("on"))

    def handle(self, viewer: str, raw: object) -> bool | None:
        """One message from a socket, under the lock. True if the room may
        have changed (broadcast to all); False to answer the sender alone;
        None for a player move whose hook returned False (send nobody a
        snapshot, only the events it emitted)."""
        if not isinstance(raw, dict):
            raise Refused("Messages are JSON objects.")
        kind = raw.get("type")
        if kind in (protocol.REQUEST_STATE, protocol.HEARTBEAT):
            return False
        if kind == HOST:
            if viewer != HOST_VIEWER:
                raise Refused("Only the host can do that.")
            self.host_step(raw.get("action"), raw)
            return True
        if kind not in self.player_moves or self.on_player is None:
            raise Refused("Unknown message type.")
        if viewer == HOST_VIEWER:
            raise Refused("The host does not play.")
        came_back = viewer in self._marked_gone
        if came_back:
            # Marked gone by the host while still on the page, and now
            # acting: they are back.
            self._marked_gone.discard(viewer)
            self.room.on_connect(viewer)
        if self.on_player(self, viewer, raw) is False and not came_back:
            return None
        return True

    # --- the host door ----------------------------------------------------

    def host_authorised(self, key: str | None, cookie: str | None) -> bool:
        return devgate.authorised(key, cookie, self.scope, self.host_key)

    def _host_token(self) -> str:
        return devgate.cookie_token(self.scope, self.host_key)

    def _with_host_cookie(self, response):
        response.set_cookie(self.cookie_name, self._host_token(),
                            max_age=config.PARTY_HOST_COOKIE_SECONDS,
                            httponly=True, samesite="lax")
        return response

    def login_html(self, failed: bool = False) -> str:
        error = '<p class="bs-error">That is not the host key.</p>' if failed else ""
        return (LOGIN_HTML.replace("{title}", html.escape(self.title))
                .replace("{path}", self.host_path).replace("{error}", error))

    def _page(self, filename: str):
        page = FRONTEND_DIR / filename
        if page.exists():
            return FileResponse(page)
        return HTMLResponse(f"<h1>{html.escape(self.title)}</h1>"
                            f"<p>{html.escape(filename)} not found.</p>")

    # --- REST helpers -----------------------------------------------------

    def _me(self, seat: Seat, user: accounts.User | None) -> dict[str, Any]:
        """What the player's own page may know before the game: themselves
        and their own prompts. Never anybody else's."""
        me: dict[str, Any] = {"id": seat.id, "name": seat.name, "joined": True,
                              "account": _account(user), "locked": not self.lobby_open}
        if self.bank is not None:
            me["prompts"] = self._slots(seat.id)
            me["prompts_max"] = self.bank.per_seat
        return me

    def _refuse(self, status: int, detail: str, reason: str,
                user: accounts.User | None = None):
        """An error the page turns into a screen, so it carries a `reason`."""
        raise HTTPException(status_code=status, detail={
            "message": detail, "reason": reason, "account": _account(user),
            "locked": not self.lobby_open})

    def _seat_for(self, user: accounts.User | None) -> Seat:
        if user is None:
            self._refuse(401, "Sign in to play.", "signed_out")
        seat = self.store.by_user(user.id)
        if seat is None:
            self._refuse(404, "You haven't joined this game yet.", "not_joined", user)
        return seat

    # --- the socket -------------------------------------------------------

    async def _serve(self, socket: WebSocket, viewer: str) -> None:
        self._dropped.pop(viewer, None)
        self._marked_gone.discard(viewer)
        self._ensure_ticker()

        old = self._sockets.get(viewer)
        self._sockets[viewer] = socket        # publish first, or the old one's
        if old is not None:                   # finally marks this viewer away
            with contextlib.suppress(Exception):
                await old.close(code=protocol.CLOSE_SUPERSEDED)

        try:
            async with self._lock:
                self.room.refresh(self.store.all_seats())
                if viewer != HOST_VIEWER:
                    self.room.on_connect(viewer)
                await self.broadcast()

            while True:
                try:
                    raw = await socket.receive_json()
                except (ValueError, KeyError):
                    await self._send(socket, protocol.error_message("Messages are JSON objects."))
                    continue
                except RuntimeError:        # we closed it: kicked or superseded
                    break
                async with self._lock:
                    if self._sockets.get(viewer) is not socket:
                        break               # replaced or kicked while it waited
                    try:
                        changed = self.handle(viewer, raw)
                    except self.refusals as exc:
                        self._events.clear()    # a refused move did nothing
                        await self._send(socket, protocol.error_message(str(exc)))
                        continue
                    if changed is None:         # nothing to show but its events
                        await self._send_events()
                        continue
                    if not changed:
                        await self._send(socket, self.snapshot(viewer))
                        continue
                    if viewer == HOST_VIEWER:   # only the host can take a seat away
                        await self._kick_seatless()
                    await self.broadcast()
                    await self._send_events()
        except WebSocketDisconnect:
            pass
        finally:
            if self._sockets.get(viewer) is socket:
                del self._sockets[viewer]
                async with self._lock:
                    if viewer != HOST_VIEWER:
                        # Not gone yet: a locked phone screen drops the socket.
                        self.room.on_drop(viewer)
                        self._dropped[viewer] = self.now()
                    await self.broadcast()

    # --- routes -----------------------------------------------------------

    def _routes(self) -> None:
        router, slug = self.router, self.slug

        @router.get(f"/{slug}", response_model=None)
        async def player_page():
            """The player page. `?code=` from the host's link pre-fills the join box."""
            return self._page(self.player_page)

        @router.get(self.host_path, response_model=None)
        async def host_page(request: Request, key: str | None = None):
            cookie = request.cookies.get(self.cookie_name)
            if not self.host_authorised(key, cookie):
                return HTMLResponse(self.login_html())
            response = self._page(self.host_page)
            # A key on the URL must leave a cookie: the page opens a WebSocket
            # at once, and a query string does not ride along on that.
            if devgate.enabled(key, self.host_key) and cookie != self._host_token():
                return self._with_host_cookie(response)
            return response

        @router.post(self.host_path, response_model=None)
        async def host_login(request: Request):
            """Trade the key for a cookie, then redirect so a refresh does
            not re-post it. Parsed by hand, as /bullshithost does."""
            body = (await request.body()).decode("utf-8", "replace")
            key = parse_qs(body).get("key", [""])[0]
            if not devgate.enabled(key, self.host_key):
                return HTMLResponse(self.login_html(failed=True), status_code=401)
            return self._with_host_cookie(RedirectResponse(self.host_path, status_code=303))

        @router.get(f"/api/{slug}/me")
        async def me(relay_session: str | None = SESSION) -> dict:
            """This account's seat, or why there isn't one (signed out, or not
            joined yet, with whether the lobby is still open)."""
            user = accounts.session_user(relay_session)
            return self._me(self._seat_for(user), user)

        @router.post(f"/api/{slug}/join")
        async def join(body: JoinBody, relay_session: str | None = SESSION) -> dict:
            user = accounts.session_user(relay_session)
            if user is None:
                self._refuse(401, "Sign in to join.", "signed_out")
            async with self._lock:
                existing = self.store.by_user(user.id)
                if existing is not None:
                    return self._me(existing, user)
                if not self.lobby_open:
                    raise HTTPException(status_code=400, detail="This game has already started.")
                if len(self.store.all_seats()) >= self.max_players:
                    raise HTTPException(status_code=400, detail="This game is full.")
                if normalise_code(body.code) != self.store.code():
                    raise HTTPException(status_code=400,
                                        detail="That code doesn't match tonight's game.")
                seat = self.store.join(user.id, user.first_name, user.last_name, user.username)
                self.room.refresh(self.store.all_seats())
                await self.broadcast()
            return self._me(seat, user)

        if self.bank is not None:
            @router.post(f"/api/{slug}/prompt")
            async def write_prompt(body: PromptBody, relay_session: str | None = SESSION) -> dict:
                """Write one of your prompts, or take it back (payload null)."""
                user = accounts.session_user(relay_session)
                seat = self._seat_for(user)
                async with self._lock:
                    try:
                        self._need_lobby("The game has started. Prompts are locked.")
                        if body.payload is None:
                            self.bank.withdraw(seat.id, body.slot)
                        else:
                            self.bank.write(seat.id, body.slot, body.payload)
                    except self.refusals as exc:
                        raise HTTPException(status_code=400, detail=str(exc)) from exc
                    await self.broadcast()
                return self._me(seat, user)

        @router.websocket(f"/ws/{slug}")
        async def socket_endpoint(socket: WebSocket, host_key: str = "",
                                  as_: str = Query("", alias="as")):
            await socket.accept()
            if as_ == "host":
                if not self.host_authorised(host_key or None, socket.cookies.get(self.cookie_name)):
                    await socket.close(code=protocol.CLOSE_UNKNOWN)
                    return
                viewer = HOST_VIEWER
            else:
                user = accounts.session_user(socket.cookies.get(config.SESSION_COOKIE))
                seat = self.store.by_user(user.id) if user else None
                if seat is None:
                    await socket.close(code=protocol.CLOSE_UNKNOWN)
                    return
                viewer = seat.id
            await self._serve(socket, viewer)
