"""READ THE ROOM's room (backend/rrroom.py): every phase, every host step,
m and n, Doubles, void rounds and the leaving rules (docs/READ_THE_ROOM.md
§5, §6, §8, §12).

The scoring arithmetic is tests/test_rrrules.py's; these check that the room
feeds the rules the right `m`, entries and final flag, and does the right
thing with what comes back. What each viewer may see is
tests/test_rr_snapshot_leaks.py's.
"""

from __future__ import annotations

import random
from fractions import Fraction

import pytest

from backend import config, partybank, rrrules
from backend.partyseats import Refused, Seat as SeatRecord
from backend.rrroom import ReadRoom

NAMES = ["Ama", "Ben", "Chi", "Dee", "Eli", "Fay", "Gus", "Hal", "Ida", "Jo",
         "Kit", "Lu", "Max", "Ned", "Oz", "Pip", "Quin", "Rae", "Sam", "Tom"]

PIZZA = rrrules.make_prompt({"kind": "split", "text": "Pineapple on pizza?",
                             "a": "Yes, obviously", "b": "Absolutely not", "id": "p1"})
GEESE = rrrules.make_prompt({"kind": "scale", "text": "How scary are geese?",
                             "low": "Not at all", "high": "Terrifying", "id": "p2"})
CATS = rrrules.make_prompt({"kind": "split", "text": "Cats or dogs?",
                            "a": "Cats", "b": "Dogs", "id": "p3"})

T0 = 1000.0


def records(n: int) -> list[SeatRecord]:
    return [SeatRecord(id=f"s{i}", user_id=f"u{i}", name=NAMES[i]) for i in range(n)]


def ids(n: int) -> list[str]:
    return [f"s{i}" for i in range(n)]


def lobby(n: int = 4, online: int | None = None) -> ReadRoom:
    room = ReadRoom(records(n), rng=random.Random(7))
    for sid in ids(n)[: n if online is None else online]:
        room.on_connect(sid)
    return room


def started(n: int = 4, plan=(PIZZA, GEESE, CATS)) -> ReadRoom:
    room = lobby(n)
    room.start(list(plan))
    return room


def answering(n: int = 4, plan=(PIZZA, GEESE, CATS), now: float = T0) -> ReadRoom:
    room = started(n, plan)
    room.open(now)
    return room


def lock_all(room: ReadRoom, picks: dict[str, tuple], now: float = T0 + 1) -> None:
    for sid, (answer, prediction, *rest) in picks.items():
        room.lock(sid, answer, prediction, bool(rest and rest[0]), now)


def play_round(room: ReadRoom, picks: dict[str, tuple], now: float = T0 + 1) -> None:
    """Lock everybody in `picks`, close if that didn't already, and reveal
    through to the guesses."""
    lock_all(room, picks, now)
    if not room.closed:
        room.close_now()
    room.reveal_room()
    room.show_guesses()


# --- the lobby --------------------------------------------------------------

def test_a_new_room_is_the_lobby_with_its_seats():
    room = lobby(3)
    assert room.phase == "lobby"
    assert list(room.seats) == ids(3)
    assert room.public(None, T0)["joined"] == 3


def test_refresh_follows_joins_and_removals_in_the_lobby_only():
    room = lobby(3)
    room.refresh(records(5))
    assert list(room.seats) == ids(5)
    room.refresh(records(4))
    assert list(room.seats) == ids(4)
    for sid in ids(4):
        room.on_connect(sid)
    room.start([PIZZA])
    room.refresh(records(2))
    room.refresh(records(6))
    assert list(room.seats) == ids(4), "the roster froze at the start"


def test_unknown_seats_are_ignored_by_every_protocol_call():
    room = answering(3)
    for call in (room.on_connect, room.on_drop, room.on_disconnect):
        call("nobody")
    assert room.public("nobody", T0)["you"] is None
    with pytest.raises(Refused):
        room.lock("nobody", "A", 1, False, T0 + 1)


def test_start_needs_three_players_joined_and_online():
    with pytest.raises(Refused, match="at least 3 players to join"):
        lobby(2).start([PIZZA])
    with pytest.raises(Refused, match="need to be online"):
        lobby(4, online=2).start([PIZZA])
    with pytest.raises(Refused, match="nothing to play"):
        lobby(3).start([])


def test_start_puts_the_first_prompt_up_and_only_once():
    room = started(4)
    assert room.phase == "prompt"
    view = room.public(None, T0)
    assert (view["round"], view["rounds"], view["final"]) == (1, 3, False)
    assert view["prompt"] == {"kind": "split", "text": "Pineapple on pizza?",
                              "a": "Yes, obviously", "b": "Absolutely not",
                              "hide_names": False}
    with pytest.raises(Refused, match="already started"):
        room.start([PIZZA])


def test_start_takes_the_banks_prompts_with_hide_names_from_the_payload():
    payload = {"kind": "split", "text": "Ever cried at an advert?", "a": "Yes",
               "b": "Never", "hide_names": True}
    room = lobby(3)
    room.start([partybank.Prompt(id="p_abc", payload=payload, tag="mid", source="player",
                                 author="s0")])
    assert room.prompt.hide_names and room.prompt.id == "p_abc"
    assert room.public("s1", T0)["prompt"]["hide_names"] is True


def test_start_clears_totals_and_deals_two_doubles_each():
    room = lobby(3)
    room.seats["s0"].total = 99
    room.seats["s0"].doubles = 0
    room.start([PIZZA])
    assert room.seats["s0"].total == 0
    assert all(s.doubles == config.RR_DOUBLES for s in room.seats.values())
    assert room.public("s0", T0)["doubles_left"] == config.RR_DOUBLES


# --- open, m and the clock ---------------------------------------------------

def test_open_fixes_m_as_the_players_online_now():
    room = started(5)
    room.on_disconnect("s4")
    room.on_drop("s3")                 # a locked phone screen is still online
    room.open(T0)
    assert room.phase == "answering" and room.m == 4
    view = room.public(None, T0 + 10)
    assert view["m"] == 4
    assert view["clock"] == {"left": config.RR_ANSWER_SECONDS - 10, "closed": False}
    assert (view["locked"], view["awaited"]) == (0, 4)


def test_open_only_from_the_prompt():
    room = answering(3)
    with pytest.raises(Refused, match="no prompt waiting"):
        room.open(T0)


def test_open_with_too_few_online_waits_and_retries_the_same_prompt():
    room = started(4)
    room.on_disconnect("s0")
    room.on_disconnect("s1")
    room.open(T0)
    assert room.phase == "waiting" and room.played == 0
    room.next_round()
    assert room.phase == "waiting", "still only two online"
    room.on_connect("s1")
    room.next_round()
    assert room.phase == "prompt" and room.prompt is PIZZA and room.round_number() == 1


def test_the_clock_runs_out_on_tick_and_only_once():
    room = answering(3)
    assert room.tick(T0 + config.RR_ANSWER_SECONDS - 0.1) is False
    assert room.tick(T0 + config.RR_ANSWER_SECONDS) is True
    assert room.phase == "answering" and room.closed
    assert room.public(None, T0 + 50)["clock"] == {"left": 0.0, "closed": True}
    assert room.tick(T0 + 60) is False


def test_extend_adds_fifteen_seconds_while_running_only():
    room = answering(3)
    room.extend(T0 + 5)
    assert room.closes_at == T0 + config.RR_ANSWER_SECONDS + config.RR_EXTEND_SECONDS
    room.close_now()
    with pytest.raises(Refused, match="isn't running"):
        room.extend(T0 + 6)
    with pytest.raises(Refused, match="isn't running"):
        room.close_now()


def test_extend_after_the_deadline_counts_from_now():
    room = answering(3)
    late = T0 + config.RR_ANSWER_SECONDS + 3      # the tick has not run yet
    room.extend(late)
    assert room.closes_at == late + config.RR_EXTEND_SECONDS
    room.lock("s0", "A", 1, False, late + 1)


def test_the_clock_closes_early_when_everyone_online_has_locked():
    room = answering(3)
    lock_all(room, {"s0": ("A", 1), "s1": ("B", 2)})
    assert not room.closed
    room.lock("s2", "B", 1, False, T0 + 2)
    assert room.closed and room.phase == "answering"
    assert room.result.n == 3


# --- locking -------------------------------------------------------------------

def test_lock_only_while_answering():
    room = started(3)
    with pytest.raises(Refused, match="Nothing to answer"):
        room.lock("s0", "A", 1, False, T0)


def test_a_lock_is_checked_by_the_rules_against_m():
    room = answering(3)
    with pytest.raises(Refused, match="Pick A or B"):
        room.lock("s0", "C", 1, False, T0 + 1)
    with pytest.raises(Refused, match="from 0 to 3"):
        room.lock("s0", "A", 4, False, T0 + 1)
    with pytest.raises(Refused, match="on or off"):
        room.lock("s0", "A", 1, "yes", T0 + 1)
    assert room.seats["s0"].entry is None


def test_a_lock_is_final():
    room = answering(3)
    room.lock("s0", "a", 2, False, T0 + 1)
    assert room.seats["s0"].entry == rrrules.Entry("s0", "A", 2, False)
    with pytest.raises(Refused, match="final"):
        room.lock("s0", "B", 1, False, T0 + 2)


def test_a_lock_after_the_deadline_is_refused_before_the_tick_catches_up():
    room = answering(3)
    with pytest.raises(Refused, match="Too late"):
        room.lock("s0", "A", 1, False, T0 + config.RR_ANSWER_SECONDS)
    assert not room.closed, "the refusal changes nothing; the tick closes it"
    assert room.tick(T0 + config.RR_ANSWER_SECONDS)


def test_a_lock_after_close_now_is_refused():
    room = answering(3)
    room.close_now()
    with pytest.raises(Refused, match="Too late"):
        room.lock("s0", "A", 1, False, T0 + 1)


def test_a_scale_lock_takes_tenths():
    room = started(3, plan=(GEESE,))
    room.open(T0)
    room.lock("s0", 7, "6.3", False, T0 + 1)
    room.lock("s1", 2, 6.2, False, T0 + 1)
    assert room.seats["s0"].entry.prediction == Fraction(63, 10)
    with pytest.raises(Refused, match="one decimal"):
        room.lock("s2", 5, "6.35", False, T0 + 1)


# --- Doubles ------------------------------------------------------------------

def test_a_double_is_spent_at_the_lock():
    room = answering(3)
    room.lock("s0", "A", 1, True, T0 + 1)
    assert room.seats["s0"].doubles == config.RR_DOUBLES - 1
    assert room.public("s0", T0 + 1)["doubles_left"] == config.RR_DOUBLES - 1


def test_two_doubles_per_game_and_no_third():
    room = started(3, plan=(PIZZA, CATS, PIZZA))
    for _ in range(2):
        room.open(T0)
        play_round(room, {"s0": ("A", 1, True), "s1": ("B", 1), "s2": ("B", 1)})
        room.next_round()
    room.open(T0)
    with pytest.raises(Refused, match="no Doubles left"):
        room.lock("s0", "A", 1, True, T0 + 1)
    room.lock("s0", "A", 1, False, T0 + 1)
    assert room.seats["s0"].doubles == 0


def test_a_double_with_nothing_to_double_is_still_spent():
    room = started(12, plan=(PIZZA,))
    room.open(T0)
    picks = {sid: ("B", 0) for sid in ids(12)}
    picks["s0"] = ("B", 12, True)               # off by 12: zero points
    play_round(room, picks)
    assert room.result.scores["s0"].points == 0
    assert room.seats["s0"].doubles == config.RR_DOUBLES - 1


def test_the_rounds_spent_list_is_exactly_whoever_locked_a_double():
    room = answering(4)
    play_round(room, {"s0": ("A", 1, True), "s1": ("B", 1, True), "s2": ("B", 1)})
    assert set(room.result.spent) == {"s0", "s1"}
    spent = {sid for sid, s in room.seats.items() if s.doubles < config.RR_DOUBLES}
    assert spent == set(room.result.spent)


# --- the two-step reveal ------------------------------------------------------

def test_reveal_needs_the_clock_closed():
    room = answering(3)
    with pytest.raises(Refused, match="still running"):
        room.reveal_room()
    room.close_now()
    room.reveal_room()
    assert room.phase == "room"
    with pytest.raises(Refused, match="no round to reveal"):
        room.reveal_room()


def test_points_land_once_at_show_the_guesses():
    room = answering(3)
    lock_all(room, {"s0": ("A", 1), "s1": ("B", 1), "s2": ("B", 2)})
    room.reveal_room()
    assert all(s.total == 0 for s in room.seats.values()), "not at the room reveal"
    room.show_guesses()
    assert room.phase == "guesses"
    assert {sid: s.total for sid, s in room.seats.items()} == {"s0": 15, "s1": 15, "s2": 9}
    with pytest.raises(Refused, match="Reveal the room first"):
        room.show_guesses()
    assert room.seats["s0"].total == 15


def test_show_the_guesses_only_from_the_room():
    room = answering(3)
    with pytest.raises(Refused, match="Reveal the room first"):
        room.show_guesses()


def test_next_round_only_after_the_guesses():
    room = answering(3)
    lock_all(room, {"s0": ("A", 1), "s1": ("B", 1), "s2": ("B", 2)})
    with pytest.raises(Refused, match="Show the guesses first"):
        room.next_round()
    room.reveal_room()
    with pytest.raises(Refused, match="Show the guesses first"):
        room.next_round()
    room.show_guesses()
    room.next_round()
    assert room.phase == "prompt" and room.prompt is GEESE and room.round_number() == 2
    assert all(s.entry is None for s in room.seats.values())


def test_the_last_round_is_final_times_two_and_a_double_makes_it_four():
    room = started(3, plan=(PIZZA, CATS))
    assert room.public(None, T0)["final"] is False
    room.open(T0)
    play_round(room, {"s0": ("A", 1), "s1": ("B", 1), "s2": ("B", 1)})
    room.next_round()
    assert room.public(None, T0)["final"] is True
    room.open(T0)
    play_round(room, {"s0": ("A", 1, True), "s1": ("B", 1), "s2": ("B", 2)})
    assert room.result.final
    assert room.result.scores["s0"].points == 15 * 4
    assert room.result.scores["s1"].points == 15 * 2
    assert room.result.scores["s1"].line == "+30: bullseye, final ×2"


def test_after_the_last_round_comes_the_final_with_joint_winners():
    room = started(3, plan=(PIZZA,))
    room.open(T0)
    play_round(room, {"s0": ("A", 1), "s1": ("B", 1), "s2": ("B", 2)})
    room.next_round()
    assert room.phase == "final"
    view = room.public(None, T0)
    assert view["winners"] == ["s0", "s1"]
    assert [row["id"] for row in view["standings"]] == ["s0", "s1", "s2"]
    with pytest.raises(Refused):
        room.next_round()


# --- void rounds ----------------------------------------------------------------

def test_nobody_locks_in_the_round_is_void_and_skips_the_guesses():
    room = answering(3)
    assert room.tick(T0 + config.RR_ANSWER_SECONDS)
    room.reveal_room()
    assert room.result.void
    assert room.public(None, T0)["reveal"] == {"void": True, "n": 0,
                                               "counts": {"A": 0, "B": 0}, "answers": []}
    with pytest.raises(Refused, match="no guesses"):
        room.show_guesses()
    room.next_round()
    assert room.phase == "prompt" and room.round_number() == 2
    assert all(s.total == 0 and s.doubles == config.RR_DOUBLES for s in room.seats.values())


def test_everybody_going_away_closes_an_empty_round_as_void():
    room = answering(3)
    for sid in ids(3):
        room.on_disconnect(sid)
    assert room.closed and room.result.void


# --- leaving and coming back (§12) ---------------------------------------------

def test_a_dropped_socket_is_still_waited_on():
    room = answering(3)
    room.on_drop("s2")
    lock_all(room, {"s0": ("A", 1), "s1": ("B", 1)})
    assert not room.closed


def test_a_player_who_goes_away_unlocked_is_not_waited_on():
    room = answering(4)
    lock_all(room, {"s0": ("A", 1), "s1": ("B", 1), "s2": ("B", 1)})
    assert not room.closed
    room.on_disconnect("s3")                     # grace ran out, or Mark gone
    assert room.closed
    assert (room.result.m, room.result.n) == (4, 3)


def test_a_player_who_locked_then_left_still_counts():
    room = answering(3)
    room.lock("s2", "A", 1, True, T0 + 1)
    room.on_disconnect("s2")
    lock_all(room, {"s0": ("B", 1), "s1": ("B", 1)})
    assert room.closed and room.result.n == 3
    room.reveal_room()
    room.show_guesses()
    assert room.seats["s2"].total == 30
    view = room.public(None, T0)
    assert {a["player"] for a in view["reveal"]["answers"]} == set(ids(3))


def test_the_meter_counts_a_locked_player_who_left():
    room = answering(4)
    room.lock("s3", "A", 1, False, T0 + 1)
    room.on_disconnect("s3")
    view = room.public(None, T0 + 2)
    assert (view["locked"], view["awaited"]) == (1, 4)
    room.on_disconnect("s2")
    view = room.public(None, T0 + 2)
    assert (view["locked"], view["awaited"]) == (1, 3)


def test_coming_back_mid_round_can_still_lock_on_the_bar_of_m():
    room = started(4)
    room.on_disconnect("s3")
    room.open(T0)
    assert room.m == 3
    room.on_connect("s3")
    with pytest.raises(Refused, match="from 0 to 3"):
        room.lock("s3", "A", 4, False, T0 + 1)
    lock_all(room, {"s0": ("A", 1), "s1": ("B", 1), "s2": ("B", 1), "s3": ("A", 3)})
    assert room.closed
    assert (room.result.m, room.result.n) == (3, 4)


def test_coming_back_waits_the_round_on_you_again():
    room = answering(4)
    room.on_disconnect("s3")
    room.on_connect("s3")
    lock_all(room, {"s0": ("A", 1), "s1": ("B", 1), "s2": ("B", 1)})
    assert not room.closed


def test_example_b_m_and_n_differ_when_two_never_lock():
    """READ_THE_ROOM.md §11, Example B, played through the room: 18 online at
    Open, 16 lock, 6 say A. Fay guessed 7 and is a bullseye; Gus guessed 6
    and is one off."""
    room = started(18, plan=(PIZZA, CATS))      # not the final round, so no ×2
    room.open(T0)
    picks = {}
    for i, sid in enumerate(ids(16)):
        picks[sid] = ("A" if i < 6 else "B", 7 if NAMES[i] == "Fay" else 6 if NAMES[i] == "Gus" else 9)
    lock_all(room, picks)
    assert not room.closed
    assert room.tick(T0 + config.RR_ANSWER_SECONDS)
    assert (room.result.m, room.result.n) == (18, 16)
    assert room.result.scores["s5"].points == 15      # Fay
    assert room.result.scores["s6"].points == 9       # Gus


def test_example_c_a_scale_through_the_room():
    answers = [3, 7, 8, 5, 9, 2, 6, 7, 4, 9]
    guesses = ["6.2", "6.3", "5.0", "8.5", "1", "1", "1", "1", "1", "1"]
    room = started(10, plan=(GEESE, PIZZA))     # not the final round, so no ×2
    room.open(T0)
    lock_all(room, {sid: (a, g) for sid, a, g in zip(ids(10), answers, guesses)})
    room.reveal_room()
    reveal = room.public(None, T0)["reveal"]
    assert (reveal["average"], reveal["average_text"]) == (6.0, "6.0")
    assert reveal["counts"]["7"] == 2 and reveal["counts"]["1"] == 0
    room.show_guesses()
    points = [room.seats[sid].total for sid in ids(4)]
    assert points == [15, 9, 8, 5]
    lone = [g["player"] for g in room.public(None, T0)["guesses"] if "LONE VOICE" in g["badges"]]
    assert lone == ["s5"]                            # the 2, four from the average


# --- the snapshot's shape ------------------------------------------------------

def test_the_players_carry_what_the_shared_helpers_need():
    room = answering(3)
    room.lock("s0", "A", 1, False, T0 + 1)
    cards = room.public(None, T0)["players"]
    assert cards[0] == {"id": "s0", "name": "Ama", "connected": True, "reconnecting": False,
                        "total": 0, "locked": True}
    assert [c["locked"] for c in cards] == [True, False, False]


def test_a_player_sees_their_own_lock_back():
    room = answering(3)
    room.lock("s0", "A", 2, True, T0 + 1)
    mine = room.public("s0", T0 + 1)["your_entry"]
    assert mine == {"answer": "A", "prediction": 2, "prediction_text": "2", "doubled": True}
    assert "your_entry" not in room.public("s1", T0 + 1)


def test_your_score_in_the_guesses():
    room = answering(3)
    play_round(room, {"s0": ("A", 1), "s1": ("B", 1), "s2": ("B", 2)})
    view = room.public("s2", T0)
    assert view["your_score"]["line"] == "+9: one off"
    assert view["your_score"]["points"] == 9
    assert [g["player"] for g in view["guesses"]] == ids(3)


def test_the_rules_ride_along_for_the_pages():
    view = lobby(3).public(None, T0)
    assert view["rules"]["doubles"] == config.RR_DOUBLES
    assert view["rules"]["rounds_max"] == config.RR_ROUNDS_MAX
    assert view["rules"]["min_players"] == config.RR_MIN_PLAYERS
