"""FastAPI app: REST routes, WebSocket endpoint, ConnectionManager.

Glue only (docs/ARCHITECTURE.md §2): calls the engine on incoming messages,
hands timer scheduling to TimerService, broadcasts a fresh state_snapshot
after every change, and evicts stale matches (T3.6). All match mutations run
under the per-match lock (T3.2).
"""

from __future__ import annotations

import asyncio
import contextlib
import random
import secrets
import time
from pathlib import Path
from urllib.parse import parse_qs

from fastapi import (
    Cookie, FastAPI, HTTPException, Query, Request, WebSocket,
    WebSocketDisconnect,
)
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from backend import (
    accounts, auth, bsserver, config, duelroom, god, hmserver, mailer, preview,
    protocol, quizgate, quizroom, rollcall, rrserver, sfserver,
)
from backend.engine import EngineResult, RelayEngine
from backend.models import LEADER_ONLY_EVENT_KINDS, Match
from backend.registry import REGISTERED_MODULES, GameRegistry
from backend.state import InMemoryStateStore, MatchLocks
from backend.timers import TimerService

FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend"
EVICTION_SWEEP_SECONDS = 60


class ConnectionManager:
    """One live socket per (match_id, player_id); fanout of personalised snapshots."""

    def __init__(self) -> None:
        self._sockets: dict[tuple[str, str], WebSocket] = {}

    def get(self, match_id: str, player_id: str) -> WebSocket | None:
        return self._sockets.get((match_id, player_id))

    def register(self, match_id: str, player_id: str, socket: WebSocket) -> None:
        self._sockets[(match_id, player_id)] = socket

    def unregister(self, match_id: str, player_id: str, socket: WebSocket) -> bool:
        """Remove the entry only if `socket` is still current (a superseded
        socket must not knock out its replacement). Returns True if removed."""
        if self._sockets.get((match_id, player_id)) is socket:
            del self._sockets[(match_id, player_id)]
            return True
        return False

    def match_sockets(self, match_id: str) -> list[tuple[str, WebSocket]]:
        return [
            (player_id, socket)
            for (mid, player_id), socket in list(self._sockets.items())
            if mid == match_id
        ]

    def drop_match(self, match_id: str) -> list[WebSocket]:
        sockets = [socket for _, socket in self.match_sockets(match_id)]
        self._sockets = {
            key: socket for key, socket in self._sockets.items() if key[0] != match_id
        }
        return sockets

    async def send(self, socket: WebSocket, payload: dict) -> None:
        try:
            await socket.send_json(payload)
        except Exception:
            pass  # a dying socket must never take the match down

    async def broadcast_state(self, match: Match) -> None:
        """Personalised snapshot to every connected player of the match."""
        for player_id, socket in self.match_sockets(match.id):
            await self.send(socket, protocol.state_snapshot(match, player_id))

    async def broadcast(self, match_id: str, payload: dict) -> None:
        for _, socket in self.match_sockets(match_id):
            await self.send(socket, payload)


async def _timer_fired(match_id: str, scope_id: str, kind: str) -> None:
    match = await store.get(match_id)
    if match is None:
        return
    async with locks.for_match(match_id):
        touch(match_id)
        if kind.startswith("duel_"):
            result = engine.on_duel_timer(match, scope_id, kind)
        elif kind == "puzzle":
            # A board deadline, on its own `fuse:<player_id>` scope so it can
            # run alongside a wait timer. The engine owns the scope's shape;
            # this only has to hand back the player id.
            result = engine.on_puzzle_expired(match, scope_id.split(":", 1)[1])
        else:
            result = engine.on_wait_expired(match, scope_id)
        if result.changed:
            await apply_and_broadcast(match, result)


async def _room_timer_fired(room_id: str, scope_id: str, kind: str) -> None:
    room = await room_store.get(room_id)
    if room is None:
        return
    async with room_locks.for_match(room_id):
        touch_room(room_id)
        result = duelroom.on_timer(room, scope_id, kind)
        if result.changed:
            await room_apply_and_broadcast(room, result)


store = InMemoryStateStore()
locks = MatchLocks()
engine = RelayEngine(GameRegistry())
manager = ConnectionManager()
timers = TimerService(_timer_fired)
last_activity: dict[str, float] = {}
_last_submit: dict[tuple[str, str], float] = {}

# Link duels (backend/duelroom.py) get their own five, never the match's.
# Room ids and match ids are both 8 hex, so a shared TimerService would make
# `cancel_match(room_id)` a silent cross-kill of somebody's race.
room_store = duelroom.DuelRoomStore()
room_locks = MatchLocks()
room_manager = ConnectionManager()
room_timers = TimerService(_room_timer_fired)
room_activity: dict[str, float] = {}

# ROLL CALL (backend/quizroom.py). One session at a time, on purpose: the
# roster is a single list of real people and a second concurrent room would
# need it keyed by session. Its own manager and lock for the same reason the
# duel rooms have theirs.
QUIZ_ROOM_ID = "rollcall"
QUIZ_HOST_VIEWER = "host"
quiz_manager = ConnectionManager()
quiz_lock = MatchLocks()
_quiz_room: quizroom.QuizRoom | None = None


def quiz_room() -> quizroom.QuizRoom:
    global _quiz_room
    if _quiz_room is None:
        _quiz_room = quizroom.create_room(rollcall.all_participants())
    return _quiz_room


def reset_quiz_room() -> quizroom.QuizRoom:
    global _quiz_room
    _quiz_room = quizroom.create_room(rollcall.all_participants())
    return _quiz_room


def refresh_quiz_seats(room: quizroom.QuizRoom) -> None:
    """Pick up anyone who registered since the room was made.

    Only in the lobby: once the questions are built, the set of cards is fixed
    for the session. A new face appearing mid-game would change what the room
    is guessing between one question and the next.
    """
    if room.phase != "lobby":
        return
    for person in rollcall.all_participants():
        if not person.registered:
            continue
        seat = room.seats.get(person.id)
        if seat is None:
            room.seats[person.id] = quizroom.Seat(participant=person)
        else:
            seat.participant = person     # they may have changed name or face


async def broadcast_quiz(room: quizroom.QuizRoom) -> None:
    """One personalised snapshot per socket. The host is given no more than a
    player: its screen is on a wall."""
    for viewer_id, socket in quiz_manager.match_sockets(QUIZ_ROOM_ID):
        is_host = viewer_id == QUIZ_HOST_VIEWER
        await quiz_manager.send(socket, protocol.quiz_room_state(
            room, None if is_host else viewer_id, is_host=is_host))


def touch(match_id: str) -> None:
    last_activity[match_id] = time.monotonic()


def touch_room(room_id: str) -> None:
    room_activity[room_id] = time.monotonic()


async def broadcast_room(room: duelroom.DuelRoom) -> None:
    """One personalised room snapshot per socket. A watcher gets `you: null`
    and, through the module's own `public`, neither choice before the reveal."""
    for seat_id, socket in room_manager.match_sockets(room.id):
        await room_manager.send(socket, protocol.duel_room_state(room, seat_id))


async def room_apply_and_broadcast(
    room: duelroom.DuelRoom, result: EngineResult
) -> None:
    room_timers.apply_result(room.id, result)
    await broadcast_room(room)


async def apply_and_broadcast(match: Match, result: EngineResult) -> None:
    """Apply an EngineResult's timer instructions and fan out the change."""
    timers.apply_result(match.id, result)
    if result.winner_team_id:
        timers.cancel_match(match.id)
    await manager.broadcast_state(match)
    for event in result.events:
        payload = protocol.event_message(event)
        if match.status != "lobby" and event.kind in LEADER_ONLY_EVENT_KINDS:
            # Who cleared / who lost cleared status is leader-only knowledge.
            for viewer_id, socket in manager.match_sockets(match.id):
                player = match.players.get(viewer_id)
                is_leader = player is not None and player.is_leader
                if is_leader or viewer_id in match.observers:
                    await manager.send(socket, payload)
        else:
            await manager.broadcast(match.id, payload)
    for team_id in result.advanced_team_ids:
        await manager.broadcast(
            match.id, protocol.level_advanced(team_id, match.teams[team_id].level)
        )
    if result.perk_used:
        await manager.broadcast(
            match.id,
            protocol.perk_used(
                result.perk_used["perk_id"], result.perk_used["by_team_id"]
            ),
        )
    if result.duel_result:
        # Both teams watched the same duel resolve, so the outcome is public.
        await manager.broadcast(match.id, protocol.duel_result(result.duel_result))
    if result.winner_team_id:
        await manager.broadcast(match.id, protocol.match_won(result.winner_team_id))


async def evict_stale(now: float | None = None) -> list[str]:
    """Evict matches with no activity for MATCH_TTL_SECONDS (T3.6).

    Timer fires and messages both refresh activity, so live matches survive;
    finished and abandoned ones age out.
    """
    now = time.monotonic() if now is None else now
    evicted = []
    for match in await store.all():
        if now - last_activity.get(match.id, now) > config.MATCH_TTL_SECONDS:
            timers.cancel_match(match.id)
            for socket in manager.drop_match(match.id):
                with contextlib.suppress(Exception):
                    await socket.close(code=protocol.CLOSE_UNKNOWN)
            await store.remove(match.id)
            locks.discard(match.id)
            last_activity.pop(match.id, None)
            evicted.append(match.id)
    return evicted


async def evict_stale_rooms(now: float | None = None) -> list[str]:
    """The same sweep for link duel rooms, over their own collaborators.

    A room nobody has open dies DUEL_ROOM_TTL_SECONDS after the last activity,
    which is really "how long a link is good for once everyone stops looking at
    it" — a tab left open keeps touching the room and it lives on.
    """
    now = time.monotonic() if now is None else now
    evicted = []
    for room in await room_store.all():
        if now - room_activity.get(room.id, now) > config.DUEL_ROOM_TTL_SECONDS:
            room_timers.cancel_match(room.id)
            for socket in room_manager.drop_match(room.id):
                with contextlib.suppress(Exception):
                    await socket.close(code=protocol.CLOSE_UNKNOWN)
            await room_store.remove(room.id)
            room_locks.discard(room.id)
            room_activity.pop(room.id, None)
            evicted.append(room.id)
    return evicted


async def _eviction_loop() -> None:
    while True:
        await asyncio.sleep(EVICTION_SWEEP_SECONDS)
        await evict_stale()
        await evict_stale_rooms()


@contextlib.asynccontextmanager
async def lifespan(app: FastAPI):
    # Fail the deploy rather than the player. If mail is configured to go
    # somewhere real but the links would point at localhost, this raises and
    # the server does not come up — deploy.sh health-checks the restart and can
    # roll back, so the mistake is caught in front of somebody who can fix it.
    # With no mail backend configured (the default) this does nothing at all.
    mailer.verify_deployment()
    # Accounts are the one thing here that outlives the process, so the
    # database is opened before the first request rather than lazily on the
    # first login (backend/accounts.py). Matches stay in memory as they were.
    accounts.connect()
    # ROLL CALL's roster: its own small database beside the accounts one. The
    # import is idempotent, so doing it on every boot keeps the table in step
    # with the file without anybody remembering to run a command.
    rollcall.connect()
    try:
        rollcall.import_roster()
    except FileNotFoundError:
        pass          # no roster on this machine, which is the normal case
    # BULLSHIT QUIZ keeps its own roster and store, for the same reason.
    bsserver.startup()
    # The party games (docs/PARTY_GAMES.md): each opens its own seat store and
    # runs one clock task, which it stops again on the way out.
    rrserver.server.startup()
    hmserver.server.startup()
    sfserver.server.startup()
    sweeper = asyncio.create_task(_eviction_loop())
    yield
    sweeper.cancel()
    sfserver.server.shutdown()
    hmserver.server.shutdown()
    rrserver.server.shutdown()


app = FastAPI(title="The Relay", lifespan=lifespan)

# Sign up / sign in / sign out, email verification, reset and magic links.
# Optional by design: guest join is untouched and the engine never asks who
# you are. See backend/auth.py and docs/ACCOUNTS.md.
app.include_router(auth.router)

# BULLSHIT QUIZ: its pages, REST and socket, all in backend/bsserver.py.
app.include_router(bsserver.router)

# The party games: pages, REST and socket each, all through backend/partyserver.py.
app.include_router(rrserver.router)        # READ THE ROOM (docs/READ_THE_ROOM.md)
app.include_router(hmserver.router)        # HIVE MIND (docs/HIVE_MIND.md)
app.include_router(sfserver.router)        # SHORT FUSE (docs/SHORT_FUSE.md)

if FRONTEND_DIR.exists():
    app.mount("/static", StaticFiles(directory=FRONTEND_DIR), name="static")


# --- REST (T3.3) ---

class JoinBody(BaseModel):
    name: str
    team_id: str | None = None
    avatar: str | None = None


class RejoinBody(BaseModel):
    code: str


def _serve_page(filename: str):
    page = FRONTEND_DIR / filename
    if page.exists():
        return FileResponse(page)
    return HTMLResponse(f"<h1>The Relay</h1><p>{filename} not found.</p>")


@app.get("/", response_model=None)
async def hub():
    # The platform's front door: a plain list of the games on offer. The
    # Relay's own landing page lives at /relay.
    return _serve_page("hub.html")


@app.get("/relay", response_model=None)
async def landing():
    return _serve_page("landing.html")


@app.get("/play", response_model=None)
async def play_app():
    return _serve_page("index.html")


@app.get("/explore", response_model=None)
async def explore_page():
    return _serve_page("explore.html")


@app.get("/games", response_model=None)
async def games_page():
    return _serve_page("games.html")


# --- ROLL CALL, the room quiz (docs/QUIZ_ROLL_CALL.md) ---------------------
# Two pages, one event: /quizhost is the projector the room reads, /quiz is the
# phone in each player's hand. Kept apart from the match pages on purpose —
# a quiz has no teams, no levels and no Grandmaster, and it is not a Match, for
# the same reasons a duel room is not one (see backend/duelroom.py).
#
# Both are static for now: the room lives in the browser while the screens are
# being designed. The server side lands with the question data.
@app.get("/quiz", response_model=None)
async def quiz_player_page():
    return _serve_page("quiz.html")


@app.get("/quizhost", response_model=None)
async def quiz_host_page(
    key: str | None = None,
    relay_quizhost: str | None = Cookie(default=None),
):
    """The projector, behind the Grandmaster's key (backend/quizgate.py)."""
    if not quizgate.authorised(key, relay_quizhost):
        return HTMLResponse(quizgate.login_html())
    response = _serve_page("quizhost.html")
    if key and not relay_quizhost:
        # A key on the URL has to leave a cookie behind, because the page it
        # unlocks immediately opens a WebSocket and a query string does not
        # ride along on that. Without this, `?key=` renders the host screen
        # and then silently fails to connect it to anything.
        response.set_cookie(
            quizgate.COOKIE_NAME, quizgate.cookie_token(),
            max_age=60 * 60 * 24 * 30, httponly=True, samesite="lax",
        )
    return response


@app.post("/quizhost", response_model=None)
async def quiz_host_login(request: Request):
    """Trade the key for a cookie, then land on the room.

    A redirect rather than rendering the page into the POST response, so the
    key is not sitting in something the browser re-posts on refresh. Body
    parsed by hand, as /god and /preview do: one password box is not worth a
    dependency on python-multipart.
    """
    body = (await request.body()).decode("utf-8", "replace")
    key = parse_qs(body).get("key", [""])[0]
    if not quizgate.enabled(key):
        return HTMLResponse(quizgate.login_html(failed=True), status_code=401)
    response = RedirectResponse(quizgate.HOST_PATH, status_code=303)
    response.set_cookie(
        quizgate.COOKIE_NAME, quizgate.cookie_token(),
        max_age=60 * 60 * 24 * 30, httponly=True, samesite="lax",
    )
    return response


@app.get("/rollcall/{token}", response_model=None)
async def rollcall_page(token: str):
    """A participant's personal link. Registration before the session, their
    seat during it. Whoever holds it is that person."""
    return _serve_page("rollcall.html")


# --- ROLL CALL registration (backend/rollcall.py) -------------------------
# Deliberately thin. The only thing a participant tells us here is the name
# and face the room will see; their three answers came from the form that
# produced the roster and are never retyped.

class RegisterBody(BaseModel):
    token: str
    name: str
    avatar: str | None = None


def _me_payload(person: rollcall.Participant) -> dict:
    """What the registration page may know: this person, and their own three
    answers. Never anybody else's, and never a subject."""
    return {
        "id": person.id,
        "email": person.email,
        "name": person.display_name,
        "avatar": person.avatar,
        "registered": person.registered,
        "suggested_name": rollcall.suggested_name(person.email),
        "answers": [
            {"category": key,
             "label": rollcall.DEFAULT_CATEGORIES.get(key, key),
             "body": body}
            for key, body in rollcall.ordered_answers(person.answers)
        ],
    }


@app.get("/api/rollcall/me")
async def rollcall_me(token: str = "") -> dict:
    person = rollcall.by_token(token)
    if person is None:
        raise HTTPException(status_code=404, detail="That link is not valid.")
    return _me_payload(person)


@app.post("/api/rollcall/register")
async def rollcall_register(body: RegisterBody) -> dict:
    try:
        person = rollcall.register(body.token, body.name, body.avatar)
    except rollcall.RegistrationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    # A new card should appear on the projector without the host refreshing.
    async with quiz_lock.for_match(QUIZ_ROOM_ID):
        room = quiz_room()
        refresh_quiz_seats(room)
        await broadcast_quiz(room)
    return _me_payload(person)


# --- the account pages (backend/auth.py) ----------------------------------
# One HTML file behind six paths. They are all the same small card on the same
# background, differing only in which form is on it, and the page picks that
# from the URL it was opened at. Six near-identical files would be six places
# to fix a change to the header.
#
# /verify, /reset and /magic are where the emailed links land. They deliberately
# do NOT spend the token on the way in: the page loads, and its script posts
# the token to the API. A GET that consumed the link would be burnt by any mail
# scanner that follows links before the human clicks it.
@app.get("/signup", response_model=None)
async def signup_page():
    return _serve_page("auth.html")


@app.get("/login", response_model=None)
async def login_page():
    return _serve_page("auth.html")


@app.get("/forgot", response_model=None)
async def forgot_page():
    return _serve_page("auth.html")


@app.get("/reset", response_model=None)
async def reset_page():
    return _serve_page("auth.html")


@app.get("/verify", response_model=None)
async def verify_page():
    return _serve_page("auth.html")


@app.get("/magic", response_model=None)
async def magic_page():
    return _serve_page("auth.html")


@app.get("/account", response_model=None)
async def account_page():
    return _serve_page("auth.html")


# --- the design gallery (backend/preview.py) ------------------------------
# A dev tool, not part of the game: every page and every screen state on
# demand, so the ones that only exist inside a running match can be looked at
# while they are being redesigned.
#
# Two ways past the door and one secret behind both: `?key=` on the URL, or the
# password form, which trades the password for a cookie so it stops riding
# along in every link. See the module docstring in backend/preview.py for what
# this gate is and, more importantly, what it is not.


@app.get(preview.PREVIEW_PATH, response_model=None)
async def preview_gallery(
    key: str | None = None,
    relay_preview: str | None = Cookie(default=None),
):
    if not preview.authorised(key, relay_preview):
        return HTMLResponse(preview.login_html())
    # Once the cookie is carrying the secret, the links stop carrying it.
    return HTMLResponse(preview.gallery_html("" if not key else key))


@app.post(preview.PREVIEW_PATH, response_model=None)
async def preview_login(request: Request):
    """Trade the password for a cookie, then land on the gallery itself.

    A redirect rather than rendering the gallery straight into the POST
    response, so the password is not sitting in a page the browser will re-post
    on refresh.

    The body is parsed by hand rather than through FastAPI's `Form`, which
    needs `python-multipart`. One password box is not worth a third runtime
    dependency on a stack that deliberately has two.
    """
    body = (await request.body()).decode("utf-8", "replace")
    key = parse_qs(body).get("key", [""])[0]
    if not preview.enabled(key):
        return HTMLResponse(preview.login_html(failed=True), status_code=401)
    response = RedirectResponse(preview.PREVIEW_PATH, status_code=303)
    response.set_cookie(
        preview.COOKIE_NAME,
        preview.cookie_token(),
        max_age=60 * 60 * 24 * 30,
        httponly=True,   # no script needs it, so no script may read it
        samesite="lax",
    )
    return response


@app.get("/api/preview")
async def preview_snapshot(
    key: str | None = None,
    preview_name: str = Query("", alias="preview"),
    game: str | None = None,
    phase: str | None = None,
    effect: str | None = None,
    relay_preview: str | None = Cookie(default=None),
) -> dict:
    """The snapshot behind one gallery entry.

    The parameter is `preview` because the client forwards the gallery link's
    query string **verbatim** (`/play?preview=X` -> `/api/preview?preview=X`).
    One name the whole way through, so there is no translation step to get
    wrong — which is exactly what did go wrong the first time.
    """
    if not preview.authorised(key, relay_preview):
        raise HTTPException(status_code=404, detail="Not found.")
    params = {
        name: value
        for name, value in (("game", game), ("phase", phase), ("effect", effect))
        if value
    }
    built = preview.snapshot(preview_name, **params)
    if built is None:
        raise HTTPException(
            status_code=404, detail=f"No preview named {preview_name!r}."
        )
    return {"state": built}


# --- God mode (backend/god.py) --------------------------------------------
# Also a dev tool, but pointed at real matches rather than throwaway ones: a
# seat that runs a session without playing in it and watches both Grandmaster
# boards. Its own secret for that reason. Same two ways past the door.


@app.get(god.GOD_PATH, response_model=None)
async def god_console(
    key: str | None = None,
    relay_god: str | None = Cookie(default=None),
):
    if not god.authorised(key, relay_god):
        return HTMLResponse(god.login_html())
    return HTMLResponse(god.console_html())


@app.post(god.GOD_PATH, response_model=None)
async def god_login(request: Request):
    """Trade the password for a cookie, then land on the console.

    A redirect rather than rendering the console into the POST response, so the
    password is not sitting in a page the browser will re-post on refresh. Body
    parsed by hand for the same reason as `/preview`: one password box is not
    worth a runtime dependency on `python-multipart`.
    """
    body = (await request.body()).decode("utf-8", "replace")
    key = parse_qs(body).get("key", [""])[0]
    if not god.enabled(key):
        return HTMLResponse(god.login_html(failed=True), status_code=401)
    response = RedirectResponse(god.GOD_PATH, status_code=303)
    response.set_cookie(
        god.COOKIE_NAME,
        god.cookie_token(),
        max_age=60 * 60 * 24 * 30,
        httponly=True,   # no script needs it, so no script may read it
        samesite="lax",
    )
    return response


def _god_seat(match: Match, observer_id: str) -> RedirectResponse:
    """Hand the browser its God seat: the client boots from the query string."""
    return RedirectResponse(
        f"/play?god={observer_id}&match={match.id}", status_code=303
    )


@app.post("/god/new", response_model=None)
async def god_new_match(
    key: str | None = None,
    relay_god: str | None = Cookie(default=None),
):
    """A match with a God running it and nobody in it yet."""
    if not god.authorised(key, relay_god):
        raise HTTPException(status_code=404, detail="Not found.")
    match = engine.create_match()
    await store.add(match)
    touch(match.id)
    observer = engine.add_observer(match)
    return _god_seat(match, observer.id)


@app.post("/god/watch", response_model=None)
async def god_watch_match(
    request: Request,
    key: str | None = None,
    relay_god: str | None = Cookie(default=None),
):
    """Sit down behind a match that is already running.

    Nothing is broadcast: a God arriving changes nothing anyone at the table
    can see, and that is the point.
    """
    if not god.authorised(key, relay_god):
        raise HTTPException(status_code=404, detail="Not found.")
    body = (await request.body()).decode("utf-8", "replace")
    match_id = parse_qs(body).get("match_id", [""])[0].strip().lower()
    match = await store.get(match_id)
    if match is None:
        return HTMLResponse(
            god.console_html(f"No match called {match_id!r}."), status_code=404
        )
    async with locks.for_match(match_id):
        touch(match_id)
        observer = engine.add_observer(match)
    return _god_seat(match, observer.id)


@app.get("/api/config")
async def get_config() -> dict:
    return {
        "teams": list(config.TEAM_IDS),
        # The ceiling the registry implies, not a hand-kept number: the client
        # clamps the host's max-players stepper to it.
        "players_per_team": engine.max_players_ceiling(),
        "max_players_ceiling": engine.max_players_ceiling(),
        "min_players_default": config.MIN_PLAYERS_PER_TEAM,
        "min_level_count": config.MIN_LEVEL_COUNT,
        "max_level_count": config.max_level_count(),
        # The host's duel-round picker: the bounds it clamps to, and the values
        # it offers inside them. `null` in the picker means each duel game
        # keeps the window it declares for itself.
        "duel_round_seconds_min": config.DUEL_ROUND_SECONDS_MIN,
        "duel_round_seconds_max": config.DUEL_ROUND_SECONDS_MAX,
        "duel_round_seconds_choices": list(config.DUEL_ROUND_SECONDS_CHOICES),
        "team_name_max": config.TEAM_NAME_MAX,
        "level_count": config.LEVEL_COUNT,
        "wait_seconds": config.WAIT_SECONDS,
        "perks": {perk_id: dict(perk) for perk_id, perk in config.PERKS.items()},
        # `fixed`/`required` reach the client because the lobby mirrors both
        # rules: a fixed role shows no game picker, and a missing required role
        # is one of the reasons the start button stays disabled.
        "roles": {
            role_id: {
                "name": role["name"],
                "games": role["games"],
                "fixed": bool(role.get("fixed")),
                "required": bool(role.get("required")),
            }
            for role_id, role in config.ROLES.items()
        },
        # How many variants the picker may offer per feature. The drawings are
        # the client's, the bounds are the server's — the same numbers it
        # validates a submitted code against, so a picker cannot build a face
        # that `set_avatar` would then refuse.
        "avatar_slots": dict(config.AVATAR_SLOTS),
        "library": engine.registry.library(),
        # The duel catalogue, for the host's round-timer note: the Grandmaster
        # never picks a duel, but the host is setting the clock for all of them.
        "duels": engine.registry.duel_library(),
    }


# --- Practice mode (/explore) ---
# Stateless: the client keeps the seed and sends it back with the answer; the
# server regenerates the (deterministic) puzzle to validate. Nothing is stored,
# and `public()` still strips the answer from what the client sees.

PRACTICE_MODULES = {module.id: module for module in REGISTERED_MODULES}


class PracticeCheckBody(BaseModel):
    seed: int
    kind: str = "main"
    answer: str


def _missions(module) -> list[dict]:
    """A game's authored practice boards, or [] if it offers none.

    Duck-typed on purpose: `missions`/`generate_mission` are not part of the
    GameModule contract, so a game that wants a training ladder can add one
    without every other game growing a method it has no use for.
    """
    catalogue = getattr(module, "missions", None)
    return list(catalogue()) if callable(catalogue) else []


def _practice_puzzle(game_id: str, kind: str, seed: int):
    module = PRACTICE_MODULES.get(game_id)
    if module is None:
        raise HTTPException(status_code=404, detail=f"unknown game '{game_id}'")
    if kind in ("main", "holding"):
        generate = module.generate_main if kind == "main" else module.generate_holding
        return module, generate(seed)
    if kind in {mission["id"] for mission in _missions(module)}:
        # An authored board: the same bomb every time, which is why these are
        # practice-only and never reach a match.
        return module, module.generate_mission(kind, seed)
    raise HTTPException(
        status_code=400, detail=f"unknown practice kind '{kind}' for '{game_id}'"
    )


@app.get("/api/practice/{game_id}/missions")
async def practice_missions(game_id: str) -> dict:
    module = PRACTICE_MODULES.get(game_id)
    if module is None:
        raise HTTPException(status_code=404, detail=f"unknown game '{game_id}'")
    return {"missions": _missions(module)}


@app.post("/api/practice/{game_id}")
async def practice_new(game_id: str, kind: str = "main") -> dict:
    seed = random.randrange(2**31)
    _, puzzle = _practice_puzzle(game_id, kind, seed)
    return {"seed": seed, "kind": kind, "puzzle": puzzle.public()}


@app.post("/api/practice/{game_id}/check")
async def practice_check(game_id: str, body: PracticeCheckBody) -> dict:
    module, puzzle = _practice_puzzle(game_id, body.kind, body.seed)
    return {"correct": module.check(puzzle, body.answer)}


# --- link duels (backend/duelroom.py) -------------------------------------
# Two people, one link, one duel, outside any match. The room is created from
# /explore, the link is the room id, and the play surface is /play — which is
# already where "you are in a live thing with other people" lives.


class DuelRoomBody(BaseModel):
    duel_game_id: str


def _room_seat(room: duelroom.DuelRoom, seat_id: str) -> dict:
    return {
        "room_id": room.id,
        "seat_id": seat_id,
        "duel_game_id": room.duel_game_id,
    }


@app.post("/api/duels")
async def create_duel_room(body: DuelRoomBody) -> dict:
    """A room with its creator in seat "a" and a link to send someone."""
    if not engine.registry.has_duel(body.duel_game_id):
        raise HTTPException(status_code=404, detail="No such duel.")
    room = duelroom.create_room(body.duel_game_id)
    await room_store.add(room)
    touch_room(room.id)
    return _room_seat(room, room.seats["a"].id)


@app.post("/api/duels/{room_id}/join")
async def join_duel_room(room_id: str) -> dict:
    """Take the free seat, or be told there is none and watch instead.

    A full room is not an error: `seat_id` comes back null and the client
    connects as a watcher, which the duel modules already understand.
    """
    room = await room_store.get(room_id)
    if room is None:
        raise HTTPException(status_code=404, detail="No such duel room.")
    async with room_locks.for_match(room_id):
        touch_room(room_id)
        seat = duelroom.claim_seat(room)
    if seat is None:
        return {"room_id": room.id, "seat_id": None,
                "duel_game_id": room.duel_game_id}
    return _room_seat(room, seat.id)


@app.get("/api/duels/{room_id}")
async def get_duel_room(room_id: str) -> dict:
    room = await room_store.get(room_id)
    if room is None:
        raise HTTPException(status_code=404, detail="No such duel room.")
    return {"room": room.public()}


@app.post("/api/matches")
async def create_match() -> dict:
    match = engine.create_match()
    await store.add(match)
    touch(match.id)
    return {"match": match.public()}


async def _require_match(match_id: str) -> Match:
    match = await store.get(match_id)
    if match is None:
        raise HTTPException(status_code=404, detail="Match not found.")
    return match


@app.post("/api/matches/{match_id}/join")
async def join_match(match_id: str, body: JoinBody) -> dict:
    match = await _require_match(match_id)
    async with locks.for_match(match_id):
        touch(match_id)
        try:
            player, result = engine.join_match(
                match, body.name, body.team_id, avatar=body.avatar
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        await apply_and_broadcast(match, result)
    return {"player": player.public(), "match": match.public()}


@app.post("/api/matches/{match_id}/rejoin")
async def rejoin_match(match_id: str, body: RejoinBody) -> dict:
    """Trade a rejoin code for the player id that owns the seat.

    Unlike /join this works at any point in a match — that is the whole point.
    Nothing changes here; the client connects with the id it gets back and the
    socket's usual `on_reconnect` does the rest.
    """
    match = await _require_match(match_id)
    async with locks.for_match(match_id):
        touch(match_id)
        try:
            player = engine.rejoin(match, body.code)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
    return {"player": player.public(), "match": match.public()}


@app.get("/api/matches/{match_id}")
async def get_match(match_id: str) -> dict:
    match = await _require_match(match_id)
    return {"match": match.public()}


# --- WebSocket (T3.4) ---

def _run_lobby_action(match: Match, player_id: str, fields: dict) -> EngineResult:
    action = fields["action"]
    if action == "set_avatar":
        return engine.set_avatar(match, player_id, fields.get("avatar"))
    if action == "set_team":
        return engine.set_team(match, player_id, fields.get("team_id", ""))
    if action == "move":
        return engine.host_move(
            match, player_id, fields.get("target_id", ""), fields.get("team_id", "")
        )
    if action == "kick":
        return engine.host_kick(match, player_id, fields.get("target_id", ""))
    if action == "set_min_players":
        return engine.host_set_min_players(match, player_id, fields.get("value", 0))
    if action == "set_max_players":
        return engine.host_set_max_players(match, player_id, fields.get("value", 0))
    if action == "set_level_count":
        return engine.host_set_level_count(match, player_id, fields.get("value", 0))
    if action == "set_duel_seconds":
        return engine.host_set_duel_seconds(match, player_id, fields.get("value", 0))
    if action == "set_team_name":
        return engine.host_set_team_name(
            match, player_id, fields.get("team_id", ""), fields.get("name", "")
        )
    if action == "start":
        return engine.host_start(match, player_id)
    if action == "cancel_session":
        return engine.host_cancel_session(match, player_id)
    if action == "end_session":
        return engine.host_end_session(match, player_id)
    if action == "leave":
        return engine.leave_match(match, player_id)
    if action == "claim_leader":
        return engine.claim_leader(match, player_id)
    if action == "release_leader":
        return engine.release_leader(match, player_id)
    if action == "assign_role":
        return engine.assign_role(
            match, player_id, fields.get("target_id", ""), fields.get("role_id", "")
        )
    if action == "assign_game":
        return engine.assign_game(
            match, player_id, fields.get("target_id", ""), fields.get("game_id", "")
        )
    if action == "god_set_leader":
        return engine.god_set_leader(match, player_id, fields.get("target_id", ""))
    return engine.claim_host(match, player_id)  # claim_host


async def _shutter_cancelled(match_id: str) -> None:
    """Close every socket of a cancelled lobby and drop the match.

    The same teardown `evict_stale` does, with the close code that tells the
    client this was the host's doing rather than a lost match.
    """
    timers.cancel_match(match_id)
    for open_socket in manager.drop_match(match_id):
        with contextlib.suppress(Exception):
            await open_socket.close(code=protocol.CLOSE_CANCELLED)
    await store.remove(match_id)
    locks.discard(match_id)
    last_activity.pop(match_id, None)


def _too_fast(match_id: str, player_id: str) -> bool:
    now = time.monotonic()
    last = _last_submit.get((match_id, player_id), 0.0)
    if (now - last) * 1000 < config.SUBMIT_MIN_INTERVAL_MS:
        return True
    _last_submit[(match_id, player_id)] = now
    return False


@app.websocket("/ws/duels/{room_id}")
async def duel_room_endpoint(socket: WebSocket, room_id: str, seat_id: str = ""):
    """A link duel. Readiness, moves, rematches, and anyone else watching.

    Its own endpoint rather than a branch on the match one: that endpoint opens
    by looking up a match, carries a God branch, a submit rate limiter and
    about fifteen message branches, and a room has none of them.
    """
    await socket.accept()
    room = await room_store.get(room_id)
    if room is None:
        await socket.close(code=protocol.CLOSE_UNKNOWN)
        return
    # A seat id must be one of this room's, or you are a watcher. An id from
    # some *other* room is not a watcher, it is a mistake worth naming.
    is_seat = room.side_of(seat_id) is not None
    if seat_id and not is_seat and not seat_id.startswith("w_"):
        await socket.close(code=protocol.CLOSE_UNKNOWN)
        return
    viewer_id = seat_id or f"w_{secrets.token_hex(6)}"

    old = room_manager.get(room_id, viewer_id)
    # Publish the replacement before closing: the old handler's finally block
    # must not mark this seat disconnected or withdraw its readiness.
    room_manager.register(room_id, viewer_id, socket)
    if old is not None:
        with contextlib.suppress(Exception):
            await old.close(code=protocol.CLOSE_SUPERSEDED)

    try:
        async with room_locks.for_match(room_id):
            touch_room(room_id)
            if is_seat:
                duelroom.on_connect(room, viewer_id)
                # Connecting shows the room. The first round opens only when
                # both players are connected and have explicitly readied up.
                module = engine.registry.duel_by_id(room.duel_game_id)
                result = duelroom.open_duel(room, module)
                if result.changed:
                    await room_apply_and_broadcast(room, result)
                else:
                    await broadcast_room(room)
            else:
                await room_manager.send(
                    socket, protocol.duel_room_state(room, viewer_id)
                )

        while True:
            raw = await socket.receive_json()
            parsed = protocol.parse_room_message(raw)
            if isinstance(parsed, str):
                await room_manager.send(socket, protocol.error_message(parsed))
                continue
            msg_type, fields = parsed

            if msg_type == protocol.DUEL_CHOICE:
                async with room_locks.for_match(room_id):
                    touch_room(room_id)
                    result = duelroom.choose(
                        room, viewer_id, fields["duel_id"],
                        fields["round"], fields["choice"],
                    )
                    if not result.ok:
                        await room_manager.send(
                            socket, protocol.error_message(result.error or "Rejected.")
                        )
                        continue
                    await room_apply_and_broadcast(room, result)
            elif msg_type in (protocol.READY, protocol.REMATCH):
                async with room_locks.for_match(room_id):
                    touch_room(room_id)
                    if msg_type == protocol.READY:
                        result = duelroom.mark_ready(
                            room, viewer_id, engine.registry.duel_by_id(room.duel_game_id)
                        )
                    else:
                        result = duelroom.rematch(room, viewer_id)
                    if not result.ok:
                        await room_manager.send(
                            socket, protocol.error_message(result.error or "Rejected.")
                        )
                        continue
                    await room_apply_and_broadcast(room, result)
            else:  # request_state / heartbeat
                async with room_locks.for_match(room_id):
                    touch_room(room_id)
                    await room_manager.send(
                        socket, protocol.duel_room_state(room, viewer_id)
                    )
    except WebSocketDisconnect:
        pass
    finally:
        if room_manager.unregister(room_id, viewer_id, socket) and is_seat:
            if await room_store.get(room_id) is not None:
                async with room_locks.for_match(room_id):
                    # Marked away, not removed: the duel carries on without
                    # them and their missing choice loses the round. Pausing
                    # would let whoever is losing freeze it by pulling the plug.
                    duelroom.on_disconnect(room, viewer_id)
                    await broadcast_room(room)


@app.websocket("/ws/quiz")
async def quiz_endpoint(
    socket: WebSocket,
    token: str = "",
    host_key: str = "",
):
    """ROLL CALL. One room, one host, everybody else on their own link.

    Two kinds of viewer and no third: a participant identified by the token in
    their invitation, and the Grandmaster, who proves it with the host key or
    the cookie that key earned. There is no watcher seat, because there is no
    public join code to arrive through.
    """
    await socket.accept()

    cookie = socket.cookies.get(quizgate.COOKIE_NAME)
    is_host = quizgate.authorised(host_key or None, cookie)
    person = rollcall.by_token(token) if token else None

    if not is_host and person is None:
        await socket.close(code=protocol.CLOSE_UNKNOWN)
        return
    if person is not None and not person.registered:
        # They have a valid link but have not chosen a name yet, so they have
        # no card. The registration page is where they belong.
        await socket.close(code=protocol.CLOSE_UNKNOWN)
        return

    viewer_id = QUIZ_HOST_VIEWER if is_host and person is None else person.id

    old = quiz_manager.get(QUIZ_ROOM_ID, viewer_id)
    # Publish the replacement before closing the old one, or that handler's
    # finally block marks this seat away a moment after it arrived.
    quiz_manager.register(QUIZ_ROOM_ID, viewer_id, socket)
    if old is not None:
        with contextlib.suppress(Exception):
            await old.close(code=protocol.CLOSE_SUPERSEDED)

    try:
        async with quiz_lock.for_match(QUIZ_ROOM_ID):
            room = quiz_room()
            refresh_quiz_seats(room)
            if person is not None:
                quizroom.on_connect(room, person.id)
            await broadcast_quiz(room)

        while True:
            raw = await socket.receive_json()
            parsed = protocol.parse_quiz_message(raw)
            if isinstance(parsed, str):
                await quiz_manager.send(socket, protocol.error_message(parsed))
                continue
            msg_type, fields = parsed

            async with quiz_lock.for_match(QUIZ_ROOM_ID):
                room = quiz_room()

                if msg_type == protocol.QUIZ_ANSWER:
                    if person is None:
                        await quiz_manager.send(socket, protocol.error_message(
                            "The host does not play."))
                        continue
                    choice = fields["choice"]
                    try:
                        quizroom.pick(
                            room, person.id,
                            config.QUIZ_SAT_OUT if choice is None else choice,
                        )
                    except quizroom.Rejected as exc:
                        await quiz_manager.send(
                            socket, protocol.error_message(str(exc)))
                        continue
                    await broadcast_quiz(room)

                elif msg_type == protocol.QUIZ_HOST:
                    if not is_host:
                        # Not an error worth explaining: a player's client has
                        # no reason to send this, so anything that does is
                        # poking at it.
                        await quiz_manager.send(socket, protocol.error_message(
                            "Only the host can do that."))
                        continue
                    action = fields["action"]
                    try:
                        if action == "reset":
                            room = reset_quiz_room()
                            refresh_quiz_seats(room)
                            for seated, _ in quiz_manager.match_sockets(QUIZ_ROOM_ID):
                                quizroom.on_connect(room, seated)
                        else:
                            {
                                "start": quizroom.start,
                                "reveal": quizroom.reveal,
                                "next": quizroom.next_question,
                                "finish": quizroom.finish,
                                "close": quizroom.close,
                            }[action](room)
                    except quizroom.Rejected as exc:
                        await quiz_manager.send(
                            socket, protocol.error_message(str(exc)))
                        continue
                    await broadcast_quiz(room)

                else:                       # request_state / heartbeat
                    await quiz_manager.send(socket, protocol.quiz_room_state(
                        room, None if is_host else viewer_id, is_host=is_host))

    except WebSocketDisconnect:
        pass
    finally:
        if quiz_manager.unregister(QUIZ_ROOM_ID, viewer_id, socket) and person:
            async with quiz_lock.for_match(QUIZ_ROOM_ID):
                # Away, not removed. With no clock in this game, waiting for a
                # dropped phone to come back would stall the whole room.
                quizroom.on_disconnect(quiz_room(), person.id)
                await broadcast_quiz(quiz_room())


@app.websocket("/ws/matches/{match_id}")
async def websocket_endpoint(socket: WebSocket, match_id: str, player_id: str = ""):
    """One socket per viewer. `player_id` carries a player id or a God's
    observer id (backend/god.py) — the ids are prefix-namespaced, and every
    path below either treats them alike or asks which it is."""
    await socket.accept()
    match = await store.get(match_id)
    if match is None or (
        player_id not in match.players and player_id not in match.observers
    ):
        await socket.close(code=protocol.CLOSE_UNKNOWN)
        return
    is_god = player_id in match.observers

    # One socket per player: the new connection supersedes the old.
    old = manager.get(match_id, player_id)
    # The old handler may finish during close(); its cleanup must see the
    # replacement and leave the player's connection state alone.
    manager.register(match_id, player_id, socket)
    if old is not None:
        with contextlib.suppress(Exception):
            await old.close(code=protocol.CLOSE_SUPERSEDED)

    async with locks.for_match(match_id):
        touch(match_id)
        if is_god:
            # A God arriving mutates nothing and tells nobody: no reconnect to
            # resume, and no broadcast, because there is no news at the table.
            await manager.send(socket, protocol.state_snapshot(match, player_id))
        else:
            player = match.players[player_id]
            if not player.connected:
                # True reconnect: resume resting/holding; fresh main while solving.
                result = engine.on_reconnect(match, player_id)
                await apply_and_broadcast(match, result)
            else:
                await manager.broadcast_state(match)
            await manager.send(socket, protocol.state_snapshot(match, player_id))

    try:
        while True:
            raw = await socket.receive_json()
            parsed = protocol.parse_client_message(raw)
            if isinstance(parsed, str):
                await manager.send(socket, protocol.error_message(parsed))
                continue
            msg_type, fields = parsed

            if is_god and msg_type not in protocol.GOD_MESSAGE_TYPES:
                # Everything else on this socket is a move in the game, and a
                # God does not get to play. The engine refuses them all anyway
                # (each looks the actor up in `match.players` and finds
                # nothing), but a read-only seat should say so rather than rely
                # on every future engine method failing closed by accident.
                await manager.send(
                    socket, protocol.error_message("A God seat only watches.")
                )
                continue

            if msg_type == protocol.LOBBY_ACTION:
                async with locks.for_match(match_id):
                    touch(match_id)
                    result = _run_lobby_action(match, player_id, fields)
                    if not result.ok:
                        await manager.send(
                            socket, protocol.error_message(result.error or "Rejected.")
                        )
                        continue
                    for kicked_id in result.kicked_player_ids:
                        kicked_socket = manager.get(match_id, kicked_id)
                        if kicked_socket is not None:
                            manager.unregister(match_id, kicked_id, kicked_socket)
                            with contextlib.suppress(Exception):
                                await kicked_socket.close(code=protocol.CLOSE_KICKED)
                    await apply_and_broadcast(match, result)
                    if player_id in result.kicked_player_ids:
                        # `leave` is the one action that kicks its own caller,
                        # so the loop above has just closed *this* socket. Stand
                        # down instead of going back around to receive_json,
                        # which would raise on a socket the server itself shut.
                        # The broadcast above already told everyone else.
                        return
                    if match.status == "cancelled":
                        # The lobby is gone. Everyone has the snapshot saying
                        # so; close them out and drop the match rather than
                        # leaving a dead code someone can still join.
                        await _shutter_cancelled(match_id)
                        return
            elif msg_type == protocol.SUBMIT_ANSWER:
                if _too_fast(match_id, player_id):
                    await manager.send(socket, protocol.error_message("Too fast."))
                    continue
                async with locks.for_match(match_id):
                    touch(match_id)
                    result = engine.submit_answer(
                        match, player_id, fields["puzzle_id"], fields["answer"]
                    )
                    if not result.ok:
                        # Protocol §2.1 wording for the stale-puzzle case.
                        text = result.error or "Rejected."
                        if text == "stale or unknown puzzle":
                            text = "Puzzle is no longer active"
                        await manager.send(socket, protocol.error_message(text))
                        continue
                    await apply_and_broadcast(match, result)
            elif msg_type == protocol.DUEL_CHOICE:
                if _too_fast(match_id, player_id):
                    await manager.send(socket, protocol.error_message("Too fast."))
                    continue
                async with locks.for_match(match_id):
                    touch(match_id)
                    result = engine.duel_choice(
                        match, player_id, fields["duel_id"],
                        fields["round"], fields["choice"],
                    )
                    if not result.ok:
                        await manager.send(
                            socket, protocol.error_message(result.error or "Rejected.")
                        )
                        continue
                    await apply_and_broadcast(match, result)
            elif msg_type in (
                protocol.CHOOSE_WAIT,
                protocol.CHOOSE_BONUS,
                protocol.BUY_PERK,
                protocol.GIVE_LEADER,
                protocol.REQUEST_STAKE,
                protocol.ANSWER_STAKE,
            ):
                async with locks.for_match(match_id):
                    touch(match_id)
                    if msg_type == protocol.CHOOSE_WAIT:
                        result = engine.choose_wait(match, player_id)
                    elif msg_type == protocol.CHOOSE_BONUS:
                        result = engine.choose_bonus(match, player_id)
                    elif msg_type == protocol.BUY_PERK:
                        result = engine.buy_perk(
                            match,
                            player_id,
                            fields["perk_id"],
                            fields.get("target_id"),
                        )
                    elif msg_type == protocol.REQUEST_STAKE:
                        result = engine.request_stake(
                            match, player_id, fields["amount"]
                        )
                    elif msg_type == protocol.ANSWER_STAKE:
                        result = engine.answer_stake(
                            match, player_id, fields["amount"]
                        )
                    else:
                        result = engine.give_leader(
                            match, player_id, fields["target_id"]
                        )
                    if not result.ok:
                        await manager.send(
                            socket, protocol.error_message(result.error or "Rejected.")
                        )
                        continue
                    await apply_and_broadcast(match, result)
            else:  # request_state / heartbeat
                async with locks.for_match(match_id):
                    touch(match_id)
                    await manager.send(socket, protocol.state_snapshot(match, player_id))
    except WebSocketDisconnect:
        pass
    finally:
        # A God leaving is news to nobody, so it skips the disconnect path
        # rather than relying on `on_disconnect` shrugging at an unknown id.
        if manager.unregister(match_id, player_id, socket) and not is_god:
            if await store.get(match_id) is not None:
                async with locks.for_match(match_id):
                    result = engine.on_disconnect(match, player_id)
                    if result.changed:
                        await manager.broadcast_state(match)
