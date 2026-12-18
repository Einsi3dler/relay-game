"""SHORT FUSE over HTTP and one WebSocket.

Everything a party game shares (the host door, joining with an account and
the code, the socket, a snapshot per viewer, the grace period, Reset with
Undo, New game night) is `backend/partyserver.py`; this module supplies the
room (`backend/sfroom.py`) and the game's own messages. Short Fuse has no
prompt bank: its prompts are letters dealt from the dictionary.

Messages on /ws/shortfuse, besides the shared ones:

    player   {"type": "word", "text": "carbon"}    a word for the bomb you hold
             {"type": "typing", "text": "garb"}    your field, as you type (§11)
             {"type": "bet", "player": <seat id>}  a Ghost's bet on the survivor
    host     rounds {rounds}, hearts {hearts}      the lobby's two settings
             start, pause, resume, next            the night's steps
             letters {bomb}                        New letters on a bomb
    server   {"type": "typing", "bomb", "turn", "player", "text"}  to everybody

A refused word goes back to its sender alone, as the socket's error, and
nothing is broadcast. A word the rate limit drops sends nothing at all, and
neither does live typing, which goes out as the lightweight `typing` event
rather than as a snapshot to every socket ten times a second per holder.

The dictionary and the prompt index load at startup (`FuseServer.startup`),
about half a second, so the first round deals at once.

**The default host key is "dev", in a public repository.** Set
`RELAY_SHORTFUSE_HOST_KEY` before running a session with real people.

This module does not import `backend/mailer.py`
(tests/test_sfserver.py checks).
"""

from __future__ import annotations

from typing import Any

from backend import config, partyseats, sfroom, sfwords
from backend.partyserver import PartyServer

SLUG = "shortfuse"
WORD, TYPING, BET = "word", sfroom.TYPING, "bet"
PLAYER_MOVES = (WORD, TYPING, BET)
HOST_ACTIONS = ("rounds", "hearts", "start", "pause", "resume", "letters", "next")

store = partyseats.SeatStore(SLUG, code_length=config.SF_CODE_LENGTH)


def make_room(seats: list[partyseats.Seat]) -> sfroom.FuseRoom:
    """A room with the host's saved Rounds and Hearts: at first, on Reset
    and on New game night."""
    return sfroom.FuseRoom(seats,
                           rounds=store.setting("rounds", config.SF_ROUNDS_DEFAULT),
                           hearts=store.setting("hearts", config.SF_LIVES))


def on_player(server: PartyServer, seat_id: str, msg: dict[str, Any]) -> bool | None:
    room: sfroom.FuseRoom = server.room
    now = server.now()
    if msg["type"] == WORD:
        # False when the rate limit dropped it: nothing changed, send nothing.
        return room.play(seat_id, msg.get("text"), now)
    if msg["type"] == TYPING:
        event = room.typing(seat_id, msg.get("text"), now)
        if event is not None:
            server.emit(event)
        return False
    room.bet(seat_id, msg.get("player"), now)
    return None


def on_host(server: PartyServer, action: str, msg: dict[str, Any]) -> None:
    room: sfroom.FuseRoom = server.room
    now = server.now()
    if action == "rounds":
        rounds = partyseats.checked_int(
            msg.get("rounds"), 1, config.SF_ROUNDS_MAX,
            f"Pick between 1 and {config.SF_ROUNDS_MAX} rounds.")
        room.set_rounds(rounds)
        server.store.set_setting("rounds", rounds)
    elif action == "hearts":
        hearts = partyseats.checked_int(
            msg.get("hearts"), config.SF_LIVES_MIN, config.SF_LIVES_MAX,
            f"Pick {config.SF_LIVES_MIN} to {config.SF_LIVES_MAX} hearts.")
        room.set_hearts(hearts)
        server.store.set_setting("hearts", hearts)
    elif action == "start":
        room.start(now)
    elif action == "pause":
        room.pause(now)
    elif action == "resume":
        room.resume(now)
    elif action == "letters":
        room.new_letters(msg.get("bomb"), now)
    else:
        room.next_round(now)


class FuseServer(PartyServer):
    """The shared server, plus the dictionary loaded before the first socket."""

    def startup(self) -> None:
        super().startup()
        sfwords.load()


server = FuseServer(
    SLUG, title="Short Fuse", store=store, make_room=make_room,
    host_key_env="RELAY_SHORTFUSE_HOST_KEY",
    grace_seconds=config.SF_GRACE_SECONDS, tick_seconds=config.SF_TICK_SECONDS,
    undo_seconds=config.SF_UNDO_SECONDS, max_players=config.SF_MAX_PLAYERS,
    player_moves=PLAYER_MOVES, host_actions=HOST_ACTIONS,
    on_player=on_player, on_host=on_host)
router = server.router            # main.py: app.include_router(sfserver.router)
