"""The command line. It shares the core with the server, and it can also ask real models, which the server never does.

Exit codes: 0 confirmed or done, 1 contradicted or invalid, 2 wrong use, 3 not checkable.
"""

import argparse
import asyncio
import json
import sys
from collections.abc import Callable, Sequence
from dataclasses import asdict
from pathlib import Path
from typing import cast

import httpx

from ..adapters.ed25519 import Ed25519Checker, Ed25519Signer, InvalidKey
from ..adapters.files import claim_from_json
from ..adapters.openai_compatible import OpenAICompatible
from ..adapters.syft_claims import syft_claims
from ..application.evaluate import IncompleteEvidence
from ..application.ports import Entry, SourceUnavailable
from ..application.receipt import InvalidReceipt, open_receipt, receipt
from ..application.witness import Examination
from ..bootstrap import Services, Settings, build
from ..domain.claim import Method, Verdict
from ..domain.evaluation import CaseResult
from ..domain.recipe import InvalidRecipe
from . import sealed_cli
from .errors import WrongUse, read_json

EXIT = {Verdict.CONFIRMED: 0, Verdict.CONTRADICTED: 1, Verdict.NOT_CHECKABLE: 3}


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="scorewitness", description="Replays a claimed benchmark score.")
    commands = parser.add_subparsers(dest="command", required=True)

    commands.add_parser("board", help="replay all claims in the ledger, and rank the confirmed ones")

    evaluate = commands.add_parser("evaluate", help="run a recipe on the recorded answers, and print a claim")
    evaluate.add_argument("recipe", help="one line of url4")

    verify = commands.add_parser("verify", help="check a claim")
    verify.add_argument("claim", help="a name in the ledger, or a file with a claim")
    verify.add_argument("--fresh", action="store_true", help="ask the models again instead of replaying")
    verify.add_argument("--server", default="http://localhost:11434/v1/", help="model server for --fresh")
    verify.add_argument("--receipt", type=Path, help="write the receipt to this file")
    verify.add_argument("--syft-claims", type=Path, help="write the result for the receipt of a PySyft enclave")

    check = commands.add_parser("check", help="check the signature of a receipt, and print what it says")
    check.add_argument("receipt", type=Path)
    check.add_argument("--key", required=True, help="the public key as base64")

    sealed_cli.add_parser(commands)
    commands.add_parser("new-key", help="make a key for signing, and print both halves")
    commands.add_parser("openapi", help="print the description of the HTTP API")
    return parser


def _entry(services: Services, name: str) -> Entry:
    if entry := services.by_id.get(name):
        return entry
    path = Path(name)
    if not path.exists():
        raise WrongUse(f"{name!r} is neither a file nor one of: {', '.join(services.by_id)}")
    value = read_json(path)
    try:
        return Entry(path.stem, path.stem, claim_from_json(value.get("claim", value)))
    except (ValueError, AttributeError) as e:
        raise WrongUse(str(e)) from None


async def _board(services: Services) -> int:
    print(f"{'rank':>4}  {'score':>6}  {'95% interval':<14}  {'compute':>7}  claim")
    for row in await services.board():
        found, interval = row.seen.found, row.seen.interval
        if row.rank and found and interval:
            span = f"{interval.low:.0%} to {interval.high:.0%}"
            tie = " (could be tied with the first)" if row.tied_with_best and row.rank > 1 else ""
            star = " *" if row.on_frontier else ""
            numbers = f"{found.score:>6.1%}  {span:<14}  {found.compute_per_case:>7.2f}"
            print(f"{row.rank:>4}  {numbers}  {row.entry.id}{star}{tie}")
        else:
            print(f"{'-':>4}  {'':>6}  {row.seen.verdict.value:<14}  {'':>7}  {row.entry.id}")
    print("* nothing else is both as good and as cheap")
    return 0


async def _evaluate(services: Services, recipe: str) -> int:
    benchmark = services.benchmarks.all()[0]
    claim, _ = await services.witness.claim(recipe, benchmark.id, services.tapes.get("main"))
    print(json.dumps(asdict(claim), indent=1, ensure_ascii=False))
    return 0


def _progress(total: int) -> Callable[[CaseResult], None]:
    done = right = 0

    def show(result: CaseResult) -> None:
        nonlocal done, right
        done, right = done + 1, right + result.correct
        print(f"\r{done} of {total} asked, {right} right", end="", file=sys.stderr, flush=True)

    return show


async def _verify(services: Services, args: argparse.Namespace) -> int:
    entry = _entry(services, args.claim)
    if args.fresh:
        benchmark = services.benchmarks.get(entry.claim.benchmark)
        progress = _progress(len(benchmark.cases) if benchmark else 0)
        async with httpx.AsyncClient(base_url=args.server, timeout=300) as client:
            source = OpenAICompatible(client, services.catalogue.server_names)
            seen = await services.witness.examine(entry.claim, source, Method.FRESH, progress)
        print(file=sys.stderr)
    else:
        seen = await services.replay(entry)
    _print(seen)
    if args.receipt:
        path = cast("Path", args.receipt)
        path.write_text(json.dumps(receipt(seen, services.signer), indent=1) + "\n", encoding="utf-8")
        print(f"receipt     {path}" + ("" if services.signer else " (unsigned: SCOREWITNESS_SIGNING_KEY isn't set)"))
    if args.syft_claims and seen.found:
        claims = syft_claims(seen, services.recipes.read(seen.claim.recipe), services.catalogue)
        args.syft_claims.write_text(json.dumps(claims, indent=1) + "\n", encoding="utf-8")
    return EXIT[seen.verdict]


def _print(seen: Examination) -> None:
    print(f"verdict     {seen.verdict.value.replace('_', ' ')} ({seen.method.value})")
    print(f"claimed     {seen.claim.score:.1%}, compute {seen.claim.compute_per_case:.2f} a case")
    if seen.found and seen.interval:
        span = f"95% interval {seen.interval.low:.0%} to {seen.interval.high:.0%}"
        print(f"found       {seen.found.score:.1%} ({span}), compute {seen.found.compute_per_case:.2f} a case")
    for finding in seen.findings:
        shown = ", ".join(finding.cases[:5]) + (" …" if len(finding.cases) > 5 else "")
        print(f"finding     {finding.message}" + (f" Cases: {shown}" if shown else ""))


def _check(args: argparse.Namespace) -> int:
    try:
        content = open_receipt(read_json(args.receipt), Ed25519Checker(args.key))
    except InvalidReceipt as e:
        print(f"invalid: {e}")
        return 1
    print("The signature is right. The receipt says:")
    print(json.dumps(content["predicate"], indent=1, ensure_ascii=False))
    return 0


def _new_key() -> int:
    private = Ed25519Signer.new_key()
    print(f"private (keep it secret, as SCOREWITNESS_SIGNING_KEY)  {private}")
    print(f"public                                                 {Ed25519Signer(private).public_key}")
    return 0


def _openapi(services: Services) -> int:
    from .http.app import openapi  # only this command needs the web framework

    print(openapi(services), end="")
    return 0


def _run(args: argparse.Namespace) -> int:
    match args.command:
        case "check":
            return _check(args)
        case "sealed":
            return sealed_cli.run(args)
        case "new-key":
            return _new_key()
        case "board":
            return asyncio.run(_board(build(Settings())))
        case "evaluate":
            return asyncio.run(_evaluate(build(Settings()), args.recipe))
        case "verify":
            return asyncio.run(_verify(build(Settings()), args))
        case _:
            return _openapi(build(Settings()))


def main(argv: Sequence[str] | None = None) -> int:
    try:
        return _run(_parser().parse_args(argv))
    except (WrongUse, InvalidKey) as e:
        code, message = 2, str(e)
    except (InvalidRecipe, SourceUnavailable) as e:
        code, message = 3, str(e)
    except InvalidReceipt as e:
        code, message = 1, str(e)
    except IncompleteEvidence as e:
        code, message = 3, f"answers aren't recorded for {len(e.missing) + len(e.altered)} cases"
    print(f"scorewitness: {message}", file=sys.stderr)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
