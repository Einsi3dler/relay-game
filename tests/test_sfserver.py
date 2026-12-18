"""SHORT FUSE over HTTP and the socket (backend/sfserver.py), through a real
FastAPI app: joining with the code, the host key, lobby settings, words and
refusal reasons, live typing events, host controls, a full game over sockets,
and the guards every party game carries.
"""

from __future__ import annotations

import ast
import contextlib
import random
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

from backend import accounts, config, sfserver, sfwords

REPO = Path(__file__).resolve().parent.parent
SLUG = "shortfuse"
CODE = "F7SE"
HOST_URL = f"/ws/{SLUG}?as=host&host_key=dev"


class Clock:
    def __init__(self) -> None:
        self.t = 5000.0

    def __call__(self) -> float:
        return self.t

    def advance(self, seconds: float) -> None:
        self.t = round(self.t + seconds, 6)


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
        return sfserver.server.room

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
    server, store = sfserver.server, sfserver.store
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
    app.include_router(sfserver.router)
    with TestClient(app) as client:
        yield Game(client, clock)
    server.reset_state()
    store.close()


def state(ws) -> dict:
    while True:
        msg = ws.receive_json()
        if msg["type"] == "state":
            return msg["state"]


def until(ws, check, limit: int = 100) -> dict:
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


def recv_type(ws, kind: str, limit: int = 40) -> dict:
    for _ in range(limit):
        msg = ws.receive_json()
        if msg["type"] == kind:
            return msg
    raise AssertionError(f"expected message type {kind!r} never arrived")


def host_step(ws, action: str, **fields) -> None:
    ws.send_json({"type": "host", "action": action, **fields})


def seated(stack: ExitStack, game: Game, players: list[Player]):
    host = stack.enter_context(game.host())
    state(host)
    sockets = []
    for player in players:
        ws = stack.enter_context(game.ws(player))
        state(ws)
        sockets.append(ws)
    return host, sockets


# --- startup, pages and the host door -----------------------------------------

def test_startup_loads_words_and_pages_serve(game):
    assert sfwords.tier_of("er") == "easy"
    page = game.client.get(f"/{SLUG}?code={CODE}")
    assert page.status_code == 200 and "shortfuse.js" in page.text
    assert "Host key" in game.client.get(f"/{SLUG}host").text
    host = game.client.get(f"/{SLUG}host?key=dev")
    assert "shortfusehost.js" in host.text


def test_the_host_key_gates_the_host_socket(game):
    with game.client.websocket_connect(f"/ws/{SLUG}?as=host&host_key=wrong") as ws:
        with pytest.raises(Exception):
            ws.receive_json()
    with game.host() as host:
        view = state(host)
        assert view["is_host"] and view["code"] == CODE and view["phase"] == "lobby"


def test_host_path_and_no_prompt_bank(game):
    assert sfserver.server.host_path == "/shortfusehost"
    assert sfserver.server.bank is None
    ama = game.join("Ama")
    me = game.client.get(f"/api/{SLUG}/me", headers=ama.headers).json()
    assert "prompts" not in me and me["name"] == "Ama"


# --- lobby settings and joining -----------------------------------------------

def test_rounds_and_hearts_settings_saved_checked_and_locked_after_start(game):
    players = [game.join("Ama"), game.join("Ben")]
    with ExitStack() as stack:
        host, _ = seated(stack, game, players)
        host_step(host, "rounds", rounds=5)
        assert until(host, lambda v: v["rounds"] == 5)["settings"]["rounds"] == 5
        host_step(host, "hearts", hearts=3)
        assert until(host, lambda v: v["hearts"] == 3)["settings"]["hearts"] == 3

        host_step(host, "rounds", rounds=config.SF_ROUNDS_MAX + 1)
        assert "Pick between 1 and" in error(host)
        host_step(host, "hearts", hearts=config.SF_LIVES_MAX + 1)
        assert "Pick" in error(host)

        host_step(host, "start")
        until(host, lambda v: v["phase"] == "playing")
        host_step(host, "rounds", rounds=2)
        assert "lobby" in error(host)
        host_step(host, "hearts", hearts=2)
        assert "lobby" in error(host)


def test_start_needs_min_players_and_latecomer_cannot_join(game):
    ama = game.join("Ama")
    with ExitStack() as stack:
        host, _ = seated(stack, game, [ama])
        host_step(host, "start")
        assert f"at least {config.SF_MIN_PLAYERS}" in error(host)

    ben = game.join("Ben")
    with ExitStack() as stack:
        host, _ = seated(stack, game, [ama, ben])
        host_step(host, "start")
        until(host, lambda v: v["phase"] == "playing")

    late = signed_in("Chi")
    res = game.client.post(f"/api/{SLUG}/join", json={"code": CODE}, headers=late)
    assert res.status_code == 400 and "already started" in res.json()["detail"]


# --- playing, refusals and live typing ----------------------------------------

def test_word_refusals_acceptance_and_live_typing_over_sockets(game):
    ama, ben, chi = (game.join(n) for n in ("Ama", "Ben", "Chi"))
    by_id = {p.seat_id: i for i, p in enumerate((ama, ben, chi))}

    with ExitStack() as stack:
        host, sockets = seated(stack, game, [ama, ben, chi])
        host_step(host, "rounds", rounds=1)
        host_step(host, "start")
        view = until(host, lambda v: v["phase"] == "playing")

        bomb = view["bombs"][0]
        holder_id = bomb["holder"]
        letters = bomb["letters"]
        holder_ws = sockets[by_id[holder_id]]
        other_id = next(p.seat_id for p in (ama, ben, chi) if p.seat_id != holder_id)
        other_ws = sockets[by_id[other_id]]
        until(holder_ws, lambda v: v["phase"] == "playing")
        until(other_ws, lambda v: v["phase"] == "playing")

        # Non-holder refused.
        other_ws.send_json({"type": "word", "text": "carbon"})
        assert error(other_ws) == "Wait for a bomb."

        # Holder refused for bad characters, missing letters, too short, unknown word.
        holder_ws.send_json({"type": "word", "text": "ab-cd"})
        assert error(holder_ws) == "Letters only"

        holder_ws.send_json({"type": "word", "text": letters})
        assert error(holder_ws) == "Longer than the letters, please"

        holder_ws.send_json({"type": "word", "text": "zzzzzzzz"})
        assert f"Needs {letters} in it" == error(holder_ws)

        holder_ws.send_json({"type": "word", "text": letters.lower() + "zzzzq"})
        assert error(holder_ws) == "Not in the dictionary"

        # Live typing reaches host and other player as lightweight `typing` event!
        holder_ws.send_json({"type": "typing", "text": "garb"})
        ev_host = recv_type(host, "typing")
        ev_other = recv_type(other_ws, "typing")
        assert ev_host == ev_other == {
            "type": "typing", "bomb": bomb["id"], "turn": bomb["turn"],
            "player": holder_id, "text": "garb",
        }

        # Valid word passes the bomb!
        good = sfwords.example(letters.lower(), set(), random.Random(1))
        holder_ws.send_json({"type": "word", "text": good})
        after = until(host, lambda v: v["bombs"][0]["holder"] != holder_id)
        assert after["recent"][0] == {"player": holder_id, "word": good.upper()}

        # Replaying the same word (even if it contains the new letters) or pausing/resuming:
        host_step(host, "letters", bomb=bomb["id"])
        after_letters = until(host, lambda v: v["bombs"][0]["turn"] > after["bombs"][0]["turn"])
        assert after_letters["bombs"][0]["holder"] == after["bombs"][0]["holder"]

        host_step(host, "pause")
        assert until(host, lambda v: v["phase"] == "paused")["paused"] == "host"
        host_step(host, "resume")
        assert until(host, lambda v: v["phase"] == "playing")["paused"] is None


def test_full_round_with_ghost_bet_and_final_standings(game):
    ama, ben, chi = (game.join(n) for n in ("Ama", "Ben", "Chi"))
    by_id = {p.seat_id: i for i, p in enumerate((ama, ben, chi))}

    with ExitStack() as stack:
        host, sockets = seated(stack, game, [ama, ben, chi])
        host_step(host, "rounds", rounds=1)
        host_step(host, "start")
        until(host, lambda v: v["phase"] == "playing")

        # Mark Ama gone -> Ama is out; Ben and Chi left. Mark Ben gone -> Chi wins!
        # First let's make Ama a Ghost by dropping Ama while still on page so Ama can bet?
        # Even cleaner: drop Ama's lives to 1 via host drop? No, drop takes all lives and marks gone.
        # Let's test Mark gone on Ama -> Ama reconnects by sending bet!
        host_step(host, "drop", player=ama.seat_id)
        view = until(host, lambda v: v["alive"] == 2)
        assert view["final_two"] is True

        # Ama bets on Chi (which also brings Ama back as connected Ghost).
        sockets[by_id[ama.seat_id]].send_json({"type": "bet", "player": chi.seat_id})
        ama_view = until(sockets[by_id[ama.seat_id]],
                         lambda v: v.get("me", {}).get("bet") == chi.seat_id)
        assert ama_view["me"]["can_bet"] is False

        # Drop Ben -> Chi wins the round, Ama's Ghost bet pays +SF_GHOST_BET_POINTS!
        host_step(host, "drop", player=ben.seat_id)
        over = until(host, lambda v: v["phase"] == "over")
        assert over["result"]["winners"] == [chi.seat_id]
        assert over["result"]["bets"] == [{"ghost": ama.seat_id, "pick": chi.seat_id, "won": True}]
        totals = {p["id"]: p["total"] for p in over["players"]}
        assert totals == {
            ama.seat_id: config.SF_GHOST_BET_POINTS,
            ben.seat_id: 1,
            chi.seat_id: 2,
        }

        host_step(host, "next")
        final = until(host, lambda v: v["phase"] == "final")
        assert final["winners"] == [ama.seat_id]


def test_reset_and_undo_keep_the_game(game):
    players = [game.join("Ama"), game.join("Ben")]
    with ExitStack() as stack:
        host, _ = seated(stack, game, players)
        host_step(host, "start")
        until(host, lambda v: v["phase"] == "playing")
        host_step(host, "reset")
        assert until(host, lambda v: v["phase"] == "lobby")["can_undo_reset"]
        host_step(host, "undo_reset")
        assert until(host, lambda v: v["phase"] == "playing")["round"] == 1


# --- guards --------------------------------------------------------------------

GAME_MODULES = ("sfroom", "sfserver", "sfrules", "sfwords")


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
def test_short_fuse_never_reaches_the_mailer(module):
    hits = [n for n in _imports(REPO / "backend" / f"{module}.py") if "mailer" in n.split(".")]
    assert not hits, f"backend/{module}.py imports the mailer: read docs/ROLL_CALL_DO_NOT_SEND.md"
    probe = f"import sys; import backend.{module}; print('backend.mailer' in sys.modules)"
    result = subprocess.run([sys.executable, "-c", probe], cwd=REPO, capture_output=True,
                            text=True, env={"RELAY_SHORTFUSE_DB": ":memory:", "PATH": ""})
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "False"


def test_the_stylesheet_uses_only_toon_colours():
    css = (REPO / "frontend" / "shortfuse.css").read_text(encoding="utf-8")
    body = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    assert not re.findall(r"#[0-9a-fA-F]{3,8}\b", body), "literal hex colour in shortfuse.css"
    assert not re.findall(r"\brgba?\(|\bhsla?\(", body), "literal colour in shortfuse.css"
    classes = set(re.findall(r"\.([a-zA-Z][\w-]*)", body))
    assert classes and all(c.startswith(("sf-", "is-", "bs-")) for c in classes)
    restyled = {c for c in classes if c.startswith("bs-")}
    assert not re.search(r"(^|[},])\s*\.bs-[\w-]+\s*[{,]", body, flags=re.M), (
        f"shortfuse.css restyles a toon component on its own: {sorted(restyled)}")


@pytest.mark.parametrize("script", ["shortfuse-common.js", "shortfuse.js", "shortfusehost.js"])
def test_the_scripts_never_write_html(script):
    js = (REPO / "frontend" / script).read_text(encoding="utf-8")
    for sink in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write"):
        assert sink not in js, f"{script} uses {sink}"


@pytest.mark.parametrize("page,script", [("shortfuse.html", "shortfuse.js"),
                                         ("shortfusehost.html", "shortfusehost.js")])
def test_the_pages_load_toon_then_party_then_the_game(page, script):
    html = (REPO / "frontend" / page).read_text(encoding="utf-8")
    order = [html.index(f"/static/{name}") for name in
             ("toon.css", "party.css", "shortfuse.css", "party-common.js",
              "shortfuse-common.js", script)]
    assert order == sorted(order)
    assert '<body class="bs' in html and "bullshit" not in html
    assert ">SHORT<" in html and ">FUSE<" in html


def test_player_screen_has_no_timer():
    html = (REPO / "frontend" / "shortfuse.html").read_text(encoding="utf-8")
    js = (REPO / "frontend" / "shortfuse.js").read_text(encoding="utf-8")
    assert "play-clock" not in html
    assert "roundClock" not in js
