"""Three ways to forge a receipt, each better than the one before. They show what each check is good for."""

import json
from base64 import b64decode, b64encode
from collections.abc import Mapping
from enum import StrEnum
from typing import Any

from ..domain.fingerprint import canonical
from ..domain.sealed import EnclaveKeys
from .ports import Signer
from .receipt import PAYLOAD_TYPE, signed_bytes
from .sealed_run import Attestor


class Forgery(StrEnum):
    SCORE = "score"
    """Change the score, and leave the signature as it is."""
    KEY = "key"
    """Change the score, name an own key as the enclave's, and sign with it."""
    EVIDENCE = "evidence"
    """All of that, and write new evidence for the own key. Only hardware can stop this one."""


async def forge(
    envelope: Mapping[str, Any], how: Forgery, signer: Signer, public_key: str, attestor: Attestor
) -> dict[str, Any]:
    statement = json.loads(b64decode(envelope["payload"]))
    released, execution = statement["predicate"]["released"], statement["predicate"]["execution"]
    released |= {"correct": released["cases"], "score": 1.0, "low": 0.95, "high": 1.0}
    released["families"] = [f | {"correct": f["cases"]} for f in released["families"]]
    if how is not Forgery.SCORE:
        execution["keys"]["signing"] = public_key
    if how is Forgery.EVIDENCE:
        binding = EnclaveKeys(**execution["keys"]).binding(execution["nonce"])
        execution["evidence"] = await attestor.evidence(binding)
    payload = canonical(statement)
    forged = dict(envelope) | {"payload": b64encode(payload).decode()}
    if how is not Forgery.SCORE:
        signature = signer.sign(signed_bytes(PAYLOAD_TYPE, payload))
        forged["signatures"] = [{"keyid": signature.key_id, "sig": b64encode(signature.value).decode()}]
    return forged
