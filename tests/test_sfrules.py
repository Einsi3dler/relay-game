"""SHORT FUSE's rules (backend/sfrules.py, docs/SHORT_FUSE.md §4, §6, §8-10,
§15, §17).

Time is always made up: every function takes the moment as an argument, so a
round is played here in round seconds with no clock and no sleeping.
"""

import random

import pytest

from backend import config, sfrules
from backend.sfrules import (
    Bucket, Play, RoundClock, Spark, Stage, bomb_count, next_free_seat,
    on_arrival, pass_seat,
)

RING = ["Ama", "Ben", "Chi", "Dee", "Eli", "Fay"]


class FixedFuse(random.Random):
    """An rng whose fuse draws are a fixed length, as in the worked
    examples, where the server "draws a fuse of 17.0 s"."""

    def __init__(self, length):
        super().__init__(0)
        self.length = length

    def uniform(self, a, b):
        assert a <= self.length <= b
        return self.length


@pytest.fixture(scope="session")
def weights():
    """The real letter weights, built once (they read the dictionary)."""
    from backend import sfwords
    return sfwords.letter_weights()


# --- §15 Example B: the fuse -------------------------------------------------

def test_example_b_the_fuse():
    clock = RoundClock.start(now=1000.0)           # the room's own clock
    t = clock.elapsed(1000.0)
    assert t == 0.0
    stage = sfrules.stage_at(t)
    assert stage.name == "Slow burn"

    goes_off = sfrules.light(t, stage, FixedFuse(17.0))
    assert goes_off == 17.0
    holder = 0                                     # lit on Ama

    # Ama plays CARBON at 0:05.2: the bomb goes to Ben, fuse unchanged.
    assert not sfrules.gone_off(goes_off, 5.2)
    holder = pass_seat(RING, holder, holding={"Ama"})
    assert RING[holder] == "Ben"
    goes_off = on_arrival(goes_off, 5.2)
    assert goes_off == 17.0

    # Ben plays HOUSE at 0:11.0: to Chi. 11 + 4 = 15 is before 17, no change.
    holder = pass_seat(RING, holder, holding={"Ben"})
    assert RING[holder] == "Chi"
    goes_off = on_arrival(goes_off, 11.0)
    assert goes_off == 17.0

    # Chi's tries fail; the fuse runs out at 0:17.0 and Chi loses a heart.
    assert not sfrules.gone_off(goes_off, 16.99)
    assert sfrules.gone_off(goes_off, 17.0)
    assert sfrules.lose_heart(2) == 1

    # Lit again at 0:19.0 for Dee, the next free player after Chi.
    assert sfrules.relight_at(17.0) == 19.0
    assert sfrules.should_relight(alive=6, other_bombs=0)
    seat = next_free_seat(RING, holder)
    assert RING[seat] == "Dee"


def test_example_b_the_minimum_hold():
    """A bomb whose fuse runs out at 0:22.0 reaches Eli at 0:19.5: pushed to
    0:23.5, four seconds after it arrived."""
    assert on_arrival(22.0, 19.5) == 23.5
    assert config.SF_MIN_HOLD_SECONDS == 4


def test_fuse_pace_steps_up_only_inside_final_warning_thresholds():
    t1, t2, t3 = config.SF_PACE_THRESHOLDS
    assert sfrules.fuse_pace(20.0, 20.0 - t1 - 0.1) == 0
    assert sfrules.fuse_pace(20.0, 20.0 - t1) == 1
    assert sfrules.fuse_pace(20.0, 20.0 - t2) == 2
    assert sfrules.fuse_pace(20.0, 20.0 - t3) == 3
    assert sfrules.fuse_pace(20.0, 20.0) == 3


# --- §15 Example C: a round's points ---------------------------------------

def test_example_c_points():
    out_at = {"Fay": 10.0, "Eli": 20.0, "Dee": 30.0, "Chi": 30.0,
              "Ben": 40.0, "Ama": None}
    bets = {"Fay": "Ama", "Eli": "Ben"}
    scores = sfrules.round_points(out_at, bets)
    assert {p: s.total for p, s in scores.items()} == {
        "Fay": 3, "Eli": 1, "Dee": 2, "Chi": 2, "Ben": 4, "Ama": 5,
    }
    assert scores["Fay"].before == 0 and scores["Fay"].bet_points == 3
    assert scores["Eli"].bet_on == "Ben" and scores["Eli"].bet_points == 0
    assert sfrules.round_winners(out_at) == ["Ama"]


def test_twenty_players_pay_nineteen_to_the_survivor():
    out_at = {f"p{i}": float(i) for i in range(19)} | {"last": None}
    scores = sfrules.round_points(out_at)
    assert scores["last"].total == 19
    assert scores["p0"].total == 0


def test_a_shared_win_shares_the_place_and_pays_bets_on_either():
    out_at = {"Ama": 5.0, "Ben": 9.0, "Chi": 9.0}
    assert sfrules.round_winners(out_at) == ["Ben", "Chi"]
    scores = sfrules.round_points(out_at, bets={"Ama": "Chi"})
    assert scores["Ben"].total == 1 and scores["Chi"].total == 1
    assert scores["Ama"].total == 0 + config.SF_GHOST_BET_POINTS


def test_night_winners_can_be_joint():
    assert sfrules.night_winners({"Ama": 12, "Ben": 12, "Chi": 3}) == ["Ama", "Ben"]
    assert sfrules.night_winners({}) == []


# --- §15 Example D: the Spark card ------------------------------------------

def test_example_d_the_spark_card(weights):
    card = Spark(letters=tuple("aelnorst"))
    card = sfrules.light_spark(card, "CARBON")
    assert card.lit == set("anor")
    assert card.progress == (4, 8) and not card.complete

    played = sfrules.play_spark(card, "steel", lives=1, rng=random.Random(4),
                                weights=weights)
    assert played.completed
    assert played.lives == 2
    assert played.card.lit == frozenset()
    assert len(played.card.letters) == config.SF_SPARK_SIZE


def test_a_finished_card_at_full_hearts_still_deals_a_new_card(weights):
    card = Spark(letters=tuple("aelnorst"), lit=frozenset("aelnors"))
    played = sfrules.play_spark(card, "tea", lives=config.SF_LIVES_MAX,
                                rng=random.Random(0), weights=weights)
    assert played.completed and played.lives == config.SF_LIVES_MAX
    assert played.card.progress == (0, config.SF_SPARK_SIZE)


def test_a_word_that_does_not_finish_the_card_keeps_it():
    card = Spark(letters=tuple("aelnorst"))
    played = sfrules.play_spark(card, "zzz", lives=2, rng=random.Random(0),
                                weights={})
    assert not played.completed and played.card == card and played.lives == 2


def test_spark_cards_are_distinct_weighted_letters_without_jqxz(weights):
    rng = random.Random(8)
    seen = {}
    for _ in range(1500):
        card = sfrules.deal_spark(rng, weights)
        assert len(card.letters) == config.SF_SPARK_SIZE
        assert len(set(card.letters)) == config.SF_SPARK_SIZE
        assert list(card.letters) == sorted(card.letters)
        assert not set(card.letters) & set(config.SF_SPARK_EXCLUDE)
        assert card.lit == frozenset()
        for letter in card.letters:
            seen[letter] = seen.get(letter, 0) + 1
    # Common letters turn up more than rare ones.
    assert seen["e"] > seen["m"] > seen.get("v", 0) > seen.get("k", 0)


def test_spark_dealing_follows_the_weights_given():
    only = {c: 1 for c in "abcdefgh"} | {"j": 10**6, "q": 10**6, "y": 0}
    card = sfrules.deal_spark(random.Random(1), only)
    assert card.letters == tuple("abcdefgh")
    with pytest.raises(ValueError):
        sfrules.deal_spark(random.Random(1), {"a": 1, "b": 1})


# --- §4 bombs and the ring ---------------------------------------------------

@pytest.mark.parametrize("alive, bombs", [
    (30, 5), (25, 5), (24, 4), (19, 4), (18, 3), (13, 3),
    (12, 2), (7, 2), (6, 1), (2, 1), (1, 1), (0, 0),
])
def test_bomb_count_follows_the_table(alive, bombs):
    assert bomb_count(alive) == bombs


def test_a_bomb_that_drops_the_count_is_not_relit():
    # 7 alive, 2 bombs. A boom takes the seventh-last player out: 6 alive, 1 bomb.
    assert not sfrules.should_relight(alive=6, other_bombs=1)
    # The same boom without an elimination: still 2 bombs for 7.
    assert sfrules.should_relight(alive=7, other_bombs=1)


def test_starting_bombs_are_evenly_spaced():
    assert sfrules.starting_seats(20, 4) == [0, 5, 10, 15]
    assert sfrules.starting_seats(7, 2) == [0, 3]
    assert sfrules.starting_seats(2, 1) == [0]
    assert sfrules.starting_seats(30, bomb_count(30)) == [0, 6, 12, 18, 24]
    assert sfrules.starting_seats(3, 5) == [0, 1, 2]


def test_passing_skips_ghosts_holders_and_reconnecting_players():
    seat = pass_seat(RING, 0, out={"Ben"}, holding={"Ama", "Chi"},
                     reconnecting={"Dee"})
    assert RING[seat] == "Eli"


def test_passing_wraps_round_the_ring():
    assert RING[pass_seat(RING, 5, holding={"Fay"})] == "Ama"
    assert RING[pass_seat(RING, 4, out={"Fay", "Ama"})] == "Ben"


def test_with_nobody_else_free_the_bomb_stays():
    others = set(RING) - {"Ama"}
    assert pass_seat(RING, 0, out=others) == 0
    assert pass_seat(RING, 0, holding=others) == 0


def test_two_players_left_pass_it_back_and_forth():
    out = {"Chi", "Dee", "Eli", "Fay"}
    assert sfrules.is_final(len(RING) - len(out))
    seat = 0
    path = []
    for _ in range(4):
        seat = pass_seat(RING, seat, out=out, holding={RING[seat]})
        path.append(RING[seat])
    assert path == ["Ben", "Ama", "Ben", "Ama"]


def test_a_relit_bomb_returns_to_its_seat_only_when_nobody_else_is_free():
    # Chi survived the boom; everyone else is busy, so it is relit on Chi.
    busy = set(RING) - {"Chi"}
    assert next_free_seat(RING, 2, holding=busy) == 2
    # Nobody free at all: the room waits.
    assert next_free_seat(RING, 2, out={"Chi"}, holding=busy) is None


def test_nobody_ever_holds_two_bombs():
    """Pass bombs round a 20-seat ring at random, with players dropping out
    and reconnecting, and check every bomb always has its own holder."""
    rng = random.Random(42)
    ring = [f"p{i}" for i in range(20)]
    bombs = sfrules.starting_seats(len(ring), bomb_count(len(ring)))
    out, away = set(), set()
    for _ in range(3000):
        holders = [ring[s] for s in bombs]
        assert len(set(holders)) == len(holders)
        assert not set(holders) & out
        i = rng.randrange(len(bombs))
        bombs[i] = pass_seat(ring, bombs[i], out=out, holding=set(holders),
                             reconnecting=away)
        holders = [ring[s] for s in bombs]
        free = [p for p in ring if p not in out and p not in holders]
        if rng.random() < 0.01 and len(ring) - len(out) > 4 and free:
            out.add(rng.choice(free))
            bombs = bombs[:bomb_count(len(ring) - len(out))]
        if rng.random() < 0.05:
            away ^= {rng.choice(ring)}


# --- §6.2 stages -------------------------------------------------------------

@pytest.mark.parametrize("elapsed, name", [
    (0.0, "Slow burn"), (89.99, "Slow burn"), (90.0, "Burning"),
    (179.9, "Burning"), (180.0, "SHORT FUSE"), (900.0, "SHORT FUSE"),
])
def test_the_stage_follows_the_round_clock(elapsed, name):
    assert sfrules.stage_at(elapsed).name == name


def test_stages_carry_their_mix_and_range():
    for stage, (starts, (low, high), mix) in zip(sfrules.stages(), config.SF_STAGES):
        assert stage.starts == starts and stage.fuse == (low, high)
        assert stage.mix == mix


def test_fuses_are_drawn_from_the_stage_range():
    rng = random.Random(3)
    for stage in sfrules.stages():
        low, high = stage.fuse
        draws = [sfrules.draw_fuse(stage, rng) for _ in range(500)]
        assert all(low <= d <= high for d in draws)
        assert max(draws) - min(draws) > (high - low) / 2      # spread, not fixed
        lit = sfrules.light(100.0, stage, rng)
        assert 100.0 + low <= lit <= 100.0 + high


def test_lighting_keeps_the_minimum_hold_even_for_a_short_range():
    quick = Stage(index=9, name="test", starts=0, fuse=(1.0, 2.0), mix={})
    assert sfrules.light(10.0, quick, random.Random(0)) == 10.0 + config.SF_MIN_HOLD_SECONDS


# --- §6.4 pause and resume ----------------------------------------------------

def test_pause_freezes_the_round_and_resume_restores_it_exactly():
    clock = RoundClock.start(now=100.0)
    goes_off = 40.0
    assert clock.elapsed(130.25) == 30.25
    remaining = goes_off - clock.elapsed(130.25)

    clock = clock.pause(130.25)
    assert not clock.running
    assert clock.elapsed(5000.0) == 30.25            # frozen, however long
    assert sfrules.stage_at(clock.elapsed(5000.0)).name == "Slow burn"
    assert not sfrules.gone_off(goes_off, clock.elapsed(5000.0))

    clock = clock.resume(6000.0)
    assert goes_off - clock.elapsed(6000.0) == remaining
    assert clock.elapsed(6001.5) == 31.75


def test_awkward_times_are_kept_to_the_bit():
    """Floating-point times that do not add up neatly still give back the very
    number banked at Pause."""
    clock = RoundClock.start(now=1000.1)
    at_pause = clock.elapsed(1000.4)
    clock = clock.pause(1000.4).resume(123456.789)
    assert clock.elapsed(123456.789) == at_pause
    clock = clock.pause(123457.1).resume(0.3)
    assert clock.elapsed(0.3) == clock.banked


def test_pause_and_resume_are_idempotent_and_the_clock_never_runs_back():
    clock = RoundClock.start(now=10.0)
    assert clock.resume(12.0) is clock
    paused = clock.pause(15.0)
    assert paused.pause(20.0) is paused
    assert clock.elapsed(5.0) == 0.0                  # a clock that stepped back


# --- §8 hearts ---------------------------------------------------------------

def test_hearts_and_elimination():
    assert sfrules.lose_heart(2) == 1
    assert sfrules.lose_heart(1) == 0 and sfrules.is_out(0)
    assert sfrules.lose_heart(0) == 0
    assert not sfrules.is_out(1)
    assert sfrules.gain_heart(1) == 2
    assert sfrules.gain_heart(config.SF_LIVES_MAX) == config.SF_LIVES_MAX


# --- §9 Ghost bets -----------------------------------------------------------

def test_ghost_bets():
    alive = {"Ama", "Ben"}
    assert sfrules.bet_problem("Fay", "Ama", alive, {}) is None
    assert sfrules.bet_problem("Ama", "Ben", alive, {}) == "Only Ghosts can bet."
    assert sfrules.bet_problem("Fay", "Ben", alive, {"Fay": "Ama"}) == "Your bet is locked in."
    assert sfrules.bet_problem("Fay", "Eli", alive, {}) == "Pick a player who is still in."


# --- §10 badges --------------------------------------------------------------

def test_badges():
    plays = [
        Play("Ama", "carbon", 3.1),
        Play("Ben", "house", 1.2),
        Play("Chi", "playground", 6.0),
        Play("Ama", "steel", 2.0),
        Play("Ben", "outplayed", 1.2),       # ties Ben's own quickest, later
        Play("Dee", "earthbound", 4.0),      # ties the longest, later
        Play("Ben", "pout", 5.0),
        Play("Ama", "arbs", 2.5),            # Ama reaches 3 after Ben
    ]
    got = {b.name: b for b in sfrules.badges(plays)}
    assert got[sfrules.LONGEST_WORD].player == "Chi"
    assert got[sfrules.LONGEST_WORD].word == "playground"
    assert got[sfrules.LONGEST_WORD].value == 10
    assert got[sfrules.QUICKEST].player == "Ben"
    assert got[sfrules.QUICKEST].word == "house"
    assert got[sfrules.MOST_DEFUSED].player == "Ben"
    assert got[sfrules.MOST_DEFUSED].value == 3
    assert sfrules.badges([]) == []


# --- §5.1 rate limiting --------------------------------------------------------

def test_a_burst_of_five_then_dropped():
    bucket = Bucket()
    allowed = []
    for _ in range(8):
        ok, bucket = sfrules.take(bucket, now=50.0)
        allowed.append(ok)
    assert allowed == [True] * config.SF_TRIES_PER_SECOND + [False] * 3


def test_the_bucket_refills_at_the_rate_and_no_further():
    bucket = Bucket()
    for _ in range(5):
        _, bucket = sfrules.take(bucket, now=0.0)
    ok, bucket = sfrules.take(bucket, now=0.1)
    assert not ok
    ok, bucket = sfrules.take(bucket, now=0.2)
    assert ok
    # A long quiet spell refills to the burst, not beyond.
    allowed = 0
    for _ in range(10):
        ok, bucket = sfrules.take(bucket, now=100.0)
        allowed += ok
    assert allowed == config.SF_TRIES_PER_SECOND


def test_a_script_settles_at_the_rate():
    bucket = Bucket()
    allowed = 0
    for i in range(1000):                    # 100 tries a second for 10 seconds
        ok, bucket = sfrules.take(bucket, now=i / 100)
        allowed += ok
    assert allowed <= config.SF_TRIES_PER_SECOND * 10 + config.SF_TRIES_PER_SECOND
    assert allowed >= config.SF_TRIES_PER_SECOND * 10 - 1


def test_a_clock_stepping_back_refills_nothing():
    bucket = Bucket()
    for _ in range(5):
        _, bucket = sfrules.take(bucket, now=10.0)
    ok, _ = sfrules.take(bucket, now=3.0)
    assert not ok


# --- §17 edge cases and rulings -------------------------------------------------

def test_a_word_after_the_fuse_ran_out_is_too_late():
    assert sfrules.gone_off(17.0, 17.0)
    assert sfrules.gone_off(17.0, 17.0001)
    assert not sfrules.gone_off(17.0, 16.9999)


def test_new_letters_give_a_fresh_minimum_hold():
    # The host deals New letters at 0:11.0 on a bomb due at 0:12.0.
    assert on_arrival(12.0, 11.0) == 11.0 + config.SF_MIN_HOLD_SECONDS
    # A fuse with longer to run is left alone.
    assert on_arrival(30.0, 11.0) == 30.0


def test_a_dropped_holder_keeps_burning_and_is_skipped_meanwhile():
    # Dropping the connection does not stop the round clock: only Pause does.
    clock = RoundClock.start(now=0.0)
    assert sfrules.gone_off(17.0, clock.elapsed(17.0))
    # And while reconnecting they are passed over.
    assert RING[pass_seat(RING, 0, holding={"Ama"}, reconnecting={"Ben"})] == "Chi"


def test_gone_longer_than_the_grace_is_out():
    assert not sfrules.gone_too_long(100.0, 100.0 + config.SF_GRACE_SECONDS)
    assert sfrules.gone_too_long(100.0, 100.0 + config.SF_GRACE_SECONDS + 0.01)


def test_everyone_left_reconnecting_pauses_the_round():
    assert sfrules.everyone_away({"Ama", "Ben"}, {"Ama", "Ben", "Fay"})
    assert not sfrules.everyone_away({"Ama", "Ben"}, {"Ama"})
    assert not sfrules.everyone_away(set(), set())
