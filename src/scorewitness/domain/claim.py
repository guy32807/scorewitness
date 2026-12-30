"""A claim says: this recipe reached this score on this benchmark. A verdict says what a witness found."""

from dataclasses import dataclass
from enum import StrEnum
from functools import cached_property

from .evaluation import Evaluation
from .fingerprint import fingerprint
from .statistics import compare

SCORE_TOLERANCE = 1e-9
COMPUTE_TOLERANCE = 1e-3


@dataclass(frozen=True)
class Claim:
    recipe: str
    benchmark: str
    benchmark_fingerprint: str
    outcomes: str
    score: float
    compute_per_case: float
    evidence: str

    @cached_property
    def fingerprint(self) -> str:
        return fingerprint(
            {
                "recipe": self.recipe,
                "benchmark": [self.benchmark, self.benchmark_fingerprint],
                "outcomes": self.outcomes,
                "score": self.score,
                "compute_per_case": self.compute_per_case,
                "evidence": self.evidence,
            }
        )


class Method(StrEnum):
    """What a witness did. The two prove different things, so a receipt always names its method.

    REPLAY uses the recorded answers. It proves that the score follows from them, and costs nothing.
    FRESH asks the models again. It also shows that the models really answer like that.
    """

    REPLAY = "replay"
    FRESH = "fresh"


class Verdict(StrEnum):
    CONFIRMED = "confirmed"
    CONTRADICTED = "contradicted"
    NOT_CHECKABLE = "not_checkable"


class Problem(StrEnum):
    UNREADABLE_RECIPE = "unreadable_recipe"
    UNKNOWN_BENCHMARK = "unknown_benchmark"
    OTHER_BENCHMARK_VERSION = "other_benchmark_version"
    MISSING_ANSWERS = "missing_answers"
    ALTERED_ANSWERS = "altered_answers"
    INCONSISTENT_CLAIM = "inconsistent_claim"
    DIFFERENT_OUTCOMES = "different_outcomes"
    DIFFERENT_COMPUTE = "different_compute"
    DIFFERENT_EVIDENCE = "different_evidence"


@dataclass(frozen=True, slots=True)
class Finding:
    """One thing that is wrong, in a sentence, with the cases where it shows."""

    problem: Problem
    message: str
    cases: tuple[str, ...] = ()


def claim_for(recipe: str, benchmark: str, benchmark_fingerprint: str, found: Evaluation) -> Claim:
    return Claim(
        recipe=recipe,
        benchmark=benchmark,
        benchmark_fingerprint=benchmark_fingerprint,
        outcomes=found.outcomes,
        score=found.score,
        compute_per_case=found.compute_per_case,
        evidence=found.evidence,
    )


def _inconsistencies(claim: Claim, cases: int) -> list[Finding]:
    """A claim can contradict itself, before anything is run."""
    if len(claim.outcomes) != cases or set(claim.outcomes) - {"0", "1"}:
        return [
            Finding(
                Problem.INCONSISTENT_CLAIM,
                f"The claim must say right or wrong for each of the {cases} cases.",
            )
        ]
    own = claim.outcomes.count("1") / cases
    if abs(own - claim.score) > SCORE_TOLERANCE:
        text = f"The claim says {claim.score:.1%}, but its own list of results gives {own:.1%}."
        return [Finding(Problem.INCONSISTENT_CLAIM, text)]
    return []


def judge_replay(claim: Claim, found: Evaluation) -> tuple[Finding, ...]:
    """With the same answers, everything has to match exactly."""
    problems = _inconsistencies(claim, len(found.results))
    if len(claim.outcomes) == len(found.results):
        pairs = zip(found.results, claim.outcomes, strict=True)
        if differing := tuple(r.case for r, said in pairs if ("1" if r.correct else "0") != said):
            text = f"{len(differing)} of {len(found.results)} cases come out differently. We found {found.score:.1%}."
            problems.append(Finding(Problem.DIFFERENT_OUTCOMES, text, differing))
    if abs(claim.compute_per_case - found.compute_per_case) > COMPUTE_TOLERANCE:
        text = (
            f"The claim says {claim.compute_per_case:.2f} compute a case, and we measured {found.compute_per_case:.2f}."
        )
        problems.append(Finding(Problem.DIFFERENT_COMPUTE, text))
    if not problems and claim.evidence != found.evidence:
        text = "The score is right, but it rests on other recorded answers than the claim names."
        problems.append(Finding(Problem.DIFFERENT_EVIDENCE, text))
    return tuple(problems)


def judge_fresh(claim: Claim, found: Evaluation, level: float = 0.05) -> tuple[Finding, ...]:
    """New answers are never quite the same. So the question is whether the difference is more than chance.

    Finding no difference isn't proof that there is none, and the receipt shows both numbers for that reason.
    """
    problems = _inconsistencies(claim, len(found.results))
    if problems:
        return tuple(problems)
    result = compare(claim.outcomes, found.outcomes)
    if result.p < level:
        pairs = zip(found.results, claim.outcomes, strict=True)
        differing = tuple(r.case for r, said in pairs if ("1" if r.correct else "0") != said)
        text = f"Asked again, the recipe reached {found.score:.1%}. That gap is more than chance (p = {result.p:.3f})."
        return (Finding(Problem.DIFFERENT_OUTCOMES, text, differing),)
    return ()
