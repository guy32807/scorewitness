"""A tiny world for the tests: four questions, three models, and what each model says."""

from dataclasses import dataclass, field
from datetime import UTC, datetime

from scorewitness.application.ports import AlteredAnswer, MissingAnswer
from scorewitness.application.witness import Witness
from scorewitness.domain.benchmark import Benchmark, Case
from scorewitness.domain.calls import Answer, Call, ModelCard
from scorewitness.domain.recipe import InvalidRecipe, Recipe, Step

CASES = tuple(Case(f"c{n}", "sums", f"What is {n} + {n}?", str(2 * n)) for n in range(1, 5))
BENCHMARK = Benchmark("sums", "Four sums", CASES)
CATALOGUE = {id: ModelCard(id, id, size, "0" * 64) for id, size in (("small", 1.0), ("middle", 2.0), ("big", 10.0))}
# Which cases each model gets right.
KNOWS = {"small": {"c1", "c2"}, "middle": {"c1", "c3"}, "big": {"c1", "c2", "c3", "c4"}}
SMALL, MIDDLE, BIG = Step("s", "small", "Solve."), Step("m", "middle", "Solve."), Step("b", "big", "Solve.")


@dataclass
class FakeModels:
    """Answers by the table above, and remembers who was asked. It can lose or change some answers."""

    missing: set[str] = field(default_factory=set[str])
    altered: set[str] = field(default_factory=set[str])
    asked: list[tuple[str, str]] = field(default_factory=list[tuple[str, str]])

    async def answer(self, call: Call) -> Answer:
        case = next(c for c in CASES if c.question in call.prompt)
        self.asked.append((call.model, case.id))
        if case.id in self.missing:
            raise MissingAnswer(call.fingerprint)
        if case.id in self.altered:
            raise AlteredAnswer("ANSWER: something else")
        right = case.id in KNOWS[call.model]
        # A wrong answer names the model, so two wrong models never agree by accident.
        return Answer(f"ANSWER: {case.expected if right else call.model}", 80, 20)


class Recipes(dict[str, Recipe]):
    """Reads a recipe by its name."""

    def read(self, text: str) -> Recipe:
        if text not in self:
            raise InvalidRecipe("Unknown recipe.")
        return self[text]


class OneBenchmark:
    def get(self, id: str) -> Benchmark | None:
        return BENCHMARK if id == BENCHMARK.id else None


class FixedClock:
    def now(self) -> datetime:
        return datetime(2027, 1, 2, 3, 4, 5, tzinfo=UTC)


def witness(**recipes: Recipe) -> Witness:
    return Witness(Recipes(recipes), OneBenchmark(), CATALOGUE, FixedClock())
