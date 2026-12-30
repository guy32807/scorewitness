"""Asks real models through the chat API that Ollama, vLLM, OpenRouter and many others share."""

import asyncio
from collections.abc import Mapping
from typing import Any

import httpx

from ..application.ports import SourceUnavailable
from ..domain.calls import Answer, Call

_WORTH_A_RETRY = {408, 429, 500, 502, 503, 504}


class OpenAICompatible:
    """`names` maps our model names to the names on the server. The settings are part of what a tape means,
    so they are fixed here and not open to each caller."""

    TEMPERATURE = 0
    SEED = 7
    MAX_TOKENS = 1024

    def __init__(self, client: httpx.AsyncClient, names: Mapping[str, str], *, tries: int = 3, wait: float = 1.0):
        self._client, self._names, self._tries, self._wait = client, names, tries, wait

    async def answer(self, call: Call) -> Answer:
        if call.model not in self._names:
            raise SourceUnavailable(f"No server is set up for {call.model}.")
        body = {
            "model": self._names[call.model],
            "messages": [{"role": "user", "content": call.prompt}],
            "temperature": self.TEMPERATURE,
            "seed": self.SEED,
            "max_tokens": self.MAX_TOKENS,
        }
        reply = await self._post(body)
        try:
            text = reply["choices"][0]["message"]["content"] or ""
            usage = reply["usage"]
            return Answer(text, int(usage["prompt_tokens"]), int(usage["completion_tokens"]))
        except (KeyError, IndexError, TypeError):
            raise SourceUnavailable("The model server sent a reply that we can't read.") from None

    async def _post(self, body: dict[str, Any]) -> Any:
        problem = "no answer"
        for attempt in range(self._tries):
            if attempt:
                await asyncio.sleep(self._wait * 2 ** (attempt - 1))
            try:
                reply = await self._client.post("chat/completions", json=body)
                if reply.is_success:
                    return reply.json()
                problem = f"status {reply.status_code}"
                if reply.status_code not in _WORTH_A_RETRY:
                    break
            except (httpx.TransportError, ValueError) as e:
                problem = type(e).__name__
        raise SourceUnavailable(f"The model server didn't answer: {problem}.")
