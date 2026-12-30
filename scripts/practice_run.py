"""Plays both sides of a double-blind run against an enclave on this machine.

    docker compose -f deploy/compose.yaml up --build --detach --wait
    uv run python scripts/practice_run.py model.gguf http://127.0.0.1:8080 receipt.json

The questions are new in every run. They exist only in a temporary folder, which is deleted at the end, so the
commitment in the receipt is all that is left of them.
"""

import contextlib
import io
import json
import sys
from pathlib import Path
from random import SystemRandom
from tempfile import TemporaryDirectory

from make_benchmark import FAMILIES

from scorewitness.adapters.ed25519 import Ed25519Signer
from scorewitness.entrypoints.cli import main

PER_FAMILY = 12


def sealed(*arguments: str) -> str:
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = main(["sealed", *arguments])
    if code:
        sys.exit(out.getvalue() or code)
    return out.getvalue().strip()


def private_questions() -> str:
    r = SystemRandom()
    cases = [
        {"id": f"{family}-{n}", "family": family, "question": question, "expected": expected}
        for family, make in FAMILIES.items()
        for n in range(PER_FAMILY)
        for question, expected in [make(r)]
    ]
    return json.dumps({"id": "private", "title": "Private questions", "cases": cases})


def play(model: Path, enclave: str, receipt: Path, workload: str) -> None:
    with TemporaryDirectory() as name:
        folder = Path(name)
        questions = folder / "questions.json"
        questions.write_text(private_questions(), encoding="utf-8")
        weights = folder / "model.gguf"
        weights.symlink_to(model.resolve())
        files = {"evaluator": questions, "model_owner": weights}
        keys = {role: Ed25519Signer.new_key() for role in files}
        for role, key in keys.items():
            (folder / f"{role}.key").write_text(key, encoding="utf-8")
        commitments = {role: sealed("prepare", role, str(file)) for role, file in files.items()}

        terms = folder / "terms.json"
        written = sealed(
            "terms",
            *("--title", "Practice run without protected hardware", "--workload", workload),
            *("--evaluator", Ed25519Signer(keys["evaluator"]).public_key),
            *("--model-owner", Ed25519Signer(keys["model_owner"]).public_key),
            *("--benchmark", commitments["evaluator"], "--model", commitments["model_owner"]),
        )
        terms.write_text(written, encoding="utf-8")
        for role, file in files.items():
            print(f"\n{role}:")
            key = str(folder / f"{role}.key")
            options = ("--terms", str(terms), "--key", key, "--enclave", enclave, "--allow-software")
            print(sealed("join", role, str(file), *options))
        print()
        print(sealed("wait", "--terms", str(terms), "--enclave", enclave, "--receipt", str(receipt)))
    print(sealed("check", str(receipt), "--allow-software"))


if __name__ == "__main__":
    model, enclave, receipt, *workload = sys.argv[1:]
    play(Path(model), enclave, Path(receipt), workload[0] if workload else "practice")
