"""The only place that knows which adapter goes with which port."""

from dataclasses import dataclass
from functools import cached_property
from pathlib import Path

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

from .adapters.clock import SystemClock
from .adapters.ed25519 import Ed25519Signer
from .adapters.files import FileBenchmarks, FileCatalogue, FileLedger
from .adapters.tape import Tapes
from .adapters.url4_recipes import Url4Recipes
from .application.board import Row, build_board
from .application.ports import Clock, Entry
from .application.witness import Examination, Witness
from .domain.claim import Method

DATA = Path(__file__).parent / "data"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="SCOREWITNESS_")

    data: Path = DATA
    signing_key: SecretStr | None = None
    """Without a key everything works, and receipts are unsigned and say so."""
    web: Path | None = None
    """The built web page, when this process should serve it too."""


@dataclass(frozen=True)
class Services:
    witness: Witness
    recipes: Url4Recipes
    benchmarks: FileBenchmarks
    catalogue: FileCatalogue
    ledger: FileLedger
    tapes: Tapes
    signer: Ed25519Signer | None
    instruction: str
    """The question that every model was asked, so its answers can be combined freely."""

    @cached_property
    def by_id(self) -> dict[str, Entry]:
        return {entry.id: entry for entry in self.ledger.entries()}

    async def replay(self, entry: Entry) -> Examination:
        return await self.witness.examine(entry.claim, self.tapes.get(entry.tape), Method.REPLAY)

    async def board(self) -> list[Row]:
        return build_board([(entry, await self.replay(entry)) for entry in self.ledger.entries()])


def build(settings: Settings, clock: Clock | None = None) -> Services:
    recipes = Url4Recipes()
    benchmarks = FileBenchmarks(settings.data / "benchmarks")
    catalogue = FileCatalogue(settings.data / "models.json")
    key = settings.signing_key
    return Services(
        witness=Witness(recipes, benchmarks, catalogue, clock or SystemClock()),
        recipes=recipes,
        benchmarks=benchmarks,
        catalogue=catalogue,
        ledger=FileLedger(settings.data / "ledger"),
        tapes=Tapes(settings.data / "tapes"),
        instruction=(settings.data / "instruction.txt").read_text(encoding="utf-8").strip(),
        signer=Ed25519Signer(key.get_secret_value()) if key and key.get_secret_value() else None,
    )
