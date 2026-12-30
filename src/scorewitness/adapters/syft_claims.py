"""Writes a result in the form that a PySyft enclave puts into its own signed receipt.

A job in a syft enclave may leave `outputs/receipt_claims.json` with the keys subject, evalPipeline, evalDataset and
results. The enclave signs them together with the code, the approvals and its attestation. So a job can use Scorewitness
for the evaluation, and still get the receipt of the platform it runs on.
https://github.com/OpenMined/PySyft/tree/dev/packages/syft-enclave
"""

from typing import Any

from ..application.witness import Examination
from ..domain.calls import Catalogue
from ..domain.fingerprint import fingerprint
from ..domain.recipe import Recipe

_SCHEME = "canonical-json-sha256/1"


def syft_claims(seen: Examination, recipe: Recipe, catalogue: Catalogue) -> dict[str, Any]:
    """Only for an examination that found something. Raises ValueError otherwise."""
    if not seen.found or not seen.interval:
        raise ValueError("Without a result there is nothing to claim.")
    pipeline = {
        "models": [
            {
                "id": id,
                "role": "model",
                "name": catalogue[id].title,
                "scheme": "sha256",
                "digest": catalogue[id].weights,
            }
            for id in recipe.models
        ],
        "config": [
            {
                "id": "recipe",
                "kind": "url4",
                "appliesTo": list(recipe.models),
                "scheme": _SCHEME,
                "digest": fingerprint(seen.claim.recipe),
                "params": {"line": seen.claim.recipe},
            }
        ],
    }
    total = len(seen.found.results)

    def metric(name: str, value: float, unit: str, higher: bool) -> dict[str, Any]:
        return {"name": name, "value": value, "unit": unit, "higherIsBetter": higher, "n": total}

    return {
        "subject": [{"name": " + ".join(recipe.models), "digest": {"sha256": fingerprint(pipeline)}}],
        "evalPipeline": pipeline,
        "evalDataset": {
            "name": seen.claim.benchmark,
            "scheme": _SCHEME,
            "digest": seen.claim.benchmark_fingerprint,
        },
        "results": {
            "counts": {"submitted": total, "completed": total, "failed": 0},
            "metrics": [
                metric("accuracy", seen.found.score, "fraction", True),
                metric("accuracy_ci95_low", round(seen.interval.low, 4), "fraction", True),
                metric("accuracy_ci95_high", round(seen.interval.high, 4), "fraction", True),
                metric("compute_per_case", seen.found.compute_per_case, "kilotoken-billion-parameters", False),
            ],
        },
    }
