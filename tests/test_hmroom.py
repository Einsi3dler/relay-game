"""HIVE MIND's room (backend/hmroom.py): every phase, every host step,
answering, the sort, the reveal, totals and the leaving rules
(docs/HIVE_MIND.md §5, §7, §8, §12).

The matching and scoring arithmetic are tests/test_hmrules.py's; these check
that the room drives the state machine faithfully, passes the right answers
and flags into `hmrules`, and applies the leaving rules without stalling.
What each viewer may see is tests/test_hm_snapshot_leaks.py's.
"""

from __future__ import annotations

import random

import pytest

from backend import config, hmroom, hmrules
from backend.hmroom import HiveRoom, reveal_times
from backend.partyseats import Refused, Seat

NAMES = [
    "Ama", "Ben", "Chi", "Dee", "Eli", "Fay", "Gus", "Hal", "Ida", "Jo",
    "Kit", "Lu", "Max", "Ned", "Oz", "Pip", "Quin", "Rae", "Sam", "Tom",
    "Uma", "Vic", "Wes", "Xia", "Yao", "Zed", "Ada", "Bex", "Cal", "Dot",
]

PROMPTS = [
    "Name a pizza topping",
    "Name something you find in a fridge",
    "Name a fruit",
]
SPARES = [
    "Name a famous singer",
    "Name a board game",
]

T0 = 1000.0


def seats(n: int) -> list[Seat]:
    return [Seat(id=f"s{i}", user_id=f"u{i}", name=NAMES[i]) for i in range(n)]


def ids(n: int) -> list[str]:
    return [f"s{i}" for i in range(n)]


def lobby(n: int = 4, online: int | None = None) -> HiveRoom:
    room = HiveRoom(seats(n), rng=random.Random(7))
    for sid in ids(n)[: n if online is None else online]:
        room.on_connect(sid)
    return room


def started(n: int = 4, prompts=PROMPTS, spares=SPARES) -> HiveRoom:
    room = lobby(n)
    room.start(list(prompts), list(spares))
    return room


def answering(n: int = 4, prompts=PROMPTS, spares=SPARES, now: float = T0) -> HiveRoom:
    room = started(n, prompts, spares)
    room.open_answers(now)
    return room


def sorting(answers: dict[str, str], n: int | None = None, prompts=PROMPTS,
            now: float = T0) -> HiveRoom:
    count = max(n or 0, len(answers), config.HM_MIN_PLAYERS)
    room = answering(count, prompts=prompts, now=now)
    for offset, (sid, text) in enumerate(answers.items(), start=1):
        room.answer(sid, text, now + offset)
    if room.phase == "answering":
        room.close_answers(now + len(answers) + 1)
    assert room.phase == "sorting"
    return room


# --- the lobby --------------------------------------------------------------

def test_a_new_room_is_the_lobby_with_its_seats():
    room = lobby(3)
    assert room.phase == "lobby"
    assert list(room.players) == ids(3)
    view = room.public(None, T0)
    assert view["phase"] == "lobby"
    assert view["here"] == 3
    assert view["round"] == 0 and view["rounds"] == 0
    assert [p["id"] for p in view["players"]] == ids(3)


def test_refresh_follows_joins_and_removals_in_the_lobby_only():
    room = lobby(3)
    room.refresh(seats(5))
    assert list(room.players) == ids(5)
    room.refresh(seats(4))
    assert list(room.players) == ids(4)
    renamed = seats(4)
    renamed[0] = Seat(id="s0", user_id="u0", name="Ama K")
    room.refresh(renamed)
    assert room.players["s0"].name == "Ama K"
    for sid in ids(4):
        room.on_connect(sid)
    room.start(PROMPTS[:1])
    room.refresh(seats(2))
    room.refresh(seats(6))
    assert list(room.players) == ids(4), "the roster froze at the start"


def test_unknown_seats_are_ignored_by_every_protocol_call():
    room = answering(3)
    for call in (room.on_connect, room.on_drop, room.on_disconnect):
        call("nobody")
    assert room.public("nobody", T0)["you"] is None
    with pytest.raises(Refused, match="not in this game"):
        room.answer("nobody", "milk", T0 + 1)
    with pytest.raises(Refused, match="not in this game"):
        room.done("nobody", T0 + 1)


def test_start_needs_min_players_joined_online_and_prompts():
    with pytest.raises(Refused, match=f"at least {config.HM_MIN_PLAYERS} players to join"):
        lobby(config.HM_MIN_PLAYERS - 1).start(PROMPTS)
    with pytest.raises(Refused, match="need to be online"):
        lobby(4, online=config.HM_MIN_PLAYERS - 1).start(PROMPTS)
    with pytest.raises(Refused, match="No prompts"):
        lobby(3).start([])


def test_start_puts_first_prompt_up_clears_totals_and_runs_only_once():
    room = lobby(4)
    room.players["s0"].total = 42
    room.start(PROMPTS, SPARES)
    assert room.phase == "prompt"
    assert room.players["s0"].total == 0
    view = room.public(None, T0)
    assert view["round"] == 1 and view["rounds"] == 3
    assert view["prompt"] == PROMPTS[0]
    assert view["final_round"] is False
    assert view["can_skip"] is True
    with pytest.raises(Refused, match="already started"):
        room.start(PROMPTS)


def test_single_round_game_is_marked_final_from_the_start():
    room = started(3, prompts=PROMPTS[:1], spares=())
    view = room.public(None, T0)
    assert view["final_round"] is True
    assert view["can_skip"] is False


# --- prompt, skip and open --------------------------------------------------

def test_skip_swaps_from_spares_in_order_and_refuses_when_empty():
    room = started(3, prompts=PROMPTS, spares=SPARES)
    assert room.prompt() == PROMPTS[0]
    room.skip()
    assert room.prompt() == SPARES[0]
    room.skip()
    assert room.prompt() == SPARES[1]
    assert room.public(None, T0)["can_skip"] is False
    with pytest.raises(Refused, match="no other prompt left"):
        room.skip()


def test_skip_refused_outside_prompt():
    room = answering(3)
    with pytest.raises(Refused, match="before you open"):
        room.skip()


def test_open_answers_starts_clock_and_refuses_outside_prompt():
    room = started(3)
    room.open_answers(T0)
    assert room.phase == "answering"
    assert room.ends_at == T0 + config.HM_ANSWER_SECONDS
    view = room.public(None, T0 + 7.5)
    assert view["clock"] == {"left": config.HM_ANSWER_SECONDS - 7.5}
    with pytest.raises(Refused, match="no prompt waiting"):
        room.open_answers(T0 + 1)


def test_open_answers_with_too_few_online_waits_and_retries_same_prompt():
    room = started(4)
    room.on_disconnect("s0")
    room.on_disconnect("s1")
    room.open_answers(T0)
    assert room.phase == "waiting"
    with pytest.raises(Refused, match="Still waiting"):
        room.next_round()
    room.on_connect("s1")
    room.next_round()
    assert room.phase == "prompt"
    assert room.prompt() == PROMPTS[0]
    assert room.round_number() == 1


# --- the clock --------------------------------------------------------------

def test_tick_closes_when_clock_runs_out_and_only_once():
    room = answering(3)
    assert room.tick(T0 + config.HM_ANSWER_SECONDS - 0.1) is False
    assert room.phase == "answering"
    assert room.tick(T0 + config.HM_ANSWER_SECONDS) is True
    assert room.phase == "sorting"
    assert room.tick(T0 + config.HM_ANSWER_SECONDS + 10) is False


def test_extend_and_close_answers():
    room = answering(3)
    room.extend(T0 + 5)
    assert room.ends_at == T0 + config.HM_ANSWER_SECONDS + config.HM_EXTEND_SECONDS
    # After deadline before tick catches up: extends from now.
    late = room.ends_at + 3
    room.extend(late)
    assert room.ends_at == late + config.HM_EXTEND_SECONDS
    room.answer("s0", "milk", late + 1)
    room.close_answers(late + 2)
    assert room.phase == "sorting"
    with pytest.raises(Refused, match="isn't running"):
        room.extend(late + 3)
    with pytest.raises(Refused, match="isn't running"):
        room.close_answers(late + 3)


# --- answering and done -----------------------------------------------------

def test_saving_resaving_and_keeping_save_time_for_identical_text():
    room = answering(3)
    room.answer("s0", "  Pepperoni  ", T0 + 2)
    first = room.players["s0"].answer
    assert first == hmrules.Answer("s0", "Pepperoni", T0 + 2)

    # Saving identical tidied text again (e.g. on blur) keeps saved_at and done.
    room.done("s0", T0 + 3)
    assert room.players["s0"].done is True
    room.answer("s0", "Pepperoni", T0 + 5)
    assert room.players["s0"].answer.saved_at == T0 + 2
    assert room.players["s0"].done is True

    # Changing the text replaces the answer, updates saved_at, and clears done.
    room.answer("s0", "Mushrooms", T0 + 8)
    assert room.players["s0"].answer == hmrules.Answer("s0", "Mushrooms", T0 + 8)
    assert room.players["s0"].done is False


def test_invalid_answers_are_refused():
    room = answering(3)
    for bad in ("", "   ", "!!!", "x" * (config.HM_ANSWER_MAX + 1), 123, None):
        with pytest.raises(Refused):
            room.answer("s0", bad, T0 + 1)
    assert room.players["s0"].answer is None


def test_answer_and_done_refused_at_or_after_deadline_even_before_tick():
    room = answering(3)
    room.answer("s0", "milk", T0 + config.HM_ANSWER_SECONDS - 0.01)
    with pytest.raises(Refused, match="Too late"):
        room.answer("s1", "butter", T0 + config.HM_ANSWER_SECONDS)
    with pytest.raises(Refused, match="Too late"):
        room.answer("s1", "butter", T0 + config.HM_ANSWER_SECONDS + 5)
    with pytest.raises(Refused, match="Too late"):
        room.done("s0", T0 + config.HM_ANSWER_SECONDS)
    assert room.players["s1"].answer is None


def test_answer_refused_outside_answering():
    room = started(3)
    with pytest.raises(Refused, match="Hold on"):
        room.answer("s0", "milk", T0)
    room = lobby(3)
    with pytest.raises(Refused, match="nothing to answer"):
        room.answer("s0", "milk", T0)
    room = sorting({"s0": "milk"})
    with pytest.raises(Refused, match="Too late"):
        room.answer("s1", "butter", T0 + 10)


def test_done_requires_answer_and_accepts_text_riding_along():
    room = answering(3)
    with pytest.raises(Refused, match="Write an answer first"):
        room.done("s0", T0 + 1)
    room.done("s0", T0 + 2, text="milk")
    assert room.players["s0"].answer == hmrules.Answer("s0", "milk", T0 + 2)
    assert room.players["s0"].done is True
    assert room.phase == "answering"


def test_clock_closes_early_when_every_online_player_is_done():
    room = answering(3)
    room.done("s0", T0 + 1, "milk")
    room.done("s1", T0 + 2, "milk")
    assert room.phase == "answering"
    room.done("s2", T0 + 3, "butter")
    assert room.phase == "sorting"
    assert room.sort is not None
    assert set(room.sort.spellings) == {"butter", "milk"}


# --- leaving rules ----------------------------------------------------------

def test_reconnecting_player_is_still_waited_on_but_gone_player_is_not():
    room = answering(4)
    room.answer("s3", "cheese", T0 + 1)
    room.on_drop("s3")                 # screen locked: still online, still waited on
    assert room.players["s3"].connected is True
    assert room.players["s3"].reconnecting is True

    for sid in ("s0", "s1", "s2"):
        room.done(sid, T0 + 2, "milk")
    assert room.phase == "answering", "still waiting on reconnecting s3"

    room.on_disconnect("s3")           # grace expired / Mark gone
    assert room.phase == "sorting", "last un-done player went offline, so round closes"
    assert room.players["s3"].answer == hmrules.Answer("s3", "cheese", T0 + 1)
    assert "cheese" in room.sort.spellings


def test_returning_player_can_keep_typing_while_clock_runs():
    room = answering(4)
    room.answer("s3", "milk", T0 + 1)
    room.on_disconnect("s3")
    room.on_connect("s3")
    room.answer("s3", "butter", T0 + 4)
    assert room.players["s3"].answer == hmrules.Answer("s3", "butter", T0 + 4)
    for sid in ids(4):
        room.done(sid, T0 + 5, room.players[sid].answer.text if room.players[sid].answer else "egg")
    assert room.phase == "sorting"


def test_next_round_enters_waiting_if_too_few_online_and_recovers():
    room = sorting({"s0": "milk", "s1": "milk", "s2": "egg"}, n=4, prompts=PROMPTS[:2])
    room.reveal(T0 + 20)
    room.on_disconnect("s2")
    room.on_disconnect("s3")
    room.next_round()
    assert room.phase == "waiting"
    assert room.index == 1
    with pytest.raises(Refused, match="Still waiting"):
        room.next_round()
    room.on_connect("s2")
    room.next_round()
    assert room.phase == "prompt"
    assert room.prompt() == PROMPTS[1]
    assert room.is_final_round() is True


# --- the sort ---------------------------------------------------------------

def test_sort_moves_merge_split_strike_unstrike_undo():
    room = sorting({
        "s0": "Coke",
        "s1": "Coca-Cola",
        "s2": "asdfgh",
        "s3": "ice cream",
        "s4": "icecream",
    }, n=5)
    assert room.sort.chip_of("ice cream") == room.sort.chip_of("icecream")

    # Merge Coke + Coca-Cola
    room.merge("coca cola", "coke")
    assert room.sort.chip_of("coke") == "coca cola"

    # Split one spelling out of ice cream
    room.split("ice cream", "icecream")
    assert room.sort.chip_of("ice cream") != room.sort.chip_of("icecream")

    # Strike and unstrike
    room.strike("asdfgh")
    assert room.sort.is_struck("asdfgh")
    with pytest.raises(hmrules.SortRefused, match="Unstrike"):
        room.merge("asdfgh", "coca cola")
    room.unstrike("asdfgh")
    assert not room.sort.is_struck("asdfgh")

    # Undo back to initial grouping
    for _ in range(4):
        room.undo()
    assert not room.sort.can_undo
    assert room.sort.chip_of("coke") != room.sort.chip_of("coca cola")
    assert room.sort.chip_of("ice cream") == room.sort.chip_of("icecream")

    # Split all (spelling=None)
    room.split("ice cream")
    assert room.sort.chip_of("ice cream") != room.sort.chip_of("icecream")


def test_sort_moves_refused_outside_sorting_or_with_bad_args():
    room = answering(3)
    for fn in (lambda: room.merge("a", "b"), lambda: room.split("a"),
               lambda: room.strike("a"), lambda: room.unstrike("a"), room.undo):
        with pytest.raises(Refused, match="nothing to sort"):
            fn()

    room = sorting({"s0": "milk", "s1": "butter"})
    with pytest.raises(Refused, match="Pick an answer"):
        room.merge(123, "milk")
    with pytest.raises(Refused, match="Pick a spelling"):
        room.split("milk", 123)
    with pytest.raises(hmrules.SortRefused):
        room.merge("milk", "milk")
    with pytest.raises(hmrules.SortRefused):
        room.undo()


# --- reveal, scoring, final round and winners -------------------------------

def test_reveal_times_schedule():
    # Lone answers at 0, middle group at +step, hive at +hive_pause.
    sort = hmrules.Sort(["a", "b", "c"])
    answers = [
        hmrules.Answer("s0", "a"),
        hmrules.Answer("s1", "b"), hmrules.Answer("s2", "b"),
        hmrules.Answer("s3", "c"), hmrules.Answer("s4", "c"), hmrules.Answer("s5", "c"),
    ]
    res = hmrules.score_round(answers, sort)
    assert reveal_times(res.steps) == [
        0.0,
        round(config.HM_REVEAL_STEP_SECONDS, 3),
        round(config.HM_REVEAL_STEP_SECONDS + config.HM_HIVE_PAUSE_SECONDS, 3),
    ]

    # When the hive is the only step, it still gets HM_HIVE_PAUSE_SECONDS.
    only_hive = hmrules.score_round(
        [hmrules.Answer("s0", "milk"), hmrules.Answer("s1", "milk")],
        hmrules.Sort(["milk"]),
    )
    assert reveal_times(only_hive.steps) == [round(config.HM_HIVE_PAUSE_SECONDS, 3)]
    assert reveal_times(()) == []


def test_reveal_scores_once_and_orders_cells_by_seat_not_save_order():
    room = answering(6, prompts=PROMPTS[:2])
    # Deliberately save in reverse seat order.
    room.answer("s5", "jalapeño", T0 + 1)
    room.answer("s4", "mushrom", T0 + 2)
    room.answer("s3", "Mushrooms", T0 + 3)
    room.answer("s2", "PEPPERONI!", T0 + 4)
    room.answer("s1", "pepperoni", T0 + 5)
    room.answer("s0", "Pepperoni", T0 + 6)
    room.close_answers(T0 + 7)
    room.reveal(T0 + 10)

    # Example A exact totals: Pepperoni (3, hive) = 9; Mushrooms (2) = 8; jalapeño (1) = 10.
    totals = {pid: p.total for pid, p in room.players.items()}
    assert totals == {"s0": 9, "s1": 9, "s2": 9, "s3": 8, "s4": 8, "s5": 10}

    view = room.public(None, T0 + 11.5)
    assert view["reveal"]["since"] == pytest.approx(1.5)
    pep = next(g for g in view["result"]["groups"] if g["id"] == "pepperoni")
    # Cells in seat order (s0, s1, s2), NOT save order (s2, s1, s0).
    assert [a["player"] for a in pep["answers"]] == ["s0", "s1", "s2"]

    with pytest.raises(Refused, match="nothing to sort"):
        room.reveal(T0 + 12)
    assert room.players["s0"].total == 9


def test_final_round_doubles_scores_and_joint_winners():
    room = started(3, prompts=PROMPTS[:2], spares=())

    # Round 1: s0 and s1 share hive (8+2=10 each), s2 lone (10).
    room.open_answers(T0)
    room.done("s0", T0 + 1, "milk")
    room.done("s1", T0 + 2, "milk")
    room.done("s2", T0 + 3, "egg")
    room.reveal(T0 + 4)
    assert {pid: p.total for pid, p in room.players.items()} == {"s0": 10, "s1": 10, "s2": 10}

    # Round 2 (final ×2): s0 and s1 share hive ((8+2)*2 = 20 each), s2 struck (0).
    room.next_round()
    assert room.is_final_round() is True
    room.open_answers(T0 + 10)
    room.done("s0", T0 + 11, "apple")
    room.done("s1", T0 + 12, "apples")
    room.done("s2", T0 + 13, "zzzzzz")
    room.strike("zzzzzz")
    room.reveal(T0 + 14)

    assert {pid: p.total for pid, p in room.players.items()} == {"s0": 30, "s1": 30, "s2": 10}
    assert room.public("s0", T0 + 14)["your_score"]["multiplier"] == config.HM_FINAL_MULTIPLIER
    assert room.public("s2", T0 + 14)["your_score"]["struck"] is True

    room.next_round()
    assert room.phase == "final"
    view = room.public(None, T0 + 20)
    assert view["winners"] == ["s0", "s1"]
    assert [(s["id"], s["total"]) for s in view["standings"]] == [
        ("s0", 30), ("s1", 30), ("s2", 10),
    ]


def test_empty_and_all_struck_rounds_score_zero():
    room = sorting({}, n=3, prompts=PROMPTS[:2])
    room.reveal(T0 + 5)
    view = room.public("s0", T0 + 6)
    assert view["result"]["groups"] == []
    assert view["result"]["hive"] == []
    assert view["your_score"]["points"] == 0
    assert view["your_score"]["line"] == "No answer: 0"

    room.next_round()
    room.open_answers(T0 + 20)
    room.done("s0", T0 + 21, "asdf")
    room.done("s1", T0 + 22, "qwerty")
    room.done("s2", T0 + 23, "asdf")
    room.strike("asdf")
    room.strike("qwerty")
    room.reveal(T0 + 24)
    view = room.public("s0", T0 + 25)
    assert view["result"]["groups"] == []
    assert len(view["result"]["struck"]) == 3
    assert all(p.total == 0 for p in room.players.values())


def test_next_round_refused_outside_reveal_or_waiting():
    room = started(3)
    with pytest.raises(Refused, match="Reveal this round first"):
        room.next_round()


def test_thirty_player_round_plays_cleanly():
    room = answering(config.HM_MAX_PLAYERS, prompts=PROMPTS[:1])
    for i in range(config.HM_MAX_PLAYERS):
        text = "milk" if i < 15 else "butter" if i < 20 else f"unique{i}"
        room.done(f"s{i}", T0 + 1 + i * 0.1, text)
    assert room.phase == "sorting"
    room.reveal(T0 + 10)
    # Final round (single round): 15-player hive gets (0 + 15) * 2 = 30;
    # 5-player butter gets 2 * 2 = 4; 10 lone players get 10 * 2 = 20.
    assert room.players["s0"].total == 30
    assert room.players["s15"].total == 4
    assert room.players["s20"].total == 20
    room.next_round()
    assert room.phase == "final"
    assert len(room.winners()) == 15
