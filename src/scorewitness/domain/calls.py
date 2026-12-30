"""One call to a model, its answer, and what it costs."""

from collections.abc import Mapping
from dataclasses import dataclass
from functools import cached_property

from .fingerprint import fingerprint


@dataclass(frozen=True)
class Call:
    """Two calls with the same fingerprint are the same call. So an answer has to be paid for only once."""

    model: str
    prompt: str

    @cached_property
    def fingerprint(self) -> str:
        return fingerprint([self.model, self.prompt])


@dataclass(frozen=True)
class Answer:
    text: str
    tokens_in: int
    tokens_out: int

    @cached_property
    def fingerprint(self) -> str:
        return fingerprint([self.text, self.tokens_in, self.tokens_out])


@dataclass(frozen=True, slots=True)
class ModelCard:
    """`weights` is the fingerprint of the model file. A name alone can mean something else tomorrow."""

    id: str
    title: str
    billions: float
    weights: str


def compute_used(card: ModelCard, answer: Answer) -> float:
    """Tokens times billions of parameters, in thousands. These models are free to run, so there is no price. This is
    a stand-in that is the same on every machine, which seconds aren't."""
    return (answer.tokens_in + answer.tokens_out) * card.billions / 1000


type Catalogue = Mapping[str, ModelCard]
