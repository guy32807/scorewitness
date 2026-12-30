"""The only place that knows which adapter goes with which port."""

import json
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path
from typing import Any, Literal

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

from .adapters.attestation import ConfidentialSpaceAttestor, SoftwareAttestor, SoftwareReader
from .adapters.clock import SystemClock
from .adapters.ed25519 import Ed25519Checkers, Ed25519Signer
from .adapters.files import FileBenchmarks, FileCatalogue, FileLedger
from .adapters.llama_server import LlamaServer
from .adapters.openai_compatible import OpenAICompatible
from .adapters.sealed_parts import SealedFolder
from .adapters.sealing import SealingKey
from .adapters.tape import Tapes
from .adapters.url4_recipes import Url4Recipes
from .application.board import Row, build_board
from .application.forgery import Forgery, forge
from .application.ports import Clock, Entry
from .application.sealed_receipt import CheckedReceipt, check_sealed_receipt, write_sealed_receipt
from .application.sealed_run import PRIVATE_MODEL, Attestor, ModelRunner, SealedRuns
from .application.witness import Examination, Witness
from .domain.claim import Method
from .domain.sealed import EnclaveKeys

DATA = Path(__file__).parent / "data"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="SCOREWITNESS_")

    data: Path = DATA
    signing_key: SecretStr | None = None
    """Without a key everything works, and receipts are unsigned and say so."""
    web: Path | None = None
    """The built web page, when this process should serve it too."""


@dataclass(frozen=True)
class SealedExample:
    """The receipt of a real double-blind run, which ran without protected hardware and so must fail that check."""

    receipt: dict[str, Any]

    async def forged(self, how: Forgery) -> dict[str, Any]:
        forger = Ed25519Signer(Ed25519Signer.new_key())
        workload = check_sealed_receipt(self.receipt, SoftwareReader(), Ed25519Checkers()).workload
        return await forge(self.receipt, how, forger, forger.public_key, SoftwareAttestor(workload))

    def check(self, receipt: dict[str, Any]) -> CheckedReceipt:
        return check_sealed_receipt(receipt, SoftwareReader(), Ed25519Checkers())


@dataclass(frozen=True)
class Services:
    witness: Witness
    recipes: Url4Recipes
    benchmarks: FileBenchmarks
    catalogue: FileCatalogue
    ledger: FileLedger
    tapes: Tapes
    signer: Ed25519Signer | None
    sealed: SealedExample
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
        sealed=SealedExample(json.loads((DATA / "sealed-example.json").read_text(encoding="utf-8"))),
        instruction=(settings.data / "instruction.txt").read_text(encoding="utf-8").strip(),
        signer=Ed25519Signer(key.get_secret_value()) if key and key.get_secret_value() else None,
    )


class EnclaveSettings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="SCOREWITNESS_ENCLAVE_")

    platform: Literal["confidential_space", "software"]
    """There is no default. An enclave without protection must be a decision, and not something forgotten."""
    workload: str = ""
    """Only for software: the digest that it says about itself."""
    incoming: Path = Path("/work/incoming")
    opened: Path = Path("/dev/shm/scorewitness")
    max_model_mb: int = 4096
    llama_server: str = "/app/llama-server"


@dataclass(frozen=True)
class Enclave:
    keys: EnclaveKeys
    runs: SealedRuns
    parts: SealedFolder
    attestor: Attestor


def build_enclave(settings: EnclaveSettings, models: ModelRunner | None = None) -> Enclave:
    """All keys are made here, and exist only in this process."""
    sealing, signer = SealingKey(), Ed25519Signer(Ed25519Signer.new_key())
    keys = EnclaveKeys(sealing.public_key, signer.public_key)
    parts = SealedFolder(settings.incoming, settings.opened, sealing.open, settings.max_model_mb * 1024**2)
    attestor: Attestor = (
        ConfidentialSpaceAttestor()
        if settings.platform == "confidential_space"
        else SoftwareAttestor(settings.workload)
    )
    runner = models or LlamaServer(
        settings.llama_server, lambda client: OpenAICompatible(client, {PRIVATE_MODEL: "model"})
    )
    runs = SealedRuns(keys, signer, Ed25519Checkers(), parts, runner, attestor, SystemClock(), write_sealed_receipt)
    return Enclave(keys, runs, parts, attestor)
