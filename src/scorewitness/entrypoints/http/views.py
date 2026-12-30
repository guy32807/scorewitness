"""What the API sends and accepts. The core has its own types, so either side can change without the other."""

from datetime import datetime
from typing import Any, Literal, Self

from pydantic import BaseModel, ConfigDict, Field

from ...application.board import Row
from ...application.ports import Entry
from ...application.sealed_receipt import CheckedReceipt
from ...application.witness import Examination
from ...domain.claim import Claim, Finding, Method, Problem, Verdict
from ...domain.recipe import Agree, Recipe, Take

Hash = Field(pattern=r"^[0-9a-f]{64}$")


class ClaimBody(BaseModel):
    """What somebody says about a recipe."""

    model_config = ConfigDict(extra="forbid")

    recipe: str = Field(min_length=1, max_length=16_000)
    benchmark: str = Field(min_length=1, max_length=100)
    benchmark_fingerprint: str = Hash
    outcomes: str = Field(pattern=r"^[01]{1,2000}$", description="One character for each case: 1 is right.")
    score: float = Field(ge=0, le=1)
    compute_per_case: float = Field(ge=0, le=1e9)
    evidence: str = Hash

    @classmethod
    def of(cls, claim: Claim) -> Self:
        return cls.model_construct(**{name: getattr(claim, name) for name in cls.model_fields})

    def to_claim(self) -> Claim:
        return Claim(**self.model_dump())


class FindingView(BaseModel):
    problem: Problem
    message: str
    cases: list[str]

    @classmethod
    def of(cls, finding: Finding) -> Self:
        return cls(problem=finding.problem, message=finding.message, cases=list(finding.cases))


class Measured(BaseModel):
    score: float
    low: float
    high: float
    cases: int
    compute_per_case: float
    outcomes: str


class ExaminationView(BaseModel):
    verdict: Verdict
    method: Method
    findings: list[FindingView]
    found: Measured | None

    @classmethod
    def of(cls, seen: Examination) -> Self:
        found, interval = seen.found, seen.interval
        return cls(
            verdict=seen.verdict,
            method=seen.method,
            findings=[FindingView.of(f) for f in seen.findings],
            found=Measured(
                score=found.score,
                low=interval.low,
                high=interval.high,
                cases=len(found.results),
                compute_per_case=found.compute_per_case,
                outcomes=found.outcomes,
            )
            if found and interval
            else None,
        )


class RowView(BaseModel):
    id: str
    title: str
    rank: int | None
    claimed_score: float
    tied_with_best: bool
    on_frontier: bool
    flaw: str | None
    examination: ExaminationView

    @classmethod
    def of(cls, row: Row) -> Self:
        return cls(
            id=row.entry.id,
            title=row.entry.title,
            rank=row.rank,
            claimed_score=row.entry.claim.score,
            tied_with_best=row.tied_with_best,
            on_frontier=row.on_frontier,
            flaw=row.entry.flaw,
            examination=ExaminationView.of(row.seen),
        )


class BoardView(BaseModel):
    benchmark: str
    title: str
    cases: int
    models: list[str]
    rows: list[RowView]


class StepView(BaseModel):
    name: str
    model: str
    instruction: str
    reads: list[str]


class RecipeView(BaseModel):
    steps: list[StepView]
    result: Literal["take", "vote", "agree"]
    members: list[str]
    needed: int | None

    @classmethod
    def of(cls, recipe: Recipe) -> Self:
        reducer = recipe.reducer
        return cls(
            steps=[
                StepView(name=s.name, model=s.model, instruction=s.instruction, reads=list(s.reads))
                for s in recipe.steps
            ],
            result="take" if isinstance(reducer, Take) else "agree" if isinstance(reducer, Agree) else "vote",
            members=list(reducer.members),
            needed=reducer.needed if isinstance(reducer, Agree) else None,
        )


class CaseSummary(BaseModel):
    id: str
    family: str


class WitnessedView(BaseModel):
    """An examination with its receipt. The receipt is a DSSE envelope with an in-toto statement."""

    claim: ClaimBody
    examination: ExaminationView
    receipt: dict[str, Any]


class ClaimView(WitnessedView):
    id: str
    title: str
    flaw: str | None
    recipe: RecipeView | None
    cases: list[CaseSummary]

    @classmethod
    def create(
        cls,
        entry: Entry,
        seen: Examination,
        receipt: dict[str, Any],
        recipe: Recipe | None,
        cases: list[CaseSummary],
    ) -> Self:
        return cls(
            id=entry.id,
            title=entry.title,
            flaw=entry.flaw,
            claim=ClaimBody.of(entry.claim),
            examination=ExaminationView.of(seen),
            receipt=receipt,
            recipe=RecipeView.of(recipe) if recipe else None,
            cases=cases,
        )


class SaidView(BaseModel):
    step: str
    model: str
    text: str
    altered: bool


class CaseView(BaseModel):
    id: str
    family: str
    question: str
    expected: str
    result: str | None
    correct: bool | None
    said: list[SaidView]


class EvaluateBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    recipe: str = Field(min_length=1, max_length=16_000)


class ModelView(BaseModel):
    id: str
    title: str
    billions: float


class IngredientsView(BaseModel):
    """What a visitor can combine, because the answers are recorded."""

    instruction: str
    models: list[ModelView]


class CheckView(BaseModel):
    name: str
    passed: bool
    message: str


class FamilyView(BaseModel):
    name: str
    cases: int
    correct: int


class ReleasedView(BaseModel):
    cases: int
    correct: int
    score: float
    low: float
    high: float
    families: list[FamilyView]
    withheld: int


class SealedView(BaseModel):
    """The receipt of a double-blind run, checked now, as strictly as for a run with real secrets."""

    title: str
    model: str = Field(description="Salted commitment to the weights.")
    benchmark: str = Field(description="Salted commitment to the questions.")
    workload: str
    minutes: float
    released: ReleasedView
    checks: list[CheckView]
    receipt: dict[str, Any]

    @classmethod
    def of(cls, checked: CheckedReceipt, receipt: dict[str, Any]) -> Self:
        predicate = checked.content["predicate"]
        terms, execution = predicate["terms"], predicate["execution"]
        start, end = (datetime.fromisoformat(execution[name]) for name in ("startedAt", "finishedAt"))
        return cls(
            title=terms["title"],
            model=terms["model"],
            benchmark=terms["benchmark"],
            workload=terms["workload"],
            minutes=round((end - start).total_seconds() / 60, 1),
            released=ReleasedView.model_validate(predicate["released"]),
            checks=[CheckView(name=c.name, passed=c.passed, message=c.message) for c in checked.checks],
            receipt=receipt,
        )


class KeyView(BaseModel):
    keys: list[dict[str, str]]
