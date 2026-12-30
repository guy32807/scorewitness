"""The rules of a double-blind run: what both sides agree to, and what may come out.

An evaluator has private questions, and a model owner has a private model. Neither shows it to the other. Both send it,
encrypted, to an enclave that runs code they have both checked. These are the rules that the enclave follows, as plain
values.
"""

from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from functools import cached_property
from hashlib import sha256

from .benchmark import Benchmark
from .evaluation import Evaluation
from .fingerprint import fingerprint
from .statistics import wilson

SALT_BYTES = 32


def commitment(salt: bytes, content: bytes) -> str:
    """Names something without giving it away. A plain hash isn't enough: whoever can guess the questions could confirm
    the guess, and two runs with the same model could be linked. The salt stays secret with the content."""
    if len(salt) != SALT_BYTES:
        raise ValueError(f"A salt has {SALT_BYTES} bytes.")
    return sha256(salt + sha256(content).digest()).hexdigest()


class Role(StrEnum):
    EVALUATOR = "evaluator"
    MODEL_OWNER = "model_owner"


class InvalidTerms(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class ReleaseRule:
    """What the result may show. Few questions give a lot away: one question and its score is that question's answer."""

    min_cases: int = 20
    min_family: int = 10
    families: bool = True

    def __post_init__(self) -> None:
        if self.min_cases < 2 or self.min_family < 2:
            raise InvalidTerms("A result must cover at least two questions.")


@dataclass(frozen=True)
class Terms:
    """What both sides sign. It names the private parts by their commitments, and the code by its digest."""

    title: str
    evaluator: str
    model_owner: str
    benchmark: str
    model: str
    workload: str
    instruction: str
    release: ReleaseRule

    def __post_init__(self) -> None:
        if self.evaluator == self.model_owner:
            raise InvalidTerms("The two sides need two different keys.")

    def key_of(self, role: Role) -> str:
        return self.evaluator if role is Role.EVALUATOR else self.model_owner

    def commitment_of(self, role: Role) -> str:
        return self.benchmark if role is Role.EVALUATOR else self.model

    @cached_property
    def fingerprint(self) -> str:
        return fingerprint(
            {
                "title": self.title,
                "evaluator": self.evaluator,
                "model_owner": self.model_owner,
                "benchmark": self.benchmark,
                "model": self.model,
                "workload": self.workload,
                "instruction": self.instruction,
                "release": [self.release.min_cases, self.release.min_family, self.release.families],
            }
        )

    @property
    def approval(self) -> bytes:
        """What each side signs. The label keeps this signature from meaning anything elsewhere."""
        return b"scorewitness/approve/v1 " + self.fingerprint.encode()

    def sealing_context(self, role: Role) -> bytes:
        """Goes into the encryption. So a part that was sealed for these terms can't be opened under other ones."""
        return f"scorewitness/part/v1 {self.fingerprint} {role.value}".encode()


@dataclass(frozen=True, slots=True)
class FamilyResult:
    name: str
    cases: int
    correct: int


@dataclass(frozen=True, slots=True)
class Released:
    """Everything that leaves the enclave about the run."""

    cases: int
    correct: int
    score: float
    low: float
    high: float
    families: tuple[FamilyResult, ...]
    withheld: int
    """How many families were too small to show."""


class TooFewCases(Exception):
    pass


def release(found: Evaluation, benchmark: Benchmark, rule: ReleaseRule) -> Released:
    """Raises TooFewCases."""
    total = len(found.results)
    if total < rule.min_cases:
        raise TooFewCases
    family_of = {case.id: case.family for case in benchmark.cases}
    sizes = Counter(case.family for case in benchmark.cases)
    correct = Counter(family_of[r.case] for r in found.results if r.correct)
    shown = _showable(sizes, rule.min_family) if rule.families else []
    interval = wilson(found.correct, total)
    return Released(
        cases=total,
        correct=found.correct,
        score=found.score,
        low=round(interval.low, 4),
        high=round(interval.high, 4),
        families=tuple(FamilyResult(name, sizes[name], correct[name]) for name in shown),
        withheld=len(sizes) - len(shown),
    )


def _showable(sizes: Mapping[str, int], least: int) -> list[str]:
    """Leaves out small families. The total minus all that is shown gives the rest away, so the rest must be big enough,
    too. If it isn't, the next smallest family is left out as well."""
    by_size = sorted(sizes, key=lambda name: (sizes[name], name))
    hidden = [name for name in by_size if sizes[name] < least]
    while hidden and sum(sizes[name] for name in hidden) < least and len(hidden) < len(by_size):
        hidden.append(by_size[len(hidden)])
    return sorted(set(by_size) - set(hidden))


# --- the enclave itself


@dataclass(frozen=True, slots=True)
class EnclaveKeys:
    """Made when the enclave starts, and never written down. When it stops, nobody can open the sealed parts."""

    sealing: str
    signing: str

    def binding(self, nonce: str) -> str:
        """Goes into the evidence, so nobody can put other keys next to real evidence. The nonce is hashed together with
        the keys. Whoever picks it can't choose what gets signed."""
        return fingerprint(["scorewitness/enclave/v1", self.sealing, self.signing, nonce])


@dataclass(frozen=True, slots=True)
class Evidence:
    """What the platform says about the enclave, after its signature was checked."""

    platform: str
    hardware: bool
    debug: bool
    workload: str
    binding: str


@dataclass(frozen=True, slots=True)
class Check:
    name: str
    passed: bool
    message: str


def appraise(evidence: Evidence, *, binding: str, workload: str, allow_software: bool = False) -> tuple[Check, ...]:
    """All checks, also after one fails, so a person sees everything that is wrong at once."""
    protected = evidence.hardware or allow_software
    hardware = (
        f"The memory is protected by hardware ({evidence.platform})."
        if evidence.hardware
        else "This ran without protected hardware. Whoever runs the machine could have read everything."
        + (" You accepted that." if allow_software else "")
    )
    return (
        Check("hardware", protected, hardware),
        Check("debug", not evidence.debug, "Debugging is on." if evidence.debug else "Debugging is off."),
        _same(
            "workload", evidence.workload, workload, "The code is the one that was agreed.", "Other code is running."
        ),
        _same("keys", evidence.binding, binding, "The keys belong to this enclave.", "The keys belong to another one."),
    )


def _same(name: str, found: str, expected: str, good: str, bad: str) -> Check:
    return Check(name, found == expected, good if found == expected else bad)


def failed(checks: Sequence[Check]) -> tuple[Check, ...]:
    return tuple(check for check in checks if not check.passed)
