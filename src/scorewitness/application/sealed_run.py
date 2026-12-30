"""What happens inside the enclave: collect two approvals and two sealed parts, run once, let the agreed result out."""

from collections.abc import Mapping
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from pathlib import PurePath
from typing import Any, Protocol

from ..domain.benchmark import Benchmark
from ..domain.calls import ModelCard
from ..domain.recipe import Recipe, Step, Take
from ..domain.sealed import EnclaveKeys, Released, Role, Terms, TooFewCases, release
from .evaluate import evaluate
from .ports import AnswerSource, Clock, SignatureChecker, Signer, SourceUnavailable

PRIVATE_MODEL = "sealed/model"


class Problem(StrEnum):
    """Why a run failed. These names go outside. An error message could quote a private question, so none ever does."""

    UNREADABLE_PART = "unreadable_part"
    OTHER_BENCHMARK = "other_benchmark"
    OTHER_MODEL = "other_model"
    TOO_FEW_CASES = "too_few_cases"
    MODEL_FAILED = "model_failed"
    ENCLAVE_FAILED = "enclave_failed"


class RunFailed(Exception):
    def __init__(self, problem: Problem):
        super().__init__(problem.value)
        self.problem = problem


class CannotOpen(Exception):
    """Another key, other terms, or a changed file. We can't tell which one, and shouldn't."""


class Refused(Exception):
    """This step isn't allowed now. The message is for the caller, and holds nothing private."""


class SealedParts(Protocol):
    """The encrypted parts, and the only way to open them. Raises RunFailed."""

    async def benchmark(self, terms: Terms) -> Benchmark: ...

    async def model(self, terms: Terms) -> PurePath: ...

    async def forget(self, terms: Terms) -> None: ...


class ModelRunner(Protocol):
    """Starts a model from its file, inside the enclave, and stops it at the end."""

    def running(self, weights: PurePath) -> AbstractAsyncContextManager[AnswerSource]: ...


class Attestor(Protocol):
    """Asks the platform for evidence about this enclave, with the binding in it."""

    async def evidence(self, binding: str) -> str: ...


class Checkers(Protocol):
    def for_key(self, public_key: str) -> SignatureChecker: ...


class State(StrEnum):
    WAITING = "waiting"
    READY = "ready"
    RUNNING = "running"
    DONE = "done"
    FAILED = "failed"


@dataclass
class Run:
    terms: Terms
    since: datetime
    approvals: dict[Role, bytes] = field(default_factory=dict[Role, bytes])
    parts: set[Role] = field(default_factory=set[Role])
    state: State = State.WAITING
    problem: Problem | None = None
    receipt: dict[str, Any] | None = None

    def waits_for(self) -> list[str]:
        missing = [f"approval of the {role.value}" for role in Role if role not in self.approvals]
        return missing + [f"part of the {role.value}" for role in Role if role not in self.parts]


@dataclass(frozen=True, slots=True)
class Finished:
    """All that a receipt says about a double-blind run."""

    terms: Terms
    approvals: Mapping[Role, bytes]
    released: Released
    keys: EnclaveKeys
    nonce: str
    evidence: str
    started: datetime
    finished: datetime


class ReceiptWriter(Protocol):
    def __call__(self, run: Finished, signer: Signer) -> dict[str, Any]: ...


class SealedRuns:
    """The runs of one enclave. They live in memory only: a restart means new keys, so old parts can't be opened."""

    def __init__(
        self,
        keys: EnclaveKeys,
        signer: Signer,
        checkers: Checkers,
        parts: SealedParts,
        models: ModelRunner,
        attestor: Attestor,
        clock: Clock,
        write_receipt: ReceiptWriter,
        most: int = 16,
    ):
        self._keys, self._signer, self._checkers = keys, signer, checkers
        self._parts, self._models, self._attestor, self._clock = parts, models, attestor, clock
        self._write_receipt, self._most = write_receipt, most
        self._runs: dict[str, Run] = {}

    def get(self, id: str) -> Run:
        """Raises KeyError."""
        return self._runs[id]

    def propose(self, terms: Terms, role: Role, signature: bytes) -> str:
        """Whoever proposes has to sign, so strangers can't fill up the enclave with terms that name others."""
        id = terms.fingerprint
        if id not in self._runs:
            self._check_signature(terms, role, signature)
            if len(self._runs) >= self._most:
                raise Refused("This enclave has no room for another run.")
            self._runs[id] = Run(terms, self._clock.now())
        self.approve(id, role, signature)
        return id

    def approve(self, id: str, role: Role, signature: bytes) -> None:
        run = self._runs[id]
        self._check_signature(run.terms, role, signature)
        run.approvals[role] = signature
        self._update(run)

    def expects_part(self, id: str, role: Role) -> Terms:
        """Call this before taking a part. A false part can stop the run, but it can't change
        the result, because the terms name the right one."""
        run = self._runs[id]
        if role not in run.approvals:
            raise Refused(f"The {role.value} has to approve the terms first.")
        if role in run.parts:
            raise Refused("This part is here already.")
        return run.terms

    def part_arrived(self, id: str, role: Role) -> None:
        run = self._runs[id]
        run.parts.add(role)
        self._update(run)

    def _check_signature(self, terms: Terms, role: Role, signature: bytes) -> None:
        if not self._checkers.for_key(terms.key_of(role)).accepts(terms.approval, signature):
            raise Refused(f"This isn't the signature of the {role.value} under these terms.")

    @staticmethod
    def _update(run: Run) -> None:
        if run.state is State.WAITING and not run.waits_for():
            run.state = State.READY

    async def execute(self, id: str) -> None:
        """Runs once. The same terms never run a second time, because each run lets out a little more."""
        run = self._runs[id]
        if run.state is not State.READY:
            raise Refused("This run isn't ready, or it was started already.")
        run.state = State.RUNNING
        try:
            run.receipt = await self._run(run)
            run.state = State.DONE
        except RunFailed as e:
            run.problem, run.state = e.problem, State.FAILED
        except Exception:
            # What went wrong could hold private text. It isn't passed on, and it isn't written to the log.
            run.problem, run.state = Problem.ENCLAVE_FAILED, State.FAILED
        finally:
            await self._parts.forget(run.terms)

    async def _run(self, run: Run) -> dict[str, Any]:
        terms, started = run.terms, self._clock.now()
        benchmark = await self._parts.benchmark(terms)
        if len(benchmark.cases) < terms.release.min_cases:
            raise RunFailed(Problem.TOO_FEW_CASES)
        weights = await self._parts.model(terms)
        recipe = Recipe((Step("model", PRIVATE_MODEL, terms.instruction),), Take("model"))
        catalogue = {PRIVATE_MODEL: ModelCard(PRIVATE_MODEL, "The sealed model", 0, terms.model)}
        try:
            async with self._models.running(weights) as source:
                found = await evaluate(recipe, benchmark, source, catalogue, parallel=2)
        except SourceUnavailable:
            raise RunFailed(Problem.MODEL_FAILED) from None
        try:
            released = release(found, benchmark, terms.release)
        except TooFewCases:
            raise RunFailed(Problem.TOO_FEW_CASES) from None
        # Asked for at the end, so the evidence is valid at the time that the receipt names.
        nonce = terms.fingerprint
        evidence = await self._attestor.evidence(self._keys.binding(nonce))
        finished = self._clock.now()
        return self._write_receipt(
            Finished(terms, run.approvals, released, self._keys, nonce, evidence, started, finished), self._signer
        )
