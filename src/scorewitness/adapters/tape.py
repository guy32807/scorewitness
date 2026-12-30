"""Recorded answers. A tape is a folder with one JSON line for each call, filed under the fingerprint of the call."""

import json
from collections.abc import Iterable
from pathlib import Path

from ..application.ports import AlteredAnswer, AnswerSource, MissingAnswer
from ..domain.calls import Answer, Call


class Tape:
    """Replays answers. Each one is checked against its own fingerprint when it's used, so a changed one is noticed.

    Later folders win over earlier ones.
    """

    def __init__(self, folders: Iterable[Path]):
        self._lines: dict[str, tuple[Answer, str]] = {}
        for folder in folders:
            for file in sorted(folder.glob("*.jsonl")):
                for line in file.read_text(encoding="utf-8").splitlines():
                    row = json.loads(line)
                    self._lines[row["call"]] = (Answer(row["text"], row["in"], row["out"]), row["answer"])

    def __len__(self) -> int:
        return len(self._lines)

    async def answer(self, call: Call) -> Answer:
        try:
            answer, written_down = self._lines[call.fingerprint]
        except KeyError:
            raise MissingAnswer(call.fingerprint) from None
        if answer.fingerprint != written_down:
            raise AlteredAnswer(answer.text)
        return answer


class Tapes:
    """All tapes of this copy, by name. `main` lies under each of the others."""

    def __init__(self, root: Path):
        self._root = root
        self._open: dict[str, Tape] = {}

    def get(self, name: str) -> Tape:
        if name not in self._open:
            folders = [self._root / "main"] + ([self._root / name] if name != "main" else [])
            self._open[name] = Tape(folders)
        return self._open[name]


class Recorder:
    """Wraps another source and writes down each new answer. What is on the tape already isn't asked again."""

    def __init__(self, source: AnswerSource, folder: Path):
        folder.mkdir(parents=True, exist_ok=True)
        self._source, self._folder = source, folder
        self._tape = Tape([folder])
        self._new: dict[str, Answer] = {}

    async def answer(self, call: Call) -> Answer:
        if call.fingerprint in self._new:
            return self._new[call.fingerprint]
        try:
            return await self._tape.answer(call)
        except MissingAnswer:
            answer = await self._source.answer(call)
        self._new[call.fingerprint] = answer
        row = {
            "call": call.fingerprint,
            "text": answer.text,
            "in": answer.tokens_in,
            "out": answer.tokens_out,
            "answer": answer.fingerprint,
        }
        file = self._folder / f"{call.model.replace('/', '--')}.jsonl"
        with file.open("a", encoding="utf-8") as tape:
            tape.write(json.dumps(row, ensure_ascii=False) + "\n")
        return answer
