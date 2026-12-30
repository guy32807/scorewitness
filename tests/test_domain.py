from itertools import product

import pytest
from hypothesis import given
from hypothesis import strategies as st

from scorewitness.domain.answers import extract, normalize
from scorewitness.domain.benchmark import Benchmark, Case
from scorewitness.domain.fingerprint import fingerprint
from scorewitness.domain.recipe import MAX_STEPS, Agree, Ask, Done, InvalidRecipe, Recipe, Step, Take, Vote
from scorewitness.domain.statistics import compare, frontier, holm, wilson


@pytest.mark.parametrize(
    ("text", "answer"),
    [
        ("Step 1: add.\nANSWER: 45", "45"),
        ("**Answer:** Tuesday.", "tuesday"),
        ("**ANSWER: Tuesday**", "tuesday"),
        ("**Answer:** ANSWER: $54", "54"),
        ("answer = $1,250.00", "1250"),
        ("ANSWER: 3\nWait.\nANSWER: 4", "4"),
        (r"So \[ \boxed{45} \]", "45"),
        (r"ANSWER: \boxed{\text{Elif}}", "elif"),
        ("The last is Elif", None),
        ("ANSWER:", None),
        ("", None),
    ],
)
def test_finds_the_marked_answer_and_never_guesses(text: str, answer: str | None):
    assert extract(text) == answer


@given(st.text())
def test_normalizing_twice_changes_nothing_for_plain_words(text: str):
    plain = "".join(c for c in text if c.isalpha() or c == " ")
    assert normalize(normalize(plain)) == normalize(plain)


def test_a_case_is_graded_by_its_marked_answer():
    case = Case("c", "f", "Q?", "Tuesday")
    assert case.grade("ANSWER: tuesday")
    assert not case.grade("It's Tuesday")


@given(st.dictionaries(st.text(), st.integers()))
def test_a_fingerprint_ignores_the_order_of_keys(value: dict[str, int]):
    assert fingerprint(value) == fingerprint(dict(reversed(value.items())))


def test_a_changed_answer_makes_another_benchmark():
    case = Case("c", "f", "Q?", "4")
    other = Case("c", "f", "Q?", "5")
    assert Benchmark("b", "B", (case,)).fingerprint != Benchmark("b", "B", (other,)).fingerprint
    assert Benchmark("b", "B", (case,)).fingerprint == Benchmark("b", "New title", (case,)).fingerprint


# --- recipes


def step(name: str, *reads: str) -> Step:
    return Step(name, "model", "Do it.", reads)


@pytest.mark.parametrize(
    ("steps", "result", "message"),
    [
        ((), Take("a"), "between 1 and"),
        (tuple(step(f"s{n}") for n in range(MAX_STEPS + 1)), Take("s0"), "between 1 and"),
        ((step("a"), step("a")), Take("a"), "Two steps"),
        ((step("a", "b"), step("b", "a")), Take("a"), "doesn't come before"),
        ((step("a", "a"),), Take("a"), "doesn't come before"),
        ((step("a"),), Take("z"), "isn't a step"),
    ],
)
def test_refuses_recipes_that_cannot_run(steps: tuple[Step, ...], result: Take, message: str):
    with pytest.raises(InvalidRecipe, match=message):
        Recipe(steps, result)


@pytest.mark.parametrize("make", [lambda: Vote(("a",)), lambda: Agree(("a", "b"), 3), lambda: Agree(("a", "b"), 1)])
def test_refuses_votes_that_make_no_sense(make: object):
    with pytest.raises(InvalidRecipe):
        make()  # type: ignore[operator]


def test_a_step_sees_the_drafts_it_reads_and_no_names():
    prompt = step("j", "a", "b").prompt("Q?", {"a": "first ", "b": "second", "c": "hidden"})
    assert prompt.startswith("Do it.\n\nQ?")
    assert "[1] first\n\n[2] second" in prompt
    assert "hidden" not in prompt


def finish(reducer: Vote | Agree, said: dict[str, str]) -> tuple[str, int]:
    """Plays the model side: gives the reducer what it asks for, until it's done."""
    answers: dict[str, str] = {}
    while isinstance(wanted := reducer.decide(answers), Ask):
        assert wanted.steps, "a reducer that asks for nothing would never end"
        answers |= {name: said[name] for name in wanted.steps}
    assert isinstance(wanted, Done)
    return wanted.text, len(answers)


MEMBERS = ("a", "b", "c")


@pytest.mark.parametrize("words", list(product(["ANSWER: 1", "ANSWER: 2", "ANSWER: 3", "no idea"], repeat=3)))
def test_stopping_early_never_changes_what_a_vote_of_three_says(words: tuple[str, ...]):
    said = dict(zip(MEMBERS, words, strict=True))
    early, asked = finish(Agree(MEMBERS, 2), said)
    full, all_asked = finish(Vote(MEMBERS), said)
    assert extract(early) == extract(full)
    assert asked <= all_asked == 3


def test_two_that_agree_save_the_third():
    assert finish(Agree(MEMBERS, 2), {"a": "ANSWER: 1", "b": "ANSWER: 1", "c": "ANSWER: 2"}) == ("ANSWER: 1", 2)


def test_in_a_tie_the_first_member_decides():
    text, _ = finish(Vote(MEMBERS), {"a": "ANSWER: 3", "b": "ANSWER: 1", "c": "ANSWER: 2"})
    assert text == "ANSWER: 3"


# --- statistics


@given(st.integers(1, 500), st.data())
def test_the_interval_holds_the_share_and_stays_between_0_and_1(total: int, data: st.DataObject):
    correct = data.draw(st.integers(0, total))
    found = wilson(correct, total)
    assert 0 <= found.low <= correct / total + 1e-9
    assert correct / total - 1e-9 <= found.high <= 1


def test_the_interval_matches_a_published_value():
    # Newcombe (1998), table I, method 3: 81 of 263
    found = wilson(81, 263)
    assert (round(found.low, 4), round(found.high, 4)) == (0.2553, 0.3662)


@pytest.mark.parametrize(("correct", "total"), [(1, 0), (-1, 5), (6, 5)])
def test_impossible_counts_are_refused(correct: int, total: int):
    with pytest.raises(ValueError, match="between 0"):
        wilson(correct, total)


def test_only_cases_that_differ_count():
    # 1 against 9 of ten differing cases: 2 * (1 + 10) / 2**10
    first, second = "1" * 50 + "1" + "0" * 9, "1" * 50 + "0" + "1" * 9
    found = compare(first, second)
    assert (found.only_first, found.only_second) == (1, 9)
    assert found.p == pytest.approx(22 / 1024)


@given(st.lists(st.tuples(st.sampled_from("01"), st.sampled_from("01")), min_size=1, max_size=60))
def test_comparing_is_the_same_both_ways(pairs: list[tuple[str, str]]):
    a, b = "".join(x for x, _ in pairs), "".join(y for _, y in pairs)
    assert compare(a, b).p == compare(b, a).p <= 1
    assert compare(a, a).p == 1


def test_runs_over_different_cases_cannot_be_compared():
    with pytest.raises(ValueError, match="same cases"):
        compare("10", "101")


def test_several_comparisons_need_stronger_evidence():
    assert holm({"a": 0.04}) == {"a"}
    assert holm({"a": 0.04, "b": 0.5}) == set()
    assert holm({"a": 0.001, "b": 0.02, "c": 0.9}) == {"a", "b"}


def test_the_frontier_keeps_what_nothing_beats():
    points = [("cheap", 0.5, 1.0), ("good", 0.9, 5.0), ("wasteful", 0.9, 6.0), ("bad", 0.4, 2.0)]
    assert frontier(points) == {"cheap", "good"}


def test_equal_points_both_stay_on_the_frontier():
    assert frontier([("a", 0.5, 1.0), ("b", 0.5, 1.0)]) == {"a", "b"}
