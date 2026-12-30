"""Runs a model file with llama.cpp, inside the enclave, reachable only from this machine."""

import asyncio
import socket
from collections.abc import AsyncGenerator, Callable
from contextlib import asynccontextmanager
from pathlib import PurePath

import httpx

from ..application.ports import AnswerSource, SourceUnavailable

type Connect = Callable[[httpx.AsyncClient], AnswerSource]


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


class LlamaServer:
    def __init__(self, program: str, connect: Connect, *, patience: float = 180, context: int = 4096):
        self._program, self._connect = program, connect
        self._patience, self._context = patience, context

    @asynccontextmanager
    async def running(self, weights: PurePath) -> AsyncGenerator[AnswerSource]:
        port = _free_port()
        try:
            # Its output holds the prompts, so nobody gets to read it.
            process = await asyncio.create_subprocess_exec(
                self._program,
                *("--model", str(weights), "--host", "127.0.0.1", "--port", str(port)),
                *("--ctx-size", str(2 * self._context), "--parallel", "2", "--no-webui"),
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL,
                # The official image finds its libraries only from its own folder.
                cwd=PurePath(self._program).parent,
            )
        except OSError:
            raise SourceUnavailable("The model runtime can't be started.") from None
        try:
            async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{port}/v1/", timeout=300) as client:
                await self._wait(process, client)
                yield self._connect(client)
        finally:
            if process.returncode is None:
                process.terminate()
                try:
                    await asyncio.wait_for(process.wait(), 10)
                except TimeoutError:
                    process.kill()
                    await process.wait()

    async def _wait(self, process: asyncio.subprocess.Process, client: httpx.AsyncClient) -> None:
        try:
            async with asyncio.timeout(self._patience):
                while process.returncode is None:
                    try:
                        if (await client.get("models")).is_success and (await client.get("/health")).is_success:
                            return
                    except httpx.TransportError:
                        pass
                    await asyncio.sleep(0.25)
        except TimeoutError:
            pass
        raise SourceUnavailable("The model didn't start.")
