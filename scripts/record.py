"""Asks real models, and keeps every answer on the main tape. What is there already isn't asked again.

    uv run python scripts/record.py single-llama3.2 vote-3      # some of the recipes in recipes.json
    uv run python scripts/record.py                             # all of them

It needs Ollama with the models of src/scorewitness/data/models.json.
"""

import asyncio
import json
import sys
from pathlib import Path

import httpx

from scorewitness.adapters.files import FileBenchmarks, FileCatalogue
from scorewitness.adapters.openai_compatible import OpenAICompatible
from scorewitness.adapters.tape import Recorder
from scorewitness.adapters.url4_recipes import Url4Recipes
from scorewitness.application.evaluate import evaluate

DATA = Path(__file__).parents[1] / "src/scorewitness/data"


async def main(names: list[str]) -> None:
    catalogue = FileCatalogue(DATA / "models.json")
    benchmark = FileBenchmarks(DATA / "benchmarks").all()[0]
    recipes: dict[str, dict[str, str]] = json.loads((DATA / "recipes.json").read_text())
    async with httpx.AsyncClient(base_url="http://localhost:11434/v1/", timeout=300) as client:
        source = Recorder(OpenAICompatible(client, catalogue.server_names), DATA / "tapes/main")
        for name in names or recipes:
            recipe = Url4Recipes().read(recipes[name]["recipe"])
            # One case at a time: a computer with one GPU gets no faster by asking for more.
            found = await evaluate(recipe, benchmark, source, catalogue, parallel=1)
            print(f"{name}: {found.score:.0%} right, {found.compute_per_case:.2f} compute a case", flush=True)


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1:]))
