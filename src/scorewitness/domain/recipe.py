"""A recipe: which models are asked, what each one reads, and how their answers become one.

Nothing here talks to a model. A reducer only says what it needs next, or that it's done. That keeps the
rules free of I/O, so they can be tested with plain values, and it lets a recipe stop early.
"""

from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Protocol

from .answers import extract

MAX_STEPS = 12


class InvalidRecipe(ValueError):
    """The recipe can't be run. The message says why, for a person."""


@dataclass(frozen=True, slots=True)
class Step:
    """One question to one model. `reads` names earlier steps whose answers it sees."""

    name: str
    model: str
    instruction: str
    reads: tuple[str, ...] = ()

    def prompt(self, question: str, answers: Mapping[str, str]) -> str:
        parts = [self.instruction, question]
        if self.reads:
            drafts = [f"[{n}] {answers[name].strip()}" for n, name in enumerate(self.reads, 1)]
            parts.append("Draft answers from other models:\n\n" + "\n\n".join(drafts))
        return "\n\n".join(parts)


@dataclass(frozen=True, slots=True)
class Ask:
    """The reducer needs these steps before it can go on. They may run side by side."""

    steps: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class Done:
    text: str


class Reducer(Protocol):
    """Turns answers into one answer. A new way to combine models is a new class, and no change anywhere else."""

    @property
    def members(self) -> tuple[str, ...]: ...

    def decide(self, answers: Mapping[str, str]) -> Ask | Done: ...


@dataclass(frozen=True, slots=True)
class Take:
    """The answer of one step. This covers a single model, and a model that writes the final answer from drafts."""

    step: str

    @property
    def members(self) -> tuple[str, ...]:
        return (self.step,)

    def decide(self, answers: Mapping[str, str]) -> Ask | Done:
        return Done(answers[self.step]) if self.step in answers else Ask((self.step,))


def _most_common(members: tuple[str, ...], answers: Mapping[str, str]) -> tuple[str | None, int]:
    """The answer with the most votes. In a tie, the member that comes first in the recipe decides."""
    votes = [vote for name in members if name in answers and (vote := extract(answers[name])) is not None]
    if not votes:
        return None, 0
    # Counter keeps the order in which votes were first seen, and max() returns the first of equals.
    counts = Counter(votes)
    best = max(counts, key=lambda vote: counts[vote])
    return best, counts[best]


@dataclass(frozen=True, slots=True)
class Vote:
    """Asks everybody at once, and takes the most common answer."""

    members: tuple[str, ...]

    def __post_init__(self) -> None:
        if len(self.members) < 2:
            raise InvalidRecipe("A vote needs at least two members.")

    def decide(self, answers: Mapping[str, str]) -> Ask | Done:
        if missing := tuple(name for name in self.members if name not in answers):
            return Ask(missing)
        best, _ = _most_common(self.members, answers)
        return Done(f"ANSWER: {best}" if best is not None else answers[self.members[0]])


@dataclass(frozen=True, slots=True)
class Agree:
    """Asks one member after another, and stops as soon as `needed` of them agree. If they never do, it's a vote.

    With the cheap models first, most questions never reach the expensive one.
    """

    members: tuple[str, ...]
    needed: int = 2

    def __post_init__(self) -> None:
        if not 2 <= self.needed <= len(self.members):
            raise InvalidRecipe("The number of members that must agree is between 2 and all of them.")

    def decide(self, answers: Mapping[str, str]) -> Ask | Done:
        asked = sum(name in answers for name in self.members)
        best, votes = _most_common(self.members, answers)
        if best is not None and votes >= self.needed:
            return Done(f"ANSWER: {best}")
        if asked < len(self.members):
            # No use in asking fewer than could still settle it.
            least = max(1, self.needed - votes)
            return Ask(self.members[asked : asked + least])
        return Done(f"ANSWER: {best}" if best is not None else answers[self.members[0]])


@dataclass(frozen=True, slots=True)
class Recipe:
    """Steps may only read steps that come before them, so a recipe can't contain a circle."""

    steps: tuple[Step, ...]
    reducer: Reducer

    def __post_init__(self) -> None:
        if not 1 <= len(self.steps) <= MAX_STEPS:
            raise InvalidRecipe(f"A recipe has between 1 and {MAX_STEPS} steps.")
        known: set[str] = set()
        for step in self.steps:
            if step.name in known:
                raise InvalidRecipe(f"Two steps are named {step.name!r}.")
            if unknown := [name for name in step.reads if name not in known]:
                raise InvalidRecipe(f"Step {step.name!r} reads {unknown[0]!r}, which doesn't come before it.")
            known.add(step.name)
        if unknown := [name for name in self.reducer.members if name not in known]:
            raise InvalidRecipe(f"The result uses {unknown[0]!r}, which isn't a step.")

    def step(self, name: str) -> Step:
        return next(step for step in self.steps if step.name == name)

    @property
    def models(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys(step.model for step in self.steps))
