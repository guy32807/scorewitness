"""What the core needs from the outside. Each port is as small as its user, and adapters fit them by shape."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from ..domain.benchmark import Benchmark
from ..domain.calls import Answer, Call
from ..domain.claim import Claim
from ..domain.recipe import Recipe


class MissingAnswer(Exception):
    """This call was never recorded."""


class AlteredAnswer(Exception):
    """The recorded answer doesn't match its own fingerprint. `text` is what stands there now.
    `step` is filled in by whoever knows which step asked."""

    def __init__(self, text: str):
        super().__init__("A recorded answer was changed.")
        self.text = text
        self.step = ""


class SourceUnavailable(Exception):
    """The model can't be reached. This says nothing about the claim."""


class AnswerSource(Protocol):
    """Answers a call, from a recording or from a model. Raises one of the three errors above."""

    async def answer(self, call: Call) -> Answer: ...


class RecipeReader(Protocol):
    def read(self, text: str) -> Recipe:
        """Raises InvalidRecipe."""
        ...


class RecipeWriter(Protocol):
    def write(self, recipe: Recipe) -> str: ...


class Benchmarks(Protocol):
    def get(self, id: str) -> Benchmark | None: ...


@dataclass(frozen=True, slots=True)
class Entry:
    """A claim with its name in the ledger. `flaw` is set for claims that we broke on purpose, to show what happens.
    `tape` names the recording that the claim rests on."""

    id: str
    title: str
    claim: Claim
    flaw: str | None = None
    tape: str = "main"


class Ledger(Protocol):
    def entries(self) -> Sequence[Entry]: ...


@dataclass(frozen=True, slots=True)
class Signature:
    key_id: str
    value: bytes


class Signer(Protocol):
    def sign(self, message: bytes) -> Signature: ...


class SignatureChecker(Protocol):
    def accepts(self, message: bytes, signature: bytes) -> bool: ...


class Clock(Protocol):
    def now(self) -> datetime: ...
