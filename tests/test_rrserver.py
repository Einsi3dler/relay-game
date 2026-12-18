"""READ THE ROOM over HTTP and the socket (backend/rrserver.py), through a real
FastAPI app: joining with the code, the host key, the prompt bank's
validator and Hide names, the host's steps, one full game played over
sockets, and the guards every party game carries.

The shared server is tests/test_partyserver.py's to test in depth; these
check Read the Room's wiring of it. All sockets in a test share one
TestClient, so they run on one event loop as in production, and the
server's clock is one the test moves by hand.
"""

from __future__ import annotations

import ast
import contextlib
import re
import subprocess
import sys
from contextlib import ExitStack
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend import accounts, config, rrserver

REPO = Path(__file__).resolve().parent.parent
SLUG = "readroom"
CODE = "K7QM"
HOST_URL = f"/ws/{SLUG}?as=host&host_key=dev"

SPLIT = {"kind": "split", "text": "Ever lied on a CV?", "a": "Yes", "b": "Never"}
SCALE = {"kind": "scale", "text": "How good is Tunde's jollof?", "low": "Tragic",
         "high": "Award-winning"}


class Clock:
    def __init__(self) -> None:
        self.t = 5000.0

    def __call__(self) -> float:
        return self.t

    def advance(self, seconds: float) -> None:
        self.t += seconds


@dataclass
class Player:
    seat_id: str
    name: str
    headers: dict


@dataclass
class Game:
    client: TestClient
    clock: Clock

    @property
    def room(self):
        return rrserver.server.room

    def join(self, first: str) -> Player:
        headers = signed_in(first)
        response = self.client.post(f"/api/{SLUG}/join", json={"code": CODE}, headers=headers)
        assert response.status_code == 200, response.text
        return Player(response.json()["id"], response.json()["name"], headers)

    def ws(self, player: Player):
        return self.client.websocket_connect(f"/ws/{SLUG}", headers=player.headers)

    def host(self):
        return self.client.websocket_connect(HOST_URL)


def signed_in(first: str) -> dict:
    user = accounts.create_user(first, "Tester", None, f"u{uuid4().hex[:10]}",
                                "a long enough password")
    return {"cookie": f"{config.SESSION_COOKIE}={accounts.create_session(user.id)}"}


@pytest.fixture
def game(monkeypatch):
    """A fresh store (RELAY_READROOM_DB is ":memory:" for the whole run,
    tests/conftest.py), a known code and host key, a hand-moved clock and a
    fast ticker."""
    server, store = rrserver.server, rrserver.store
    store.close()
    store.connect()
    store.set_code(CODE)
    server.reset_state()
    clock = Clock()
    monkeypatch.setattr(server, "clock", clock)
    monkeypatch.setattr(server, "tick_seconds", 0.01)
    monkeypatch.setattr(server, "host_key", "dev")

    @contextlib.asynccontextmanager
    async def lifespan(app):
        server.startup()
        yield
        server.shutdown()

    app = FastAPI(lifespan=lifespan)
    app.include_router(rrserver.router)
    with TestClient(app) as client:
        yield Game(client, clock)
    server.reset_state()
    store.close()


def state(ws) -> dict:
    while True:
        msg = ws.receive_json()
        if msg["type"] == "state":
            return msg["state"]


def until(ws, check, limit: int = 60) -> dict:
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


def host_step(ws, action: str, **fields) -> None:
    ws.send_json({"type": "host", "action": action, **fields})


def seated(stack: ExitStack, game: Game, players: list[Player]):
    """The host's socket and one per player, each past its first snapshot.
    That snapshot is sent after the player's own on_connect, so from here on
    they count as online; acting sooner races the server."""
    host = stack.enter_context(game.host())
    state(host)
    sockets = []
    for player in players:
        ws = stack.enter_context(game.ws(player))
        state(ws)
        sockets.append(ws)
    return host, sockets


def lock(ws, answer, prediction, doubled=False) -> None:
    ws.send_json({"type": "lock", "answer": answer, "prediction": prediction, "doubled": doubled})


def only_deck_out() -> None:
    """Tag every built-in prompt Leave out, so the draw is exactly the
    prompts a test wrote."""
    for prompt in rrserver.bank.deck():
        rrserver.bank.set_tag(prompt.id, "out")


# --- pages and the host door --------------------------------------------------

def test_the_pages_serve(game):
    page = game.client.get(f"/{SLUG}?code={CODE}")
    assert page.status_code == 200 and "readroom.js" in page.text
    assert "Host key" in game.client.get(f"/{SLUG}host").text
    host = game.client.get(f"/{SLUG}host?key=dev")
    assert "readroomhost.js" in host.text


def test_the_host_key_gates_the_host_socket(game):
    with game.client.websocket_connect(f"/ws/{SLUG}?as=host&host_key=wrong") as ws:
        with pytest.raises(Exception):
            ws.receive_json()
    with game.host() as host:
        view = state(host)
        assert view["is_host"] and view["code"] == CODE and view["phase"] == "lobby"


def test_the_host_key_comes_from_its_own_variable():
    assert rrserver.server.host_path == "/readroomhost"
    assert rrserver.server.slug == SLUG


# --- joining and prompts ------------------------------------------------------

def test_join_gives_two_prompt_slots(game):
    headers = signed_in("Ama")
    me = game.client.post(f"/api/{SLUG}/join", json={"code": " k7qm "}, headers=headers).json()
    assert me["name"] == "Ama" and me["prompts_max"] == config.RR_PROMPTS_PER_PLAYER
    assert [p["written"] for p in me["prompts"]] == [False, False]
    wrong = game.client.post(f"/api/{SLUG}/join", json={"code": "NOPE"}, headers=signed_in("Ben"))
    assert wrong.status_code == 400


def test_a_players_prompt_goes_through_the_rules(game):
    ama = game.join("Ama")
    saved = game.client.post(f"/api/{SLUG}/prompt", headers=ama.headers, json={
        "slot": 0, "payload": {**SPLIT, "text": "  Ever lied   on a CV?", "tag": "spicy",
                               "id": "mine"}}).json()
    assert saved["prompts"][0]["payload"] == {**SPLIT, "hide_names": False}
    refused = game.client.post(f"/api/{SLUG}/prompt", headers=ama.headers, json={
        "slot": 1, "payload": {**SCALE, "high": "Tragic"}})
    assert refused.status_code == 400 and "same thing" in refused.json()["detail"]
    refused = game.client.post(f"/api/{SLUG}/prompt", headers=ama.headers, json={
        "slot": 1, "payload": {"kind": "quiz", "text": "?"}})
    assert refused.status_code == 400 and refused.json()["detail"] == "Pick Split or Scale."


def test_the_host_ticks_hide_names_in_the_review(game):
    ama = game.join("Ama")
    game.client.post(f"/api/{SLUG}/prompt", headers=ama.headers,
                     json={"slot": 0, "payload": SPLIT})
    with game.host() as host:
        review = state(host)["review"]
        assert len(review) == 1 + len(rrserver.bank.deck())
        mine = next(item for item in review if item["source"] == "player")
        host_step(host, "edit", prompt=mine["id"], payload={**mine["payload"], "hide_names": True})
        review = until(host, lambda v: any(i["payload"].get("hide_names") for i in v["review"]))["review"]
    edited = next(item for item in review if item["id"] == mine["id"])
    assert edited["payload"]["hide_names"] is True and edited["edited"] is True
    slot = game.client.get(f"/api/{SLUG}/me", headers=ama.headers).json()["prompts"][0]
    assert slot["payload"]["hide_names"] is True and slot["edited"] is True


def test_rounds_tonight_is_saved_and_checked(game):
    with game.host() as host:
        state(host)
        host_step(host, "rounds", rounds=7)
        assert until(host, lambda v: v["settings"].get("rounds") == 7)
        host_step(host, "rounds", rounds=config.RR_ROUNDS_MAX + 1)
        assert "Pick between 1 and" in error(host)
        host_step(host, "rounds", rounds=True)
        assert "Pick between 1 and" in error(host)
    assert rrserver.store.setting("rounds") == 7


def test_a_bad_saved_rounds_setting_is_clamped(game):
    rrserver.store.set_setting("rounds", 999)
    assert rrserver.rounds_tonight(rrserver.server) == config.RR_ROUNDS_MAX
    rrserver.store.set_setting("rounds", "lots")
    assert rrserver.rounds_tonight(rrserver.server) == config.RR_ROUNDS_DEFAULT


# --- the socket -------------------------------------------------------------------

def test_start_needs_three_players(game):
    with ExitStack() as stack:
        host, _ = seated(stack, game, [game.join("Ama"), game.join("Ben")])
        host_step(host, "start")
        assert "at least 3 players" in error(host)


def test_only_the_host_steps_and_only_players_lock(game):
    a = game.join("Ama")
    with game.host() as host, game.ws(a) as ws:
        state(ws)
        host_step(ws, "start")
        assert error(ws) == "Only the host can do that."
        lock(host, "A", 1)
        assert error(host) == "The host does not play."


def test_a_bad_lock_is_refused_to_its_sender_alone(game):
    players = [game.join(n) for n in ("Ama", "Ben", "Chi")]
    rrserver.bank.add(SPLIT)
    only_deck_out()
    with ExitStack() as stack:
        host, sockets = seated(stack, game, players)
        host_step(host, "start")
        host_step(host, "open")
        until(host, lambda v: v["phase"] == "answering")
        lock(sockets[0], "A", 9)
        assert error(sockets[0]) == "Predict a whole number from 0 to 3."
        lock(sockets[0], "A", 1)
        lock(sockets[0], "B", 1)
        assert "final" in error(sockets[0])


def test_a_latecomer_cannot_join_after_the_start(game):
    players = [game.join(n) for n in ("Ama", "Ben", "Chi")]
    with ExitStack() as stack:
        host, _ = seated(stack, game, players)
        host_step(host, "start")
        until(host, lambda v: v["phase"] == "prompt")
    late = signed_in("Dee")
    joined = game.client.post(f"/api/{SLUG}/join", json={"code": CODE}, headers=late)
    assert joined.status_code == 400 and "already started" in joined.json()["detail"]
    me = game.client.get(f"/api/{SLUG}/me", headers=late)
    assert me.status_code == 404 and me.json()["detail"]["locked"] is True


def test_a_full_game_over_sockets(game):
    """Two rounds, the second the final: a Split where everybody locks (the
    clock closes early), then a Scale nobody locks (the clock runs out and
    the round is void), then the final standings."""
    ama, ben, chi = (game.join(n) for n in ("Ama", "Ben", "Chi"))
    rrserver.bank.add(SPLIT)
    rrserver.bank.add(SCALE, tag="fascinating")     # the best tag closes the night
    only_deck_out()
    with ExitStack() as stack:
        host, (a, b, c) = seated(stack, game, [ama, ben, chi])
        host_step(host, "rounds", rounds=2)
        host_step(host, "start")
        view = until(host, lambda v: v["phase"] == "prompt")
        assert view["rounds"] == 2 and view["round"] == 1
        assert "review" not in view, "the review folds away once the game starts"
        assert view["prompt"]["kind"] == "split"

        host_step(host, "open")
        view = until(a, lambda v: v["phase"] == "answering")
        assert view["m"] == 3 and view["doubles_left"] == config.RR_DOUBLES
        assert view["clock"]["left"] == config.RR_ANSWER_SECONDS

        lock(a, "A", 1, True)
        mine = until(a, lambda v: "your_entry" in v)
        assert mine["your_entry"] == {"answer": "A", "prediction": 1, "prediction_text": "1",
                                      "doubled": True}
        assert mine["doubles_left"] == config.RR_DOUBLES - 1
        seen = until(host, lambda v: v.get("locked") == 1)
        assert "your_entry" not in seen and "reveal" not in seen
        lock(b, "B", 1)
        lock(c, "B", 2)
        view = until(host, lambda v: v.get("clock", {}).get("closed"))
        assert view["locked"] == 3

        host_step(host, "reveal")
        view = until(host, lambda v: v["phase"] == "room")
        assert view["reveal"]["counts"] == {"A": 1, "B": 2}
        assert {x["player"]: x["answer"] for x in view["reveal"]["answers"]} == {
            ama.seat_id: "A", ben.seat_id: "B", chi.seat_id: "B"}
        assert "guesses" not in view and all(p["total"] == 0 for p in view["players"])

        host_step(host, "guesses")
        view = until(host, lambda v: v["phase"] == "guesses")
        totals = {p["id"]: p["total"] for p in view["players"]}
        assert totals == {ama.seat_id: 30, ben.seat_id: 15, chi.seat_id: 9}
        mine = until(c, lambda v: v["phase"] == "guesses")
        assert mine["your_score"]["line"] == "+9: one off"

        host_step(host, "next")
        view = until(host, lambda v: v["phase"] == "prompt" and v["round"] == 2)
        assert view["final"] is True and view["prompt"]["kind"] == "scale"
        host_step(host, "open")
        until(host, lambda v: v["phase"] == "answering")
        game.clock.advance(config.RR_ANSWER_SECONDS + 1)
        view = until(host, lambda v: v.get("clock", {}).get("closed"))
        assert view["locked"] == 0

        host_step(host, "guesses")
        assert error(host) == "Reveal the room first."
        host_step(host, "reveal")
        view = until(host, lambda v: v["phase"] == "room")
        assert view["reveal"]["void"] is True
        host_step(host, "next")
        view = until(host, lambda v: v["phase"] == "final")
        assert view["winners"] == [ama.seat_id]
        assert [s["name"] for s in view["standings"]] == ["Ama", "Ben", "Chi"]
        final = until(a, lambda v: v["phase"] == "final")
        assert final["doubles_left"] == config.RR_DOUBLES - 1


def test_a_hide_names_prompt_reaches_the_room_from_the_bank(game):
    players = [game.join(n) for n in ("Ama", "Ben", "Chi")]
    rrserver.bank.add({**SPLIT, "hide_names": True})
    only_deck_out()
    with ExitStack() as stack:
        host, sockets = seated(stack, game, players)
        host_step(host, "rounds", rounds=1)
        host_step(host, "start")
        view = until(host, lambda v: v["phase"] == "prompt")
        assert view["prompt"]["hide_names"] is True and view["final"] is True
        host_step(host, "open")
        for ws, answer in zip(sockets, "ABB"):
            lock(ws, answer, 1)
        until(host, lambda v: v.get("clock", {}).get("closed"))
        host_step(host, "reveal")
        view = until(host, lambda v: v["phase"] == "room")
        assert view["reveal"]["counts"] == {"A": 1, "B": 2}
        assert "answers" not in view["reveal"]
        mine = until(sockets[0], lambda v: v["phase"] == "room")
        assert "answers" not in mine["reveal"] and mine["your_entry"]["answer"] == "A"


def test_reset_and_undo_keep_the_game(game):
    players = [game.join(n) for n in ("Ama", "Ben", "Chi")]
    with ExitStack() as stack:
        host, _ = seated(stack, game, players)
        host_step(host, "start")
        until(host, lambda v: v["phase"] == "prompt")
        host_step(host, "reset")
        assert until(host, lambda v: v["phase"] == "lobby")["can_undo_reset"]
        host_step(host, "undo_reset")
        assert until(host, lambda v: v["phase"] == "prompt")["round"] == 1


def test_mark_gone_is_the_leaving_rule(game):
    players = [game.join(n) for n in ("Ama", "Ben", "Chi", "Dee")]
    rrserver.bank.add(SPLIT)
    only_deck_out()
    with ExitStack() as stack:
        host, sockets = seated(stack, game, players)
        host_step(host, "start")
        host_step(host, "open")
        until(host, lambda v: v["phase"] == "answering")
        for ws, answer in zip(sockets[:3], "ABB"):
            lock(ws, answer, 1)
        view = until(host, lambda v: v.get("locked") == 3)
        assert view["clock"]["closed"] is False
        host_step(host, "drop", player=players[3].seat_id)
        view = until(host, lambda v: v.get("clock", {}).get("closed"))
        assert (view["m"], view["locked"]) == (4, 3)


# --- guards --------------------------------------------------------------------

GAME_MODULES = ("rrroom", "rrserver", "rrrules")


def _imports(path: Path) -> list[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    names: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names += [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            names.append(node.module or "")
            names += [alias.name for alias in node.names]
    return names


@pytest.mark.parametrize("module", GAME_MODULES)
def test_read_the_room_never_reaches_the_mailer(module):
    hits = [n for n in _imports(REPO / "backend" / f"{module}.py") if "mailer" in n.split(".")]
    assert not hits, f"backend/{module}.py imports the mailer: read docs/ROLL_CALL_DO_NOT_SEND.md"
    probe = f"import sys; import backend.{module}; print('backend.mailer' in sys.modules)"
    result = subprocess.run([sys.executable, "-c", probe], cwd=REPO, capture_output=True,
                            text=True, env={"RELAY_READROOM_DB": ":memory:", "PATH": ""})
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "False"


def test_the_stylesheet_uses_only_toon_colours():
    css = (REPO / "frontend" / "readroom.css").read_text(encoding="utf-8")
    body = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    assert not re.findall(r"#[0-9a-fA-F]{3,8}\b", body), "literal hex colour in readroom.css"
    assert not re.findall(r"\brgba?\(|\bhsla?\(", body), "literal colour in readroom.css"
    classes = set(re.findall(r"\.([a-zA-Z][\w-]*)", body))
    assert classes and all(c.startswith(("rr-", "is-", "bs-")) for c in classes)
    restyled = {c for c in classes if c.startswith("bs-")}
    assert not re.search(r"(^|[},])\s*\.bs-[\w-]+\s*[{,]", body, flags=re.M), (
        f"readroom.css restyles a toon component on its own: {sorted(restyled)}")


@pytest.mark.parametrize("script", ["readroom-common.js", "readroom.js", "readroomhost.js"])
def test_the_scripts_never_write_html(script):
    js = (REPO / "frontend" / script).read_text(encoding="utf-8")
    for sink in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write"):
        assert sink not in js, f"{script} uses {sink}"


@pytest.mark.parametrize("page,script", [("readroom.html", "readroom.js"),
                                         ("readroomhost.html", "readroomhost.js")])
def test_the_pages_load_toon_then_party_then_the_game(page, script):
    html = (REPO / "frontend" / page).read_text(encoding="utf-8")
    order = [html.index(f"/static/{name}") for name in
             ("toon.css", "party.css", "readroom.css", "party-common.js",
              "readroom-common.js", script)]
    assert order == sorted(order)
    assert '<body class="bs' in html and "bullshit" not in html
    assert "READ THE" in html and ">ROOM<" in html
