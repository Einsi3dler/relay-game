"""READ THE ROOM rules (backend/rrrules.py), checked against the spec.

The worked examples of docs/READ_THE_ROOM.md §11 are reproduced number for
number, Gus's 9 and Ben's 6.3 included. If one of these fails, the formula is
wrong, not the test.
"""

from __future__ import annotations

import json
from decimal import Decimal
from fractions import Fraction

import pytest

from backend import config, rrrules
from backend.rrrules import (BULLSEYE, LONE_VOICE, MIND_READER, SCALE, SPLIT,
                             Entry, Prompt, Refused)

PIZZA = Prompt(kind=SPLIT, text="Pineapple on pizza?", a="Yes, obviously",
               b="Absolutely not")
GEESE = Prompt(kind=SCALE, text="How scary are geese?", low="Not at all",
               high="Terrifying")


def split_entries(named: dict[str, tuple[str, int]], a: int, b: int,
                  guess: int) -> list[Entry]:
    """`named` players as given, then fillers so the room has `a` As and `b`
    Bs in all, each filler guessing `guess`."""
    entries = [Entry(p, side, pred) for p, (side, pred) in named.items()]
    have_a = sum(1 for e in entries if e.answer == "A")
    have_b = len(entries) - have_a
    entries += [Entry(f"a{i}", "A", guess) for i in range(a - have_a)]
    entries += [Entry(f"b{i}", "B", guess) for i in range(b - have_b)]
    return entries


def doubled(entries: list[Entry], *who: str) -> list[Entry]:
    return [Entry(e.player, e.answer, e.prediction, e.player in who) for e in entries]


# --- §11, the worked examples ---------------------------------------------

def test_example_a_a_split():
    entries = split_entries({"Ama": ("A", 7), "Ben": ("B", 9), "Chi": ("B", 14),
                             "Dee": ("B", 0), "Eli": ("A", 18), "Fay": ("B", 9)},
                            a=7, b=11, guess=10)
    entries = doubled(entries, "Ben")
    assert len(entries) == 18

    result = rrrules.score_round(entries, 18, PIZZA)
    s = result.scores

    assert (result.m, result.n, result.counts) == (18, 18, {"A": 7, "B": 11})
    assert (s["Ama"].off, s["Ama"].points) == (0, 15)
    assert (s["Ben"].off, s["Ben"].points) == (2, 16)
    assert (s["Chi"].off, s["Chi"].points) == (7, 3)
    assert (s["Dee"].off, s["Dee"].points) == (7, 3)
    assert (s["Eli"].off, s["Eli"].points) == (11, 0)
    assert s["Ama"].badges == (BULLSEYE, MIND_READER)
    assert result.with_badge(MIND_READER) == ["Ama"]
    assert result.with_badge(BULLSEYE) == ["Ama"]
    # Ben scored more than Ama while being further off.
    assert s["Ben"].points > s["Ama"].points

    assert s["Ama"].line == "+15: bullseye"
    assert s["Fay"].line == "+8: two off"
    assert s["Ben"].line == "+16: two off, doubled"
    assert s["Eli"].line == "+0: eleven off"
    assert result.spent == ("Ben",)


def test_example_b_somebody_does_not_lock_in():
    entries = split_entries({"Fay": ("A", 7), "Gus": ("A", 6)}, a=6, b=10, guess=6)
    assert len(entries) == 16

    result = rrrules.score_round(entries, 18, PIZZA)
    fay, gus = result.scores["Fay"], result.scores["Gus"]

    assert (result.m, result.n, result.counts["A"]) == (18, 16, 6)
    assert fay.distance == Fraction(2, 9)        # 0.22
    assert gus.distance == Fraction(2, 3)        # 0.67
    assert (fay.off, fay.points, fay.bullseye) == (0, 15, True)
    assert (gus.off, gus.points, gus.bullseye) == (1, 9, False)
    assert gus.line == "+9: one off"


def test_example_c_a_scale():
    answers = {"Ama": 3, "Ben": 7, "Chi": 8, "Dee": 5, "Eve": 9, "Fen": 2,
               "Gil": 6, "Hal": 7, "Ian": 4, "Jo": 9}
    guesses = {"Ama": 6.2, "Ben": 6.3, "Chi": 5.0, "Dee": 8.5}
    entries = [rrrules.make_entry(GEESE, 10, p, ans, guesses.get(p, 7.5))
               for p, ans in answers.items()]

    result = rrrules.score_round(entries, 10, GEESE)
    s = result.scores

    assert result.average == 6 and result.average_text == "6.0"
    assert (s["Ama"].off, s["Ama"].points) == (0, 15)
    assert (s["Ben"].off, s["Ben"].points) == (1, 9)
    assert (s["Chi"].off, s["Chi"].points) == (2, 8)
    assert (s["Dee"].off, s["Dee"].points) == (5, 5)
    assert s["Ama"].badges == (BULLSEYE, MIND_READER)
    # The player who answered 2 is 4.0 from the average.
    assert result.with_badge(LONE_VOICE) == ["Fen"]
    assert result.counts[2] == 1 and result.counts[9] == 2 and result.counts[1] == 0
    assert s["Ben"].line == "+9: 0.3 off"
    assert s["Chi"].line == "+8: 1.0 off"


def test_bens_six_point_three_is_exact():
    """6.3 arrives as a float. Read naively it is 6.2999999999999998..., which
    would still round to 1 here, but the scale works in exact tenths."""
    entry = rrrules.make_entry(GEESE, 10, "Ben", 7, 6.3)
    assert entry.prediction == Fraction(63, 10)
    assert rrrules.scale_off(entry.prediction, 6) == 1     # 0.6 -> 1
    assert rrrules.prediction_text(SCALE, entry.prediction) == "6.3"


# --- rounding --------------------------------------------------------------

@pytest.mark.parametrize("value, expected", [
    (Fraction(1, 2), 1), (Fraction(3, 2), 2), (Fraction(5, 2), 3),
    (Fraction(49, 100), 0), (0, 0), (Fraction(2, 3), 1), (Fraction(2, 9), 0),
])
def test_half_up(value, expected):
    assert rrrules.half_up(value) == expected


def test_half_up_is_not_pythons_round():
    assert round(0.5) == 0 and round(2.5) == 2
    assert rrrules.half_up(Fraction(1, 2)) == 1 and rrrules.half_up(Fraction(5, 2)) == 3


def test_split_off_of_exactly_one_half_rounds_up():
    # |1/4 - 1/2| x 2 = 0.5
    assert rrrules.split_distance(1, 4, 1, 2) == Fraction(1, 2)
    assert rrrules.split_off(1, 4, 1, 2) == 1


def test_scale_off_of_exactly_one_half_rounds_up():
    average = rrrules.scale_average([6, 6, 6, 7])           # 6.25
    assert average == Fraction(25, 4)
    assert rrrules.scale_off(Fraction(6), average) == 1      # 0.25 x 2 = 0.5
    assert rrrules.scale_off(Fraction(13, 2), average) == 1  # 6.5, the same
    assert rrrules.tenths_text(average) == "6.3"


@pytest.mark.parametrize("value, text", [
    (6, "6.0"), (Fraction(61, 10), "6.1"), (Fraction(181, 30), "6.0"),
    (Fraction(121, 20), "6.1"), (Fraction(19, 3), "6.3"), (10, "10.0"),
])
def test_tenths_text(value, text):
    assert rrrules.tenths_text(value) == text


# --- points ----------------------------------------------------------------

def test_points_table():
    assert rrrules.round_points(0) == 15
    assert rrrules.round_points(3) == 7
    assert rrrules.round_points(10) == 0
    assert rrrules.round_points(14) == 0


def test_final_round_and_a_double_is_times_four():
    assert rrrules.round_points(0, doubled=True, final=True) == 60
    assert rrrules.round_points(2, doubled=True, final=True) == 32
    assert rrrules.round_points(2, final=True) == 16

    entries = doubled(split_entries({"Ama": ("A", 7), "Ben": ("B", 9)},
                                    a=7, b=11, guess=10), "Ama", "Ben")
    result = rrrules.score_round(entries, 18, PIZZA, final=True)
    assert result.final
    assert result.scores["Ama"].points == 60
    assert result.scores["Ben"].points == 32
    assert result.scores["a0"].points == 14                 # 3 off, final only
    assert result.scores["Ama"].line == "+60: bullseye, doubled, final ×2"
    assert result.scores["a0"].line == "+14: three off, final ×2"


def test_a_double_with_nothing_to_double_is_still_spent():
    entries = doubled(split_entries({"Eli": ("A", 18)}, a=7, b=11, guess=7), "Eli")
    result = rrrules.score_round(entries, 18, PIZZA)
    assert result.scores["Eli"].points == 0
    assert result.spent == ("Eli",)


# --- void rounds and refunds (§6, §12) -------------------------------------

def test_nobody_locks_in_the_round_is_void():
    for prompt in (PIZZA, GEESE):
        result = rrrules.score_round([], 12, prompt)
        assert result.void
        assert result.n == 0 and result.m == 12
        assert result.scores == {}
        assert result.spent == ()
        assert result.average is None


def test_only_a_scored_round_spends_doubles():
    """The refund rule: the room charges for exactly `spent`, so a void round
    can never cost a Double, and a scored one costs every Double locked."""
    entries = [Entry("Ama", "A", 2, True), Entry("Ben", "B", 1, False),
               Entry("Chi", "B", 0, True)]
    assert rrrules.score_round(entries, 3, PIZZA).spent == ("Ama", "Chi")
    assert rrrules.score_round([], 3, PIZZA).spent == ()


# --- the other §12 rulings -------------------------------------------------

def test_one_player_locks_in_scores_normally():
    result = rrrules.score_round([Entry("Ama", "B", 0)], 8, PIZZA)
    assert not result.void
    assert result.counts == {"A": 0, "B": 1}
    assert result.scores["Ama"].points == 15
    assert result.with_badge(LONE_VOICE) == []


def test_everyone_on_one_side_has_no_lone_voice():
    entries = [Entry(p, "A", 5) for p in ("Ama", "Ben", "Chi", "Dee", "Eli")]
    result = rrrules.score_round(entries, 5, PIZZA)
    assert result.counts == {"A": 5, "B": 0}
    assert result.with_badge(LONE_VOICE) == []


def test_a_returner_predicts_on_the_bar_of_m_cells():
    """m = 3 when it opened; a fourth player came back and locked. n = 4."""
    entries = [Entry("Ama", "A", 1), Entry("Ben", "A", 2),
               Entry("Chi", "B", 2), Entry("Dee", "B", 3)]
    result = rrrules.score_round(entries, 3, PIZZA)
    assert result.n == 4
    # |2/3 - 2/4| x 4 = 2/3 -> 1 off; |1/3 - 1/2| x 4 = 2/3 -> 1; 3/3 -> 2.
    assert [result.scores[p].off for p in ("Ama", "Ben", "Chi", "Dee")] == [1, 1, 1, 2]
    with pytest.raises(Refused):
        rrrules.make_entry(PIZZA, 3, "Dee", "B", 4)


# --- badges (§7.3) ---------------------------------------------------------

def test_split_lone_voice_is_the_only_player_on_their_side():
    entries = [Entry("Ama", "A", 1), Entry("Ben", "B", 1), Entry("Chi", "B", 1),
               Entry("Dee", "B", 1)]
    result = rrrules.score_round(entries, 4, PIZZA)
    assert result.with_badge(LONE_VOICE) == ["Ama"]
    assert result.scores["Ama"].badges == (BULLSEYE, MIND_READER, LONE_VOICE)


def test_split_two_lockers_one_each_side_is_nobodys_lone_voice():
    entries = [Entry("Ama", "A", 2), Entry("Ben", "B", 1)]
    result = rrrules.score_round(entries, 4, PIZZA)
    assert result.counts == {"A": 1, "B": 1}
    assert result.with_badge(LONE_VOICE) == []


def test_no_lone_voice_on_a_hide_names_prompt():
    hidden = Prompt(kind=SPLIT, text="Ever cheated at cards?", a="Yes", b="No",
                    hide_names=True)
    entries = [Entry("Ama", "A", 1), Entry("Ben", "B", 1), Entry("Chi", "B", 1)]
    result = rrrules.score_round(entries, 3, hidden)
    assert result.with_badge(LONE_VOICE) == []
    assert result.with_badge(BULLSEYE) == ["Ama", "Ben", "Chi"]

    hidden_scale = Prompt(kind=SCALE, text="How nosy are you?", low="Not", high="Very",
                          hide_names=True)
    entries = [Entry(p, ans, Fraction(5)) for p, ans in
               (("Ama", 1), ("Ben", 9), ("Chi", 9), ("Dee", 9))]
    assert rrrules.score_round(entries, 4, hidden_scale).with_badge(LONE_VOICE) == []


def test_scale_lone_voice_needs_the_gap():
    # 3 and 9 around an average of 6: 3.0 away, under RR_OUTLIER_GAP.
    entries = [Entry("Ama", 3, Fraction(6)), Entry("Ben", 9, Fraction(6)),
               Entry("Chi", 6, Fraction(6))]
    result = rrrules.score_round(entries, 3, GEESE)
    assert config.RR_OUTLIER_GAP == 4
    assert result.with_badge(LONE_VOICE) == []


def test_scale_lone_voice_ties_share():
    # 1 and 10 around 5.5: both 4.5 away.
    entries = [Entry(p, ans, Fraction(11, 2)) for p, ans in
               (("Ama", 1), ("Ben", 10), ("Chi", 5), ("Dee", 6))]
    result = rrrules.score_round(entries, 4, GEESE)
    assert result.average == Fraction(11, 2)
    assert result.with_badge(LONE_VOICE) == ["Ama", "Ben"]


def test_scale_with_two_answers_has_no_lone_voice():
    entries = [Entry("Ama", 1, Fraction(5)), Entry("Ben", 10, Fraction(5))]
    assert rrrules.score_round(entries, 3, GEESE).with_badge(LONE_VOICE) == []


def test_mind_reader_ties_share():
    entries = [Entry("Ama", "A", 3), Entry("Ben", "B", 1), Entry("Chi", "B", 1),
               Entry("Dee", "B", 3)]
    result = rrrules.score_round(entries, 4, PIZZA)
    assert result.with_badge(MIND_READER) == ["Ben", "Chi"]
    assert result.with_badge(BULLSEYE) == ["Ben", "Chi"]


def test_mind_reader_without_a_bullseye():
    entries = [Entry("Ama", "A", 3), Entry("Ben", "B", 2), Entry("Chi", "B", 0)]
    result = rrrules.score_round(entries, 3, PIZZA)
    # a = 1: offs 2, 1, 1.
    assert result.with_badge(MIND_READER) == ["Ben", "Chi"]
    assert result.with_badge(BULLSEYE) == []


def test_no_mind_reader_when_nobody_scored():
    # Everybody answered 1; everybody guessed 10.0, 9 away: off 18.
    entries = [Entry(p, 1, Fraction(10), True) for p in ("Ama", "Ben", "Chi")]
    result = rrrules.score_round(entries, 3, GEESE)
    assert all(s.points == 0 for s in result.scores.values())
    assert result.with_badge(MIND_READER) == []
    assert result.spent == ("Ama", "Ben", "Chi")


# --- totals ----------------------------------------------------------------

def test_winners_ties_are_joint():
    assert rrrules.winners({"Ama": 40, "Ben": 52, "Chi": 52}) == ["Ben", "Chi"]
    assert rrrules.winners({}) == []


# --- prompts (§4) ----------------------------------------------------------

def test_make_prompt_cleans_both_kinds():
    split = rrrules.make_prompt({"kind": "split", "text": "  Cats  or dogs? ",
                                 "a": " Cats", "b": "Dogs "})
    assert (split.text, split.a, split.b, split.tag) == ("Cats or dogs?", "Cats", "Dogs", "")
    assert split.as_dict() == {"id": "", "kind": "split", "text": "Cats or dogs?",
                               "a": "Cats", "b": "Dogs", "tag": "", "hide_names": False}

    scale = rrrules.make_prompt({"kind": "scale", "text": "How loud?", "low": "Quiet",
                                 "high": "Loud", "tag": "spicy", "hide_names": True})
    assert (scale.low, scale.high, scale.tag, scale.hide_names) == ("Quiet", "Loud", "spicy", True)
    assert "a" not in scale.as_dict() and scale.as_dict()["high"] == "Loud"


@pytest.mark.parametrize("data, message", [
    ({"kind": "poll", "text": "Q?", "a": "x", "b": "y"}, "Pick Split or Scale."),
    ({"kind": "split", "text": "   ", "a": "x", "b": "y"}, "Write the question first."),
    ({"kind": "split", "text": "Q" * (config.RR_PROMPT_MAX + 1), "a": "x", "b": "y"},
     f"Keep the question to {config.RR_PROMPT_MAX} characters."),
    ({"kind": "split", "text": "Q?", "a": "x"}, "Fill in both sides."),
    ({"kind": "split", "text": "Q?", "a": "x" * (config.RR_SIDE_MAX + 1), "b": "y"},
     f"Keep each side to {config.RR_SIDE_MAX} characters."),
    ({"kind": "split", "text": "Q?", "a": "Yes", "b": " yes "},
     "The two sides say the same thing."),
    ({"kind": "scale", "text": "Q?", "low": "x", "high": ""},
     "Label both ends of the scale."),
    ({"kind": "scale", "text": "Q?", "low": "x", "high": "y" * (config.RR_SIDE_MAX + 1)},
     f"Keep each label to {config.RR_SIDE_MAX} characters."),
    ({"kind": "scale", "text": "Q?", "low": "Meh", "high": "MEH"},
     "The two ends say the same thing."),
    ({"kind": "split", "text": "Q?", "a": "x", "b": "y", "tag": "rude"},
     "A deck tag is one of family, spicy."),
    ({"kind": "split", "text": "Q?", "a": "x", "b": "y", "hide_names": "yes"},
     "Hide names is on or off."),
    ("not a mapping", "A prompt is a question and its two sides or ends."),
])
def test_prompt_problems(data, message):
    assert rrrules.prompt_problem(data) == message
    with pytest.raises(Refused, match=message.replace(".", r"\.")):
        rrrules.make_prompt(data)


def test_prompt_limits_are_inclusive():
    rrrules.make_prompt({"kind": "split", "text": "Q" * config.RR_PROMPT_MAX,
                         "a": "x" * config.RR_SIDE_MAX, "b": "y" * config.RR_SIDE_MAX})


# --- answers, predictions and Doubles --------------------------------------

@pytest.mark.parametrize("answer, ok", [
    ("A", True), ("b", True), (" B ", True), ("C", False), ("", False), (1, False), (None, False),
])
def test_split_answers(answer, ok):
    assert (rrrules.answer_problem(SPLIT, answer) is None) == ok


@pytest.mark.parametrize("answer, ok", [
    (1, True), (10, True), (0, False), (11, False), (5.0, False), ("5", False), (True, False),
])
def test_scale_answers(answer, ok):
    assert (rrrules.answer_problem(SCALE, answer) is None) == ok


@pytest.mark.parametrize("prediction, ok", [
    (0, True), (18, True), (-1, False), (19, False), (7.0, False), ("7", False), (False, False),
])
def test_split_predictions(prediction, ok):
    assert (rrrules.prediction_problem(SPLIT, prediction, 18) is None) == ok


@pytest.mark.parametrize("prediction, exact", [
    (1, Fraction(1)), (10, Fraction(10)), (1.0, Fraction(1)), (6.3, Fraction(63, 10)),
    (6.300000000000001, Fraction(63, 10)), ("6.3", Fraction(63, 10)),
    (" 7.40 ", Fraction(37, 5)), (Decimal("2.5"), Fraction(5, 2)), (Fraction(9, 2), Fraction(9, 2)),
    (6.35, None), (0.9, None), (10.1, None), (0, None), (11, None), (True, None),
    (float("nan"), None), (float("inf"), None), (Decimal("Infinity"), None),
    (Decimal("NaN"), None), ("1e999999999", None), ("abc", None), ("6,3", None),
    ("1/3", None), (None, None), ([6], None),
])
def test_scale_predictions(prediction, exact):
    assert rrrules.scale_prediction(prediction) == exact
    assert (rrrules.prediction_problem(SCALE, prediction, 10) is None) == (exact is not None)


def test_doubles():
    assert rrrules.double_problem(False, 0) is None
    assert rrrules.double_problem(True, 1) is None
    assert rrrules.double_problem(True, 0) == "You have no Doubles left."
    assert rrrules.double_problem(1, 2) == "A Double is on or off."


def test_make_entry_canonicalises_and_refuses():
    entry = rrrules.make_entry(PIZZA, 18, "Ama", "a", 7, True, doubles_left=2)
    assert entry == Entry("Ama", "A", 7, True)

    with pytest.raises(Refused, match="Pick A or B"):
        rrrules.make_entry(PIZZA, 18, "Ama", None, 7)
    with pytest.raises(Refused, match="from 0 to 18"):
        rrrules.make_entry(PIZZA, 18, "Ama", "A", None)
    # A Double is never free by default.
    with pytest.raises(Refused, match="no Doubles left"):
        rrrules.make_entry(PIZZA, 18, "Ama", "A", 7, True)
    with pytest.raises(Refused, match="Pick a number from 1 to 10"):
        rrrules.make_entry(GEESE, 10, "Ama", 0, 5.0)


def test_score_round_rejects_a_room_bug():
    with pytest.raises(ValueError):
        rrrules.score_round([Entry("Ama", "A", 1), Entry("Ama", "B", 1)], 3, PIZZA)
    with pytest.raises(ValueError):
        rrrules.score_round([Entry("Ama", "a", 1)], 3, PIZZA)      # not canonical
    with pytest.raises(ValueError):
        rrrules.score_round([Entry("Ama", "A", 4)], 3, PIZZA)      # beyond m
    with pytest.raises(ValueError):
        rrrules.score_round([Entry("Ama", 5, 5.0)], 3, PIZZA)      # a Scale entry
    with pytest.raises(ValueError):
        rrrules.score_round([], 0, PIZZA)


# --- the deck --------------------------------------------------------------

def test_the_deck_loads_and_is_shaped_as_promised():
    deck = rrrules.load_deck()
    splits = [p for p in deck if p.kind == SPLIT]
    spicy = [p for p in deck if p.tag == "spicy"]

    assert 140 <= len(deck) <= 170
    assert 0.6 <= len(splits) / len(deck) <= 0.72          # about two thirds
    assert 15 <= len(spicy) <= 25                          # about 20
    assert {p.tag for p in deck} == set(config.PARTY_DECK_TAGS)
    assert all(p.text.endswith("?") for p in deck)
    assert len({p.id for p in deck}) == len(deck)
    assert deck[0].id == "deck-001"
    assert not any(p.hide_names for p in deck)
    for p in deck:
        assert rrrules.prompt_problem(p.as_dict()) is None
        assert rrrules.make_prompt(p.as_dict()) == p


def test_the_deck_file_has_exactly_the_documented_keys():
    raw = json.loads(rrrules.DECK_PATH.read_text(encoding="utf-8"))
    for item in raw:
        if item["kind"] == SPLIT:
            assert set(item) == {"kind", "text", "a", "b", "tag"}
        else:
            assert set(item) == {"kind", "text", "low", "high", "tag"}


@pytest.mark.parametrize("bad, message", [
    ({"kind": "split", "text": "Q?", "a": "x", "b": "y"}, "keys are"),
    ({"kind": "split", "text": "Q?", "a": "x", "b": "y", "tag": "fun"}, "tag is one of"),
    ({"kind": "split", "text": "Q?", "a": "x", "b": "x", "tag": "family"}, "same thing"),
    ({"kind": "scale", "text": "Q?", "a": "x", "b": "y", "tag": "family"}, "keys are"),
    ({"kind": "poll", "text": "Q?", "tag": "family"}, "kind is split or scale"),
])
def test_a_bad_deck_is_refused_by_name(tmp_path, bad, message):
    good = {"kind": "split", "text": "Cats or dogs?", "a": "Cats", "b": "Dogs", "tag": "family"}
    path = tmp_path / "deck.json"
    path.write_text(json.dumps([good, bad]), encoding="utf-8")
    with pytest.raises(ValueError, match=f"prompt 2: .*{message}"):
        rrrules.load_deck(path)


def test_a_deck_with_a_question_twice_is_refused(tmp_path):
    good = {"kind": "split", "text": "Cats or dogs?", "a": "Cats", "b": "Dogs", "tag": "family"}
    path = tmp_path / "deck.json"
    path.write_text(json.dumps([good, {**good, "text": "cats  or DOGS?"}]), encoding="utf-8")
    with pytest.raises(ValueError, match="twice"):
        rrrules.load_deck(path)
