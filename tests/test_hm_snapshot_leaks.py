"""HIVE MIND's security boundary: `HiveRoom.public` (docs/HIVE_MIND.md §9,
PARTY_GAMES.md §2.5).

Two kinds of check, over a room driven through every phase with six players
and two rounds (normal + final), for every viewer (each player and the host's
shared screen):

  * **Differential, before sorting.** Two rooms where every *other* player
    writes completely different answers (the same people save and mark Done at
    the same moments) must produce identical snapshots for `viewer` in lobby,
    prompt and answering. Any leaked text, length, spelling or derived signal
    changes the snapshot.
  * **Differential, while sorting.** Two rooms with the same set of distinct
    spellings, but different counts, different authors, different save order
    and different capitalisation/punctuation, must produce identical snapshots
    for `viewer` through every sort move (provided `viewer`'s own answer is
    unchanged). Any leaked count, name, save order or typed form changes the
    snapshot.
  * **By key.** Before sorting, no answer-, sort- or score-shaped key appears
    outside the viewer's own `your_answer`; while sorting, player cards carry
    no `saved` or `done` flags and no counts/names/scores appear; the host
    never receives any `your_*` key.
"""

from __future__ import annotations

import json
import random
from typing import Any, Iterator

import pytest

from backend import hmroom
from backend.hmroom import HiveRoom
from backend.partyseats import Seat

N = 6
IDS = [f"s{i}" for i in range(N)]
NAMES = ["Ama", "Ben", "Chi", "Dee", "Eli", "Fay"]
VIEWERS = [None] + IDS
T0 = 1000.0

PROMPTS = ["Name a pizza topping", "Name a dairy product"]


def records() -> list[Seat]:
    return [Seat(id=sid, user_id=f"u{sid}", name=name) for sid, name in zip(IDS, NAMES)]


def views(room: HiveRoom, now: float) -> dict[str | None, dict[str, Any]]:
    """Every viewer's snapshot, as JSON would carry it."""
    return {v: json.loads(json.dumps(room.public(v, now))) for v in VIEWERS}


# Round specs: list of (saves, done_order, sort_moves).
# `saves` is a list of (seat, text, offset) applied in that order.
# `s5` does not answer in round 0; `s4` disconnects before close in round 1.
BASE = [
    (
        [("s0", "Pepperoni", 1), ("s1", "pepperoni", 2), ("s2", "PEPPERONI!", 3),
         ("s3", "Mushrooms", 4), ("s4", "jalapeño", 5)],
        ["s0", "s1", "s2", "s3"],
        [("strike", "jalapeno"), ("unstrike", "jalapeno"), ("merge", "mushrooms", "pepperoni"),
         ("undo",)],
    ),
    (
        [("s0", "Milk", 1), ("s1", "milk", 2), ("s2", "butter", 3),
         ("s3", "Cheese", 4), ("s4", "asdfgh", 5), ("s5", "cream", 6)],
        ["s0", "s1", "s2", "s3"],
        [("strike", "asdfgh")],
    ),
]


def drive(rounds) -> list[tuple[str, int, dict]]:
    """Play PROMPTS with these moves. Returns (label, round_index, views) at
    every step a viewer could see."""
    room = HiveRoom(records(), rng=random.Random(5))
    for sid in IDS:
        room.on_connect(sid)
    frames = [("lobby", -1, views(room, T0))]
    room.start(PROMPTS, spares=["Name a fruit"])
    now = T0
    for i, (saves, dones, moves) in enumerate(rounds):
        frames.append(("prompt", i, views(room, now)))
        room.open_answers(now)
        frames.append(("answering", i, views(room, now + 0.5)))
        for k, (sid, text, dt) in enumerate(saves, start=1):
            room.answer(sid, text, now + dt)
            frames.append((f"saved {k}", i, views(room, now + dt + 0.1)))
        for k, sid in enumerate(dones, start=1):
            room.done(sid, now + 10 + k)
            frames.append((f"done {k}", i, views(room, now + 10 + k + 0.1)))
        if i == 1:
            room.on_disconnect("s4")
            frames.append(("s4 left", i, views(room, now + 20)))
        if room.phase == "answering":
            room.close_answers(now + 25)
        frames.append(("sorting", i, views(room, now + 25)))
        for m, move in enumerate(moves, start=1):
            op = move[0]
            if op == "merge":
                room.merge(move[1], move[2])
            elif op == "split":
                room.split(move[1], move[2] if len(move) > 2 else None)
            elif op == "strike":
                room.strike(move[1])
            elif op == "unstrike":
                room.unstrike(move[1])
            elif op == "undo":
                room.undo()
            frames.append((f"sort {m}", i, views(room, now + 25 + m)))
        room.reveal(now + 40)
        frames.append(("reveal", i, views(room, now + 41)))
        room.next_round()
        now += 100
    frames.append((room.phase, len(rounds), views(room, now)))
    assert room.phase == "final"
    return frames


def is_before_sorting(label: str) -> bool:
    return (label in ("lobby", "prompt", "answering", "s4 left")
            or label.startswith(("saved ", "done ")))


def is_sorting(label: str) -> bool:
    return label == "sorting" or label.startswith("sort ")


def same_frames(a, b, viewer, keep) -> None:
    ka = [(label, i, v[viewer]) for label, i, v in a if keep(label, i)]
    kb = [(label, i, v[viewer]) for label, i, v in b if keep(label, i)]
    assert ka, "keep matched no frames"
    assert [(label, i) for label, i, _ in ka] == [(label, i) for label, i, _ in kb]
    for (label, i, va), (_, _, vb) in zip(ka, kb):
        assert va == vb, (
            f"viewer {viewer!r} can tell the rooms apart at {label!r} of round {i + 1}")


BASELINE = drive(BASE)


# --- differential 1: before sorting, nobody sees anybody else's answer ------

ALT_WORDS = ["anchovies", "olives", "basil", "truffle", "garlic", "spinach"]


def other_answers_changed(viewer: str | None, round_index: int):
    rounds = [list(r) for r in BASE]
    saves, dones, moves = rounds[round_index]
    new_saves = [
        (sid, text if sid == viewer else ALT_WORDS[idx % len(ALT_WORDS)], dt)
        for idx, (sid, text, dt) in enumerate(saves)
    ]
    # Keep only valid sort moves (doesn't matter: we only compare before sorting).
    rounds[round_index] = (new_saves, dones, [])
    return [tuple(r) for r in rounds]


@pytest.mark.parametrize("round_index", range(len(PROMPTS)))
@pytest.mark.parametrize("viewer", VIEWERS)
def test_nobody_sees_another_players_answer_before_sorting(viewer, round_index):
    changed = drive(other_answers_changed(viewer, round_index))
    same_frames(
        BASELINE, changed, viewer,
        lambda label, i: i < round_index or (i == round_index and is_before_sorting(label)),
    )


# --- differential 2: during sorting, nobody sees counts, names or order -----

def same_distinct_spellings_different_counts_and_authors(viewer: str | None):
    """Round 0 with the exact same three distinct spellings (pepperoni,
    mushrooms, jalapeno), but completely different counts (1 pepperoni, 2
    mushrooms, 2 jalapenos instead of 3/1/1), different authors, reversed
    save order, and different typed capitalisation — while keeping `viewer`'s
    own answer identical so their `your_answer`/`your_chip` match."""
    base_saves, base_dones, moves = BASE[0]
    base_map = {sid: text for sid, text, _ in base_saves}

    # Build a new assignment for all 5 savers that uses the exact same 3
    # spellings with different counts/authors/casing.
    variants = {
        "pepperoni": "pEpPeRoNi",
        "mushrooms": "MUSHROOMS!",
        "jalapeno": "JALAPENO",
    }
    if viewer == "s0":
        assign = {"s0": base_map["s0"], "s1": variants["mushrooms"], "s2": variants["mushrooms"],
                  "s3": variants["jalapeno"], "s4": variants["jalapeno"]}
    elif viewer == "s1":
        assign = {"s0": variants["mushrooms"], "s1": base_map["s1"], "s2": variants["mushrooms"],
                  "s3": variants["jalapeno"], "s4": variants["jalapeno"]}
    elif viewer == "s2":
        assign = {"s0": variants["mushrooms"], "s1": variants["jalapeno"], "s2": base_map["s2"],
                  "s3": variants["jalapeno"], "s4": variants["mushrooms"]}
    elif viewer == "s3":
        assign = {"s0": variants["jalapeno"], "s1": variants["jalapeno"], "s2": variants["pepperoni"],
                  "s3": base_map["s3"], "s4": variants["mushrooms"]}
    elif viewer == "s4":
        assign = {"s0": variants["mushrooms"], "s1": variants["mushrooms"], "s2": variants["pepperoni"],
                  "s3": variants["jalapeno"], "s4": base_map["s4"]}
    else:
        # Host (None) or non-saver (s5): freely scramble everyone.
        assign = {"s0": variants["jalapeno"], "s1": variants["mushrooms"], "s2": variants["mushrooms"],
                  "s3": variants["jalapeno"], "s4": variants["pepperoni"]}

    # Reverse the save order too!
    new_saves = [(sid, assign[sid], dt) for sid, dt in zip(reversed(list(assign)), range(1, 6))]
    return [(new_saves, base_dones, moves), BASE[1]]


@pytest.mark.parametrize("viewer", VIEWERS)
def test_sorting_hides_counts_authors_typed_case_and_save_order(viewer):
    changed = drive(same_distinct_spellings_different_counts_and_authors(viewer))
    same_frames(BASELINE, changed, viewer, lambda label, i: i == 0 and is_sorting(label))


@pytest.mark.parametrize("viewer", VIEWERS)
def test_reveal_does_show_the_difference_control(viewer):
    """Control for the test above: at the reveal, the two rooms DO differ."""
    changed = drive(same_distinct_spellings_different_counts_and_authors(viewer))
    rev = [(va[viewer], vb[viewer]) for (label, i, va), (_, _, vb)
           in zip(BASELINE, changed) if label == "reveal" and i == 0]
    assert rev and rev[0][0] != rev[0][1]


# --- checks by key ----------------------------------------------------------

SORT_KEYS = {"sort", "chips", "spellings", "suggestions", "can_undo", "your_chip"}
REVEAL_KEYS = {"result", "groups", "steps", "hive", "struck", "scores", "your_score",
               "unique", "points", "line", "size", "reveal", "standings", "winners"}
FORBIDDEN_IN_SORT = {"saved", "done", "count", "counts", "size", "answers", "scores",
                     "points", "result", "hive", "your_score", "saved_at"}


def walk(value: Any, path: str = "") -> Iterator[tuple[str, str, Any, Any]]:
    if isinstance(value, dict):
        for key, child in value.items():
            here = f"{path}.{key}"
            yield here, key, child, value
            yield from walk(child, here)
    elif isinstance(value, list):
        for i, child in enumerate(value):
            yield from walk(child, f"{path}[{i}]")


def keys_outside_own(view: dict) -> set[str]:
    return {
        key for path, key, _, _ in walk(view)
        if not path.startswith(".your_") and not path.startswith(".limits")
    }


def string_values(value: Any) -> Iterator[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for child in value.values():
            yield from string_values(child)
    elif isinstance(value, list):
        for child in value:
            yield from string_values(child)


def test_the_baseline_reached_every_phase():
    labels = {label for label, _, _ in BASELINE}
    assert {"lobby", "prompt", "answering", "sorting", "reveal", "final"} <= labels


@pytest.mark.parametrize("viewer", VIEWERS)
def test_no_answer_sort_or_score_keys_before_sorting(viewer):
    for label, i, frame in BASELINE:
        if is_before_sorting(label):
            leaked = keys_outside_own(frame[viewer]) & (SORT_KEYS | REVEAL_KEYS | {"answer", "answers"})
            assert not leaked, f"{label} of round {i + 1}: {sorted(leaked)} for {viewer!r}"


@pytest.mark.parametrize("viewer", VIEWERS)
def test_no_counts_names_or_saved_flags_during_sorting(viewer):
    for label, i, frame in BASELINE:
        if is_sorting(label):
            view = frame[viewer]
            leaked = keys_outside_own(view) & FORBIDDEN_IN_SORT
            assert not leaked, f"{label} of round {i + 1}: {sorted(leaked)} for {viewer!r}"
            # Also confirm no player name or seat id appears as a value inside `sort`.
            vals = {v.lower() for v in string_values(view["sort"])}
            for token in NAMES + IDS:
                assert token.lower() not in vals, f"{token} leaked into sort at {label}"


def test_the_host_gets_no_player_private_keys():
    for label, i, frame in BASELINE:
        host = frame[None]
        assert not {k for k in host if k.startswith("your_")}, label
        assert host["you"] is None


@pytest.mark.parametrize("viewer", IDS)
def test_a_player_sees_only_their_own_answer_and_chip(viewer):
    for label, i, frame in BASELINE:
        view = frame[viewer]
        assert view["you"] == viewer
        if label == "sorting" and i == 0:
            if viewer == "s5":
                assert "your_answer" not in view and "your_chip" not in view
            else:
                assert "your_answer" in view and "your_chip" in view
                chip_ids = {c["id"] for c in view["sort"]["chips"]}
                assert view["your_chip"] in chip_ids


def test_during_answering_everyone_sees_saved_and_done_flags():
    """The one thing §9 lets everybody see while the clock runs."""
    frame = next(f for label, i, f in BASELINE if label == "done 2" and i == 0)
    for viewer in VIEWERS:
        players = {p["id"]: p for p in frame[viewer]["players"]}
        assert [pid for pid in IDS if players[pid]["saved"]] == ["s0", "s1", "s2", "s3", "s4"]
        assert [pid for pid in IDS if players[pid]["done"]] == ["s0", "s1"]
