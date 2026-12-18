"""READ THE ROOM's security boundary: `ReadRoom.public` (docs/READ_THE_ROOM.md
§9, PARTY_GAMES.md §2.5).

Two kinds of check, over a room driven through every phase with six players,
two normal prompts and two Hide names prompts, for every viewer (each player
and the host's shared screen):

  * **Differential.** Two rooms that differ only in something a viewer may
    not know yet must give that viewer identical snapshots. If anybody's
    answer could be read off a snapshot while the clock runs, by any key,
    nested or derived (a count, an average, an order, a total), changing the
    answers would change the snapshot. The same for predictions and Doubles
    until the guesses, and, on a Hide names prompt, for *who* gave which
    answer, in every phase up to the final standings.
  * **By key.** Before their phase, no answer-, count- or prediction-shaped
    key appears anywhere except in the viewer's own `your_entry`; on a Hide
    names prompt no object anywhere carries an answer beside a name or a
    seat id; the host never gets a `your_*` key.

A player's own lock is theirs to see (`your_entry`), so each differential
varies everybody but the viewer.
"""

from __future__ import annotations

import json
import random
from typing import Any, Iterator

import pytest

from backend import rrrules
from backend.partyseats import Seat as SeatRecord
from backend.rrroom import ReadRoom

N = 6
IDS = [f"s{i}" for i in range(N)]
NAMES = ["Ama", "Ben", "Chi", "Dee", "Eli", "Fay"]
VIEWERS = [None] + IDS
T0 = 1000.0


def _prompt(kind: str, text: str, hide: bool, pid: str) -> rrrules.Prompt:
    ends = {"a": "Yes", "b": "No"} if kind == rrrules.SPLIT else {"low": "Never", "high": "Always"}
    return rrrules.make_prompt({"kind": kind, "text": text, "hide_names": hide, "id": pid, **ends})


SPLIT = _prompt("split", "Pineapple on pizza?", False, "p1")
SCALE = _prompt("scale", "How scary are geese?", False, "p2")
HIDDEN_SPLIT = _prompt("split", "Ever lied on a CV?", True, "p3")
HIDDEN_SCALE = _prompt("scale", "How often do you cry at adverts?", True, "p4")
PLAN = [SPLIT, SCALE, HIDDEN_SPLIT, HIDDEN_SCALE]

# One round's picks: seat -> (answer, prediction, doubled). A seat missing
# from a round's picks never locks in it. s4 locks every round; in round 3
# it goes away straight after, so later rounds have a smaller m.
BASE = [
    {"s0": ("A", 2, True), "s1": ("B", 3, False), "s2": ("A", 4, False),
     "s3": ("B", 1, False), "s4": ("B", 5, True)},
    {"s0": (3, "4.5", False), "s1": (9, "6.1", True), "s2": (5, "5.0", False),
     "s3": (1, "2.2", False), "s4": (7, "7.7", False), "s5": (8, "9.9", False)},
    {"s0": ("B", 2, False), "s1": ("A", 4, False), "s2": ("B", 1, True),
     "s3": ("A", 3, False), "s4": ("A", 2, False)},
    {"s0": (2, "3.3", False), "s1": (6, "5.5", False), "s2": (10, "8.0", False),
     "s3": (4, "4.4", True), "s5": (7, "6.6", False)},
]


# --- driving the room ---------------------------------------------------------

def records() -> list[SeatRecord]:
    return [SeatRecord(id=sid, user_id=f"u{sid}", name=name) for sid, name in zip(IDS, NAMES)]


def views(room: ReadRoom, now: float) -> dict[str | None, dict[str, Any]]:
    """Every viewer's snapshot, as JSON would carry it."""
    return {v: json.loads(json.dumps(room.public(v, now))) for v in VIEWERS}


def drive(rounds: list[dict[str, tuple]]) -> list[tuple[str, int, dict]]:
    """Play PLAN with these picks. Returns (label, round index, views) at
    every step a viewer could be shown."""
    room = ReadRoom(records(), rng=random.Random(5))
    for sid in IDS:
        room.on_connect(sid)
    frames = [("lobby", -1, views(room, T0))]
    room.start(PLAN)
    now = T0
    for i, picks in enumerate(rounds):
        frames.append(("prompt", i, views(room, now)))
        room.open(now)
        frames.append(("answering", i, views(room, now + 1)))
        order = sorted(picks)
        for count, sid in enumerate(order, start=1):
            answer, prediction, doubled = picks[sid]
            room.lock(sid, answer, prediction, doubled, now + 1 + count)
            frames.append((f"locked {count}", i, views(room, now + 2 + count)))
        if i == 2:
            room.on_disconnect("s4")
            frames.append(("one left", i, views(room, now + 9)))
        if not room.closed:
            room.close_now()
        frames.append(("closed", i, views(room, now + 10)))
        room.reveal_room()
        frames.append(("room", i, views(room, now + 11)))
        room.show_guesses()
        frames.append(("guesses", i, views(room, now + 12)))
        room.next_round()
        now += 100
    frames.append((room.phase, len(rounds), views(room, now)))
    assert room.phase == "final"
    return frames


BEFORE_ROOM = {"prompt", "answering", "closed", "one left"}
BEFORE_GUESSES = BEFORE_ROOM | {"room"}


def is_before_room(label: str) -> bool:
    return label in BEFORE_ROOM or label.startswith("locked")


def is_before_guesses(label: str) -> bool:
    return label in BEFORE_GUESSES or label.startswith("locked")


# --- changing what a viewer may not know --------------------------------------

def _other_answer(kind: str, answer):
    if kind == rrrules.SPLIT:
        return "B" if answer == "A" else "A"
    return 11 - answer if answer != 5.5 else answer


def _other_prediction(kind: str, prediction):
    if kind == rrrules.SPLIT:
        return 0 if prediction else 1
    return "9.1" if prediction != "9.1" else "1.3"


def everything_else(viewer: str | None, round_index: int) -> list[dict[str, tuple]]:
    """BASE with every other locker's answer, prediction and Double changed
    in one round (the same people lock)."""
    rounds = [dict(r) for r in BASE]
    kind = PLAN[round_index].kind
    rounds[round_index] = {
        sid: pick if sid == viewer else
        (_other_answer(kind, pick[0]), _other_prediction(kind, pick[1]), not pick[2])
        for sid, pick in BASE[round_index].items()}
    return rounds


def guesses_only(viewer: str | None, round_index: int) -> list[dict[str, tuple]]:
    """BASE with every other locker's prediction and Double changed in one
    round, and every answer kept."""
    rounds = [dict(r) for r in BASE]
    kind = PLAN[round_index].kind
    rounds[round_index] = {
        sid: pick if sid == viewer else (pick[0], _other_prediction(kind, pick[1]), not pick[2])
        for sid, pick in BASE[round_index].items()}
    return rounds


def who_said_what(viewer: str | None, round_index: int) -> list[dict[str, tuple]]:
    """BASE with the answers passed round among the other lockers in one
    round: the same counts and average, different people behind them."""
    rounds = [dict(r) for r in BASE]
    others = [sid for sid in sorted(BASE[round_index]) if sid != viewer]
    answers = [BASE[round_index][sid][0] for sid in others]
    rotated = answers[1:] + answers[:1]
    assert rotated != answers, "the rotation must actually move an answer"
    rounds[round_index] = dict(BASE[round_index])
    for sid, answer in zip(others, rotated):
        _, prediction, doubled = BASE[round_index][sid]
        rounds[round_index][sid] = (answer, prediction, doubled)
    return rounds


def same_frames(a, b, viewer, keep) -> None:
    assert [(label, i) for label, i, _ in a] == [(label, i) for label, i, _ in b]
    for (label, i, va), (_, _, vb) in zip(a, b):
        if keep(label, i):
            assert va[viewer] == vb[viewer], (
                f"viewer {viewer!r} can tell the rooms apart at {label!r} of round {i + 1}")


BASELINE = drive(BASE)


# --- the differential checks ----------------------------------------------------

@pytest.mark.parametrize("round_index", range(len(PLAN)))
@pytest.mark.parametrize("viewer", VIEWERS)
def test_nobody_sees_an_answer_prediction_or_double_while_the_clock_runs(viewer, round_index):
    changed = drive(everything_else(viewer, round_index))
    same_frames(BASELINE, changed, viewer,
                lambda label, i: i < round_index or (i == round_index and is_before_room(label)))


@pytest.mark.parametrize("round_index", range(len(PLAN)))
@pytest.mark.parametrize("viewer", VIEWERS)
def test_nobody_sees_a_prediction_or_double_before_the_guesses(viewer, round_index):
    changed = drive(guesses_only(viewer, round_index))
    same_frames(BASELINE, changed, viewer,
                lambda label, i: i < round_index or (i == round_index and is_before_guesses(label)))


@pytest.mark.parametrize("round_index", [2, 3])
@pytest.mark.parametrize("viewer", VIEWERS)
def test_a_hide_names_prompt_never_says_who_said_what(viewer, round_index):
    assert PLAN[round_index].hide_names
    changed = drive(who_said_what(viewer, round_index))
    same_frames(BASELINE, changed, viewer, lambda label, i: True)


@pytest.mark.parametrize("viewer", VIEWERS)
def test_a_normal_prompt_does_show_who_said_what(viewer):
    """The control for the test above: the same rotation on a prompt that
    shows names is visible, so the differential is not vacuous."""
    changed = drive(who_said_what(viewer, 0))
    room_frames = [(va[viewer], vb[viewer]) for (label, i, va), (_, _, vb)
                   in zip(BASELINE, changed) if label == "room" and i == 0]
    assert room_frames and room_frames[0][0] != room_frames[0][1]


# --- the checks by key ------------------------------------------------------------

ANSWER_KEYS = {"answer", "answers", "counts", "average", "average_text", "reveal", "n", "void"}
GUESS_KEYS = {"prediction", "prediction_text", "predictions", "guesses", "doubled",
              "points", "line", "badges", "off", "bullseye", "your_score", "scores", "spent"}
IDENTITY_KEYS = {"player", "id", "name", "by", "seat", "you"}


def walk(value: Any, path: str = "") -> Iterator[tuple[str, str, Any, Any]]:
    """(path, key, value, the dict holding it) for every key, at any depth."""
    if isinstance(value, dict):
        for key, child in value.items():
            here = f"{path}.{key}"
            yield here, key, child, value
            yield from walk(child, here)
    elif isinstance(value, list):
        for i, child in enumerate(value):
            yield from walk(child, f"{path}[{i}]")


def keys_outside_own_entry(view: dict) -> set[str]:
    return {key for path, key, _, _ in walk(view) if not path.startswith(".your_entry")}


def test_the_baseline_reached_every_phase():
    labels = {label for label, _, _ in BASELINE}
    assert {"lobby", "prompt", "answering", "closed", "room", "guesses", "final"} <= labels


@pytest.mark.parametrize("viewer", VIEWERS)
def test_no_answer_shaped_key_before_the_room(viewer):
    for label, i, frame in BASELINE:
        if is_before_room(label):
            leaked = keys_outside_own_entry(frame[viewer]) & (ANSWER_KEYS | GUESS_KEYS)
            assert not leaked, f"{label} of round {i + 1}: {sorted(leaked)} for {viewer!r}"


@pytest.mark.parametrize("viewer", VIEWERS)
def test_no_prediction_shaped_key_before_the_guesses(viewer):
    for label, i, frame in BASELINE:
        if label == "room":
            leaked = keys_outside_own_entry(frame[viewer]) & GUESS_KEYS
            assert not leaked, f"room of round {i + 1}: {sorted(leaked)} for {viewer!r}"


@pytest.mark.parametrize("viewer", VIEWERS)
def test_no_object_pairs_an_answer_with_a_person_on_a_hide_names_prompt(viewer):
    for label, i, frame in BASELINE:
        if 0 <= i < len(PLAN) and PLAN[i].hide_names and label != "final":
            view = frame[viewer]
            assert "answers" not in view.get("reveal", {}), f"{label} of round {i + 1}"
            for path, key, _, holder in walk(view):
                if key == "answer" and not path.startswith(".your_entry"):
                    assert not (IDENTITY_KEYS & set(holder)), f"{path} in {label} of round {i + 1}"


def test_the_host_gets_nothing_of_a_players_own():
    for label, i, frame in BASELINE:
        host = frame[None]
        assert not {k for k in host if k.startswith("your_")} and "doubles_left" not in host, label
        assert host["you"] is None


@pytest.mark.parametrize("viewer", IDS)
def test_a_player_sees_only_their_own_doubles(viewer):
    for label, i, frame in BASELINE:
        view = frame[viewer]
        counted = [path for path, key, _, _ in walk(view) if key == "doubles_left"]
        assert counted == [".doubles_left"], label
        if "your_entry" in view:
            mine = BASE[i][viewer]
            assert view["your_entry"]["answer"] == mine[0]


def test_during_the_clock_everybody_sees_who_has_locked():
    """The one thing §9 lets everybody see while the clock runs."""
    frame = next(f for label, i, f in BASELINE if label == "locked 2" and i == 0)
    for viewer in VIEWERS:
        locked = [p["id"] for p in frame[viewer]["players"] if p["locked"]]
        assert locked == ["s0", "s1"]
        assert frame[viewer]["locked"] == 2
