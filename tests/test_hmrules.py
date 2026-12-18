"""HIVE MIND rules (backend/hmrules.py), checked against docs/HIVE_MIND.md.

The worked examples of §11 are reproduced number for number. If one of these
fails, the rule is wrong, not the test.
"""

from __future__ import annotations

import json
import random

import pytest

from backend import config, hmrules, wordlist
from backend.hmrules import Answer, Sort, SortRefused


def answers(*texts: tuple[str, str]) -> list[Answer]:
    """Answers from (player, text) pairs, saved in the order given."""
    return [Answer(player, text, saved_at=float(i)) for i, (player, text) in enumerate(texts)]


def points(result: hmrules.RoundResult) -> dict[str, int]:
    return {p: s.points for p, s in result.scores.items()}


# --- §5.1, one answer -------------------------------------------------------

def test_an_answer_is_one_line_of_text_within_the_limit():
    assert hmrules.answer_problem("Pepperoni") is None
    assert hmrules.answer_problem("x" * config.HM_ANSWER_MAX) is None
    assert hmrules.answer_problem("x" * (config.HM_ANSWER_MAX + 1))
    assert hmrules.answer_problem("   ")
    assert hmrules.answer_problem("?!")              # nothing left once normalised
    assert hmrules.answer_problem(["milk", "eggs"])  # one answer, not a list
    assert hmrules.answer_problem(None)


def test_tidy_keeps_what_was_typed_but_not_the_mess_around_it():
    assert hmrules.tidy("  Ice \t cream\n") == "Ice cream"
    assert hmrules.tidy("milk\x00") == "milk"
    assert hmrules.tidy("Jalapeño!") == "Jalapeño!"


# --- §5.2, normal forms and keys ------------------------------------------

@pytest.mark.parametrize("typed, normal", [
    ("Pepperoni!", "pepperoni"),
    ("PEPPERONI", "pepperoni"),
    ("jalapeño", "jalapeno"),
    ("the Beatles", "beatles"),
    ("The", "the"),                       # an article alone is the answer
    ("An apple", "apple"),
    ("Salt & Vinegar", "salt and vinegar"),
    ("  Ice-Cream ", "ice cream"),
    ("Straße", "strasse"),
    ("McDonald's", "mcdonald s"),
])
def test_normal_form(typed, normal):
    assert hmrules.normal_form(typed) == normal


@pytest.mark.parametrize("spelling, expected", [
    ("cheeses", {"cheeses", "cheese", "chees"}),
    ("boxes", {"boxes", "box", "boxe"}),
    ("glasses", {"glasses", "glasse", "glass"}),
    ("berries", {"berries", "berrie", "berry"}),
    ("mushrooms", {"mushrooms", "mushroom"}),
    ("ties", {"ties", "tie"}),             # ies only becomes y past four letters
    ("glass", {"glass"}),                  # no s dropped after an s
    ("is", {"is"}),                        # nothing under two letters
    ("ice creams", {"ice creams", "ice cream"}),
])
def test_plural_keys(spelling, expected):
    assert hmrules.keys(spelling) == expected


def test_letters_only_form():
    assert hmrules.letters_only("ice cream") == "icecream"
    assert hmrules.loose_keys("ice creams") == {"icecreams", "icecream"}


def test_real_means_every_word_is_known():
    assert hmrules.is_real("ice cream")
    assert not hmrules.is_real("icecream")
    assert not hmrules.is_real("burna boy")
    assert hmrules.is_real("plan b")           # single letters count
    assert hmrules.is_real("mcdonald s") is False
    assert hmrules.is_real("1984")             # a number is never a typo
    assert hmrules.is_real("24 carrots")
    assert not hmrules.is_real("7up")          # letters and digits mixed: a brand


# --- typos ------------------------------------------------------------------

def test_distance_counts_damerau_edits_up_to_the_limit():
    assert hmrules.distance("mushroom", "mushroom", 2) == 0
    assert hmrules.distance("mushrom", "mushroom", 2) == 1      # deletion
    assert hmrules.distance("theatre", "theater", 2) == 1       # swap
    assert hmrules.distance("beer", "bear", 2) == 1             # substitution
    assert hmrules.distance("abcdef", "badcfe", 3) == 3
    assert hmrules.distance("cat", "elephant", 2) == 3          # capped at limit + 1
    assert hmrules.distance("kitten", "sitting", 1) == 2


def test_distance_one_is_exactly_the_dictionarys_edits1():
    for word in ("mushroom", "yoghurt", "ab"):
        for near in wordlist.edits1(word):
            assert hmrules.distance(word, near, 2) == 1
    for word in ("ab", "cat"):
        once = wordlist.edits1(word)
        for near in once:
            for far in wordlist.edits1(near):
                if far != word and far not in once:
                    assert hmrules.distance(word, far, 1) == 2   # more than one


def test_typo_allowance_follows_the_config():
    assert hmrules.typo_allowance(config.HM_FUZZY_MIN_LENGTH - 1) == 0
    assert hmrules.typo_allowance(config.HM_FUZZY_MIN_LENGTH) == 1
    assert hmrules.typo_allowance(config.HM_FUZZY_LONG_LENGTH - 1) == 1
    assert hmrules.typo_allowance(config.HM_FUZZY_LONG_LENGTH) == 2


# --- §5.2, the automatic grouping ------------------------------------------

def grouped(*spellings: str) -> tuple[tuple[str, ...], ...]:
    return hmrules.group_spellings(hmrules.normal_form(s) for s in spellings)


def test_a_typo_joins_the_word():
    assert grouped("mushrom", "mushroom") == (("mushrom", "mushroom"),)
    assert grouped("mushrom", "Mushrooms") == (("mushrom", "mushrooms"),)


def test_a_typo_in_a_name_joins_the_name():
    assert grouped("Burna Boy", "burna boi") == (("burna boi", "burna boy"),)


def test_spaces_do_not_split_an_answer():
    assert grouped("ice cream", "icecream", "Ice-creams") == \
        (("ice cream", "ice creams", "icecream"),)


def test_plurals_join_their_singular():
    assert grouped("glasses", "glass") == (("glass", "glasses"),)
    assert grouped("berries", "berry") == (("berries", "berry"),)


def test_two_real_words_stay_apart():
    assert grouped("beer", "bear") == (("bear",), ("beer",))
    assert grouped("plant", "plane") == (("plane",), ("plant",))     # a letter changed
    assert grouped("night", "light") == (("light",), ("night",))
    assert grouped("grey", "gray") == (("gray",), ("grey",))
    assert grouped("plane", "planet") == (("plane",), ("planet",))   # added at the end
    assert grouped("range", "orange") == (("orange",), ("range",))   # added at the start


@pytest.mark.parametrize("one, other", [
    ("yoghurt", "yogurt"), ("peperoni", "pepperoni"), ("colour", "color"),
    ("travelling", "traveling"), ("judgement", "judgment"),
    ("centre", "center"), ("theatre", "theater"), ("metre", "meter"), ("fibre", "fiber"),
    ("centres", "center"), ("theatre tickets", "theater ticket"),
])
def test_two_spellings_of_one_word_merge_on_their_own(one, other):
    assert wordlist.is_word(one.split()[0]) and wordlist.is_word(other.split()[0])
    assert len(grouped(one, other)) == 1
    assert hmrules.suggestions(grouped(one, other)) == ()


@pytest.mark.parametrize("one, other", [
    ("planet", "plant"), ("choose", "chose"), ("desert", "dessert"), ("money", "monkey"),
])
def test_the_known_cost_some_different_words_merge_too(one, other):
    # One inner letter apart, like a spelling: the host splits these (§5.2).
    assert len(grouped(one, other)) == 1


def test_a_swap_is_only_suggested():
    for one, other in (("angel", "angle"), ("dairy", "diary"), ("trial", "trail"),
                       ("causal", "casual")):
        groups = grouped(one, other)
        assert len(groups) == 2
        assert hmrules.suggestions(groups) == (tuple(sorted((one, other))),)


def test_short_answers_only_match_exactly():
    assert grouped("cat", "cot") == (("cat",), ("cot",))


def test_numbers_are_never_typos_of_each_other():
    assert grouped("1984", "1985") == (("1984",), ("1985",))
    assert grouped("iphone 15", "iphone 16") == (("iphone 15",), ("iphone 16",))
    assert grouped("7up", "7 Up") == (("7 up", "7up"),)


def test_the_chain_guard_never_joins_two_real_words_through_a_typo():
    # `planr` is one typo from both; it joins one of them and never both.
    groups = grouped("plane", "planr", "plant")
    assert ("plant",) in groups
    assert not any({"plane", "plant"} <= set(g) for g in groups)


def test_the_chain_guard_never_joins_two_real_words_through_a_variant():
    # planet and plant are one inner letter apart and merge; plane is not
    # near plant (a letter changed) or planet (a letter added at the end).
    assert grouped("plane", "planet", "plant") == (("plane",), ("planet", "plant"))
    # beanch is a variant of both beach and bench, which are different words.
    groups = grouped("beach", "beanch", "bench")
    assert not any({"beach", "bench"} <= set(g) for g in groups)
    assert hmrules.suggestions(groups) == ()


def test_the_chain_guard_keeps_drifting_typos_apart_and_suggests_them():
    # whizkid and wizkd are each one typo from wizkid but two from each other.
    groups = grouped("wizkid", "wizkd", "whizkid")
    assert groups == (("whizkid", "wizkid"), ("wizkd",))
    assert hmrules.suggestions(groups) == (("wizkd", "wizkid"),)


def test_the_grouping_ignores_the_order_answers_came_in():
    spellings = ["mushrom", "mushroom", "plane", "planr", "plant", "planet", "wizkid",
                 "wizkd", "whizkid", "ice cream", "icecream", "beer", "bear",
                 "yoghurt", "yogurt", "centre", "center", "angel", "angle"]
    expected = hmrules.group_spellings(spellings)
    for seed in range(20):
        random.Random(seed).shuffle(spellings)
        assert hmrules.group_spellings(spellings) == expected


# --- suggestions --------------------------------------------------------------

def test_what_is_left_to_suggest_is_swaps_and_guarded_typos():
    assert hmrules.suggestions(grouped("casual", "causal")) == (("casual", "causal"),)
    assert hmrules.suggestions(grouped("wizkid", "wizkd", "whizkid")) == (("wizkd", "wizkid"),)


def test_suggestions_stay_conservative():
    assert hmrules.suggestions(grouped("beer", "bear")) == ()        # too short
    assert hmrules.suggestions(grouped("plane", "planet")) == ()     # letter added at the end
    assert hmrules.suggestions(grouped("range", "orange")) == ()     # letter added at the start
    assert hmrules.suggestions(grouped("night", "light")) == ()      # a letter changed
    assert hmrules.suggestions(grouped("plant", "plane")) == ()
    assert hmrules.suggestions(grouped("plane", "planr", "plant")) == ()
    assert hmrules.suggestions(grouped("plane", "planet", "plant")) == ()


# --- §0, the points table -------------------------------------------------

@pytest.mark.parametrize("size, unique", [(1, 10), (2, 8), (3, 6), (4, 4), (5, 2),
                                          (6, 0), (7, 0), (20, 0)])
def test_uniqueness_points(size, unique):
    assert hmrules.uniqueness_points(size) == unique


@pytest.mark.parametrize("size, total", [(2, 10), (3, 9), (4, 8), (5, 7), (6, 6),
                                         (10, 10), (20, 20)])
def test_the_hive_adds_one_per_player(size, total):
    assert hmrules.uniqueness_points(size) + hmrules.hive_points(size, True) == total


def test_a_round_with_one_group_of_each_size_up_to_six():
    fruit = ("apple", "banana", "cherry", "grape", "lemon", "mango")
    texts = [(f"p{size}_{i}", fruit[size - 1]) for size in range(1, 7) for i in range(size)]
    result = hmrules.score_round(answers(*texts), Sort.of(answers(*texts)))
    by_size = {s.size: s for s in result.scores.values()}
    assert {size: s.unique for size, s in by_size.items()} == \
        {1: 10, 2: 8, 3: 6, 4: 4, 5: 2, 6: 0}
    assert {size: s.hive for size, s in by_size.items()} == \
        {1: 0, 2: 0, 3: 0, 4: 0, 5: 0, 6: 6}
    assert {size: s.points for size, s in by_size.items()} == \
        {1: 10, 2: 8, 3: 6, 4: 4, 5: 2, 6: 6}
    assert result.hive == ("mango",)


# --- §11, the worked examples ---------------------------------------------

EXAMPLE_A = answers(("Ama", "Pepperoni"), ("Ben", "pepperoni"), ("Chi", "PEPPERONI!"),
                    ("Dee", "Mushrooms"), ("Eli", "mushrom"), ("Fay", "jalapeño"))


def test_example_a_a_round():
    sort = Sort.of(EXAMPLE_A)
    result = hmrules.score_round(EXAMPLE_A, sort)
    assert points(result) == {"Ama": 9, "Ben": 9, "Chi": 9, "Dee": 8, "Eli": 8, "Fay": 10}
    assert [g.label for g in result.groups] == ["jalapeño", "Mushrooms", "Pepperoni"]
    assert result.hive == ("pepperoni",)
    assert result.scores["Ama"].line == "Pepperoni, 3 of you: 6 + 3 for the hive = 9"
    assert result.scores["Eli"].line == "Mushrooms, 2 of you: 8"
    assert result.scores["Fay"].line == "jalapeño, nobody else: 10"


EXAMPLE_B = answers(("Ama", "Milk"), ("Ben", "milk"), ("Chi", "MILK"), ("Dee", "milk."),
                    ("Eli", "Milk!"), ("Fay", "milk"), ("Gus", "milk"), ("Hal", "butter"),
                    ("Ife", "Butter"), ("Jo", "buter"), ("Kai", "a sense of regret"),
                    ("Lu", "asdfgh"))


def test_example_b_a_big_hive_and_a_strike():
    sort = Sort.of(EXAMPLE_B)
    assert sort.is_marked("asdfgh")
    sort.strike("asdfgh")
    result = hmrules.score_round(EXAMPLE_B, sort)
    assert points(result) == {
        "Ama": 7, "Ben": 7, "Chi": 7, "Dee": 7, "Eli": 7, "Fay": 7, "Gus": 7,
        "Hal": 6, "Ife": 6, "Jo": 6, "Kai": 10, "Lu": 0,
    }
    assert [g.label for g in result.groups] == ["a sense of regret", "butter", "milk"]
    assert result.scores["Ama"].line == "milk, 7 of you: 0 + 7 for the hive = 7"
    assert result.scores["Lu"].struck and result.scores["Lu"].group is None
    assert result.scores["Lu"].line == "asdfgh: struck, 0"
    assert [a.player for a in result.struck] == ["Lu"]


EXAMPLE_C = answers(("Ama", "Apple"), ("Ben", "apples"), ("Chi", "aple"), ("Dee", "Banana"),
                    ("Eli", "banana"), ("Fay", "bananna"), ("Gus", "mango"), ("Hal", "durian"))


def test_example_c_the_final_round_and_a_split_hive():
    sort = Sort.of(EXAMPLE_C)
    result = hmrules.score_round(EXAMPLE_C, sort, final=True)
    assert points(result) == {"Ama": 18, "Ben": 18, "Chi": 18, "Dee": 18, "Eli": 18,
                              "Fay": 18, "Gus": 20, "Hal": 20}
    assert result.hive == ("aple", "banana")
    assert [[g.label for g in step] for step in result.steps] == \
        [["durian", "mango"], ["Apple", "Banana"]]
    assert result.scores["Ama"].line == "Apple, 3 of you: (6 + 3 for the hive) × 2 = 18"
    assert result.scores["Gus"].line == "mango, nobody else: 10 × 2 = 20"
    assert all(s.multiplier == config.HM_FINAL_MULTIPLIER for s in result.scores.values())


EXAMPLE_D = answers(("Ama", "butter"), ("Ben", "Cheese"), ("Chi", "Coke"), ("Dee", "cream"),
                    ("Eli", "ice cream"), ("Fay", "Icecream"), ("Gus", "milk"),
                    ("Hal", "yoghurt"), ("Ife", "yogurt"), ("Jo", "halloumi"),
                    ("Kai", "asdf"), ("Lu", "Milk"))


def test_example_d_the_sort():
    sort = Sort.of(EXAMPLE_D)
    view = sort.public()
    assert [c["label"] for c in view["chips"]] == [
        "asdf", "butter", "cheese", "coke", "cream", "halloumi", "ice cream",
        "milk", "yoghurt"]
    stacked = {c["label"]: c["spellings"] for c in view["chips"] if len(c["spellings"]) > 1}
    assert stacked == {"ice cream": ["ice cream", "icecream"], "yoghurt": ["yoghurt", "yogurt"]}
    assert [c["label"] for c in view["chips"] if c["marked"]] == ["asdf", "halloumi"]
    assert view["suggestions"] == []

    sort.strike("asdf")
    sort.strike("coke")

    result = hmrules.score_round(EXAMPLE_D, sort)
    assert points(result) == {
        "Ama": 10, "Ben": 10, "Chi": 0, "Dee": 10, "Eli": 10, "Fay": 10,
        "Gus": 10, "Hal": 10, "Ife": 10, "Jo": 10, "Kai": 0, "Lu": 10,
    }
    assert result.hive == ("ice cream", "milk", "yoghurt")
    assert result.scores["Hal"].line == "yoghurt, 2 of you: 8 + 2 for the hive = 10"


# --- scoring rulings -------------------------------------------------------

def test_no_hive_when_nobody_shares():
    round_ = answers(("Ama", "kiwi"), ("Ben", "lime"), ("Chi", "plum"))
    result = hmrules.score_round(round_, Sort.of(round_))
    assert result.hive == ()
    assert points(result) == {"Ama": 10, "Ben": 10, "Chi": 10}
    assert len(result.steps) == 1


def test_struck_answers_are_in_no_group_and_do_not_make_a_hive():
    round_ = answers(("Ama", "asdf"), ("Ben", "asdf"), ("Chi", "asdf"), ("Dee", "kiwi"))
    sort = Sort.of(round_)
    sort.strike("asdf")
    result = hmrules.score_round(round_, sort)
    assert points(result) == {"Ama": 0, "Ben": 0, "Chi": 0, "Dee": 10}
    assert result.hive == ()
    assert [g.id for g in result.groups] == ["kiwi"]


def test_everything_struck_scores_nothing():
    round_ = answers(("Ama", "asdf"), ("Ben", "qwerty"))
    sort = Sort.of(round_)
    sort.strike("asdf")
    sort.strike("qwerty")
    result = hmrules.score_round(round_, sort, players=["Ama", "Ben", "Chi"])
    assert result.groups == () and result.steps == () and result.hive == ()
    assert points(result) == {"Ama": 0, "Ben": 0, "Chi": 0}
    assert result.scores["Chi"].line == "No answer: 0"


def test_one_answer_per_player():
    round_ = answers(("Ama", "kiwi"), ("Ama", "lime"))
    with pytest.raises(ValueError):
        hmrules.score_round(round_, Sort.of(round_))


def test_the_label_prefers_a_real_spelling_then_the_commonest_then_the_earliest():
    assert hmrules.reveal_label(answers(("a", "mushrom"), ("b", "mushrom"),
                                        ("c", "mushroom"))) == "mushroom"
    assert hmrules.reveal_label(answers(("a", "Burna Boy"), ("b", "burna boi"),
                                        ("c", "burna boi"))) == "burna boi"
    assert hmrules.reveal_label(answers(("a", "Pepperoni"), ("b", "pepperoni"))) == "Pepperoni"
    assert hmrules.reveal_label([Answer("a", "pepperoni", 5.0),
                                 Answer("b", "Pepperoni", 1.0)]) == "Pepperoni"


# --- §8, the reveal order --------------------------------------------------

def test_the_reveal_goes_lone_answers_then_up_by_size_then_the_hive():
    texts = [("a1", "kiwi"), ("a2", "lime"),
             ("b1", "grape"), ("b2", "grape"),
             ("c1", "lemon"), ("c2", "lemon"), ("c3", "lemon"),
             ("d1", "melon"), ("d2", "melon"), ("d3", "melon"), ("d4", "melon")]
    round_ = answers(*texts)
    result = hmrules.score_round(round_, Sort.of(round_))
    assert [[g.id for g in step] for step in result.steps] == \
        [["kiwi", "lime"], ["grape"], ["lemon"], ["melon"]]
    assert [g.id for g in result.groups] == ["kiwi", "lime", "grape", "lemon", "melon"]
    assert result.hive == ("melon",)


# --- §8, the sort -----------------------------------------------------------

def test_merge_split_strike_and_undo():
    sort = Sort(["cream", "ice cream", "icecream", "kefir", "milk", "yoghurt", "yogurt"])
    auto = sort.public()
    assert sort.chips() == ("cream", "ice cream", "kefir", "milk", "yoghurt")
    assert sort.members("yoghurt") == ("yoghurt", "yogurt")
    assert not sort.can_undo

    sort.merge("yoghurt", "kefir")
    assert sort.members("kefir") == ("kefir", "yoghurt", "yogurt")
    sort.merge("cream", "ice cream")
    assert sort.chip_of("icecream") == "cream"
    sort.split("cream", "cream")
    assert sort.members("ice cream") == ("ice cream", "icecream")
    sort.strike("milk")
    assert sort.is_struck("milk")
    sort.unstrike("milk")
    sort.split("ice cream")
    sort.split("kefir", "kefir")
    assert sort.chips() == ("cream", "ice cream", "icecream", "kefir", "milk", "yoghurt")

    for _ in range(7):
        sort.undo()
    assert sort.public() == auto
    with pytest.raises(SortRefused):
        sort.undo()


def test_moves_that_do_not_apply_are_refused_and_change_nothing():
    sort = Sort(["cream", "milk", "asdf"])
    sort.strike("asdf")
    before = sort.public()
    for move in (lambda: sort.merge("milk", "milk"),
                 lambda: sort.merge("milk", "nope"),
                 lambda: sort.merge("milk", "asdf"),      # struck: unstrike first
                 lambda: sort.split("milk"),              # nothing merged
                 lambda: sort.split("milk", "cream"),
                 lambda: sort.strike("asdf"),
                 lambda: sort.unstrike("milk")):
        with pytest.raises(SortRefused):
            move()
    assert sort.public() == before


def test_a_split_keeps_the_strike_and_the_sort_decides_the_groups():
    round_ = answers(("Ama", "angel"), ("Ben", "angle"), ("Chi", "milk"))
    sort = Sort.of(round_)
    assert points(hmrules.score_round(round_, sort)) == {"Ama": 10, "Ben": 10, "Chi": 10}
    assert hmrules.score_round(round_, sort).hive == ()
    sort.merge("angel", "angle")
    assert points(hmrules.score_round(round_, sort)) == {"Ama": 10, "Ben": 10, "Chi": 10}
    assert hmrules.score_round(round_, sort).hive == ("angel",)
    sort.strike("angel")
    sort.split("angel", "angle")
    assert sort.is_struck("angel") and sort.is_struck("angle")
    assert sort.groups() == (("milk",),)


def test_the_host_splits_a_wrong_automatic_merge_in_plain_sight():
    round_ = answers(("Ama", "planet"), ("Ben", "plant"), ("Chi", "Planets"))
    sort = Sort.of(round_)
    assert sort.public()["chips"][0]["spellings"] == ["planet", "planets", "plant"]
    assert hmrules.score_round(round_, sort).scores["Ben"].size == 3
    sort.split("planet", "plant")
    assert sort.chips() == ("planet", "plant")
    assert points(hmrules.score_round(round_, sort)) == {"Ama": 10, "Ben": 10, "Chi": 10}
    sort.undo()
    assert sort.chips() == ("planet",)


def test_a_suggestion_comes_back_with_undo_and_goes_with_a_strike():
    sort = Sort(["dairy", "diary"])
    assert list(sort.open_suggestions()) == [("dairy", "diary")]
    sort.merge("dairy", "diary")
    assert sort.open_suggestions() == {}
    sort.undo()
    assert list(sort.open_suggestions()) == [("dairy", "diary")]
    sort.strike("diary")
    assert sort.open_suggestions() == {}


# --- §9, the public sort view leaks nothing --------------------------------

def test_the_sort_view_depends_only_on_the_distinct_answers():
    one = answers(("Ama", "Milk"), ("Ben", "milk"), ("Chi", "MILK!"), ("Dee", "yoghurt"),
                  ("Eli", "yogurt"), ("Fay", "Halloumi"), ("Gus", "milk"), ("Hal", "trial"),
                  ("Ife", "trail"), ("Jo", "trail"))
    other = answers(("Zed", "halloumi"), ("Yas", "YOGURT"), ("Xan", "Yoghurt"),
                    ("Wil", "milk"), ("Vi", "Trial"), ("Ul", "TRAIL!"))
    first, second = Sort.of(one), Sort.of(other)
    assert first.public() == second.public()
    assert first.public()["suggestions"] == [{"a": "trail", "b": "trial",
                                              "spellings": ["trail", "trial"]}]
    for sort in (first, second):
        sort.merge("trail", "trial")
        sort.strike("halloumi")
    assert first.public() == second.public()


def test_the_sort_view_carries_no_names_counts_or_save_order():
    round_ = answers(("Ama", "milk"), ("Ben", "milk"), ("Chi", "Ama's cake"),
                     ("Dee", "yoghurt"), ("Eli", "yogurt"))
    view = Sort.of(round_).public()
    text = json.dumps(view)
    for name in ("Ben", "Chi", "Dee", "Eli"):
        assert name not in text
    assert "Ama's" not in text                   # spellings are normal forms
    assert set(view) == {"chips", "suggestions", "can_undo"}
    for chip in view["chips"]:
        assert set(chip) == {"id", "label", "spellings", "struck", "marked"}
        assert chip["id"] == chip["spellings"][0]
        assert chip["spellings"] == sorted(chip["spellings"])
    assert [c["label"] for c in view["chips"]] == sorted(c["label"] for c in view["chips"])
    reversed_view = Sort.of(list(reversed(round_))).public()
    assert reversed_view == view


def test_the_sort_label_never_says_which_spelling_was_commoner():
    few = Sort.of(answers(("a", "mushrooms"), ("b", "mushroom"), ("c", "mushroom")))
    many = Sort.of(answers(("a", "mushrooms"), ("b", "mushrooms"), ("c", "mushroom")))
    assert few.public() == many.public()
    assert few.label("mushroom") == "mushroom"


# --- §4, the deck -----------------------------------------------------------

def test_the_deck_loads_and_is_fit_to_play():
    deck = hmrules.load_deck()
    assert 140 <= len(deck) <= 160
    spicy = [p for p in deck if p.tag == "spicy"]
    assert 15 <= len(spicy) <= 25
    assert {p.tag for p in deck} == set(config.PARTY_DECK_TAGS)
    assert all(len(p.text) <= config.HM_PROMPT_MAX for p in deck)
    assert all(p.text.startswith("Name ") for p in deck)
    assert len({hmrules.normal_form(p.text) for p in deck}) == len(deck)


@pytest.mark.parametrize("content", [
    '{"text": "Name a fruit", "tag": "family"}',
    '[{"text": "Name a fruit", "tag": "mild"}]',
    '[{"text": "Name a fruit"}]',
    '[{"text": "Name a fruit", "tag": "family", "by": "Ama"}]',
    '[{"text": "", "tag": "family"}]',
    '[{"text": "' + "x" * (config.HM_PROMPT_MAX + 1) + '", "tag": "family"}]',
    '[{"text": "Name a fruit", "tag": "family"}, {"text": "name a FRUIT", "tag": "spicy"}]',
])
def test_a_bad_deck_is_refused(tmp_path, content):
    path = tmp_path / "deck.json"
    path.write_text(content, encoding="utf-8")
    with pytest.raises(ValueError):
        hmrules.load_deck(path)
