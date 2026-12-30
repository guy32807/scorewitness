"""Benchmarks, models and claims as JSON files. They live in Git, so their history can't be changed quietly."""

import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from ..application.ports import Entry
from ..domain.benchmark import Benchmark, Case
from ..domain.calls import ModelCard
from ..domain.claim import Claim


def _load(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


class FileBenchmarks:
    def __init__(self, folder: Path):
        found = [_load(file) for file in sorted(folder.glob("*.json"))]
        self._all = {b["id"]: Benchmark(b["id"], b["title"], tuple(Case(**c) for c in b["cases"])) for b in found}

    def get(self, id: str) -> Benchmark | None:
        return self._all.get(id)

    def all(self) -> Sequence[Benchmark]:
        return list(self._all.values())


class FileCatalogue(dict[str, ModelCard]):
    """The models by name. `server_names` is what a model server calls them."""

    def __init__(self, file: Path):
        rows = _load(file)
        super().__init__(
            {m["id"]: ModelCard(m["id"], m["title"], m["billions"], m["weights"]) for m in rows},
        )
        self.server_names: dict[str, str] = {m["id"]: m["server_name"] for m in rows}


def claim_from_json(value: Any) -> Claim:
    """Raises ValueError when something is missing or has the wrong type."""
    try:
        claim = Claim(**value)
        strings = (claim.recipe, claim.benchmark, claim.benchmark_fingerprint, claim.outcomes, claim.evidence)
        numbers = (claim.score, claim.compute_per_case)
        if not all(type(s) is str for s in strings) or not all(type(n) in (int, float) for n in numbers):
            raise TypeError("a field has the wrong type")
    except TypeError as e:
        raise ValueError(f"This isn't a claim: {e}") from None
    return claim


class FileLedger:
    """One file for each claim."""

    def __init__(self, folder: Path):
        rows = [(file.stem, _load(file)) for file in sorted(folder.glob("*.json"))]
        self._entries = [
            Entry(name, row["title"], claim_from_json(row["claim"]), row.get("flaw"), row.get("tape", "main"))
            for name, row in rows
        ]

    def entries(self) -> Sequence[Entry]:
        return self._entries
