"""READ THE ROOM over HTTP and one WebSocket.

Everything every party game shares (the host door, joining with an account
and a code, the socket, a snapshot per viewer, the grace period, the clocks,
Reset with Undo, New game night and the prompt review) is
`backend/partyserver.py`. This module supplies the room (`backend/rrroom.py`),
the prompt bank's validator, and Read the Room's own messages:

    player   {"type": "lock", "answer", "prediction", "doubled"}
             A Split's answer is "A" or "B" and its prediction a whole number
             of the round's m cells; a Scale's answer is 1..10 and its
             prediction "6.3" (a string or a number, in tenths).
    host     rounds {rounds}   lobby only: Rounds tonight, saved
             start             draw tonight's prompts and put the first up
             open              fix m and start the clock
             extend            +15 s on the answer clock
             close             Close now
             reveal            Reveal the room
             guesses           Show the guesses (the points land here)
             next              next round, or try again after waiting

**Where Hide names lives.** In the prompt bank's payload, as `hide_names`,
beside `kind`, `text` and the sides or ends. The validator below keeps it
(it is part of `rrrules.Prompt.as_dict`), so the host's Hide names tick in
the review is an ordinary `edit` of the prompt, and the room reads it back
when it rebuilds the prompt at the start. Rounds tonight lives in the seat
store's settings ("rounds"), so it survives a restart with the join code.

main.py includes `router`, and calls `server.startup()` from its lifespan
and `server.shutdown()` on the way out.

Nothing here can send mail: this module, the room and the rules never
import backend/mailer.py (tests/test_rrserver.py checks).
"""

from __future__ import annotations

from typing import Any

from backend import config, partybank, partyseats, rrroom, rrrules
from backend.partyserver import PartyServer

SLUG = "readroom"

PLAYER_MOVES = ("lock",)
HOST_ACTIONS = ("rounds", "start", "open", "extend", "close", "reveal", "guesses", "next")

# A player's (or the host's) payload never sets these: the bank keys prompts
# by its own ids, and a deck tag is the deck file's to give.
_NOT_FROM_PAYLOADS = ("id", "tag")


def clean_prompt(payload: dict[str, Any]) -> dict[str, Any]:
    """The prompt bank's validator: the same `rrrules.make_prompt` gate for a
    player's prompt, the host's tidy-up, the host's own and the deck, so a
    built-in prompt is never one a player would have been refused. Returns
    the cleaned prompt without the rules' `id` and `tag`."""
    given = {k: v for k, v in payload.items() if k not in _NOT_FROM_PAYLOADS}
    try:
        prompt = rrrules.make_prompt(given)
    except rrrules.Refused as exc:
        raise partyseats.Refused(str(exc)) from exc
    cleaned = prompt.as_dict()
    for key in _NOT_FROM_PAYLOADS:
        cleaned.pop(key, None)
    return cleaned


store = partyseats.SeatStore(SLUG, code_length=config.RR_CODE_LENGTH)
bank = partybank.PromptBank(store, per_seat=config.RR_PROMPTS_PER_PLAYER,
                            validate=clean_prompt, deck=rrrules.DECK_PATH)


def rounds_tonight(server: PartyServer) -> int:
    """The saved Rounds tonight, or the default. A setting saved by an older
    build is clamped rather than trusted."""
    saved = server.store.setting("rounds", config.RR_ROUNDS_DEFAULT)
    if isinstance(saved, bool) or not isinstance(saved, int):
        return config.RR_ROUNDS_DEFAULT
    return max(1, min(config.RR_ROUNDS_MAX, saved))


def on_player(server: PartyServer, seat_id: str, msg: dict[str, Any]) -> None:
    """The one player move: lock in."""
    server.room.lock(seat_id, msg.get("answer"), msg.get("prediction"),
                     msg.get("doubled", False), server.now())


def on_host(server: PartyServer, action: str, msg: dict[str, Any]) -> None:
    """Read the Room's own host steps; partyserver handles the shared ones."""
    room: rrroom.ReadRoom = server.room
    if action == "rounds":
        if room.phase != "lobby":
            raise partyseats.Refused("The game has started. Rounds are set.")
        server.store.set_setting("rounds", partyseats.checked_int(
            msg.get("rounds"), 1, config.RR_ROUNDS_MAX,
            f"Pick between 1 and {config.RR_ROUNDS_MAX} rounds."))
    elif action == "start":
        if room.phase != "lobby":
            raise partyseats.Refused("The game has already started.")
        room.start(server.bank.draw(rounds_tonight(server), room.rng))
    elif action == "open":
        room.open(server.now())
    elif action == "extend":
        room.extend(server.now())
    elif action == "close":
        room.close_now()
    elif action == "reveal":
        room.reveal_room()
    elif action == "guesses":
        room.show_guesses()
    elif action == "next":
        room.next_round()


server = PartyServer(
    SLUG, title="Read the Room", store=store, bank=bank, make_room=rrroom.ReadRoom,
    host_key_env="RELAY_READROOM_HOST_KEY",
    grace_seconds=config.RR_GRACE_SECONDS, tick_seconds=config.RR_TICK_SECONDS,
    undo_seconds=config.RR_UNDO_SECONDS, max_players=config.RR_MAX_PLAYERS,
    player_moves=PLAYER_MOVES, host_actions=HOST_ACTIONS,
    on_player=on_player, on_host=on_host, refusals=(rrrules.Refused,))

router = server.router
