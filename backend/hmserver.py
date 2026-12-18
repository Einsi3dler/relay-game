"""HIVE MIND over HTTP and one WebSocket.

Everything the party games share (the host door, joining with an account
and the code, the socket, a snapshot per viewer, grace periods, Reset with
Undo, New game night, the blind prompt review) is `backend/partyserver.py`.
This module is the Hive Mind half: the prompt validator, the store and the
bank, and what each player move and host step does to the room
(`backend/hmroom.py`). docs/HIVE_MIND.md §0.1 is how a session runs.

    player moves   answer {text}           save my answer (latest wins)
                   done {text?}            I'm finished; text, if sent, saves first
    host steps     rounds {rounds}         Rounds tonight, saved in the store
                   start                   draw tonight's prompts and play
                   skip                    swap the prompt that is up
                   open | extend | close   Open answers, +15 s, Close now
                   merge {a, b}            the sort: two chips are one answer
                   split {chip, spelling?} one spelling out, or all of them
                   strike | unstrike {chip}
                   undo                    the last sort move
                   reveal | next           Reveal; Next round (or Try again)

`backend/main.py` wires it like Bullshit Quiz's server:

    app.include_router(hmserver.router)
    hmserver.server.startup()       # in the lifespan, before the yield
    hmserver.server.shutdown()      # after it

This module does not import `backend/mailer.py` (tests/test_hmserver.py
checks).
"""

from __future__ import annotations

import random
from typing import Any

from backend import config, hmroom, hmrules, partybank, partyseats
from backend.partybank import Prompt, PromptBank
from backend.partyserver import PartyServer

SLUG = "hivemind"
ROUNDS = "rounds"          # the store's setting: Rounds tonight


def clean_prompt(payload: dict[str, Any]) -> dict[str, Any]:
    """The bank's validator, for a player writing, the host tidying and the
    deck loading alike: one line of text, at most HM_PROMPT_MAX characters."""
    if set(payload) != {"text"}:
        raise partyseats.Refused("A prompt is one line of text.")
    problem = hmrules.prompt_problem(payload.get("text"))
    if problem:
        raise partyseats.Refused(problem)
    return {"text": hmrules.tidy(payload["text"])}


store = partyseats.SeatStore(SLUG, code_length=config.HM_CODE_LENGTH)
bank = PromptBank(store, per_seat=config.HM_PROMPTS_PER_PLAYER, validate=clean_prompt,
                  deck=partybank.DATA_DIR / "hivemind_deck.json")


# --- tonight's prompts ------------------------------------------------------

def _text(prompt: Prompt) -> str:
    return prompt.payload["text"]


def tonight(prompts: PromptBank, rounds: int, rng: random.Random) -> tuple[list[str], list[str]]:
    """Tonight's prompts in the order they are played, and the spares Skip
    swaps in, as wording only: the room never learns who wrote what.

    The plan is the bank's weighted draw (partybank.plan_rounds), with the
    best prompts as the opener and the finale. The spares are the rest of the
    pool, the best tags first and shuffled within a tag. The same wording
    twice (a player who wrote a built-in prompt) is played once, and the
    plan is topped up from the spares, just before the finale.
    """
    plan = prompts.draw(rounds, rng)
    drawn = {p.id for p in plan}
    rest = [p for p in prompts.pool() if p.id not in drawn]
    rng.shuffle(rest)
    rank = list(config.PARTY_TAG_WEIGHTS)
    rest.sort(key=lambda p: rank.index(p.tag))

    seen: set[str] = set()

    def first_time(prompt: Prompt) -> bool:
        key = hmrules.normal_form(_text(prompt))
        if key in seen:
            return False
        seen.add(key)
        return True

    played = [p for p in plan if first_time(p)]
    spares = [p for p in rest if first_time(p)]
    while len(played) < len(plan) and spares:
        played.insert(max(0, len(played) - 1), spares.pop(0))
    return [_text(p) for p in played], [_text(p) for p in spares]


def rounds_tonight(seats: partyseats.SeatStore) -> int:
    """Rounds tonight as the host saved it. The setting outlives the code
    that wrote it (a lower HM_ROUNDS_MAX after a deploy), so it is clamped
    rather than trusted."""
    saved = seats.setting(ROUNDS, config.HM_ROUNDS_DEFAULT)
    if isinstance(saved, bool) or not isinstance(saved, int):
        return config.HM_ROUNDS_DEFAULT
    return max(1, min(config.HM_ROUNDS_MAX, saved))


# --- the hooks --------------------------------------------------------------

def on_player(server: PartyServer, seat_id: str, msg: dict[str, Any]) -> None:
    room: hmroom.HiveRoom = server.room          # type: ignore[assignment]
    if msg["type"] == "answer":
        room.answer(seat_id, msg.get("text"), server.now())
    elif "text" in msg:
        room.done(seat_id, server.now(), msg.get("text"))
    else:
        room.done(seat_id, server.now())


def on_host(server: PartyServer, action: str, msg: dict[str, Any]) -> None:
    room: hmroom.HiveRoom = server.room          # type: ignore[assignment]
    now = server.now()
    if action == "rounds":
        if room.phase != "lobby":
            raise partyseats.Refused("The game has started. Rounds are set.")
        server.store.set_setting(ROUNDS, partyseats.checked_int(
            msg.get("rounds"), 1, config.HM_ROUNDS_MAX,
            f"Pick between 1 and {config.HM_ROUNDS_MAX} rounds."))
    elif action == "start":
        if room.phase != "lobby":
            raise partyseats.Refused("The game has already started.")
        prompts, spares = tonight(server.bank, rounds_tonight(server.store), room.rng)
        room.start(prompts, spares)
    elif action == "skip":
        room.skip()
    elif action == "open":
        room.open_answers(now)
    elif action == "extend":
        room.extend(now)
    elif action == "close":
        room.close_answers(now)
    elif action == "merge":
        room.merge(msg.get("a"), msg.get("b"))
    elif action == "split":
        room.split(msg.get("chip"), msg.get("spelling"))
    elif action == "strike":
        room.strike(msg.get("chip"))
    elif action == "unstrike":
        room.unstrike(msg.get("chip"))
    elif action == "undo":
        room.undo()
    elif action == "reveal":
        room.reveal(now)
    else:                                        # "next"
        room.next_round()


HOST_ACTIONS = ("rounds", "start", "skip", "open", "extend", "close", "merge", "split",
                "strike", "unstrike", "undo", "reveal", "next")

server = PartyServer(
    SLUG, title="Hive Mind", store=store, bank=bank, make_room=hmroom.HiveRoom,
    host_key_env="RELAY_HIVEMIND_HOST_KEY", grace_seconds=config.HM_GRACE_SECONDS,
    tick_seconds=config.HM_TICK_SECONDS, undo_seconds=config.HM_UNDO_SECONDS,
    max_players=config.HM_MAX_PLAYERS, player_moves=("answer", "done"),
    host_actions=HOST_ACTIONS, on_player=on_player, on_host=on_host,
    refusals=(hmrules.SortRefused,))
router = server.router
