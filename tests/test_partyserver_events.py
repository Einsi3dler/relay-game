"""PARTY GAMES server: lightweight events beside the snapshots.

`PartyServer.emit` and a player hook returning False (backend/partyserver.py,
"Lightweight events") exist for Short Fuse's live typing: up to ten updates a
second from every bomb holder, where a full per-viewer snapshot to every
socket each time would be wasteful. These check the addition on its own,
with the smallest room, through a real app: an event reaches every socket,
host included; a quiet move sends no snapshot to anybody; a loud one still
broadcasts, events after the state; a refused move's events go nowhere; and
everything that was there before behaves as it did (tests/test_partyserver.py
covers the rest, unchanged).
"""

from __future__ import annotations

import contextlib
from contextlib import ExitStack
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend import accounts, config
from backend.partyseats import Refused, Seat, SeatStore
from backend.partyserver import PartyServer

SLUG = "eventtest"
CODE = "K7QM"


class Room:
    """Seats, a phase, and a count of loud moves."""

    def __init__(self, seats: list[Seat]):
        self.phase = "lobby"
        self.loud = 0
        self.seats: dict[str, dict] = {}
        self.refresh(seats)

    def refresh(self, seats):
        if self.phase == "lobby":
            self.seats = {s.id: self.seats.get(s.id) or {"name": s.name, "connected": False,
                                                          "reconnecting": False}
                          for s in seats}

    def on_connect(self, seat_id):
        if seat_id in self.seats:
            self.seats[seat_id].update(connected=True, reconnecting=False)

    def on_drop(self, seat_id):
        if seat_id in self.seats:
            self.seats[seat_id]["reconnecting"] = True

    def on_disconnect(self, seat_id):
        if seat_id in self.seats:
            self.seats[seat_id].update(connected=False, reconnecting=False)

    def tick(self, now):
        return False

    def public(self, viewer, now):
        return {"phase": self.phase, "loud": self.loud,
                "players": [{"id": sid, "name": s["name"], "connected": s["connected"],
                             "reconnecting": s["reconnecting"], "total": 0}
                            for sid, s in self.seats.items()]}


def on_player(server, seat_id, msg):
    kind = msg["type"]
    if kind == "whisper":                  # quiet: an event, no snapshot
        server.emit({"type": "whisper", "from": seat_id, "text": msg.get("text")})
        return False
    if kind == "shout":                    # loud: a snapshot and an event
        server.room.loud += 1
        server.emit({"type": "echo", "text": msg.get("text")})
        return None
    if kind == "mutter":                   # refused after emitting
        server.emit({"type": "whisper", "from": seat_id, "text": "never sent"})
        raise Refused("Speak up.")
    if kind == "nothing":                  # quiet, and nothing to say
        return False


def on_host(server, action, msg):
    if action == "start":
        server.room.phase = "playing"


@pytest.fixture
def store(monkeypatch):
    monkeypatch.setenv("RELAY_EVENTTEST_DB", ":memory:")
    seats = SeatStore(SLUG, code_length=4)
    seats.connect()
    seats.set_code(CODE)
    yield seats
    seats.close()


@pytest.fixture
def game(store):
    server = PartyServer(SLUG, title="Event Test", store=store, make_room=Room,
                         host_key_env="RELAY_EVENTTEST_HOST_KEY", grace_seconds=30,
                         tick_seconds=0.01, undo_seconds=10, max_players=4,
                         player_moves=("whisper", "shout", "mutter", "nothing"),
                         host_actions=("start",), on_player=on_player, on_host=on_host,
                         clock=lambda: 1000.0)

    @contextlib.asynccontextmanager
    async def lifespan(app):
        server.startup()
        yield
        server.shutdown()

    app = FastAPI(lifespan=lifespan)
    app.include_router(server.router)
    with TestClient(app) as client:
        yield server, client


def join(client, first: str) -> dict:
    user = accounts.create_user(first, "Tester", None, f"u{uuid4().hex[:10]}",
                                "a long enough password")
    headers = {"cookie": f"{config.SESSION_COOKIE}={accounts.create_session(user.id)}"}
    response = client.post(f"/api/{SLUG}/join", json={"code": CODE}, headers=headers)
    assert response.status_code == 200, response.text
    return {"id": response.json()["id"], "headers": headers}


def until(ws, check, limit: int = 50) -> dict:
    """Read snapshots until one passes `check`, skipping anything else."""
    for _ in range(limit):
        msg = ws.receive_json()
        if msg["type"] == "state" and check(msg["state"]):
            return msg["state"]
    raise AssertionError("expected snapshot never arrived")


def everyone_here(view) -> bool:
    return all(p["connected"] and not p["reconnecting"] for p in view["players"])


def sockets(game, stack, *names):
    """Players with sockets open, and the host's, every queue read empty.
    Each socket that opens broadcasts once, so the snapshot in which
    everybody is connected is the last one any socket is sent."""
    _, client = game
    players = [join(client, name) for name in names]
    host = stack.enter_context(client.websocket_connect(f"/ws/{SLUG}?as=host&host_key=dev"))
    socks = [stack.enter_context(client.websocket_connect(f"/ws/{SLUG}", headers=p["headers"]))
             for p in players]
    for ws in [host, *socks]:
        until(ws, lambda v: len(v["players"]) == len(names) and everyone_here(v))
    return players, host, socks


def next_message(ws) -> dict:
    return ws.receive_json()


def test_a_quiet_move_sends_its_event_to_every_socket_and_no_snapshot(game):
    with ExitStack() as stack:
        players, host, (ada, bo) = sockets(game, stack, "Ada", "Bo")
        ada.send_json({"type": "whisper", "text": "garb"})
        expected = {"type": "whisper", "from": players[0]["id"], "text": "garb"}
        # The very next message on every socket is the event: no state came
        # first, not even to the sender.
        for ws in (host, ada, bo):
            assert next_message(ws) == expected
        # And nothing else was queued behind it: the next message is the
        # answer to this request.
        for ws in (host, ada, bo):
            ws.send_json({"type": "request_state"})
            msg = next_message(ws)
            assert msg["type"] == "state" and msg["state"]["loud"] == 0


def test_a_quiet_move_with_nothing_to_say_sends_nothing(game):
    with ExitStack() as stack:
        _, host, (ada,) = sockets(game, stack, "Ada")
        ada.send_json({"type": "nothing"})
        ada.send_json({"type": "request_state"})
        msg = next_message(ada)
        assert msg["type"] == "state"
        host.send_json({"type": "request_state"})
        assert next_message(host)["type"] == "state"


def test_a_loud_move_broadcasts_the_state_then_the_event(game):
    with ExitStack() as stack:
        _, host, (ada, bo) = sockets(game, stack, "Ada", "Bo")
        bo.send_json({"type": "shout", "text": "boom"})
        for ws in (host, ada, bo):
            first, second = next_message(ws), next_message(ws)
            assert first["type"] == "state" and first["state"]["loud"] == 1
            assert second == {"type": "echo", "text": "boom"}


def test_a_refused_move_sends_its_error_and_drops_its_events(game):
    with ExitStack() as stack:
        _, host, (ada, bo) = sockets(game, stack, "Ada", "Bo")
        ada.send_json({"type": "mutter"})
        assert next_message(ada) == {"type": "error", "error": "Speak up."}
        # Nobody got the event, then or with the next message.
        ada.send_json({"type": "whisper", "text": "after"})
        for ws in (host, ada, bo):
            msg = next_message(ws)
            assert msg["type"] == "whisper" and msg["text"] == "after"


def test_a_quiet_move_from_somebody_marked_gone_still_broadcasts(game):
    """Acting again brings a player the host marked gone back, which the
    room must hear about and everybody must see."""
    with ExitStack() as stack:
        players, host, (ada,) = sockets(game, stack, "Ada")
        host.send_json({"type": "host", "action": "drop", "player": players[0]["id"]})
        for ws in (host, ada):
            view = next_message(ws)["state"]
            assert view["players"][0]["connected"] is False
        ada.send_json({"type": "whisper", "text": "back"})
        for ws in (host, ada):
            first, second = next_message(ws), next_message(ws)
            assert first["type"] == "state" and first["state"]["players"][0]["connected"]
            assert second["type"] == "whisper"


def test_emit_refuses_what_is_not_an_event(game):
    server, _ = game
    for bad in ({"type": "state", "state": {}}, {"type": "error", "error": "x"},
                {"text": "no type"}, {"type": ""}, ["not", "a", "dict"]):
        with pytest.raises(ValueError):
            server.emit(bad)
    assert server._events == []


def test_handle_reports_a_quiet_move(game):
    server, client = game
    ada = join(client, "Ada")
    server.room.on_connect(ada["id"])
    assert server.handle(ada["id"], {"type": "whisper", "text": "x"}) is None
    assert server.handle(ada["id"], {"type": "shout", "text": "x"}) is True
    assert server.handle(ada["id"], {"type": "request_state"}) is False
    server._events.clear()


def test_the_client_hands_events_to_onEvent():
    """party-common.js passes anything that is neither a state nor an error
    to the page's onEvent, and still never writes HTML."""
    from pathlib import Path
    js = (Path(__file__).resolve().parent.parent / "frontend" / "party-common.js").read_text()
    assert "handlers.onEvent(msg)" in js
    assert "innerHTML" not in js
