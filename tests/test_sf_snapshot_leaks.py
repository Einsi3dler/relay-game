"""SHORT FUSE's security boundary: `FuseRoom.public` and live typing events
(docs/SHORT_FUSE.md §6, §12, PARTY_GAMES.md §2.5).

The secret that matters most is the fuse: no client may ever learn when a
bomb will go off, how long its fuse was, or anything derived from either.

Checks:
  * **Differential on fuses.** Build two rooms identical in every way except
    their `fuse_rng` (e.g. a 15 s fuse vs a 29 s fuse, and two different
    random fuse streams across multiple bombs). Drive both with the exact
    same words, live typing, pause/resume and New letters until the earlier
    fuse booms. Every viewer's snapshots (`None` + every player) and every
    emitted typing event must be identical up to that moment.
  * **Differential on Ghost bets.** Two rooms where a Ghost bets on different
    living players must give every *other* viewer identical snapshots until
    the round ends (`phase == "over"`).
  * **By key & size.** No snapshot in any phase carries a fuse-shaped key or
    a dictionary/prompt-index key; no snapshot ever ships a word list;
    Spark letters appear only under `.me.spark`; the host never gets `me`.
"""

from __future__ import annotations

import json
import random
from typing import Any, Iterator

import pytest

from backend import config, sfwords
from backend.partyseats import Seat
from backend.sfroom import BOOM, GHOST, LIT, FuseRoom

NAMES = ["Ama", "Ben", "Chi", "Dee", "Eli", "Fay", "Gus", "Hal"]
IDS = [f"s{i}" for i in range(len(NAMES))]
VIEWERS = [None] + IDS
T0 = 1000.0
STEP = config.SF_TICK_SECONDS


@pytest.fixture(scope="module", autouse=True)
def _load_words():
    sfwords.load()


class FixedFuse(random.Random):
    def __init__(self, length: float):
        super().__init__(0)
        self.length = length

    def uniform(self, a: float, b: float) -> float:
        return min(max(self.length, a), b)


def seats(n: int = len(IDS)) -> list[Seat]:
    return [Seat(id=IDS[i], user_id=f"u{i}", name=NAMES[i]) for i in range(n)]


def views(room: FuseRoom, now: float) -> dict[str | None, dict[str, Any]]:
    return {v: json.loads(json.dumps(room.public(v, now))) for v in VIEWERS[: len(room.players) + 1]}


def good_word(room: FuseRoom, prompt: str) -> str:
    return sfwords.example(prompt, room.round.used, random.Random(1))


def drive_until_boom(fuse_rng: random.Random, *, n: int = 8, seed: int = 11):
    """Drive a multi-bomb room through start, live typing, accepted words,
    New letters, pause/resume, and ticks up to the tick right before any
    bomb booms. Returns (frames, events, boom_tick)."""
    room = FuseRoom(seats(n), rng=random.Random(seed), fuse_rng=fuse_rng)
    for sid in IDS[:n]:
        room.on_connect(sid)

    t = T0
    frames: list[tuple[str, dict[str | None, dict[str, Any]]]] = [("lobby", views(room, t))]
    events: list[dict[str, Any]] = []

    room.start(t)
    frames.append(("start", views(room, t)))

    # Drive up to 25 seconds, playing words, typing, New letters, pause/resume.
    for tick_i in range(1, 250):
        t = round(t + STEP, 6)
        room.tick(t)
        if any(b.state == BOOM for b in room.round.bombs):
            return frames, events, tick_i
        if tick_i in (5, 15, 25, 45, 70, 95, 120, 140):
            frames.append((f"tick {tick_i}", views(room, t)))

        # Live typing from first lit bomb holder
        lit_bombs = [b for b in room.round.bombs if b.state == LIT]
        if tick_i in (10, 35, 80) and lit_bombs:
            ev = room.typing(lit_bombs[0].holder, lit_bombs[0].prompt + "xx", t)
            if ev is not None:
                events.append(ev)

        # Play a good word on bomb 0 at tick 20 and bomb 1 at tick 55
        if tick_i == 20 and lit_bombs:
            b = lit_bombs[0]
            room.play(b.holder, good_word(room, b.prompt), t)
            frames.append(("play 1", views(room, t)))
        if tick_i == 55 and len(lit_bombs) > 1:
            b = lit_bombs[1]
            room.play(b.holder, good_word(room, b.prompt), t)
            frames.append(("play 2", views(room, t)))

        # Host New letters on bomb 0 at tick 65
        if tick_i == 65 and lit_bombs:
            room.new_letters(lit_bombs[0].id, t)
            frames.append(("new_letters", views(room, t)))

        # Pause at tick 85, stay paused 3 seconds (30 ticks), resume at tick 115
        if tick_i == 85:
            room.pause(t)
            frames.append(("paused", views(room, t)))
        if tick_i == 115:
            room.resume(t)
            frames.append(("resumed", views(room, t)))

    return frames, events, None


# --- differential 1: fuses stay hidden until coarse final-seconds pace ------

def _strip_pace(view: dict[str, Any]) -> dict[str, Any]:
    copy = json.loads(json.dumps(view))
    for b in copy.get("bombs") or []:
        assert isinstance(b.get("pace"), int) and 0 <= b["pace"] <= len(config.SF_PACE_THRESHOLDS)
        b.pop("pace", None)
    return copy


@pytest.mark.parametrize("viewer", VIEWERS)
def test_no_viewer_can_tell_a_short_fuse_from_a_long_fuse_before_boom(viewer):
    short_frames, short_events, short_boom = drive_until_boom(FixedFuse(15.0))
    long_frames, long_events, long_boom = drive_until_boom(FixedFuse(29.0))
    assert short_boom is not None
    assert long_boom is None or long_boom > short_boom

    # Before the short fuse enters its final coarse warning window (SF_PACE_THRESHOLDS[0]),
    # snapshots must be 100% identical including pace == 0. Inside the warning window, ONLY
    # the coarse integer `pace` (0..3) may differ — never any other key or timing field.
    assert len(short_frames) >= 8
    warn_cutoff = short_boom - int(config.SF_PACE_THRESHOLDS[0] / STEP)
    for (label_a, va), (label_b, vb) in zip(short_frames, long_frames):
        assert label_a == label_b
        assert _strip_pace(va[viewer]) == _strip_pace(vb[viewer]), (
            f"viewer {viewer!r} saw a fuse leak outside coarse pace at {label_a!r}")
        if label_a.startswith("tick ") and int(label_a.split()[1]) < warn_cutoff:
            assert va[viewer] == vb[viewer], f"viewer {viewer!r} saw early pace at {label_a!r}"
    assert short_events == long_events[: len(short_events)]


@pytest.mark.parametrize("viewer", VIEWERS)
def test_random_fuse_streams_produce_identical_snapshots_until_first_boom(viewer):
    frames_a, events_a, boom_a = drive_until_boom(random.Random(101))
    frames_b, events_b, boom_b = drive_until_boom(random.Random(202))
    assert boom_a != boom_b
    shared = min(len(frames_a), len(frames_b))
    assert shared >= 5
    for idx in range(shared):
        la, va = frames_a[idx]
        lb, vb = frames_b[idx]
        assert la == lb
        assert _strip_pace(va[viewer]) == _strip_pace(vb[viewer]), (
            f"viewer {viewer!r} saw a fuse leak outside coarse pace at {la!r}")
    shared_ev = min(len(events_a), len(events_b))
    assert events_a[:shared_ev] == events_b[:shared_ev]


# --- differential 2: Ghost bets are private until round over ----------------

def test_ghost_bets_are_hidden_from_everyone_else_until_round_ends():
    def run_with_bet(pick_index: int):
        room = FuseRoom(seats(4), rng=random.Random(7), fuse_rng=FixedFuse(15.0), hearts=2)
        for sid in IDS[:4]:
            room.on_connect(sid)
        t = T0
        room.start(t)
        # Drop first holder down to 1 life so they become a Ghost on first boom.
        ghost = room.round.bombs[0].holder
        room.players[ghost].lives = 1
        for _ in range(155):
            t = round(t + STEP, 6)
            room.tick(t)
            if room.players[ghost].out_at is not None:
                break
        assert room.public(ghost, t)["me"]["status"] == GHOST
        alive = room.alive()
        assert len(alive) >= 2
        room.bet(ghost, alive[pick_index], t)
        mid = views(room, t)
        # Finish the round by disconnecting everyone except alive[0].
        for pid in alive[1:]:
            room.on_disconnect(pid)
        t = round(t + STEP, 6)
        room.tick(t)
        assert room.phase == "over"
        end = views(room, t)
        return ghost, mid, end

    ghost, mid_a, end_a = run_with_bet(0)
    _, mid_b, end_b = run_with_bet(1)

    for viewer in [None] + IDS[:4]:
        if viewer == ghost:
            assert mid_a[viewer]["me"]["bet"] != mid_b[viewer]["me"]["bet"]
        else:
            assert mid_a[viewer] == mid_b[viewer], f"viewer {viewer!r} saw another Ghost's bet early"

    # Control: once the round is over, everyone sees the bets!
    assert end_a[None]["result"]["bets"] != end_b[None]["result"]["bets"]


# --- checks by key & payload size -------------------------------------------

FUSE_KEYS = {
    "goes_off", "relight", "fuse", "fuse_length", "left", "remaining",
    "expires", "expires_at", "deadline", "arrived", "duration", "ttl", "boom_at",
}
DICTIONARY_KEYS = {
    "dictionary", "words", "wordlist", "solutions", "prompt_index",
    "tier", "tiers", "difficulty", "blocked", "counts",
}


def walk(value: Any, path: str = "") -> Iterator[tuple[str, str, Any]]:
    if isinstance(value, dict):
        for key, child in value.items():
            here = f"{path}.{key}"
            yield here, key, child
            yield from walk(child, here)
    elif isinstance(value, list):
        for i, child in enumerate(value):
            yield from walk(child, f"{path}[{i}]")


def test_no_fuse_or_dictionary_keys_in_any_phase_for_any_viewer():
    room = FuseRoom(seats(6), rng=random.Random(3), fuse_rng=FixedFuse(15.0), rounds=1, hearts=2)
    for sid in IDS[:6]:
        room.on_connect(sid)
    t = T0
    snapshots = [("lobby", views(room, t))]
    room.start(t)
    snapshots.append(("playing", views(room, t)))
    room.pause(t)
    snapshots.append(("paused", views(room, t)))
    room.resume(t)
    # Run until boom, then finish round -> over -> final.
    for _ in range(155):
        t = round(t + STEP, 6)
        room.tick(t)
        if any(b.state == BOOM for b in room.round.bombs):
            snapshots.append(("boom", views(room, t)))
            break
    for pid in room.alive()[1:]:
        room.on_disconnect(pid)
    t = round(t + STEP, 6)
    room.tick(t)
    assert room.phase == "over"
    snapshots.append(("over", views(room, t)))
    room.next_round(t)
    assert room.phase == "final"
    snapshots.append(("final", views(room, t)))

    for label, frame in snapshots:
        # Host never receives `me`
        assert "me" not in frame[None], f"host received me at {label}"
        for viewer, view in frame.items():
            raw = json.dumps(view)
            assert len(raw) < 20_000, f"suspiciously large snapshot ({len(raw)} bytes) at {label}"
            keys = {k for _, k, _ in walk(view)}
            leaked_fuse = keys & FUSE_KEYS
            assert not leaked_fuse, f"fuse keys {sorted(leaked_fuse)} leaked at {label} for {viewer!r}"
            leaked_dict = keys & DICTIONARY_KEYS
            assert not leaked_dict, f"dict keys {sorted(leaked_dict)} leaked at {label} for {viewer!r}"
            # Spark letters only ever under `.me.spark`, never on `players[*]`
            for path, key, val in walk(view):
                if key == "spark" and isinstance(val, dict):
                    assert path == ".me.spark", f"spark letters leaked at {path} ({label})"
