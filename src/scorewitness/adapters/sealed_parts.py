"""Keeps the encrypted parts in a folder, and opens them for one run.

What a side seals starts with its salt, followed by the content: a benchmark as JSON, or a model file.
"""

import asyncio
import json
from collections.abc import AsyncIterable, Callable, Iterator
from hashlib import sha256
from pathlib import Path
from secrets import token_bytes
from shutil import rmtree
from typing import BinaryIO

from ..application.sealed_run import CannotOpen, Problem, Refused, RunFailed
from ..domain.benchmark import Benchmark, Case
from ..domain.sealed import SALT_BYTES, Role, Terms

type Opener = Callable[[BinaryIO, bytes], Iterator[bytes]]
"""Decrypts a file under a context. Raises CannotOpen."""

MAX_BENCHMARK = 16 * 1024 * 1024
MAX_CASES = 5_000


def benchmark_from_json(content: bytes) -> Benchmark:
    """Raises ValueError. The message never quotes the content."""
    try:
        value = json.loads(content)
        cases = tuple(Case(**{k: str(c[k]) for k in ("id", "family", "question", "expected")}) for c in value["cases"])
        found = Benchmark(str(value["id"]), str(value["title"]), cases)
    except (KeyError, TypeError, ValueError):
        raise ValueError("A benchmark has an id, a title, and cases with id, family, question and expected.") from None
    if not 1 <= len(cases) <= MAX_CASES or len({c.id for c in cases}) != len(cases):
        raise ValueError(f"A benchmark has between 1 and {MAX_CASES} cases, each with its own id.")
    return found


def commit_to_file(file: BinaryIO, salt: bytes) -> str:
    """The same commitment as in the domain, for a file that doesn't fit into memory."""
    digest = sha256()
    while block := file.read(1024 * 1024):
        digest.update(block)
    return sha256(salt + digest.digest()).hexdigest()


class WithSalt:
    """Reads the salt first, and then the file."""

    def __init__(self, salt: bytes, file: BinaryIO):
        self._salt, self._file = salt, file

    def read(self, size: int, /) -> bytes:
        start, self._salt = self._salt[:size], self._salt[size:]
        return start + self._file.read(size - len(start))


def new_salt() -> bytes:
    return token_bytes(SALT_BYTES)


class SealedFolder:
    """`incoming` holds only encrypted files. `open` holds the model in the clear while it runs, so it must be a folder
    in memory, which the enclave protects."""

    def __init__(self, incoming: Path, opened: Path, opener: Opener, max_bytes: int):
        self._incoming, self._opened, self._opener, self._max = incoming, opened, opener, max_bytes
        for folder in (incoming, opened):
            folder.mkdir(parents=True, exist_ok=True, mode=0o700)

    def _file(self, terms: Terms, role: Role) -> Path:
        return self._incoming / f"{terms.fingerprint}.{role.value}"

    async def store(self, terms: Terms, role: Role, blocks: AsyncIterable[bytes]) -> None:
        """Raises Refused when it's too large. A half-finished file never counts as a part."""
        target, size = self._file(terms, role), 0
        limit = MAX_BENCHMARK if role is Role.EVALUATOR else self._max
        partial = target.with_name(f"{target.name}.{token_bytes(4).hex()}")
        try:
            with partial.open("xb") as out:
                async for block in blocks:
                    size += len(block)
                    if size > limit:
                        raise Refused(f"This part is larger than {limit // 1024**2} MB.")
                    await asyncio.to_thread(out.write, block)
            partial.replace(target)
        finally:
            partial.unlink(missing_ok=True)

    def _open(self, terms: Terms, role: Role) -> Iterator[bytes]:
        with self._file(terms, role).open("rb") as sealed:
            yield from self._opener(sealed, terms.sealing_context(role))

    async def benchmark(self, terms: Terms) -> Benchmark:
        def read() -> Benchmark:
            try:
                content = b"".join(self._open(terms, Role.EVALUATOR))
            except CannotOpen:
                raise RunFailed(Problem.UNREADABLE_PART) from None
            salt, body = content[:SALT_BYTES], content[SALT_BYTES:]
            if sha256(salt + sha256(body).digest()).hexdigest() != terms.benchmark:
                raise RunFailed(Problem.OTHER_BENCHMARK)
            try:
                return benchmark_from_json(body)
            except ValueError:
                raise RunFailed(Problem.UNREADABLE_PART) from None

        return await asyncio.to_thread(read)

    async def model(self, terms: Terms) -> Path:
        def read() -> Path:
            target, digest = self._opened / f"{terms.fingerprint}.gguf", sha256()
            salt = b""
            try:
                with target.open("wb") as out:
                    for block in self._open(terms, Role.MODEL_OWNER):
                        if not salt:
                            salt, block = block[:SALT_BYTES], block[SALT_BYTES:]
                        digest.update(block)
                        out.write(block)
            except CannotOpen:
                target.unlink(missing_ok=True)
                raise RunFailed(Problem.UNREADABLE_PART) from None
            if sha256(salt + digest.digest()).hexdigest() != terms.model:
                target.unlink(missing_ok=True)
                raise RunFailed(Problem.OTHER_MODEL)
            return target

        return await asyncio.to_thread(read)

    async def forget(self, terms: Terms) -> None:
        for role in Role:
            self._file(terms, role).unlink(missing_ok=True)
        (self._opened / f"{terms.fingerprint}.gguf").unlink(missing_ok=True)

    def forget_all(self) -> None:
        for folder in (self._incoming, self._opened):
            rmtree(folder, ignore_errors=True)
