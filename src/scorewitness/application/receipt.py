"""Turns an examination into a receipt that anyone can check later, without us.

The content is an in-toto statement, and the envelope is DSSE. Both are open standards for signing what a build or a
test has found, so existing tools can read our receipts.
https://github.com/in-toto/attestation and https://github.com/secure-systems-lab/dsse
"""

import binascii
import json
from base64 import b64decode, b64encode
from collections.abc import Mapping
from typing import Any, cast

from ..domain.fingerprint import canonical
from .ports import SignatureChecker, Signer
from .witness import Examination

PAYLOAD_TYPE = "application/vnd.in-toto+json"
STATEMENT_TYPE = "https://in-toto.io/Statement/v1"
PREDICATE_TYPE = "https://github.com/guy32807/scorewitness/blob/main/docs/receipt.md#v1"


def signed_bytes(payload_type: str, payload: bytes) -> bytes:
    """What DSSE signs: the type and the content, each with its length. So one can't pass for the other."""
    kind = payload_type.encode()
    return b"DSSEv1 %d %s %d %s" % (len(kind), kind, len(payload), payload)


def statement(seen: Examination) -> dict[str, Any]:
    claim, found, interval = seen.claim, seen.found, seen.interval
    return {
        "_type": STATEMENT_TYPE,
        "subject": [{"name": "claim", "digest": {"sha256": claim.fingerprint}}],
        "predicateType": PREDICATE_TYPE,
        "predicate": {
            "verdict": seen.verdict.value,
            "method": seen.method.value,
            "witnessedAt": seen.at.isoformat(timespec="seconds"),
            "recipe": claim.recipe,
            "benchmark": {"id": claim.benchmark, "digest": {"sha256": claim.benchmark_fingerprint}},
            "claimed": {"score": claim.score, "computePerCase": claim.compute_per_case},
            "found": found
            and interval
            and {
                "score": found.score,
                "interval95": [round(interval.low, 4), round(interval.high, 4)],
                "cases": len(found.results),
                "computePerCase": found.compute_per_case,
                "evidence": {"sha256": found.evidence},
            },
            "findings": [
                {"problem": f.problem.value, "message": f.message, "cases": list(f.cases)} for f in seen.findings
            ],
        },
    }


def receipt(seen: Examination, signer: Signer | None) -> dict[str, Any]:
    """Without a key, the receipt is still useful, and it has no signatures. It never pretends to have one."""
    payload = canonical(statement(seen))
    signatures: list[dict[str, str]] = []
    if signer:
        signature = signer.sign(signed_bytes(PAYLOAD_TYPE, payload))
        signatures.append({"keyid": signature.key_id, "sig": b64encode(signature.value).decode()})
    return {"payloadType": PAYLOAD_TYPE, "payload": b64encode(payload).decode(), "signatures": signatures}


class InvalidReceipt(ValueError):
    """The receipt can't be trusted. The message says why."""


def open_envelope(envelope: Mapping[str, Any]) -> dict[str, Any]:
    """Reads the content without checking the signature. Raises InvalidReceipt."""
    try:
        if envelope["payloadType"] != PAYLOAD_TYPE:
            raise InvalidReceipt("The receipt holds another kind of content.")
        return cast("dict[str, Any]", json.loads(b64decode(envelope["payload"], validate=True)))
    except (KeyError, TypeError, ValueError) as e:
        if isinstance(e, InvalidReceipt):
            raise
        raise InvalidReceipt("This isn't a receipt in the DSSE format.") from None


def open_receipt(envelope: Mapping[str, Any], checker: SignatureChecker) -> dict[str, Any]:
    """Checks the signature first, and reads the content only after that. Raises InvalidReceipt."""
    try:
        kind, payload = envelope["payloadType"], b64decode(envelope["payload"], validate=True)
        signatures = [b64decode(s["sig"], validate=True) for s in envelope["signatures"]]
    except (KeyError, TypeError, ValueError, binascii.Error):
        raise InvalidReceipt("This isn't a receipt in the DSSE format.") from None
    if kind != PAYLOAD_TYPE:
        raise InvalidReceipt("The receipt holds another kind of content.")
    if not signatures:
        raise InvalidReceipt("The receipt has no signature.")
    message = signed_bytes(PAYLOAD_TYPE, payload)
    if not any(checker.accepts(message, signature) for signature in signatures):
        raise InvalidReceipt("The signature doesn't fit the content and the key.")
    content = json.loads(payload)
    if content.get("predicateType") != PREDICATE_TYPE:
        raise InvalidReceipt("The signature is right, but this is another kind of statement.")
    return cast("dict[str, Any]", content)
