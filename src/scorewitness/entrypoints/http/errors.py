"""One form for every error (RFC 9457), and a limit for request bodies."""

import re
from http import HTTPStatus
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from .telemetry import log


def problem(request: Request, status: int, detail: str, **more: Any) -> JSONResponse:
    body = {
        "type": "about:blank",
        "title": HTTPStatus(status).phrase,
        "status": status,
        "detail": detail,
        "trace": getattr(request.state, "trace", None),
        **more,
    }
    return JSONResponse(body, status, media_type="application/problem+json")


class BodyLimit:
    """Refuses a large body while it comes in. The length in the header can be missing or wrong."""

    def __init__(self, app: ASGIApp, limit: int, except_for: re.Pattern[str] | None = None):
        self._app, self._limit, self._except_for = app, limit, except_for

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or (self._except_for and self._except_for.fullmatch(scope["path"])):
            return await self._app(scope, receive, send)
        size = 0

        async def limited() -> Message:
            nonlocal size
            message = await receive()
            size += len(message.get("body", b""))
            if size > self._limit:
                raise HTTPException(413, f"A request has at most {self._limit // 1024} KB.")
            return message

        await self._app(scope, limited, send)


def handle_errors(app: FastAPI) -> None:
    async def http_error(request: Request, e: Exception) -> Response:
        assert isinstance(e, StarletteHTTPException)
        return problem(request, e.status_code, str(e.detail))

    async def invalid_request(request: Request, e: Exception) -> Response:
        assert isinstance(e, RequestValidationError)
        # The input isn't sent back. It can be long, and the sender has it.
        errors = [{"field": ".".join(map(str, x["loc"][1:])), "message": x["msg"]} for x in e.errors()]
        return problem(request, 422, "The request isn't valid.", errors=errors)

    async def unexpected(request: Request, e: Exception) -> Response:
        fields = {"trace": getattr(request.state, "trace", None)}
        log.error("unexpected error", exc_info=e, extra={"fields": fields})
        return problem(request, 500, "Something went wrong on our side. Please name the trace when you report it.")

    app.add_exception_handler(StarletteHTTPException, http_error)
    app.add_exception_handler(RequestValidationError, invalid_request)
    app.add_exception_handler(Exception, unexpected)
