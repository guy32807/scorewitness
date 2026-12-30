"""The server inside the enclave. The network around it isn't trusted, and it doesn't have to be: parts arrive
encrypted, approvals are signed, and the receipt carries its own evidence.

    uvicorn --factory scorewitness.entrypoints.http.enclave:from_environment
"""

import asyncio
import re
from base64 import b64decode
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from typing import Annotated, Any

from fastapi import FastAPI, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field

from ...adapters.ed25519 import InvalidKey
from ...application.sealed_receipt import terms_from_json
from ...application.sealed_run import Refused, State
from ...bootstrap import Enclave, EnclaveSettings, build_enclave
from ...domain.sealed import InvalidTerms, Role
from .errors import BodyLimit, handle_errors, problem
from .telemetry import Telemetry, log, log_as_json

_PART = re.compile(r"/v1/runs/[0-9a-f]{64}/parts/\w+")


class Proposal(BaseModel):
    model_config = ConfigDict(extra="forbid")

    terms: dict[str, Any]
    role: Role
    signature: str = Field(max_length=200)


class Approval(BaseModel):
    model_config = ConfigDict(extra="forbid")

    signature: str = Field(max_length=200)


class RunView(BaseModel):
    id: str
    state: State
    waits_for: list[str]
    problem: str | None
    receipt: dict[str, Any] | None


class EvidenceView(BaseModel):
    sealing: str
    signing: str
    nonce: str
    evidence: str


def _signature(text: str) -> bytes:
    try:
        return b64decode(text, validate=True)
    except ValueError:
        raise HTTPException(422, "A signature is written as base64.") from None


def create_enclave_app(enclave: Enclave) -> FastAPI:
    # One run at a time: each needs the memory for a whole model.
    ready: asyncio.Queue[str] = asyncio.Queue()
    queued: set[str] = set()

    async def work() -> None:
        while True:
            id = await ready.get()
            await enclave.runs.execute(id)
            run = enclave.runs.get(id)
            log.info("run ended", extra={"fields": {"run": id, "state": run.state, "problem": run.problem}})

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncGenerator[None]:
        worker = asyncio.create_task(work())
        try:
            yield
        finally:
            worker.cancel()
            enclave.parts.forget_all()

    app = FastAPI(title="Scorewitness enclave", version="0.2.0", docs_url=None, redoc_url=None, lifespan=lifespan)
    # Parts have their own limits, and they are written to disk while they come in.
    app.add_middleware(BodyLimit, limit=64 * 1024, except_for=_PART)
    app.add_middleware(Telemetry)
    handle_errors(app)

    async def refused(request: Request, e: Exception):
        return problem(request, 409, str(e))

    async def invalid(request: Request, e: Exception):
        return problem(request, 422, str(e))

    app.add_exception_handler(Refused, refused)
    app.add_exception_handler(InvalidTerms, invalid)
    app.add_exception_handler(InvalidKey, invalid)

    def view(id: str) -> RunView:
        try:
            run = enclave.runs.get(id)
        except KeyError:
            raise HTTPException(404, "This enclave knows no such run. After a restart, all runs are gone.") from None
        if run.state is State.READY and id not in queued:
            queued.add(id)
            ready.put_nowait(id)
        return RunView(id=id, state=run.state, waits_for=run.waits_for(), problem=run.problem, receipt=run.receipt)

    @app.get("/v1/evidence")
    async def get_evidence(  # pyright: ignore[reportUnusedFunction]
        nonce: Annotated[str, Query(min_length=16, max_length=100)],
    ) -> EvidenceView:
        """Proof of what runs here, made now for your nonce. Check it before you send anything."""
        evidence = await enclave.attestor.evidence(enclave.keys.binding(nonce))
        return EvidenceView(sealing=enclave.keys.sealing, signing=enclave.keys.signing, nonce=nonce, evidence=evidence)

    @app.post("/v1/runs", status_code=201)
    async def post_run(body: Proposal) -> RunView:  # pyright: ignore[reportUnusedFunction]
        """Both sides send the same terms, each with its own signature. The order doesn't matter."""
        return view(enclave.runs.propose(terms_from_json(body.terms), body.role, _signature(body.signature)))

    @app.put("/v1/runs/{id}/parts/{role}")
    async def put_part(id: str, role: Role, request: Request) -> RunView:  # pyright: ignore[reportUnusedFunction]
        """The encrypted part of one side, as plain bytes."""
        view(id)
        terms = enclave.runs.expects_part(id, role)
        await enclave.parts.store(terms, role, request.stream())
        enclave.runs.part_arrived(id, role)
        return view(id)

    @app.get("/v1/runs/{id}")
    async def get_run(id: str) -> RunView:  # pyright: ignore[reportUnusedFunction]
        return view(id)

    @app.get("/healthz")
    async def healthz() -> dict[str, str]:  # pyright: ignore[reportUnusedFunction]
        return {"status": "ok"}

    return app


def from_environment() -> FastAPI:
    log_as_json()
    return create_enclave_app(build_enclave(EnclaveSettings()))  # pyright: ignore[reportCallIssue]
