"""PARTY GAMES server (backend/partyserver.py) through a real FastAPI app.

The rooms are each game's to test. These check the wiring every party game
gets from the shared server, using the smallest room that satisfies the
`PartyRoom` protocol: a signed-in account joins with the code and is the
seat from then on, the host key gates the host, every socket gets its own
snapshot, a dropped phone is only gone after the grace period, and the
host's shared tools (remove, mark gone, reset with undo, new game night, the
prompt review) work.

All the sockets in a test share one TestClient, so they run on one event
loop the way they do in production; each player is told apart by the
session cookie it sends. The server's clock is a `Clock` the test moves by
hand, so the grace period and the room's clocks run in no time.
"""

from __future__ import annotations

import contextlib
import json
import time
from contextlib import ExitStack
from dataclasses import dataclass
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from backend import accounts, config, protocol
from backend.partybank import PromptBank
from backend.partyseats import Refused, Seat, SeatStore, clean
from backend.partyserver import PartyServer

SLUG = "partytest"
CODE = "K7QM"
HOST_URL = f"/ws/{SLUG}?as=host&host_key=dev"


# --- the smallest room ----------------------------------------------------

class FakeRoom:
    """Seats with a connection state, a phase, one secret per player, and an
    alarm the clock can run out on."""

    def __init__(self, seats: list[Seat]):
        self.phase = "lobby"
        self.seats: dict[str, dict] = {}
        self.secrets: dict[str, str] = {}
        self.alarm: float | None = None
        self.refresh(seats)

    def refresh(self, seats):
        if self.phase != "lobby":
            return
        present = {s.id for s in seats}
        for gone in [sid for sid in self.seats if sid not in present]:
            del self.seats[gone]
        for s in seats:
            self.seats.setdefault(s.id, {"connected": False, "reconnecting": False, "gone": False})
            self.seats[s.id]["name"] = s.name

    def on_connect(self, seat_id):
        if seat_id in self.seats:
            self.seats[seat_id].update(connected=True, reconnecting=False, gone=False)

    def on_drop(self, seat_id):
        seat = self.seats.get(seat_id)
        if seat and seat["connected"]:
            seat["reconnecting"] = True

    def on_disconnect(self, seat_id):
        if seat_id in self.seats:
            self.seats[seat_id].update(connected=False, reconnecting=False, gone=True)

    def tick(self, now):
        if self.alarm is not None and now >= self.alarm:
            self.alarm, self.phase = None, "rung"
            return True
        return False

    def public(self, viewer, now):
        view = {"phase": self.phase, "whispers": len(self.secrets),
                "players": [{"id": sid, "name": s["name"], "connected": s["connected"],
                             "reconnecting": s["reconnecting"], "total": 0}
                            for sid, s in self.seats.items()]}
        if viewer in self.secrets:
            view["secret"] = self.secrets[viewer]
        return view


class RulesRefused(ValueError):
    """A rules module's own refusal, as rrrules.Refused is."""


def on_player(server, seat_id, msg):
    text = msg.get("text")
    if not isinstance(text, str) or not text:
        raise Refused("Say something.")
    if text == "against the rules":
        raise RulesRefused("The rules say no.")
    server.room.secrets[seat_id] = text


def on_host(server, action, msg):
    if action == "start":
        server.room.phase = "playing"
    elif action == "alarm":
        server.room.alarm = server.now() + 5


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self) -> float:
        return self.t

    def advance(self, seconds: float) -> None:
        self.t += seconds


def one_line(payload):
    text = clean(payload.get("text"))
    if not text:
        raise Refused("Write the prompt first.")
    return {"text": text}


# --- fixtures and helpers -------------------------------------------------

@dataclass
class Player:
    seat_id: str
    name: str
    headers: dict


@dataclass
class Game:
    server: PartyServer
    client: TestClient
    clock: Clock

    @property
    def room(self) -> FakeRoom:
        return self.server.room

    def join(self, first: str = "Player", code: str = CODE) -> Player:
        headers = signed_in(first)
        response = self.client.post(f"/api/{SLUG}/join", json={"code": code}, headers=headers)
        assert response.status_code == 200, response.text
        return Player(response.json()["id"], response.json()["name"], headers)

    def ws(self, player: Player):
        return self.client.websocket_connect(f"/ws/{SLUG}", headers=player.headers)

    def host(self):
        return self.client.websocket_connect(HOST_URL)


def signed_in(first: str) -> dict:
    """A fresh site account, and the cookie header a browser signed in to it sends."""
    user = accounts.create_user(first, "Tester", None, f"u{uuid4().hex[:10]}",
                                "a long enough password")
    return {"cookie": f"{config.SESSION_COOKIE}={accounts.create_session(user.id)}"}


@pytest.fixture
def store(monkeypatch):
    monkeypatch.setenv("RELAY_PARTYTEST_DB", ":memory:")
    monkeypatch.delenv("RELAY_PARTYTEST_HOST_KEY", raising=False)
    seats = SeatStore(SLUG, code_length=4)
    seats.connect()
    seats.set_code(CODE)
    yield seats
    seats.close()


def make_server(store, clock, **overrides) -> PartyServer:
    options = dict(title="Party Test", store=store, make_room=FakeRoom,
                   host_key_env="RELAY_PARTYTEST_HOST_KEY", grace_seconds=30,
                   tick_seconds=0.01, undo_seconds=10, max_players=4,
                   player_moves=("whisper",), host_actions=("start", "alarm"),
                   on_player=on_player, on_host=on_host, refusals=(RulesRefused,),
                   clock=clock)
    options.update(overrides)
    return PartyServer(SLUG, **options)


@contextlib.contextmanager
def serving(server: PartyServer, clock: Clock):
    @contextlib.asynccontextmanager
    async def lifespan(app):
        server.startup()
        yield
        server.shutdown()

    app = FastAPI(lifespan=lifespan)
    app.include_router(server.router)
    with TestClient(app) as client:
        yield Game(server, client, clock)


@pytest.fixture
def game(store):
    clock = Clock()
    with serving(make_server(store, clock), clock) as running:
        yield running


@pytest.fixture
def bank_game(store):
    clock = Clock()
    bank = PromptBank(store, per_seat=2, validate=one_line,
                      deck=[{"text": "Name a fruit", "tag": "family"},
                            {"text": "Name a sin", "tag": "spicy"}])
    with serving(make_server(store, clock, bank=bank), clock) as running:
        yield running


def state(ws) -> dict:
    """Read until the next snapshot, skipping anything else."""
    while True:
        msg = ws.receive_json()
        if msg["type"] == "state":
            return msg["state"]


def until(ws, check, limit: int = 50) -> dict:
    """Read snapshots until one passes `check`. Every change broadcasts to
    every socket, so a socket can have several queued."""
    for _ in range(limit):
        view = state(ws)
        if check(view):
            return view
    raise AssertionError("expected snapshot never arrived")


def error(ws) -> str:
    while True:
        msg = ws.receive_json()
        if msg["type"] == "error":
            return msg["error"]


def closed_with(ws) -> int:
    """Read until the server closes this socket; its close code."""
    with pytest.raises(WebSocketDisconnect) as closed:
        for _ in range(50):
            ws.receive_json()
    return closed.value.code


def wait_for(check, timeout: float = 2.0) -> None:
    """For what the clock task does on its own, without blocking on a socket."""
    deadline = time.monotonic() + timeout
    while not check():
        if time.monotonic() > deadline:
            raise AssertionError("never happened")
        time.sleep(0.01)


def player_view(view: dict, seat_id: str) -> dict:
    return next(p for p in view["players"] if p["id"] == seat_id)


def host_step(ws, action: str, **fields) -> None:
    ws.send_json({"type": "host", "action": action, **fields})


def reason(response) -> str:
    return response.json()["detail"]["reason"]


# --- pages and the host door ----------------------------------------------

def test_pages_serve(game):
    assert game.client.get(f"/{SLUG}?code={CODE}").status_code == 200
    assert "Host key" in game.client.get(f"/{SLUG}host").text


def test_the_host_key_is_refused_then_accepted(game):
    wrong = game.client.post(f"/{SLUG}host", data={"key": "nope"})
    assert wrong.status_code == 401 and "not the host key" in wrong.text
    right = game.client.post(f"/{SLUG}host", data={"key": "dev"}, follow_redirects=False)
    assert right.status_code == 303 and game.server.cookie_name in right.cookies
    assert "Host key" not in game.client.get(f"/{SLUG}host").text


def test_a_key_on_the_url_leaves_a_cookie(game):
    page = game.client.get(f"/{SLUG}host?key=dev")
    assert "Host key" not in page.text
    assert game.server.cookie_name in page.headers.get("set-cookie", "")


def test_the_host_key_comes_from_the_environment(store, monkeypatch):
    monkeypatch.setenv("RELAY_PARTYTEST_HOST_KEY", "s3cret")
    server = make_server(store, Clock())
    assert server.host_key == "s3cret"
    assert not server.host_authorised("dev", None)
    assert server.host_authorised("s3cret", None)


def test_player_moves_may_not_shadow_the_reserved_types(store):
    with pytest.raises(ValueError):
        make_server(store, Clock(), player_moves=("whisper", "host"))


# --- joining --------------------------------------------------------------

def test_signed_out_is_asked_to_sign_in(game):
    response = game.client.get(f"/api/{SLUG}/me")
    assert response.status_code == 401 and reason(response) == "signed_out"
    assert game.client.post(f"/api/{SLUG}/join", json={"code": CODE}).status_code == 401


def test_signed_in_but_not_joined(game):
    response = game.client.get(f"/api/{SLUG}/me", headers=signed_in("Ada"))
    assert response.status_code == 404 and reason(response) == "not_joined"
    assert response.json()["detail"]["locked"] is False
    assert response.json()["detail"]["account"]["first_name"] == "Ada"


def test_join_with_the_code(game):
    headers = signed_in("Grace")
    joined = game.client.post(f"/api/{SLUG}/join", json={"code": " k7qm "}, headers=headers)
    assert joined.status_code == 200
    me = joined.json()
    assert me["name"] == "Grace" and me["joined"] and me["locked"] is False
    assert "prompts" not in me                     # this game has no bank
    assert game.client.get(f"/api/{SLUG}/me", headers=headers).json()["id"] == me["id"]
    again = game.client.post(f"/api/{SLUG}/join", json={"code": CODE}, headers=headers)
    assert again.json()["id"] == me["id"]          # harmless


def test_a_wrong_code_is_refused(game):
    response = game.client.post(f"/api/{SLUG}/join", json={"code": "NOPE"},
                                headers=signed_in("Ada"))
    assert response.status_code == 400 and "doesn't match" in response.json()["detail"]
    assert game.server.store.all_seats() == []


def test_a_full_room_is_refused(game):
    for i in range(4):
        game.join(f"P{i}")
    response = game.client.post(f"/api/{SLUG}/join", json={"code": CODE},
                                headers=signed_in("Late"))
    assert response.status_code == 400 and "full" in response.json()["detail"]


def test_two_of_the_same_first_name(game):
    assert game.join("Sam").name == "Sam"
    assert game.join("Sam").name == "Sam T."


def test_nobody_joins_after_the_start(game):
    game.join("Ada")
    with game.host() as host:
        host_step(host, "start")
        until(host, lambda v: v["phase"] == "playing")
    late = signed_in("Late")
    response = game.client.post(f"/api/{SLUG}/join", json={"code": CODE}, headers=late)
    assert response.status_code == 400 and "already started" in response.json()["detail"]
    me = game.client.get(f"/api/{SLUG}/me", headers=late)
    assert reason(me) == "not_joined" and me.json()["detail"]["locked"] is True


# --- the socket -----------------------------------------------------------

@pytest.mark.parametrize("url, signed", [
    (f"/ws/{SLUG}", False),
    (f"/ws/{SLUG}", True),                         # signed in, never joined
    (f"/ws/{SLUG}?as=host", False),
    (f"/ws/{SLUG}?as=host&host_key=wrong", False),
])
def test_a_socket_without_a_seat_or_the_key_is_closed(game, url, signed):
    headers = signed_in("Nobody") if signed else {}
    with pytest.raises(WebSocketDisconnect) as closed:
        with game.client.websocket_connect(url, headers=headers) as ws:
            ws.receive_json()
    assert closed.value.code == protocol.CLOSE_UNKNOWN


def test_the_host_cookie_opens_the_host_socket(game):
    game.client.post(f"/{SLUG}host", data={"key": "dev"})
    with game.client.websocket_connect(f"/ws/{SLUG}?as=host") as host:
        view = state(host)
    assert view["is_host"] is True and view["you"] is None


def test_only_the_host_sees_the_code(game):
    ada = game.join("Ada")
    with game.host() as host:
        view = state(host)
        assert view["code"] == CODE and view["can_undo_reset"] is False
        assert view["settings"] == {}
    with game.ws(ada) as ws:
        view = state(ws)
        assert "code" not in view and "settings" not in view
        assert view["you"] == ada.seat_id and view["is_host"] is False


def test_every_viewer_gets_their_own_snapshot(game):
    ada, bo = game.join("Ada"), game.join("Bo")
    with ExitStack() as stack:
        host = stack.enter_context(game.host())
        a = stack.enter_context(game.ws(ada))
        b = stack.enter_context(game.ws(bo))
        a.send_json({"type": "whisper", "text": "apple"})
        assert until(a, lambda v: v["whispers"] == 1)["secret"] == "apple"
        for other in (b, host):
            view = until(other, lambda v: v["whispers"] == 1)
            assert "apple" not in json.dumps(view)


def test_connecting_and_dropping_show_on_the_roster(game):
    ada = game.join("Ada")
    with game.host() as host:
        with game.ws(ada) as ws:
            until(host, lambda v: player_view(v, ada.seat_id)["connected"])
            ws.close()
            until(host, lambda v: player_view(v, ada.seat_id)["reconnecting"])


def test_messages_are_checked(game):
    ada = game.join("Ada")
    with ExitStack() as stack:
        host = stack.enter_context(game.host())
        ws = stack.enter_context(game.ws(ada))
        ws.send_json({"type": "host", "action": "start"})
        assert "host" in error(ws).lower()
        ws.send_json({"type": "dance"})
        assert error(ws) == "Unknown message type."
        ws.send_json(["not", "an", "object"])
        assert error(ws) == "Messages are JSON objects."
        ws.send_text("not json")
        assert error(ws) == "Messages are JSON objects."
        ws.send_json({"type": "whisper", "text": ""})
        assert error(ws) == "Say something."               # a hook's refusal
        ws.send_json({"type": "whisper", "text": "against the rules"})
        assert error(ws) == "The rules say no."            # one the game listed
        host.send_json({"type": "whisper", "text": "hi"})
        assert error(host) == "The host does not play."
        host_step(host, "conquer")
        assert error(host) == "Unknown host action."
        ws.send_json({"type": "request_state"})
        assert state(ws)["you"] == ada.seat_id
    assert game.room.phase == "lobby"


def test_a_newer_socket_takes_over(game):
    ada = game.join("Ada")
    with game.ws(ada) as first:
        state(first)
        with game.ws(ada) as second:
            assert closed_with(first) == protocol.CLOSE_SUPERSEDED
            state(second)
            assert game.room.seats[ada.seat_id]["connected"]


# --- the grace period and the clock ---------------------------------------

def test_coming_back_inside_the_grace_period_changes_nothing(game):
    ada = game.join("Ada")
    with ExitStack() as stack:
        host = stack.enter_context(game.host())
        stack.enter_context(game.ws(ada)).close()
        until(host, lambda v: player_view(v, ada.seat_id)["reconnecting"])
        game.clock.advance(29)
        time.sleep(0.1)                                    # ten beats of the clock
        assert not game.room.seats[ada.seat_id]["gone"]
        stack.enter_context(game.ws(ada))
        until(host, lambda v: player_view(v, ada.seat_id)["connected"]
              and not player_view(v, ada.seat_id)["reconnecting"])
        game.clock.advance(60)
        time.sleep(0.1)
        assert not game.room.seats[ada.seat_id]["gone"]


def test_staying_away_past_the_grace_period_is_leaving(game):
    ada = game.join("Ada")
    with ExitStack() as stack:
        host = stack.enter_context(game.host())
        stack.enter_context(game.ws(ada)).close()
        until(host, lambda v: player_view(v, ada.seat_id)["reconnecting"])
        game.clock.advance(30)
        wait_for(lambda: game.room.seats[ada.seat_id]["gone"])
        view = until(host, lambda v: not player_view(v, ada.seat_id)["reconnecting"])
        assert player_view(view, ada.seat_id)["connected"] is False


def test_the_clock_runs_the_rooms_clocks(game):
    with game.host() as host:
        host_step(host, "alarm")
        state(host)
        game.clock.advance(5)
        until(host, lambda v: v["phase"] == "rung")


def test_tick_is_callable_directly(game):
    game.room.alarm = game.clock() + 1
    assert game.server.tick() is False
    game.clock.advance(1)
    assert game.server.tick() is True and game.room.phase == "rung"


# --- the host's shared tools ----------------------------------------------

def test_reset_and_undo(game):
    ada = game.join("Ada")
    with ExitStack() as stack:
        host = stack.enter_context(game.host())
        stack.enter_context(game.ws(ada)).send_json({"type": "whisper", "text": "kept"})
        host_step(host, "start")
        until(host, lambda v: v["phase"] == "playing" and v["whispers"] == 1)
        host_step(host, "reset")
        view = until(host, lambda v: v["phase"] == "lobby")
        assert view["can_undo_reset"] is True and view["whispers"] == 0
        assert game.room.seats[ada.seat_id]["connected"]   # still here in the new room
        host_step(host, "undo_reset")
        view = until(host, lambda v: v["phase"] == "playing")
        assert view["whispers"] == 1 and view["can_undo_reset"] is False


def test_undo_runs_out(game):
    with game.host() as host:
        host_step(host, "start")
        until(host, lambda v: v["phase"] == "playing")
        host_step(host, "reset")
        until(host, lambda v: v["phase"] == "lobby" and v["can_undo_reset"])
        game.clock.advance(11)
        until(host, lambda v: v["can_undo_reset"] is False)    # the clock closes it
        host_step(host, "undo_reset")
        assert error(host) == "Too late to undo the reset."


def test_a_reset_in_the_lobby_has_nothing_to_undo(game):
    with game.host() as host:
        host_step(host, "reset")
        assert until(host, lambda v: True)["can_undo_reset"] is False


def test_remove_in_the_lobby_closes_their_socket(game):
    ada = game.join("Ada")
    with ExitStack() as stack:
        host = stack.enter_context(game.host())
        ws = stack.enter_context(game.ws(ada))
        host_step(host, "remove", player=ada.seat_id)
        assert closed_with(ws) == protocol.CLOSE_KICKED
        until(host, lambda v: v["players"] == [])
    assert game.server.store.all_seats() == []
    game.join("Ada")                                   # they can join again


def test_remove_needs_the_lobby_and_a_real_player(game):
    ada = game.join("Ada")
    with game.host() as host:
        host_step(host, "remove", player="s_nobody")
        assert "not in this game" in error(host)
        host_step(host, "start")
        until(host, lambda v: v["phase"] == "playing")
        host_step(host, "remove", player=ada.seat_id)
        assert "Mark gone" in error(host)


def test_mark_gone_then_back_by_acting(game):
    ada = game.join("Ada")
    with ExitStack() as stack:
        host = stack.enter_context(game.host())
        ws = stack.enter_context(game.ws(ada))
        host_step(host, "start")
        host_step(host, "drop", player=ada.seat_id)
        until(host, lambda v: v["phase"] == "playing"
              and not player_view(v, ada.seat_id)["connected"])
        assert game.room.seats[ada.seat_id]["gone"]
        ws.send_json({"type": "whisper", "text": "back"})
        until(host, lambda v: player_view(v, ada.seat_id)["connected"])


def test_new_game_night(game):
    ada = game.join("Ada")
    with ExitStack() as stack:
        host = stack.enter_context(game.host())
        ws = stack.enter_context(game.ws(ada))
        host_step(host, "start")
        host_step(host, "new_game")
        assert closed_with(ws) == protocol.CLOSE_KICKED
        view = until(host, lambda v: v["phase"] == "lobby" and v["code"] != CODE)
        assert view["players"] == [] and view["can_undo_reset"] is False
    assert game.server.store.all_seats() == []
    stale = game.client.post(f"/api/{SLUG}/join", json={"code": CODE}, headers=signed_in("Ada"))
    assert stale.status_code == 400


# --- the prompt bank, for the games that have one -------------------------

def test_without_a_bank_there_is_no_prompt_route_or_review(game):
    ada = game.join("Ada")
    response = game.client.post(f"/api/{SLUG}/prompt", json={"slot": 0, "payload": {"text": "Q"}},
                                headers=ada.headers)
    assert response.status_code in (404, 405)
    with game.host() as host:
        assert "review" not in state(host)
        host_step(host, "tag", prompt="d_x", tag="mid")
        assert error(host) == "Unknown host action."


def test_writing_a_prompt(bank_game):
    ada = bank_game.join("Ada")
    me = bank_game.client.get(f"/api/{SLUG}/me", headers=ada.headers).json()
    assert me["prompts_max"] == 2 and [s["written"] for s in me["prompts"]] == [False, False]
    written = bank_game.client.post(f"/api/{SLUG}/prompt", headers=ada.headers,
                                    json={"slot": 1, "payload": {"text": " Name  a pet "}})
    assert written.status_code == 200
    assert written.json()["prompts"][1] == {"slot": 1, "written": True,
                                            "payload": {"text": "Name a pet"}, "edited": False}
    bad = bank_game.client.post(f"/api/{SLUG}/prompt", headers=ada.headers,
                                json={"slot": 2, "payload": {"text": "Q"}})
    assert bad.status_code == 400
    gone = bank_game.client.post(f"/api/{SLUG}/prompt", headers=ada.headers,
                                 json={"slot": 1, "payload": None})
    assert [s["written"] for s in gone.json()["prompts"]] == [False, False]


def test_the_host_reviews_blind_and_the_author_sees_the_tidying(bank_game):
    ada = bank_game.join("Ada")
    bank_game.client.post(f"/api/{SLUG}/prompt", headers=ada.headers,
                          json={"slot": 0, "payload": {"text": "name a pet lol"}})
    with ExitStack() as stack:
        host = stack.enter_context(bank_game.host())
        ws = stack.enter_context(bank_game.ws(ada))
        view = state(host)
        assert view["spicy"] is False
        review = view["review"]
        assert [item["source"] for item in review] == ["player", "deck", "deck"]
        assert ada.seat_id not in json.dumps(review) and "Ada" not in json.dumps(review)
        assert "review" not in state(ws)

        prompt = review[0]["id"]
        host_step(host, "tag", prompt=prompt, tag="fascinating")
        host_step(host, "edit", prompt=prompt, payload={"text": "Name a pet"})
        mine = until(ws, lambda v: v["mine"][0].get("edited"))["mine"]
        assert mine[0]["payload"] == {"text": "Name a pet"} and "tag" not in json.dumps(mine)
        view = until(host, lambda v: v["review"][0]["edited"])
        assert view["review"][0]["tag"] == "fascinating"

        host_step(host, "spicy", on=True)
        until(host, lambda v: v["spicy"] is True)
        host_step(host, "add_prompt", payload={"text": "The host's own"})
        view = until(host, lambda v: any(i["source"] == "host" for i in v["review"]))
        mine_id = next(i["id"] for i in view["review"] if i["source"] == "host")
        host_step(host, "delete_prompt", prompt=mine_id)
        until(host, lambda v: not any(i["source"] == "host" for i in v["review"]))
        host_step(host, "add_prompt", payload={"text": ""})
        assert error(host) == "Write the prompt first."


def test_the_bank_locks_when_the_game_starts(bank_game):
    ada = bank_game.join("Ada")
    with bank_game.host() as host:
        prompt = state(host)["review"][0]["id"]
        host_step(host, "start")
        view = until(host, lambda v: v["phase"] == "playing")
        assert "review" not in view
        host_step(host, "tag", prompt=prompt, tag="out")
        assert "locked" in error(host)
    late = bank_game.client.post(f"/api/{SLUG}/prompt", headers=ada.headers,
                                 json={"slot": 0, "payload": {"text": "Too late"}})
    assert late.status_code == 400 and "locked" in late.json()["detail"]
    assert bank_game.client.get(f"/api/{SLUG}/me", headers=ada.headers).json()["locked"] is True
