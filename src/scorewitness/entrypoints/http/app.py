"""The HTTP side: it turns requests into calls to the core, and results into JSON. It decides nothing by itself."""

import json
from typing import Annotated

from fastapi import FastAPI, HTTPException, Request
from fastapi import Path as InPath
from fastapi.responses import JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from ...application.evaluate import IncompleteEvidence, trace
from ...application.forgery import Forgery
from ...application.ports import Entry
from ...application.receipt import receipt
from ...bootstrap import Services
from ...domain.claim import Claim, Method
from ...domain.recipe import InvalidRecipe
from .errors import BodyLimit, handle_errors, problem
from .telemetry import Telemetry
from .views import (
    BoardView,
    CaseSummary,
    CaseView,
    ClaimBody,
    ClaimView,
    EvaluateBody,
    ExaminationView,
    IngredientsView,
    KeyView,
    ModelView,
    RowView,
    SaidView,
    SealedView,
    WitnessedView,
)

MAX_BODY = 64 * 1024


def create_app(services: Services) -> FastAPI:
    app = FastAPI(
        title="Scorewitness",
        version="0.2.0",
        description="Replays a claimed benchmark score, and signs what it found.",
        docs_url=None,
        redoc_url=None,
        openapi_url="/api/openapi.json",
    )
    app.add_middleware(BodyLimit, limit=MAX_BODY)
    app.add_middleware(Telemetry)
    _handle_errors(app)
    _add_routes(app, services)
    return app


def _handle_errors(app: FastAPI) -> None:
    handle_errors(app)

    async def invalid_recipe(request: Request, e: Exception) -> Response:
        return problem(request, 422, str(e))

    async def incomplete(request: Request, e: Exception) -> Response:
        assert isinstance(e, IncompleteEvidence)
        detail = f"Answers for {len(e.missing) + len(e.altered)} cases aren't recorded, so this can't be replayed."
        return problem(request, 422, detail, cases=[*e.missing, *e.altered][:10])

    app.add_exception_handler(InvalidRecipe, invalid_recipe)
    app.add_exception_handler(IncompleteEvidence, incomplete)


def _add_routes(app: FastAPI, services: Services) -> None:
    benchmark = services.benchmarks.all()[0]
    summaries = [CaseSummary(id=c.id, family=c.family) for c in benchmark.cases]
    cases = {case.id: case for case in benchmark.cases}
    board: BoardView | None = None

    def find(id: str) -> Entry:
        if entry := services.by_id.get(id):
            return entry
        raise HTTPException(404, "There is no claim with this name.")

    async def witnessed(claim: Claim) -> WitnessedView:
        seen = await services.witness.examine(claim, services.tapes.get("main"), Method.REPLAY)
        return WitnessedView(
            claim=ClaimBody.of(claim),
            examination=ExaminationView.of(seen),
            receipt=receipt(seen, services.signer),
        )

    @app.get("/api/board", operation_id="board")
    async def get_board() -> BoardView:  # pyright: ignore[reportUnusedFunction]
        """All claims, each replayed. Only confirmed ones have a rank."""
        nonlocal board
        # The files can't change while we run, so one replay is enough. Two at once would only do the work twice.
        if board is None:
            board = BoardView(
                benchmark=benchmark.id,
                title=benchmark.title,
                cases=len(benchmark.cases),
                models=[card.title for card in services.catalogue.values()],
                rows=[RowView.of(row) for row in await services.board()],
            )
        return board

    @app.get("/api/claims/{id}", operation_id="claim")
    async def get_claim(id: str) -> ClaimView:  # pyright: ignore[reportUnusedFunction]
        """Replays one claim now, and signs a receipt for it."""
        entry = find(id)
        seen = await services.replay(entry)
        try:
            recipe = services.recipes.read(entry.claim.recipe)
        except InvalidRecipe:
            recipe = None
        return ClaimView.create(entry, seen, receipt(seen, services.signer), recipe, summaries)

    @app.get("/api/claims/{id}/cases/{case}", operation_id="case")
    async def get_case(  # pyright: ignore[reportUnusedFunction]
        id: str, case: Annotated[str, InPath(max_length=100)]
    ) -> CaseView:
        """One question with everything that the models said."""
        entry = find(id)
        if case not in cases:
            raise HTTPException(404, "There is no case with this name.")
        asked = cases[case]
        recipe = services.recipes.read(entry.claim.recipe)
        said, result = await trace(recipe, asked, services.tapes.get(entry.tape), services.catalogue)
        return CaseView(
            id=asked.id,
            family=asked.family,
            question=asked.question,
            expected=asked.expected,
            result=result.text if result else None,
            correct=result.correct if result else None,
            said=[SaidView(step=s.step, model=s.model, text=s.text, altered=s.altered) for s in said],
        )

    @app.get("/api/ingredients", operation_id="ingredients")
    async def get_ingredients() -> IngredientsView:  # pyright: ignore[reportUnusedFunction]
        """What can be combined freely, because every answer is recorded."""
        models = [ModelView(id=m.id, title=m.title, billions=m.billions) for m in services.catalogue.values()]
        return IngredientsView(instruction=services.instruction, models=models)

    @app.post("/api/evaluate", operation_id="evaluate")
    async def post_evaluate(body: EvaluateBody) -> WitnessedView:  # pyright: ignore[reportUnusedFunction]
        """Runs a recipe on the recorded answers. The result is a claim that can be checked like any other."""
        claim, _ = await services.witness.claim(body.recipe, benchmark.id, services.tapes.get("main"))
        return await witnessed(claim)

    @app.post("/api/witness", operation_id="witness")
    async def post_witness(body: ClaimBody) -> WitnessedView:  # pyright: ignore[reportUnusedFunction]
        """Replays a claim that somebody sends, and signs what came out."""
        return await witnessed(body.to_claim())

    @app.get("/api/sealed/example", operation_id="sealedExample")
    async def get_sealed_example(  # pyright: ignore[reportUnusedFunction]
        forgery: Forgery | None = None,
    ) -> SealedView:
        """The receipt of a double-blind run, checked now. With `forgery`, somebody has tampered with it first."""
        shown = await services.sealed.forged(forgery) if forgery else services.sealed.receipt
        return SealedView.of(services.sealed.check(shown), shown)

    @app.get("/.well-known/scorewitness-keys.json", operation_id="keys")
    async def get_keys() -> KeyView:  # pyright: ignore[reportUnusedFunction]
        """The public key for our receipts. The list is empty when this copy has no key."""
        return KeyView(keys=[services.signer.jwk] if services.signer else [])

    @app.get("/healthz", include_in_schema=False)
    async def healthz() -> dict[str, str]:  # pyright: ignore[reportUnusedFunction]
        """The process runs."""
        return {"status": "ok"}

    @app.get("/readyz", include_in_schema=False)
    async def readyz() -> JSONResponse:  # pyright: ignore[reportUnusedFunction]
        """The data is there. A missing key only weakens us, so it's named and doesn't stop anything."""
        answers = len(services.tapes.get("main"))
        ready = bool(answers and services.by_id)
        body = {
            "status": "ready" if ready else "not ready",
            "answers": answers,
            "claims": len(services.by_id),
            "receipts": "signed" if services.signer else "unsigned",
        }
        return JSONResponse(body, 200 if ready else 503)


def serve_web(app: FastAPI, folder: str) -> None:
    app.mount("/", StaticFiles(directory=folder, html=True))


def openapi(services: Services) -> str:
    """The description of the API. The web page gets its types from it."""
    return json.dumps(create_app(services).openapi(), indent=1, ensure_ascii=False) + "\n"
