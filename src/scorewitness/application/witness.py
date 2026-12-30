"""The main use case: take a claim, run it again, and say what was found."""

from dataclasses import dataclass
from datetime import datetime

from ..domain.calls import Catalogue
from ..domain.claim import (
    Claim,
    Finding,
    Method,
    Problem,
    Verdict,
    claim_for,
    judge_fresh,
    judge_replay,
)
from ..domain.evaluation import Evaluation
from ..domain.recipe import InvalidRecipe
from ..domain.statistics import Interval, wilson
from .evaluate import IncompleteEvidence, OnResult, evaluate
from .ports import AnswerSource, Benchmarks, Clock, RecipeReader


@dataclass(frozen=True, slots=True)
class Examination:
    claim: Claim
    method: Method
    verdict: Verdict
    findings: tuple[Finding, ...]
    found: Evaluation | None
    at: datetime

    @property
    def interval(self) -> Interval | None:
        return wilson(self.found.correct, len(self.found.results)) if self.found else None


class Witness:
    """The answers come in with each call, so the same witness can replay a recording or ask real models."""

    def __init__(self, reader: RecipeReader, benchmarks: Benchmarks, catalogue: Catalogue, clock: Clock):
        self._reader, self._benchmarks, self._catalogue, self._clock = reader, benchmarks, catalogue, clock

    async def examine(
        self, claim: Claim, source: AnswerSource, method: Method, on_result: OnResult | None = None
    ) -> Examination:
        """Raises SourceUnavailable. A model that can't be reached is our problem, and not a verdict."""

        def says(verdict: Verdict, *findings: Finding, found: Evaluation | None = None) -> Examination:
            return Examination(claim, method, verdict, findings, found, self._clock.now())

        benchmark = self._benchmarks.get(claim.benchmark)
        if benchmark is None:
            finding = Finding(Problem.UNKNOWN_BENCHMARK, f"We don't have a benchmark named {claim.benchmark!r}.")
            return says(Verdict.NOT_CHECKABLE, finding)
        if benchmark.fingerprint != claim.benchmark_fingerprint:
            text = "The claim was made on another version of this benchmark, so the two scores can't be compared."
            return says(Verdict.NOT_CHECKABLE, Finding(Problem.OTHER_BENCHMARK_VERSION, text))

        try:
            recipe = self._reader.read(claim.recipe)
            found = await evaluate(recipe, benchmark, source, self._catalogue, on_result=on_result)
        except InvalidRecipe as e:
            return says(Verdict.NOT_CHECKABLE, Finding(Problem.UNREADABLE_RECIPE, str(e)))
        except IncompleteEvidence as e:
            return says(*_about(e, len(benchmark.cases)))

        judge = judge_replay if method is Method.REPLAY else judge_fresh
        findings = judge(claim, found)
        return says(Verdict.CONTRADICTED if findings else Verdict.CONFIRMED, *findings, found=found)

    async def claim(self, recipe_text: str, benchmark_id: str, source: AnswerSource) -> tuple[Claim, Evaluation]:
        """Runs a recipe and writes down what came out, as a claim that others can check."""
        benchmark = self._benchmarks.get(benchmark_id)
        if benchmark is None:
            raise InvalidRecipe(f"We don't have a benchmark named {benchmark_id!r}.")
        found = await evaluate(self._reader.read(recipe_text), benchmark, source, self._catalogue)
        return claim_for(recipe_text, benchmark.id, benchmark.fingerprint, found), found


def _about(e: IncompleteEvidence, total: int) -> tuple[Verdict, *tuple[Finding, ...]]:
    findings: list[Finding] = []
    if e.altered:
        text = f"Recorded answers were changed later. This affects {len(e.altered)} of {total} cases."
        findings.append(Finding(Problem.ALTERED_ANSWERS, text, e.altered))
    if e.missing:
        text = f"Recorded answers are missing for {len(e.missing)} of {total} cases. They can only be asked again."
        findings.append(Finding(Problem.MISSING_ANSWERS, text, e.missing))
    return (Verdict.CONTRADICTED if e.altered else Verdict.NOT_CHECKABLE, *findings)
