"""The command line for both sides of a double-blind run.

prepare   puts a secret salt next to your benchmark or model, and prints the commitment for the terms
terms     writes the terms, which both sides read and then approve
join      checks the enclave, approves the terms, encrypts your part and sends it
wait      waits for the result and saves the receipt
check     checks a receipt, from the platform's evidence down to the score
"""

import argparse
import json
import time
from base64 import b64encode
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from secrets import token_hex
from typing import Any

import httpx

from ..adapters.attestation import AnyEvidence
from ..adapters.ed25519 import Ed25519Checkers, Ed25519Signer
from ..adapters.sealed_parts import WithSalt, benchmark_from_json, commit_to_file, new_salt
from ..adapters.sealing import seal
from ..application.sealed_receipt import (
    CheckedReceipt,
    InvalidEvidence,
    check_sealed_receipt,
    terms_from_json,
    terms_to_json,
)
from ..bootstrap import DATA
from ..domain.sealed import SALT_BYTES, Check, EnclaveKeys, InvalidTerms, ReleaseRule, Role, Terms, appraise, failed
from .errors import WrongUse, read_json


def add_parser(commands: Any) -> None:
    sealed = commands.add_parser("sealed", help="double-blind runs: a private model and private questions")
    steps = sealed.add_subparsers(dest="step", required=True)

    prepare = steps.add_parser("prepare", help="make a salt for your part, and print its commitment")
    prepare.add_argument("role", choices=[r.value for r in Role])
    prepare.add_argument("file", type=Path)

    terms = steps.add_parser("terms", help="print the terms, for both sides to read")
    terms.add_argument("--title", required=True)
    terms.add_argument("--evaluator", required=True, help="public key of the side with the questions")
    terms.add_argument("--model-owner", required=True, help="public key of the side with the model")
    terms.add_argument("--benchmark", required=True, help="commitment that prepare printed")
    terms.add_argument("--model", required=True, help="commitment that prepare printed")
    terms.add_argument("--workload", required=True, help="digest of the enclave image that both sides checked")
    terms.add_argument("--instruction", type=Path, help="file with the text that goes in front of every question")
    terms.add_argument("--min-cases", type=int, default=ReleaseRule().min_cases)
    terms.add_argument("--min-family", type=int, default=ReleaseRule().min_family)
    terms.add_argument("--no-families", action="store_true", help="let out the total only")

    join = steps.add_parser("join", help="check the enclave, approve the terms and send your part")
    join.add_argument("role", choices=[r.value for r in Role])
    join.add_argument("file", type=Path)
    join.add_argument("--terms", type=Path, required=True)
    join.add_argument("--key", type=Path, required=True, help="file with your private key, from new-key")
    join.add_argument("--enclave", required=True, help="address of the enclave")

    wait = steps.add_parser("wait", help="wait for the result")
    wait.add_argument("--terms", type=Path, required=True)
    wait.add_argument("--enclave", required=True)
    wait.add_argument("--receipt", type=Path, required=True)
    wait.add_argument("--minutes", type=float, default=60)

    check = steps.add_parser("check", help="check the receipt of a double-blind run")
    check.add_argument("receipt", type=Path)
    check.add_argument("--workload", help="digest of the enclave image that you checked yourself")

    for parser in (join, check):
        parser.add_argument(
            "--allow-software", action="store_true", help="accept an enclave without protected hardware, for practice"
        )


def run(args: argparse.Namespace) -> int:
    match args.step:
        case "prepare":
            return _prepare(Role(args.role), args.file)
        case "terms":
            return _write_terms(args)
        case "join":
            return _join(args)
        case "wait":
            return _wait(args)
        case _:
            return _check(args)


def _salt_file(file: Path) -> Path:
    return file.with_name(f"{file.name}.salt")


def _salt(file: Path) -> bytes:
    try:
        salt = _salt_file(file).read_bytes()
    except OSError:
        raise WrongUse(f"There is no salt for {file}. Run `scorewitness sealed prepare` first.") from None
    if len(salt) != SALT_BYTES:
        raise WrongUse(f"{_salt_file(file)} isn't a salt.")
    return salt


def _validate(role: Role, file: Path) -> None:
    if not file.is_file():
        raise WrongUse(f"{file} isn't a file.")
    if role is Role.EVALUATOR:
        try:
            benchmark_from_json(file.read_bytes())
        except ValueError as e:
            raise WrongUse(str(e)) from None


def _prepare(role: Role, file: Path) -> int:
    _validate(role, file)
    if not _salt_file(file).exists():
        _salt_file(file).touch(mode=0o600)
        _salt_file(file).write_bytes(new_salt())
    with file.open("rb") as content:
        print(commit_to_file(content, _salt(file)))
    return 0


def _write_terms(args: argparse.Namespace) -> int:
    instruction = args.instruction or DATA / "instruction.txt"
    try:
        terms = Terms(
            title=args.title,
            evaluator=args.evaluator,
            model_owner=args.model_owner,
            benchmark=args.benchmark,
            model=args.model,
            workload=args.workload,
            instruction=instruction.read_text(encoding="utf-8").strip(),
            release=ReleaseRule(args.min_cases, args.min_family, not args.no_families),
        )
    except InvalidTerms as e:
        raise WrongUse(str(e)) from None
    except OSError:
        raise WrongUse(f"{instruction} can't be read.") from None
    print(json.dumps(terms_to_json(terms), indent=1))
    return 0


def _terms(path: Path) -> Terms:
    try:
        return terms_from_json(read_json(path))
    except InvalidTerms as e:
        raise WrongUse(str(e)) from None


def _show(checks: tuple[Check, ...]) -> None:
    for check in checks:
        print(f"{'ok    ' if check.passed else 'FAILED'}  {check.name:<10} {check.message}")


def _ask(client: httpx.Client, method: str, path: str, **more: Any) -> Any:
    try:
        reply = client.request(method, path, **more)
        body = reply.json()
    except (httpx.HTTPError, ValueError) as e:
        raise WrongUse(f"The enclave can't be reached: {type(e).__name__}.") from None
    if not reply.is_success:
        raise WrongUse(f"The enclave refused: {body.get('detail', reply.status_code)}")
    return body


def _checked_keys(client: httpx.Client, terms: Terms, allow_software: bool) -> EnclaveKeys | None:
    """The most important step: nothing private leaves this computer before every check has passed."""
    nonce = token_hex(32)
    said = _ask(client, "GET", "/v1/evidence", params={"nonce": nonce})
    keys = EnclaveKeys(said["sealing"], said["signing"])
    try:
        evidence = AnyEvidence().read(said["evidence"], datetime.now(UTC))
    except InvalidEvidence as e:
        _show((Check("evidence", False, str(e)),))
        return None
    checks = appraise(evidence, binding=keys.binding(nonce), workload=terms.workload, allow_software=allow_software)
    _show(checks)
    return None if failed(checks) else keys


def _join(args: argparse.Namespace) -> int:
    role, file, terms = Role(args.role), args.file, _terms(args.terms)
    _validate(role, file)
    salt = _salt(file)
    with file.open("rb") as content:
        if commit_to_file(content, salt) != terms.commitment_of(role):
            raise WrongUse("The terms name another file than this one.")
    signer = Ed25519Signer(args.key.read_text().strip())
    if signer.public_key != terms.key_of(role):
        raise WrongUse(f"This isn't the key that the terms name for the {role.value}.")

    with httpx.Client(base_url=args.enclave, timeout=httpx.Timeout(60, write=600)) as client:
        keys = _checked_keys(client, terms, args.allow_software)
        if not keys:
            print("Nothing was sent.")
            return 1
        signature = b64encode(signer.sign(terms.approval).value).decode()
        proposal = {"terms": terms_to_json(terms), "role": role.value, "signature": signature}
        id = _ask(client, "POST", "/v1/runs", json=proposal)["id"]

        def sealed() -> Iterator[bytes]:
            with file.open("rb") as content:
                yield from seal(WithSalt(salt, content), keys.sealing, terms.sealing_context(role))

        state = _ask(client, "PUT", f"/v1/runs/{id}/parts/{role.value}", content=sealed())
    waits = ", ".join(state["waits_for"])
    print(f"Approved, and your part was sent. Run {id[:12]} " + (f"waits for: {waits}." if waits else "can start."))
    return 0


def _wait(args: argparse.Namespace) -> int:
    id, end = _terms(args.terms).fingerprint, time.monotonic() + args.minutes * 60
    with httpx.Client(base_url=args.enclave, timeout=30) as client:
        while (said := _ask(client, "GET", f"/v1/runs/{id}"))["state"] not in ("done", "failed"):
            if time.monotonic() > end:
                print(f"Still {said['state']}. " + ", ".join(said["waits_for"]))
                return 3
            time.sleep(1)
    if said["state"] == "failed":
        print(f"The run failed: {said['problem'].replace('_', ' ')}.")
        return 1
    args.receipt.write_text(json.dumps(said["receipt"], indent=1) + "\n", encoding="utf-8")
    print(f"Done. The receipt is in {args.receipt}. Check it with: scorewitness sealed check {args.receipt}")
    return 0


def _check(args: argparse.Namespace) -> int:
    envelope = read_json(args.receipt)
    found = check_sealed_receipt(
        envelope, AnyEvidence(), Ed25519Checkers(), workload=args.workload, allow_software=args.allow_software
    )
    _show(found.checks)
    if not found.trusted:
        print("Don't rely on this receipt.")
        return 1
    _print_result(found)
    return 0


def _print_result(found: CheckedReceipt) -> None:
    result = found.content["predicate"]["released"]
    print(f"{found.content['predicate']['terms']['title']}: {result['correct']} of {result['cases']} right")
    print(f"{result['score']:.1%} (95% interval {result['low']:.0%} to {result['high']:.0%})")
    for family in result["families"]:
        print(f"  {family['name']:<12} {family['correct']} of {family['cases']}")
    if result["withheld"]:
        print(f"  {result['withheld']} families are too small to show")
