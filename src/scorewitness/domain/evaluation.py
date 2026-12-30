"""What came out when a recipe was run over a benchmark."""

from dataclasses import dataclass
from functools import cached_property

from .fingerprint import fingerprint


@dataclass(frozen=True, slots=True)
class UsedCall:
    step: str
    call: str
    answer: str


@dataclass(frozen=True, slots=True)
class CaseResult:
    case: str
    text: str
    correct: bool
    compute: float
    calls: tuple[UsedCall, ...]


@dataclass(frozen=True)
class Evaluation:
    results: tuple[CaseResult, ...]

    @property
    def outcomes(self) -> str:
        """One character for each case, in order: 1 is right, 0 is wrong."""
        return "".join("1" if r.correct else "0" for r in self.results)

    @property
    def correct(self) -> int:
        return sum(r.correct for r in self.results)

    @property
    def score(self) -> float:
        return self.correct / len(self.results)

    @property
    def compute_per_case(self) -> float:
        return round(sum(r.compute for r in self.results) / len(self.results), 4)

    @cached_property
    def evidence(self) -> str:
        """Names every answer that the score rests on. Change one of them, and this changes too."""
        return fingerprint([[r.case, sorted([c.call, c.answer] for c in r.calls)] for r in self.results])
