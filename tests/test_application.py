import asyncio
from dataclasses import replace

import pytest

from scorewitness.application.board import build_board
from scorewitness.application.evaluate import IncompleteEvidence, evaluate, trace
from scorewitness.application.ports import Entry, SourceUnavailable
from scorewitness.application.receipt import receipt, statement
from scorewitness.domain.calls import Answer, Call
from scorewitness.domain.claim import Claim, Method, Problem, Verdict, claim_for, judge_fresh
from scorewitness.domain.evaluation import CaseResult, Evaluation
from scorewitness.domain.recipe import Agree, InvalidRecipe, Recipe, Step, Take, Vote

from .world import BENCHMARK, BIG, CASES, CATALOGUE, MIDDLE, SMALL, FakeModels, FixedClock, witness

ALONE = Recipe((SMALL,), Take("s"))
VOTE = Recipe((SMALL, MIDDLE, BIG), Vote(("s", "m", "b")))
AGREE = Recipe((SMALL, MIDDLE, BIG), Agree(("s", "m", "b")))
JUDGE = Recipe((SMALL, MIDDLE, Step("j", "big", "Judge.", ("s", "m"))), Take("j"))


# --- running a recipe


async def test_scores_and_costs_one_model():
    found = await evaluate(ALONE, BENCHMARK, FakeModels(), CATALOGUE)
    assert (found.outcomes, found.score, found.compute_per_case) == ("1100", 0.5, 0.1)


async def test_stopping_early_gives_the_same_answers_for_less():
    models = FakeModels()
    early = await evaluate(AGREE, BENCHMARK, models, CATALOGUE)
    full = await evaluate(VOTE, BENCHMARK, FakeModels(), CATALOGUE)
    assert early.outcomes == full.outcomes
    assert early.compute_per_case < full.compute_per_case
    # Only the first question had two that agree.
    assert ("big", "c1") not in models.asked
    assert ("big", "c2") in models.asked


async def test_a_step_that_two_others_read_runs_once():
    models = FakeModels()
    left, right = Step("l", "middle", "Left.", ("s",)), Step("r", "middle", "Right.", ("s",))
    diamond = Recipe((SMALL, left, right, Step("e", "big", "End.", ("l", "r"))), Take("e"))
    await evaluate(diamond, BENCHMARK, models, CATALOGUE)
    assert sum(model == "small" for model, _ in models.asked) == len(CASES)


async def test_steps_that_nothing_uses_are_not_paid_for():
    models = FakeModels()
    await evaluate(Recipe((SMALL, BIG), Take("s")), BENCHMARK, models, CATALOGUE)
    assert {model for model, _ in models.asked} == {"small"}


async def test_drafts_run_side_by_side():
    both_here = asyncio.Barrier(2)

    class Waits(FakeModels):
        async def answer(self, call: Call) -> Answer:
            if "Judge" not in call.prompt:
                await asyncio.wait_for(both_here.wait(), 2)
            return await super().answer(call)

    found = await evaluate(JUDGE, BENCHMARK, Waits(), CATALOGUE, parallel=1)
    assert found.score == 1


async def test_results_keep_the_order_of_the_questions():
    class LastFirst(FakeModels):
        async def answer(self, call: Call) -> Answer:
            position = next(n for n, c in enumerate(CASES) if c.question in call.prompt)
            await asyncio.sleep((len(CASES) - position) / 500)
            return await super().answer(call)

    seen: list[str] = []
    found = await evaluate(ALONE, BENCHMARK, LastFirst(), CATALOGUE, on_result=lambda r: seen.append(r.case))
    assert [r.case for r in found.results] == ["c1", "c2", "c3", "c4"]
    assert seen == ["c4", "c3", "c2", "c1"]


async def test_names_every_case_without_evidence():
    with pytest.raises(IncompleteEvidence) as e:
        await evaluate(ALONE, BENCHMARK, FakeModels(missing={"c3", "c1"}, altered={"c2"}), CATALOGUE)
    assert (e.value.missing, e.value.altered) == (("c1", "c3"), ("c2",))


async def test_an_unknown_model_stops_before_anything_is_asked():
    models = FakeModels()
    with pytest.raises(InvalidRecipe, match="don't know the model"):
        await evaluate(Recipe((Step("x", "stranger", "Solve."),), Take("x")), BENCHMARK, models, CATALOGUE)
    assert models.asked == []


async def test_a_trace_shows_every_word_and_marks_a_changed_one():
    said, result = await trace(JUDGE, CASES[1], FakeModels(), CATALOGUE)
    assert [(s.step, s.text) for s in said] == [("s", "ANSWER: 4"), ("m", "ANSWER: middle"), ("j", "ANSWER: 4")]
    assert result is not None
    assert result.correct

    said, result = await trace(ALONE, CASES[1], FakeModels(altered={"c2"}), CATALOGUE)
    assert [(s.step, s.altered) for s in said] == [("s", True)]
    assert result is None

    assert await trace(ALONE, CASES[1], FakeModels(missing={"c2"}), CATALOGUE) == ([], None)


# --- judging a claim

WITNESS = witness(alone=ALONE, vote=VOTE, judge=JUDGE)


async def honest(recipe: str = "alone") -> Claim:
    claim, _ = await WITNESS.claim(recipe, "sums", FakeModels())
    return claim


async def test_confirms_an_honest_claim():
    seen = await WITNESS.examine(await honest(), FakeModels(), Method.REPLAY)
    assert (seen.verdict, seen.findings) == (Verdict.CONFIRMED, ())


@pytest.mark.parametrize(
    ("change", "verdict", "problem", "cases"),
    [
        ({"score": 0.75}, Verdict.CONTRADICTED, Problem.INCONSISTENT_CLAIM, ()),
        ({"outcomes": "11"}, Verdict.CONTRADICTED, Problem.INCONSISTENT_CLAIM, ()),
        ({"outcomes": "1110", "score": 0.75}, Verdict.CONTRADICTED, Problem.DIFFERENT_OUTCOMES, ("c3",)),
        ({"outcomes": "1010"}, Verdict.CONTRADICTED, Problem.DIFFERENT_OUTCOMES, ("c2", "c3")),
        ({"compute_per_case": 0.05}, Verdict.CONTRADICTED, Problem.DIFFERENT_COMPUTE, ()),
        ({"evidence": "0" * 64}, Verdict.CONTRADICTED, Problem.DIFFERENT_EVIDENCE, ()),
        ({"benchmark": "other"}, Verdict.NOT_CHECKABLE, Problem.UNKNOWN_BENCHMARK, ()),
        ({"benchmark_fingerprint": "0" * 64}, Verdict.NOT_CHECKABLE, Problem.OTHER_BENCHMARK_VERSION, ()),
        ({"recipe": "gibberish"}, Verdict.NOT_CHECKABLE, Problem.UNREADABLE_RECIPE, ()),
    ],
)
async def test_names_what_is_wrong(
    change: dict[str, object], verdict: Verdict, problem: Problem, cases: tuple[str, ...]
):
    claim = replace(await honest(), **change)  # type: ignore[arg-type]
    seen = await WITNESS.examine(claim, FakeModels(), Method.REPLAY)
    assert (seen.verdict, [(f.problem, f.cases) for f in seen.findings]) == (verdict, [(problem, cases)])


async def test_missing_answers_prove_nothing_and_changed_ones_do():
    claim = await honest()
    lost = await WITNESS.examine(claim, FakeModels(missing={"c2"}), Method.REPLAY)
    changed = await WITNESS.examine(claim, FakeModels(missing={"c2"}, altered={"c1"}), Method.REPLAY)
    assert lost.verdict is Verdict.NOT_CHECKABLE
    assert changed.verdict is Verdict.CONTRADICTED
    assert [f.problem for f in changed.findings] == [Problem.ALTERED_ANSWERS, Problem.MISSING_ANSWERS]


async def test_a_model_that_is_down_is_no_verdict():
    class Down:
        async def answer(self, call: Call) -> Answer:
            raise SourceUnavailable("down")

    with pytest.raises(SourceUnavailable):
        await WITNESS.examine(await honest(), Down(), Method.REPLAY)


async def test_asked_again_a_small_difference_is_chance_and_an_impossible_claim_is_not():
    seen = await WITNESS.examine(replace(await honest(), outcomes="1010"), FakeModels(), Method.FRESH)
    assert seen.verdict is Verdict.CONFIRMED
    seen = await WITNESS.examine(replace(await honest(), score=1.0), FakeModels(), Method.FRESH)
    assert seen.verdict is Verdict.CONTRADICTED


# --- receipts and the board


async def test_a_receipt_says_what_was_done_and_found():
    seen = await WITNESS.examine(replace(await honest(), score=0.75), FakeModels(), Method.REPLAY)
    content = statement(seen)
    assert content["subject"][0]["digest"]["sha256"] == seen.claim.fingerprint
    predicate = content["predicate"]
    assert (predicate["verdict"], predicate["method"]) == ("contradicted", "replay")
    assert (predicate["claimed"]["score"], predicate["found"]["score"]) == (0.75, 0.5)
    assert predicate["witnessedAt"] == FixedClock().now().isoformat()


async def test_without_a_key_a_receipt_is_plainly_unsigned():
    seen = await WITNESS.examine(await honest(), FakeModels(), Method.REPLAY)
    assert receipt(seen, None)["signatures"] == []


async def test_only_confirmed_claims_get_a_place():
    async def row(id: str, recipe: str, **change: object):
        claim = replace(await honest(recipe), **change)  # type: ignore[arg-type]
        return Entry(id, id, claim), await WITNESS.examine(claim, FakeModels(), Method.REPLAY)

    rows = build_board([await row("alone", "alone"), await row("liar", "alone", score=1.0), await row("j", "judge")])
    assert [(r.entry.id, r.rank) for r in rows] == [("j", 1), ("alone", 2), ("liar", None)]
    # Two of four questions differ. That can easily be chance, and the board has to say so.
    assert rows[1].tied_with_best
    assert {r.entry.id for r in rows if r.on_frontier} == {"j", "alone"}


def test_a_board_without_confirmed_claims_is_fine():
    assert build_board([]) == []


def run_of(outcomes: str) -> Evaluation:
    return Evaluation(tuple(CaseResult(f"c{n}", "", o == "1", 1.0, ()) for n, o in enumerate(outcomes)))


def test_asked_again_a_gap_that_chance_cannot_explain_contradicts_the_claim():
    claimed, found = run_of("1" * 18 + "00"), run_of("1" * 8 + "0" * 12)
    findings = judge_fresh(claim_for("r", "b", "f", claimed), found)
    assert [f.problem for f in findings] == [Problem.DIFFERENT_OUTCOMES]
    assert findings[0].cases == tuple(f"c{n}" for n in range(8, 18))
    assert "more than chance" in findings[0].message
    assert judge_fresh(claim_for("r", "b", "f", claimed), run_of("1" * 15 + "0" * 5)) == ()
