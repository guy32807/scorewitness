"""Writes the ledger from the main tape: one honest claim for each recipe, and six that are broken on purpose.

uv run python scripts/make_ledger.py
"""

import asyncio
import json
from dataclasses import asdict, replace
from pathlib import Path

from scorewitness.adapters.files import FileBenchmarks, FileCatalogue
from scorewitness.adapters.tape import Tape
from scorewitness.adapters.url4_recipes import Url4Recipes
from scorewitness.application.evaluate import evaluate
from scorewitness.domain.benchmark import Benchmark
from scorewitness.domain.calls import Answer, Call
from scorewitness.domain.claim import Claim, claim_for

DATA = Path(__file__).parents[1] / "src/scorewitness/data"


def write(name: str, title: str, claim: Claim, flaw: str | None = None, tape: str = "main") -> None:
    row = {"title": title, "flaw": flaw, "tape": tape, "claim": asdict(claim)}
    text = json.dumps(row, indent=1, ensure_ascii=False)
    (DATA / f"ledger/{name}.json").write_text(text + "\n", encoding="utf-8")


def with_more_right(claim: Claim, count: int) -> Claim:
    outcomes = claim.outcomes.replace("0", "1", count)
    return replace(claim, outcomes=outcomes, score=outcomes.count("1") / len(outcomes))


async def main() -> None:
    (DATA / "ledger").mkdir(exist_ok=True)
    catalogue, reader = FileCatalogue(DATA / "models.json"), Url4Recipes()
    benchmark = FileBenchmarks(DATA / "benchmarks").all()[0]
    tape = Tape([DATA / "tapes/main"])
    claims: dict[str, Claim] = {}
    for name, row in json.loads((DATA / "recipes.json").read_text(encoding="utf-8")).items():
        found = await evaluate(reader.read(row["recipe"]), benchmark, tape, catalogue)
        claims[name] = claim_for(row["recipe"], benchmark.id, benchmark.fingerprint, found)
        write(name, row["title"], claims[name])

    small, judged = claims["llama3.2-alone"], claims["llama3-judges"]
    write(
        "broken-rounded-up",
        "A score that was rounded up",
        replace(small, score=round(small.score + 0.06, 2)),
        "The score is six points higher than the claim's own list of results.",
    )
    write(
        "broken-better-results",
        "Results that were improved",
        with_more_right(small, 9),
        "Nine wrong results were changed to right, and the score fits them.",
    )
    write(
        "broken-hidden-cost",
        "A cost that was left out",
        replace(judged, compute_per_case=claims["llama3-alone"].compute_per_case),
        "The claim gives the cost of one model, and leaves out the two that wrote the drafts.",
    )
    last = replace(benchmark.cases[-1], expected="0")
    other = Benchmark(benchmark.id, benchmark.title, (*benchmark.cases[:-1], last))
    write(
        "broken-other-questions",
        "Another version of the questions",
        replace(small, benchmark_fingerprint=other.fingerprint),
        "One expected answer in the benchmark was changed before the run.",
    )
    changed = small.recipe.replace("in at most six short steps", "in at most five short steps")
    write(
        "broken-no-evidence",
        "Answers that nobody recorded",
        replace(small, recipe=changed),
        "The instruction differs by one word, so none of the recorded answers belong to it.",
    )

    step = reader.read(small.recipe).steps[0]
    wrong = [case for case, said in zip(benchmark.cases, small.outcomes, strict=True) if said == "0"][:4]
    lines: list[str] = []
    for case in wrong:
        call = Call(step.model, step.prompt(case.question, {}))
        real = await tape.answer(call)
        edited = Answer(f"{real.text}\n\nANSWER: {case.expected}", real.tokens_in, real.tokens_out)
        row = {"call": call.fingerprint, "text": edited.text, "in": edited.tokens_in, "out": edited.tokens_out}
        lines.append(json.dumps({**row, "answer": real.fingerprint}, ensure_ascii=False) + "\n")
    (DATA / "tapes/altered").mkdir(exist_ok=True)
    (DATA / "tapes/altered/edited.jsonl").write_text("".join(lines), encoding="utf-8")
    write(
        "broken-edited-answers",
        "Recorded answers that were edited",
        with_more_right(small, 4),
        "Four recorded answers got a new last line with the right answer.",
        tape="altered",
    )
    print(f"Wrote {len(claims)} honest claims and 6 broken ones")


if __name__ == "__main__":
    asyncio.run(main())
