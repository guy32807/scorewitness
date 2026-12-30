"""Runs a recipe over a benchmark. The recipe says what it needs next, and this gets it."""

import asyncio
from collections.abc import Callable, Coroutine, Iterable
from dataclasses import dataclass
from typing import Any

from ..domain.benchmark import Benchmark, Case
from ..domain.calls import Answer, Call, Catalogue, compute_used
from ..domain.evaluation import CaseResult, Evaluation, UsedCall
from ..domain.recipe import Done, InvalidRecipe, Recipe
from .ports import AlteredAnswer, AnswerSource, MissingAnswer

type OnResult = Callable[[CaseResult], None]


class IncompleteEvidence(Exception):
    """Some cases can't be graded, because their recorded answers are missing or were changed."""

    def __init__(self, missing: tuple[str, ...], altered: tuple[str, ...]):
        super().__init__(f"{len(missing)} missing, {len(altered)} altered")
        self.missing, self.altered = missing, altered


@dataclass(frozen=True, slots=True)
class Said:
    step: str
    model: str
    text: str
    altered: bool = False


class _CaseRun:
    """One case. Each step runs at most once, however many others read it."""

    def __init__(self, recipe: Recipe, case: Case, source: AnswerSource, catalogue: Catalogue):
        self._recipe, self._case, self._source, self._catalogue = recipe, case, source, catalogue
        self._answers: dict[str, Answer] = {}
        self._calls: dict[str, UsedCall] = {}

    def _texts(self) -> dict[str, str]:
        return {name: answer.text for name, answer in self._answers.items()}

    def _still_needed(self, names: tuple[str, ...]) -> list[str]:
        """The given steps and all that they read, without what we have, in the order of the recipe."""
        wanted = set(names)
        for step in reversed(self._recipe.steps):
            if step.name in wanted:
                wanted.update(step.reads)
        return [s.name for s in self._recipe.steps if s.name in wanted and s.name not in self._answers]

    def said(self) -> list[Said]:
        steps = [s for s in self._recipe.steps if s.name in self._answers]
        return [Said(s.name, s.model, self._answers[s.name].text) for s in steps]

    async def _run_step(self, name: str) -> tuple[str, UsedCall, Answer]:
        step = self._recipe.step(name)
        call = Call(step.model, step.prompt(self._case.question, self._texts()))
        try:
            answer = await self._source.answer(call)
        except AlteredAnswer as e:
            e.step = name
            raise
        return name, UsedCall(name, call.fingerprint, answer.fingerprint), answer

    async def _get(self, names: tuple[str, ...]) -> None:
        """Runs the steps in waves. Everything in one wave has what it needs, so it runs side by side."""
        waiting = self._still_needed(names)
        while waiting:
            ready = [n for n in waiting if all(r in self._answers for r in self._recipe.step(n).reads)]
            for name, call, answer in await _together([self._run_step(n) for n in ready]):
                self._answers[name], self._calls[name] = answer, call
            waiting = [n for n in waiting if n not in self._answers]

    async def result(self) -> CaseResult:
        while not isinstance(decision := self._recipe.reducer.decide(self._texts()), Done):
            await self._get(decision.steps)
        used = {name: self._catalogue[self._recipe.step(name).model] for name in self._answers}
        return CaseResult(
            case=self._case.id,
            text=decision.text,
            correct=self._case.grade(decision.text),
            compute=sum(compute_used(used[name], answer) for name, answer in self._answers.items()),
            calls=tuple(self._calls[s.name] for s in self._recipe.steps if s.name in self._calls),
        )


async def trace(
    recipe: Recipe, case: Case, source: AnswerSource, catalogue: Catalogue
) -> tuple[list[Said], CaseResult | None]:
    """One case with every word, so a person can see where it went wrong. Without a result, an answer was missing or
    changed, and the last entry shows the changed one."""
    run = _CaseRun(recipe, case, source, catalogue)
    result, altered = None, list[Said]()
    try:
        result = await run.result()
    except AlteredAnswer as e:
        altered.append(Said(e.step, recipe.step(e.step).model, e.text, altered=True))
    except MissingAnswer:
        pass
    return run.said() + altered, result


async def _together[T](jobs: Iterable[Coroutine[Any, Any, T]]) -> list[T]:
    """Like asyncio.gather, but the first error stops the others and arrives by itself."""
    try:
        async with asyncio.TaskGroup() as group:
            tasks = [group.create_task(job) for job in jobs]
    except* Exception as errors:
        raise errors.exceptions[0] from None
    return [task.result() for task in tasks]


async def evaluate(
    recipe: Recipe,
    benchmark: Benchmark,
    source: AnswerSource,
    catalogue: Catalogue,
    *,
    parallel: int = 8,
    on_result: OnResult | None = None,
) -> Evaluation:
    """Raises InvalidRecipe for an unknown model, IncompleteEvidence, or SourceUnavailable."""
    if unknown := [model for model in recipe.models if model not in catalogue]:
        raise InvalidRecipe(f"We don't know the model {unknown[0]!r}.")

    places = asyncio.Semaphore(parallel)
    missing: set[str] = set()
    altered: set[str] = set()

    async def run(case: Case) -> CaseResult | None:
        async with places:
            try:
                result = await _CaseRun(recipe, case, source, catalogue).result()
            except MissingAnswer:
                missing.add(case.id)
                return None
            except AlteredAnswer:
                altered.add(case.id)
                return None
        if on_result:
            on_result(result)
        return result

    results = await _together([run(case) for case in benchmark.cases])
    if missing or altered:
        order = [case.id for case in benchmark.cases]
        raise IncompleteEvidence(
            tuple(c for c in order if c in missing),
            tuple(c for c in order if c in altered),
        )
    return Evaluation(tuple(r for r in results if r is not None))
