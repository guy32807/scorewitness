"""Cases with one right answer each. The fingerprint covers every word, so a changed question is another benchmark."""

from dataclasses import dataclass
from functools import cached_property

from .answers import extract, normalize
from .fingerprint import fingerprint


@dataclass(frozen=True, slots=True)
class Case:
    id: str
    family: str
    question: str
    expected: str

    def grade(self, text: str) -> bool:
        return extract(text) == normalize(self.expected)


@dataclass(frozen=True)
class Benchmark:
    id: str
    title: str
    cases: tuple[Case, ...]

    @cached_property
    def fingerprint(self) -> str:
        return fingerprint([self.id, [[c.id, c.question, c.expected] for c in self.cases]])
