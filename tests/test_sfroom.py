"""SHORT FUSE's room (backend/sfroom.py): the state machine, on made-up time.

The room keeps no clock, so every test passes `now` itself and moves it ten
beats a second with `run`, as the server's clock task does. Fuses draw from
the room's own fuse stream, which these tests replace with a fixed length,
so "the bomb goes off at 20 s" is something a test can count on. Words come
from the real dictionary: `good(room, bomb)` is an answer nobody has played.
"""

from __future__ import annotations

import random

import pytest

from backend import config, sfroom, sfrules, sfwords
from backend.partyseats import Refused, Seat
from backend.sfroom import BOOM, GHOST, IN, LIT, WATCHING, FuseRoom, WordRefused

NAMES = [
    "Ama", "Ben", "Chi", "Dee", "Eli", "Fay", "Gus", "Hal", "Ida", "Jo",
    "Kit", "Lu", "Max", "Ned", "Oz", "Pip", "Quin", "Rae", "Sam", "Tom",
    "Uma", "Vic", "Wes", "Xia", "Yao", "Zed", "Ada", "Bex", "Cal", "Dot",
]
T0 = 1000.0
STEP = config.SF_TICK_SECONDS


class FixedFuse(random.Random):
    """Every fuse the same length, kept inside the stage's range."""

    def __init__(self, length: float = 20.0):
        super().__init__(0)
        self.length = length

    def uniform(self, a, b):
        return min(max(self.length, a), b)


@pytest.fixture(scope="module", autouse=True)
def words():
    sfwords.load()


class Clock:
    def __init__(self):
        self.t = T0

    def __call__(self):
        return self.t


def seats(n: int) -> list[Seat]:
    return [Seat(id=f"s{i}", user_id=f"u{i}", name=NAMES[i]) for i in range(n)]


def room_of(n: int, fuse: float = 20.0, seed: int = 7, start: bool = True, **kw) -> FuseRoom:
    room = FuseRoom(seats(n), rng=random.Random(seed), fuse_rng=FixedFuse(fuse), **kw)
    for seat in seats(n):
        room.on_connect(seat.id)
    room.clock = Clock()
    if start:
        room.start(T0)
    return room


def run(room: FuseRoom, until: float) -> None:
    """Tick ten times a second up to wall time T0 + `until`, as the server
    would, without accumulating binary-float drift in `+= 0.1`."""
    while room.clock.t + STEP <= T0 + until + 1e-9:
        room.clock.t = round(room.clock.t + STEP, 6)
        room.tick(room.clock.t)


def now(room: FuseRoom) -> float:
    return room.clock.t


def at(room: FuseRoom) -> float:
    """The round clock now."""
    return room.round.clock.elapsed(now(room))


def good(room: FuseRoom, bomb) -> str:
    return sfwords.example(bomb.prompt, room.round.used, random.Random(1))


def lit(room: FuseRoom) -> list:
    return [b for b in room.round.bombs if b.state == LIT]


def bomb(room: FuseRoom, i: int = 0):
    return room.round.bombs[i]


def holder_seat(room: FuseRoom, b) -> int:
    return room.round.ring.index(b.holder)


def last_hearts(room: FuseRoom, *ids: str) -> None:
    for pid in ids:
        room.players[pid].lives = 1


# --- the lobby --------------------------------------------------------------

def test_the_lobby_follows_the_seats_and_freezes_at_the_start():
    room = FuseRoom(seats(3))
    assert room.phase == "lobby" and list(room.players) == ["s0", "s1", "s2"]
    room.refresh(seats(2))
    assert list(room.players) == ["s0", "s1"]
    for s in seats(2):
        room.on_connect(s.id)
    room.start(T0)
    room.refresh(seats(5))
    assert list(room.players) == ["s0", "s1"]


def test_starting_needs_two_players_here():
    room = FuseRoom(seats(3))
    room.on_connect("s0")
    with pytest.raises(Refused, match="at least 2"):
        room.start(T0)
    room.on_connect("s1")
    room.start(T0)
    assert room.phase == "playing" and sorted(room.round.ring) == ["s0", "s1"]
    with pytest.raises(Refused):
        room.start(T0)


def test_rounds_and_hearts_are_lobby_settings_and_saved_values_are_bounded():
    room = FuseRoom(seats(2), rounds=99, hearts=7)
    assert room.rounds == config.SF_ROUNDS_DEFAULT and room.hearts == config.SF_LIVES
    room.set_rounds(5)
    room.set_hearts(3)
    assert (room.rounds, room.hearts) == (5, 3)
    for s in seats(2):
        room.on_connect(s.id)
    room.start(T0)
    assert all(room.players[p].lives == 3 for p in room.round.ring)
    with pytest.raises(Refused):
        room.set_rounds(2)
    with pytest.raises(Refused):
        room.set_hearts(2)


# --- the start --------------------------------------------------------------

@pytest.mark.parametrize("n", [2, 6, 7, 13, 19, 25, 30])
def test_the_start_lights_one_bomb_per_six_evenly_round_a_shuffled_ring(n):
    names = NAMES + [f"P{i}" for i in range(20)]
    room = FuseRoom([Seat(f"s{i}", f"u{i}", names[i]) for i in range(n)],
                    rng=random.Random(3), fuse_rng=FixedFuse())
    for i in range(n):
        room.on_connect(f"s{i}")
    room.start(T0)
    ring = room.round.ring
    assert sorted(ring) == sorted(f"s{i}" for i in range(n))
    bombs = room.round.bombs
    assert len(bombs) == sfrules.bomb_count(n)
    assert [b.seat for b in bombs] == sfrules.starting_seats(n, len(bombs))
    assert all(b.state == LIT and b.holder == ring[b.seat] for b in bombs)
    assert len({b.prompt for b in bombs}) == len(bombs)
    for pid in ring:
        player = room.players[pid]
        assert player.lives == config.SF_LIVES and player.in_round
        assert len(player.spark.letters) == config.SF_SPARK_SIZE and not player.spark.lit


def test_a_seat_whose_player_is_reconnecting_lights_on_the_next_one():
    room = room_of(6, start=False)
    room.start(T0)
    first = room.round.ring[0]
    ring = room.round.ring
    # Start again with the first seat's player away: same shuffle, same ring.
    room = room_of(6, start=False)
    room.on_drop(first)
    room.start(T0)
    assert room.round.ring == ring
    assert bomb(room).holder == ring[1]


# --- words ------------------------------------------------------------------

def test_a_good_word_passes_the_bomb_clockwise_with_new_letters():
    room = room_of(3)
    b = bomb(room)
    ama = b.holder
    seat, prompt, fuse, turn = b.seat, b.prompt, b.goes_off, b.turn
    run(room, 5.2)
    word = good(room, b)
    assert room.play(ama, word, now(room)) is True
    assert b.holder == room.round.ring[(seat + 1) % 3]
    assert b.prompt != prompt and b.turn == turn + 1
    assert b.goes_off == fuse                       # 5.2 + 4 is before 20: unchanged
    assert room.round.used == {word: ama}
    assert room.round.recent[0] == {"player": ama, "word": word.upper()}
    assert room.players[ama].defused == 1
    assert room.players[ama].spark.lit == set(word) & set(room.players[ama].spark.letters)


def test_passing_skips_ghosts_and_reconnecting_players():
    room = room_of(5)
    ring = room.round.ring
    b = bomb(room)
    room.players[ring[1]].out_at = 1                # a Ghost
    room.on_drop(ring[2])                           # reconnecting
    room.play(ring[0], good(room, b), now(room))
    assert b.holder == ring[3]


def test_with_nobody_else_free_the_bomb_stays_with_new_letters():
    room = room_of(2)
    b = bomb(room)
    other = next(p for p in room.round.ring if p != b.holder)
    room.on_drop(other)
    me, prompt = b.holder, b.prompt
    room.play(me, good(room, b), now(room))
    assert b.holder == me and b.prompt != prompt


@pytest.mark.parametrize("typed, reason", [
    ("car-boot", "Letters only"),
    ("", "Letters only"),
    (None, "Letters only"),
    ("x", "Needs {P} in it"),
    ("{p}", "Longer than the letters, please"),
    ("{p}qqzz", "Not in the dictionary"),
    ("a" * 31, "Not in the dictionary"),
])
def test_refusals_say_why_and_change_nothing(typed, reason):
    room = room_of(3)
    b = bomb(room)
    holder, prompt = b.holder, b.prompt
    if isinstance(typed, str):
        typed = typed.replace("{p}", prompt)
    with pytest.raises(WordRefused) as refused:
        room.play(holder, typed, now(room))
    assert str(refused.value) == reason.replace("{P}", prompt.upper())
    assert (b.holder, b.prompt, room.round.used) == (holder, prompt, {})


def test_a_word_played_already_names_who_played_it():
    room = room_of(3)
    b = bomb(room)
    first = b.holder
    word = good(room, b)
    prompt = b.prompt
    room.play(first, word, now(room))
    b.prompt = prompt                                # same letters for the next holder
    with pytest.raises(WordRefused, match=f"^{room.players[first].name} already played that$"):
        room.play(b.holder, word, now(room))
    # Round the ring and back to the first player: "You".
    room.play(b.holder, good(room, b), now(room))
    room.play(b.holder, good(room, b), now(room))
    assert b.holder == first
    b.prompt = prompt
    with pytest.raises(WordRefused, match="^You already played that$"):
        room.play(first, word, now(room))


def test_only_the_holder_may_play():
    room = room_of(3)
    idle = next(p for p in room.round.ring if p != bomb(room).holder)
    with pytest.raises(WordRefused, match="Wait for a bomb"):
        room.play(idle, "carbon", now(room))
    with pytest.raises(Refused):
        room.play("s_nobody", "carbon", now(room))


def test_tries_beyond_five_a_second_are_dropped_without_a_word():
    room = room_of(3)
    holder = bomb(room).holder
    for _ in range(config.SF_TRIES_PER_SECOND):
        with pytest.raises(WordRefused):
            room.play(holder, "zzzzzz", now(room))
    assert room.play(holder, "zzzzzz", now(room)) is False      # dropped, silently
    run(room, 0.2)                                              # one try back
    with pytest.raises(WordRefused):
        room.play(holder, "zzzzzz", now(room))
    assert room.play(holder, "zzzzzz", now(room)) is False


def test_a_word_at_the_moment_the_fuse_runs_out_is_too_late():
    room = room_of(2, fuse=20.0)
    b = bomb(room)
    run(room, 19.9)
    holder, word = b.holder, good(room, b)
    # The fuse has run out on the round clock, but no tick has seen it yet.
    with pytest.raises(WordRefused, match="Too late"):
        room.play(holder, word, T0 + 20.0)
    assert b.state == LIT and b.holder == holder
    room.clock.t = T0 + 20.0
    assert room.tick(now(room)) is True and b.state == BOOM


def test_finishing_the_spark_card_earns_a_heart_and_a_new_card():
    room = room_of(3)
    b = bomb(room)
    ama = room.players[b.holder]
    ama.lives = 1
    ama.spark = sfrules.Spark(letters=tuple("aelnorst"), lit=frozenset("aelost"))
    b.prompt = "arb"
    room.play(ama.id, "carbon", now(room))           # lights N and R: all eight
    assert ama.lives == 2 and ama.sparks == 1
    assert not ama.spark.lit and ama.spark.letters != tuple("aelnorst")


# --- fuses ------------------------------------------------------------------

def test_a_fuse_goes_off_on_its_holder_then_the_bomb_is_lit_again_further_on():
    room = room_of(3, fuse=20.0)
    b = bomb(room)
    chi, seat, prompt = b.holder, b.seat, b.prompt
    run(room, 19.9)
    assert b.state == LIT
    run(room, 20.0)
    assert b.state == BOOM and b.holder is None
    assert room.players[chi].lives == config.SF_LIVES - 1
    boom = b.boom
    assert boom["player"] == chi and boom["letters"] == prompt.upper() and not boom["out"]
    example = boom["example"].lower()
    assert sfwords.check(example, prompt, room.round.used) is None
    assert room.players[chi].last_boom == boom
    run(room, 21.9)
    assert b.state == BOOM
    run(room, 22.0)                                  # SF_BOOM_SECONDS later
    assert b.state == LIT and b.holder == room.round.ring[(seat + 1) % 3]
    assert b.goes_off == pytest.approx(22.0 + 20.0)  # a new fuse


def test_the_minimum_hold_pushes_a_short_fuse_back():
    room = room_of(3, fuse=20.0)
    b = bomb(room)
    run(room, 18.0)                                  # 2 s left on the fuse
    room.play(b.holder, good(room, b), now(room))
    assert b.goes_off == pytest.approx(at(room) + config.SF_MIN_HOLD_SECONDS)
    run(room, 18.0 + config.SF_MIN_HOLD_SECONDS - 0.1)
    assert b.state == LIT
    run(room, 18.0 + config.SF_MIN_HOLD_SECONDS + 0.1)
    assert b.state == BOOM


def test_new_letters_give_the_same_holder_a_fresh_minimum_hold():
    room = room_of(3, fuse=20.0)
    b = bomb(room)
    holder, prompt = b.holder, b.prompt
    run(room, 19.0)
    room.new_letters(b.id, now(room))
    assert b.holder == holder and b.prompt != prompt
    assert b.goes_off == pytest.approx(19.0 + config.SF_MIN_HOLD_SECONDS)
    assert b.arrived == pytest.approx(19.0)          # QUICKEST counts from here
    with pytest.raises(Refused):
        room.new_letters(99, now(room))
    with pytest.raises(Refused):
        room.new_letters(True, now(room))
    run(room, 23.0)
    assert b.state == BOOM
    with pytest.raises(Refused):
        room.new_letters(b.id, now(room))            # not lit


def test_new_letters_cannot_rescue_a_fuse_that_has_run_out():
    room = room_of(2, fuse=20.0)
    run(room, 19.9)
    with pytest.raises(Refused, match="Too late"):
        room.new_letters(bomb(room).id, T0 + 20.05)


def test_the_stage_follows_the_round_clock_and_the_letters_follow_the_stage():
    room = room_of(2, fuse=25.0)
    b = bomb(room)
    assert sfwords.tier_of(b.prompt) == "easy"
    seen = []
    while at(room) < 200:
        run(room, now(room) - T0 + 1.0)
        if b.state == LIT and (not seen or seen[-1][1] != b.prompt):
            seen.append((sfrules.stage_at(b.arrived).index, b.prompt))
        if room.phase != "playing":
            break
        # Keep everyone alive: hearts never run out in this test.
        for pid in room.round.ring:
            room.players[pid].lives = 2
    stages = {i for i, _ in seen}
    assert {0, 1, 2} <= stages
    for index, prompt in seen:
        assert sfwords.tier_of(prompt) in sfrules.stages()[index].mix


# --- the bomb count ---------------------------------------------------------

def test_a_bomb_that_takes_the_seventh_last_player_out_is_not_lit_again():
    room = room_of(7, fuse=20.0)
    assert len(room.round.bombs) == 2
    first = bomb(room, 0)
    last_hearts(room, first.holder)
    room.round.bombs[1].goes_off = 1000.0            # the other bomb burns on
    run(room, 20.0)
    assert first.state == BOOM and first.last and len(room.alive()) == 6
    run(room, 22.0)
    assert room.round.bombs == [bomb(room, 0)] and bomb(room).id == 2


def test_same_tick_eliminations_share_a_place_and_its_points():
    room = room_of(7, fuse=20.0)
    a, b = room.round.bombs
    last_hearts(room, a.holder, b.holder)
    out = [a.holder, b.holder]
    run(room, 20.0)
    assert room.players[out[0]].out_at == room.players[out[1]].out_at
    assert a.last and not b.last                     # five left: one bomb is enough
    run(room, 22.0)
    assert [x.id for x in room.round.bombs] == [b.id] and b.state == LIT
    # Play on to the end: the two share the first place out, worth 0 each.
    finish(room)
    scores = {s["player"]: s for s in room.round.result["scores"]}
    assert scores[out[0]]["points"] == scores[out[1]]["points"] == 0


def test_no_player_ever_holds_two_bombs_and_no_letters_repeat():
    room = room_of(10, fuse=12.0, seed=11)
    bot = random.Random(4)
    while room.phase == "playing":
        run(room, now(room) - T0 + STEP)
        holders = [b.holder for b in lit(room)]
        assert len(holders) == len(set(holders))
        prompts = [b.prompt for b in lit(room)]
        assert len(prompts) == len(set(prompts))
        assert len(room.round.bombs) <= max(sfrules.bomb_count(10), 1)
        for b in lit(room):
            if bot.random() < 0.03:
                room.play(b.holder, good(room, b), now(room))
    assert room.phase == "over"


def finish(room: FuseRoom, limit: float = 2000.0) -> None:
    """Let fuses run until the round is over."""
    while room.phase == "playing" and now(room) - T0 < limit:
        run(room, now(room) - T0 + 1.0)
    assert room.phase == "over"


# --- pause ------------------------------------------------------------------

def test_pause_freezes_every_fuse_and_the_stage_and_resume_restores_them_exactly():
    room = room_of(13, fuse=20.0)
    run(room, 7.3)
    room.play(bomb(room).holder, good(room, bomb(room)), now(room))
    left = {b.id: b.goes_off - at(room) for b in room.round.bombs}
    elapsed = at(room)
    room.pause(now(room))
    assert room.phase == "paused" and room.round.paused == {"host"}
    run(room, 7.3 + 3600)                            # an hour of nothing
    assert all(b.state == LIT for b in room.round.bombs)
    assert at(room) == elapsed
    with pytest.raises(WordRefused, match="Paused"):
        room.play(bomb(room).holder, "carbon", now(room))
    assert room.typing(bomb(room).holder, "car", now(room)) is None
    room.resume(now(room))
    assert room.phase == "playing"
    assert {b.id: b.goes_off - at(room) for b in room.round.bombs} == left
    with pytest.raises(Refused):
        room.resume(now(room))


def test_pause_and_resume_are_for_a_round_in_play():
    room = room_of(2, start=False)
    with pytest.raises(Refused):
        room.pause(T0)
    room.start(T0)
    room.pause(T0)
    with pytest.raises(Refused, match="already"):
        room.pause(T0)


def test_a_gap_in_the_ticks_counts_as_a_pause():
    """Reset then Undo, or a stalled server: no fuse burns while nobody
    could play."""
    room = room_of(2, fuse=20.0)
    run(room, 5.0)
    room.clock.t += 60                               # a minute unticked
    room.tick(now(room))
    assert at(room) == pytest.approx(5.0, abs=STEP)
    assert bomb(room).state == LIT


# --- leaving ----------------------------------------------------------------

def test_a_holder_who_drops_keeps_burning():
    room = room_of(3, fuse=20.0)
    b = bomb(room)
    holder = b.holder
    room.on_drop(holder)
    run(room, 20.0)
    assert b.state == BOOM and b.boom["player"] == holder


def test_a_player_gone_past_the_grace_period_is_out_and_their_bomb_moves_on():
    room = room_of(4, fuse=20.0)
    b = bomb(room)
    gone, seat = b.holder, b.seat
    run(room, 3.0)
    room.on_drop(gone)
    room.on_disconnect(gone)                         # the server's grace ran out
    assert room.players[gone].out_at is not None and room.players[gone].lives == 0
    room.tick(now(room))
    assert b.state == LIT and b.holder == room.round.ring[(seat + 1) % 4]
    assert room.players[gone].connected is False
    room.on_connect(gone)                            # back: still out this round
    assert gone not in room.alive()
    assert room.public(gone, now(room))["me"]["status"] == GHOST


def test_everyone_left_reconnecting_pauses_the_round_until_one_is_back():
    room = room_of(2, fuse=20.0)
    run(room, 5.0)
    for pid in room.round.ring:
        room.on_drop(pid)
    run(room, 5.1)
    assert room.phase == "paused" and room.round.paused == {"away"}
    assert room.public(None, now(room))["paused"] == "away"
    run(room, 25.0)
    assert bomb(room).state == LIT
    room.on_connect(room.round.ring[0])
    run(room, 25.1)
    assert room.phase == "playing"
    assert at(room) == pytest.approx(5.1, abs=STEP)


def test_the_host_pause_outlasts_everyone_coming_back():
    room = room_of(2)
    room.pause(now(room))
    for pid in room.round.ring:
        room.on_drop(pid)
    run(room, 1.0)
    assert room.round.paused == {"host", "away"}
    for pid in room.round.ring:
        room.on_connect(pid)
    run(room, 2.0)
    assert room.phase == "paused" and room.round.paused == {"host"}
    room.resume(now(room))
    assert room.phase == "playing"


def test_the_last_one_left_after_a_leaver_wins():
    room = room_of(2)
    leaver = bomb(room).holder
    room.on_disconnect(leaver)
    room.tick(now(room))
    assert room.phase == "over"
    assert room.round.result["winners"] == [p for p in room.round.ring if p != leaver]


# --- a whole round, points and bets ------------------------------------------

def test_a_full_round_to_a_winner():
    room = room_of(2, fuse=20.0)
    ring = room.round.ring
    first = bomb(room).holder
    other = next(p for p in ring if p != first)
    run(room, 20.0)                                  # first loses a heart
    run(room, 42.0)                                  # relit for the other at 22, off at 42
    assert room.players[first].lives == room.players[other].lives == 1
    run(room, 64.0)                                  # back to the first: out
    assert room.phase == "over"
    result = room.round.result
    assert result["winners"] == [other]
    assert {s["player"]: s["points"] for s in result["scores"]} == {other: 1, first: 0}
    assert result["booms"][0]["player"] == first and result["booms"][0]["out"]
    assert room.players[other].total == 1 and room.history == [{"round": 1, "winners": [other]}]
    view = room.public(None, now(room))
    assert view["phase"] == "over" and view["bombs"] == [] and view["result"] == result
    assert room.tick(now(room) + 1) is False


def test_ghost_bets_are_private_until_the_round_ends_and_pay_the_survivor():
    room = room_of(3, fuse=20.0)
    ring = room.round.ring
    ghost = bomb(room).holder
    last_hearts(room, ghost)
    run(room, 20.0)
    assert room.public(ghost, now(room))["me"]["status"] == GHOST
    assert room.public(ghost, now(room))["me"]["can_bet"] is True
    alive = room.alive()
    pick, loser = alive[0], alive[1]
    with pytest.raises(Refused, match="Only Ghosts"):
        room.bet(pick, loser, now(room))
    with pytest.raises(Refused, match="still in"):
        room.bet(ghost, ghost, now(room))
    with pytest.raises(Refused):
        room.bet(ghost, ["not", "an", "id"], now(room))
    room.bet(ghost, pick, now(room))
    with pytest.raises(Refused, match="locked in"):
        room.bet(ghost, loser, now(room))
    assert room.public(ghost, now(room))["me"]["bet"] == pick
    for viewer in (None, pick, loser):
        view = room.public(viewer, now(room))
        assert "bets" not in str(view) and view.get("me", {}).get("bet") is None
    room.on_disconnect(loser)
    run(room, now(room) - T0 + 0.1)
    assert room.phase == "over"
    result = room.round.result
    assert result["bets"] == [{"ghost": ghost, "pick": pick, "won": True}]
    scores = {s["player"]: s for s in result["scores"]}
    assert scores[ghost]["points"] == config.SF_GHOST_BET_POINTS
    assert scores[ghost]["bet_on"] == pick and scores[pick]["points"] == 2
    assert ring and room.players[ghost].total == config.SF_GHOST_BET_POINTS


def test_badges_at_the_end_of_a_round():
    room = room_of(3, fuse=20.0)
    b = bomb(room)
    run(room, 1.0)
    room.play(b.holder, good(room, b), now(room))
    run(room, 4.0)
    room.play(b.holder, good(room, b), now(room))
    for pid in room.round.ring[1:]:
        room.on_disconnect(pid)
    room.tick(now(room))
    names = [x["name"] for x in room.round.result["badges"]]
    assert names == ["LONGEST WORD", "QUICKEST", "MOST DEFUSED"]
    quickest = room.round.result["badges"][1]
    assert quickest["detail"].endswith(" s")


def test_next_round_reshuffles_the_ring_with_full_hearts_and_the_last_ends_the_night():
    room = room_of(6, fuse=20.0, rounds=2)
    first_ring = list(room.round.ring)
    finish(room)
    totals = {p.id: p.total for p in room.players.values()}
    room.next_round(now(room))
    assert room.phase == "playing" and room.round_no == 2
    assert sorted(room.round.ring) == sorted(first_ring) and room.round.ring != first_ring
    assert all(room.players[p].lives == config.SF_LIVES for p in room.round.ring)
    assert {p.id: p.total for p in room.players.values()} == totals
    with pytest.raises(Refused):
        room.next_round(now(room))
    finish(room)
    room.next_round(now(room))
    assert room.phase == "final"
    view = room.public(None, now(room))
    top = max(p.total for p in room.players.values())
    assert view["winners"] == sorted(p.id for p in room.players.values() if p.total == top)
    assert [s["total"] for s in view["standings"]] == sorted(
        (p.total for p in room.players.values()), reverse=True)
    assert len(view["past"]) == 2


def test_a_player_gone_between_rounds_sits_the_next_one_out_and_watches():
    room = room_of(3, fuse=20.0)
    finish(room)
    away = room.round.ring[0]
    room.on_disconnect(away)
    room.next_round(now(room))
    assert away not in room.round.ring and len(room.round.ring) == 2
    room.on_connect(away)
    me = room.public(away, now(room))["me"]
    assert me["status"] == WATCHING and me["can_bet"] is False
    with pytest.raises(Refused, match="sitting this round out"):
        room.bet(away, room.round.ring[0], now(room))


def test_the_next_round_needs_two_players_here():
    room = room_of(2, fuse=20.0)
    finish(room)
    room.on_disconnect(room.round.ring[0])
    with pytest.raises(Refused, match="at least 2"):
        room.next_round(now(room))


# --- live typing --------------------------------------------------------------

def test_typing_is_passed_on_only_for_a_holder_capped_and_rate_limited():
    room = room_of(3)
    b = bomb(room)
    idle = next(p for p in room.round.ring if p != b.holder)
    assert room.typing(idle, "carb", now(room)) is None
    event = room.typing(b.holder, "Garb ge\n" + "x" * 40, now(room))
    assert event == {"type": "typing", "bomb": b.id, "turn": b.turn, "player": b.holder,
                     "text": ("Garbge" + "x" * 40)[:config.SF_WORD_MAX]}
    assert room.typing(b.holder, 42, now(room)) is None
    sent = sum(room.typing(b.holder, "g", now(room)) is not None for _ in range(30))
    assert sent == config.SF_TYPING_HZ - 1           # one went above
    run(room, 0.5)
    assert room.typing(b.holder, "g", now(room)) is not None


# --- what each viewer sees ----------------------------------------------------

def test_snapshot_shapes_per_phase_and_viewer():
    room = room_of(3, start=False)
    lobby = room.public(None, T0)
    assert set(lobby) == {"phase", "round", "rounds", "hearts", "players", "here", "past",
                          "limits", "min_players", "can_start"}
    assert room.public("s0", T0)["me"] == {"status": None}
    room.start(T0)
    host = room.public(None, T0)
    assert set(host) == {"phase", "round", "rounds", "hearts", "players", "here", "past",
                         "limits", "ring", "bombs", "clock", "stage", "paused", "alive", "seated",
                         "final_two", "recent"}
    assert set(host["players"][0]) == {"id", "name", "connected", "reconnecting", "total",
                                       "in_round", "lives", "out", "spark", "defused", "holding"}
    assert set(host["bombs"][0]) == {"id", "seat", "state", "holder", "letters", "turn",
                                     "pace", "last", "boom"}
    holder = bomb(room).holder
    me = room.public(holder, T0)["me"]
    assert me["status"] == IN and me["holding"] == 1 and me["nearest"] is None
    assert me["letters"] == bomb(room).prompt.upper()
    assert len(me["spark"]["letters"]) == config.SF_SPARK_SIZE
    assert "me" not in host and room.public("s_stranger", T0).get("me") is None


def test_nearest_bomb_counts_the_passes_to_you():
    room = room_of(6)
    ring = room.round.ring
    b = bomb(room)
    assert b.seat == 0
    nearest = [room.public(p, now(room))["me"]["nearest"] for p in ring]
    assert nearest == [None, 1, 2, 3, 4, 5]
    room.players[ring[1]].out_at = 1
    room.on_drop(ring[2])
    assert room.public(ring[3], now(room))["me"]["nearest"] == 1


def test_the_final_two_is_called():
    room = room_of(3)
    assert room.public(None, now(room))["final_two"] is False
    room.on_disconnect(room.round.ring[2])
    room.tick(now(room))
    assert room.public(None, now(room))["final_two"] is True


def test_bomb_pace_steps_up_before_boom_and_freezes_while_paused():
    room = room_of(3, fuse=15.0)
    t = now(room)
    assert room.public(None, t)["bombs"][0]["pace"] == 0
    seen = [0]
    for _ in range(155):
        t = round(t + config.SF_TICK_SECONDS, 6)
        changed = room.tick(t)
        b = room.public(None, t)["bombs"][0]
        if b["state"] == BOOM:
            assert b["pace"] == 0
            break
        if b["pace"] != seen[-1]:
            assert changed, "pace transitions must signal a broadcast"
            seen.append(b["pace"])
    assert seen == [0, 1, 2, 3]


def test_the_round_clock_and_stage_are_public_in_whole_seconds():
    room = room_of(2, fuse=30.0)
    for pid in room.round.ring:
        room.players[pid].lives = 3
    run(room, 95.37)
    view = room.public(None, now(room))
    assert view["clock"] == {"seconds": int(at(room)), "running": True}
    assert view["stage"] == {"index": 1, "name": "Burning", "next": "SHORT FUSE",
                             "next_at": 180}


def test_tick_says_when_something_changed():
    room = room_of(2, fuse=20.0)
    room.clock.t += STEP
    assert room.tick(now(room)) is False
    room.play(bomb(room).holder, good(room, bomb(room)), now(room))
    room.on_disconnect("s_nobody")
    room.clock.t += STEP
    assert room.tick(now(room)) is False             # the word broadcast already
    room.on_disconnect(room.round.ring[0])
    assert room.tick(now(room)) is True
    assert sfroom.PHASES == ("lobby", "playing", "paused", "over", "final")
