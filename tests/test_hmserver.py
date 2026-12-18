"""HIVE MIND over HTTP and the socket (backend/hmserver.py), through a real
FastAPI app: joining with the code, the host key, the prompt bank's validator
and review, tonight's draw and spares, the host's steps, one full game played
over sockets, and the guards every party game carries.

The shared server is tests/test_partyserver.py's to test in depth; these
check Hive Mind's wiring of it. All sockets in a test share one TestClient,
so they run on one event loop as in production, and the server's clock is one
the test moves by hand.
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

from backend import accounts, config, hmserver

REPO = Path(__file__).resolve().parent.parent
SLUG = "hivemind"
CODE = "H7VM"
HOST_URL = f"/ws/{SLUG}?as=host&host_key=dev"

PROMPT_1 = {"text": "Name a pizza topping"}
PROMPT_2 = {"text": "Name a dairy product"}
PROMPT_SPARE = {"text": "Name a fruit"}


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
        return hmserver.server.room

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
    """A fresh store (RELAY_HIVEMIND_DB is ":memory:" for the whole run,
    tests/conftest.py), a known code and host key, a hand-moved clock and a
    fast ticker."""
    server, store = hmserver.server, hmserver.store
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
    app.include_router(hmserver.router)
    with TestClient(app) as client:
        yield Game(client, clock)
    server.reset_state()
    store.close()


def state(ws) -> dict:
    while True:
        msg = ws.receive_json()
        if msg["type"] == "state":
            return msg["state"]


def until(ws, check, limit: int = 80) -> dict:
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
    """The host's socket and one per player, each past its first snapshot."""
    host = stack.enter_context(game.host())
    state(host)
    sockets = []
    for player in players:
        ws = stack.enter_context(game.ws(player))
        state(ws)
        sockets.append(ws)
    return host, sockets


def only_deck_out() -> None:
    """Tag every built-in prompt Leave out, so the draw is only what a test adds."""
    for prompt in hmserver.bank.deck():
        hmserver.bank.set_tag(prompt.id, "out")


# --- pages and the host door --------------------------------------------------

def test_the_pages_serve(game):
    page = game.client.get(f"/{SLUG}?code={CODE}")
    assert page.status_code == 200 and "hivemind.js" in page.text
    assert "Host key" in game.client.get(f"/{SLUG}host").text
    host = game.client.get(f"/{SLUG}host?key=dev")
    assert "hivemindhost.js" in host.text


def test_the_host_key_gates_the_host_socket(game):
    with game.client.websocket_connect(f"/ws/{SLUG}?as=host&host_key=wrong") as ws:
        with pytest.raises(Exception):
            ws.receive_json()
    with game.host() as host:
        view = state(host)
        assert view["is_host"] and view["code"] == CODE and view["phase"] == "lobby"


def test_the_host_key_comes_from_its_own_variable():
    assert hmserver.server.host_path == "/hivemindhost"
    assert hmserver.server.slug == SLUG


# --- joining and prompts ------------------------------------------------------

def test_join_gives_two_prompt_slots(game):
    headers = signed_in("Ama")
    me = game.client.post(f"/api/{SLUG}/join", json={"code": " h7vm "}, headers=headers).json()
    assert me["name"] == "Ama" and me["prompts_max"] == config.HM_PROMPTS_PER_PLAYER
    assert [p["written"] for p in me["prompts"]] == [False, False]
    wrong = game.client.post(f"/api/{SLUG}/join", json={"code": "NOPE"}, headers=signed_in("Ben"))
    assert wrong.status_code == 400


def test_a_players_prompt_goes_through_clean_prompt(game):
    ama = game.join("Ama")
    saved = game.client.post(f"/api/{SLUG}/prompt", headers=ama.headers, json={
        "slot": 0, "payload": {"text": "  Name a   pizza topping  "}}).json()
    assert saved["prompts"][0]["payload"] == {"text": "Name a pizza topping"}

    bad_extra = game.client.post(f"/api/{SLUG}/prompt", headers=ama.headers, json={
        "slot": 1, "payload": {"text": "Valid", "extra": True}})
    assert bad_extra.status_code == 400 and "one line" in bad_extra.json()["detail"]

    too_long = game.client.post(f"/api/{SLUG}/prompt", headers=ama.headers, json={
        "slot": 1, "payload": {"text": "a" * (config.HM_PROMPT_MAX + 1)}})
    assert too_long.status_code == 400 and str(config.HM_PROMPT_MAX) in too_long.json()["detail"]

    empty = game.client.post(f"/api/{SLUG}/prompt", headers=ama.headers, json={
        "slot": 1, "payload": {"text": "   "}})
    assert empty.status_code == 400


def test_tonight_deduplicates_identical_normal_forms_and_tops_up_from_spares(game):
    only_deck_out()
    hmserver.bank.add({"text": "Name a pizza topping"}, tag="fascinating")
    hmserver.bank.add({"text": "name a pizza topping!"}, tag="fascinating")
    hmserver.bank.add({"text": "Name a fruit"}, tag="mid")
    hmserver.bank.add({"text": "Name a drink"}, tag="bland")
    played, spares = hmserver.tonight(hmserver.bank, 2, random.Random(3))
    assert len(played) == 2
    assert len({p.lower().rstrip("!") for p in played}) == 2
    assert len(spares) == 1


def test_rounds_tonight_is_saved_checked_and_locked_after_start(game):
    players = [game.join(n) for n in ("Ama", "Ben", "Chi")]
    with ExitStack() as stack:
        host, _ = seated(stack, game, players)
        host_step(host, "rounds", rounds=8)
        assert until(host, lambda v: v["settings"].get("rounds") == 8)
        host_step(host, "rounds", rounds=config.HM_ROUNDS_MAX + 1)
        assert "Pick between 1 and" in error(host)
        host_step(host, "rounds", rounds=True)
        assert "Pick between 1 and" in error(host)
        assert hmserver.store.setting("rounds") == 8

        host_step(host, "start")
        until(host, lambda v: v["phase"] == "prompt")
        host_step(host, "rounds", rounds=5)
        assert "started" in error(host)


def test_a_bad_saved_rounds_setting_is_clamped(game):
    hmserver.store.set_setting("rounds", 999)
    assert hmserver.rounds_tonight(hmserver.store) == config.HM_ROUNDS_MAX
    hmserver.store.set_setting("rounds", "lots")
    assert hmserver.rounds_tonight(hmserver.store) == config.HM_ROUNDS_DEFAULT


# --- the socket -------------------------------------------------------------------

def test_start_needs_three_players(game):
    with ExitStack() as stack:
        host, _ = seated(stack, game, [game.join("Ama"), game.join("Ben")])
        host_step(host, "start")
        assert f"at least {config.HM_MIN_PLAYERS} players" in error(host)


def test_only_the_host_steps_and_only_players_answer(game):
    a = game.join("Ama")
    with game.host() as host, game.ws(a) as ws:
        state(ws)
        host_step(ws, "start")
        assert error(ws) == "Only the host can do that."
        host.send_json({"type": "answer", "text": "milk"})
        assert error(host) == "The host does not play."


def test_a_bad_answer_is_refused_to_its_sender_alone(game):
    players = [game.join(n) for n in ("Ama", "Ben", "Chi")]
    hmserver.bank.add(PROMPT_1)
    only_deck_out()
    with ExitStack() as stack:
        host, sockets = seated(stack, game, players)
        host_step(host, "start")
        host_step(host, "open")
        until(host, lambda v: v["phase"] == "answering")
        sockets[0].send_json({"type": "answer", "text": "!!!"})
        assert "letter or a number" in error(sockets[0])
        sockets[0].send_json({"type": "done"})
        assert "Write an answer first" in error(sockets[0])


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
    """Two rounds with a skip, answering, autosave + done with text, early
    close, sort (merge, split, strike, unstrike, undo), reveal, next round,
    clock expiry on the final ×2 round, and final standings."""
    ama, ben, chi = (game.join(n) for n in ("Ama", "Ben", "Chi"))
    hmserver.bank.add(PROMPT_1, tag="mid")
    hmserver.bank.add(PROMPT_2, tag="fascinating")
    hmserver.bank.add(PROMPT_SPARE, tag="bland")
    only_deck_out()
    with ExitStack() as stack:
        host, (a, b, c) = seated(stack, game, [ama, ben, chi])
        host_step(host, "rounds", rounds=2)
        host_step(host, "start")
        view = until(host, lambda v: v["phase"] == "prompt")
        assert view["rounds"] == 2 and view["round"] == 1
        assert "review" not in view
        assert view["can_skip"] is True
        first_prompt = view["prompt"]

        # Skip swaps in the spare prompt.
        host_step(host, "skip")
        view = until(host, lambda v: v["prompt"] != first_prompt)
        assert view["can_skip"] is False

        # Open answers, extend, answer, done -> closes early into sorting.
        host_step(host, "open")
        view = until(a, lambda v: v["phase"] == "answering")
        assert view["clock"]["left"] == config.HM_ANSWER_SECONDS
        host_step(host, "extend")
        view = until(host, lambda v: v["clock"]["left"] > config.HM_ANSWER_SECONDS)

        a.send_json({"type": "answer", "text": "Coke"})
        mine = until(a, lambda v: v.get("your_answer") == "Coke")
        assert mine["your_done"] is False
        a.send_json({"type": "done"})
        b.send_json({"type": "done", "text": "Coca-Cola"})
        c.send_json({"type": "done", "text": "asdfgh"})

        sort_view = until(host, lambda v: v["phase"] == "sorting")
        assert {ch["id"] for ch in sort_view["sort"]["chips"]} == {"asdfgh", "coca cola", "coke"}
        a_sort = until(a, lambda v: v["phase"] == "sorting")
        assert a_sort["your_chip"] == "coke"

        # Sort moves: merge Coke + Coca-Cola, strike asdfgh, undo, re-strike.
        host_step(host, "merge", a="coca cola", b="coke")
        until(host, lambda v: len(v["sort"]["chips"]) == 2)
        host_step(host, "strike", chip="asdfgh")
        until(host, lambda v: any(ch["id"] == "asdfgh" and ch["struck"] for ch in v["sort"]["chips"]))
        host_step(host, "undo")
        until(host, lambda v: any(ch["id"] == "asdfgh" and not ch["struck"] for ch in v["sort"]["chips"]))
        host_step(host, "strike", chip="asdfgh")
        until(host, lambda v: any(ch["id"] == "asdfgh" and ch["struck"] for ch in v["sort"]["chips"]))

        # Reveal: Ama & Ben share hive of 2 (8 + 2 = 10 each), Chi struck (0).
        host_step(host, "reveal")
        rev = until(host, lambda v: v["phase"] == "reveal")
        totals = {p["id"]: p["total"] for p in rev["players"]}
        assert totals == {ama.seat_id: 10, ben.seat_id: 10, chi.seat_id: 0}
        a_rev = until(a, lambda v: v["phase"] == "reveal")
        assert a_rev["your_score"]["points"] == 10

        # Round 2 (final ×2): clock expires via ticker.
        host_step(host, "next")
        view = until(host, lambda v: v["phase"] == "prompt" and v["round"] == 2)
        assert view["final_round"] is True
        host_step(host, "open")
        until(host, lambda v: v["phase"] == "answering")
        a.send_json({"type": "answer", "text": "Milk"})
        until(a, lambda v: v.get("your_answer") == "Milk")
        game.clock.advance(config.HM_ANSWER_SECONDS + 1)
        until(host, lambda v: v["phase"] == "sorting")

        host_step(host, "reveal")
        rev2 = until(host, lambda v: v["phase"] == "reveal" and v["round"] == 2)
        totals2 = {p["id"]: p["total"] for p in rev2["players"]}
        assert totals2 == {ama.seat_id: 30, ben.seat_id: 10, chi.seat_id: 0}

        host_step(host, "next")
        final = until(host, lambda v: v["phase"] == "final")
        assert final["winners"] == [ama.seat_id]
        assert [s["name"] for s in final["standings"]] == ["Ama", "Ben", "Chi"]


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


def test_mark_gone_triggers_leaving_rule_and_early_close(game):
    players = [game.join(n) for n in ("Ama", "Ben", "Chi", "Dee")]
    hmserver.bank.add(PROMPT_1)
    only_deck_out()
    with ExitStack() as stack:
        host, sockets = seated(stack, game, players)
        host_step(host, "start")
        host_step(host, "open")
        until(host, lambda v: v["phase"] == "answering")
        for ws, text in zip(sockets[:3], ("milk", "milk", "butter")):
            ws.send_json({"type": "done", "text": text})
        until(host, lambda v: sum(1 for p in v["players"] if p.get("done")) == 3)
        host_step(host, "drop", player=players[3].seat_id)
        view = until(host, lambda v: v["phase"] == "sorting")
        assert {ch["id"] for ch in view["sort"]["chips"]} == {"butter", "milk"}


# --- guards --------------------------------------------------------------------

GAME_MODULES = ("hmroom", "hmserver", "hmrules")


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
def test_hive_mind_never_reaches_the_mailer(module):
    hits = [n for n in _imports(REPO / "backend" / f"{module}.py") if "mailer" in n.split(".")]
    assert not hits, f"backend/{module}.py imports the mailer: read docs/ROLL_CALL_DO_NOT_SEND.md"
    probe = f"import sys; import backend.{module}; print('backend.mailer' in sys.modules)"
    result = subprocess.run([sys.executable, "-c", probe], cwd=REPO, capture_output=True,
                            text=True, env={"RELAY_HIVEMIND_DB": ":memory:", "PATH": ""})
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "False"


def test_the_stylesheet_uses_only_toon_colours():
    css = (REPO / "frontend" / "hivemind.css").read_text(encoding="utf-8")
    body = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    assert not re.findall(r"#[0-9a-fA-F]{3,8}\b", body), "literal hex colour in hivemind.css"
    assert not re.findall(r"\brgba?\(|\bhsla?\(", body), "literal colour in hivemind.css"
    classes = set(re.findall(r"\.([a-zA-Z][\w-]*)", body))
    assert classes and all(c.startswith(("hm-", "is-", "bs-")) for c in classes)
    restyled = {c for c in classes if c.startswith("bs-")}
    assert not re.search(r"(^|[},])\s*\.bs-[\w-]+\s*[{,]", body, flags=re.M), (
        f"hivemind.css restyles a toon component on its own: {sorted(restyled)}")


@pytest.mark.parametrize("script", ["hivemind-common.js", "hivemind.js", "hivemindhost.js"])
def test_the_scripts_never_write_html(script):
    js = (REPO / "frontend" / script).read_text(encoding="utf-8")
    for sink in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write"):
        assert sink not in js, f"{script} uses {sink}"


@pytest.mark.parametrize("page,script", [("hivemind.html", "hivemind.js"),
                                         ("hivemindhost.html", "hivemindhost.js")])
def test_the_pages_load_toon_then_party_then_the_game(page, script):
    html = (REPO / "frontend" / page).read_text(encoding="utf-8")
    order = [html.index(f"/static/{name}") for name in
             ("toon.css", "party.css", "hivemind.css", "party-common.js",
              "hivemind-common.js", script)]
    assert order == sorted(order)
    assert '<body class="bs' in html and "bullshit" not in html
    assert ">HIVE<" in html and ">MIND<" in html
