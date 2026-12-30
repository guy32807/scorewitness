"""The receipt of a double-blind run. It carries its own evidence, so nobody has to trust a published key."""

from base64 import b64decode, b64encode
from collections.abc import Mapping
from dataclasses import asdict, dataclass
from datetime import datetime
from typing import Any, Protocol, cast

from ..domain.fingerprint import canonical
from ..domain.sealed import Check, EnclaveKeys, Evidence, InvalidTerms, ReleaseRule, Role, Terms, appraise
from .ports import Signer
from .receipt import PAYLOAD_TYPE, STATEMENT_TYPE, InvalidReceipt, open_envelope, signed_bytes
from .sealed_run import Checkers, Finished

SEALED_TYPE = "https://github.com/guy32807/scorewitness/blob/main/docs/sealed-receipt.md#v1"


class InvalidEvidence(Exception):
    """The evidence isn't signed by the platform, or wasn't valid at that time."""


class EvidenceReader(Protocol):
    def read(self, evidence: str, at: datetime) -> Evidence:
        """Raises InvalidEvidence."""
        ...


def terms_to_json(terms: Terms) -> dict[str, Any]:
    return asdict(terms)


def terms_from_json(value: Any) -> Terms:
    """Raises InvalidTerms."""
    try:
        fields: dict[str, Any] = dict(value)
        terms = Terms(release=ReleaseRule(**fields.pop("release")), **fields)
    except (TypeError, KeyError, ValueError) as e:
        if isinstance(e, InvalidTerms):
            raise
        raise InvalidTerms("These aren't terms for a double-blind run.") from None
    texts = [v for k, v in asdict(terms).items() if k != "release"]
    rule = terms.release
    if not all(type(t) is str and len(t) <= 4000 for t in texts):
        raise InvalidTerms("Every field of the terms is a text with at most 4,000 characters.")
    if type(rule.min_cases) is not int or type(rule.min_family) is not int or type(rule.families) is not bool:
        raise InvalidTerms("The release rule has two whole numbers and a yes or no.")
    return terms


def write_sealed_receipt(run: Finished, signer: Signer) -> dict[str, Any]:
    content = {
        "_type": STATEMENT_TYPE,
        "subject": [
            {"name": "model", "digest": {"saltedSha256": run.terms.model}},
            {"name": "benchmark", "digest": {"saltedSha256": run.terms.benchmark}},
        ],
        "predicateType": SEALED_TYPE,
        "predicate": {
            "terms": terms_to_json(run.terms),
            "approvals": {role.value: b64encode(signature).decode() for role, signature in run.approvals.items()},
            "released": asdict(run.released),
            "execution": {
                "startedAt": run.started.isoformat(timespec="seconds"),
                "finishedAt": run.finished.isoformat(timespec="seconds"),
                "keys": asdict(run.keys),
                "nonce": run.nonce,
                "evidence": run.evidence,
            },
        },
    }
    payload = canonical(content)
    signature = signer.sign(signed_bytes(PAYLOAD_TYPE, payload))
    return {
        "payloadType": PAYLOAD_TYPE,
        "payload": b64encode(payload).decode(),
        "signatures": [{"keyid": signature.key_id, "sig": b64encode(signature.value).decode()}],
    }


@dataclass(frozen=True, slots=True)
class CheckedReceipt:
    content: dict[str, Any]
    checks: tuple[Check, ...]

    @property
    def workload(self) -> str:
        return self.content["predicate"]["terms"]["workload"]

    @property
    def trusted(self) -> bool:
        return all(check.passed for check in self.checks)


def check_sealed_receipt(
    envelope: Mapping[str, Any],
    reader: EvidenceReader,
    checkers: Checkers,
    *,
    workload: str | None = None,
    allow_software: bool = False,
) -> CheckedReceipt:
    """Follows the chain: the platform vouches for the enclave, the enclave for its key, and the key for the result.

    `workload` is the digest of the code that you have checked yourself. Without it, you rely on the digest that both
    sides approved. Raises InvalidReceipt when the receipt can't be read at all.
    """
    statement = open_envelope(envelope)
    if statement.get("predicateType") != SEALED_TYPE:
        raise InvalidReceipt("This isn't the receipt of a double-blind run.")
    try:
        predicate = cast("dict[str, Any]", statement["predicate"])
        terms = terms_from_json(predicate["terms"])
        execution = cast("dict[str, Any]", predicate["execution"])
        keys = EnclaveKeys(**execution["keys"])
        finished = datetime.fromisoformat(execution["finishedAt"])
        approvals = {role: b64decode(predicate["approvals"][role.value]) for role in Role}
        message = signed_bytes(PAYLOAD_TYPE, b64decode(envelope["payload"]))
        signatures = [b64decode(s["sig"]) for s in envelope["signatures"]]
        nonce, raw_evidence = str(execution["nonce"]), str(execution["evidence"])
        signed = any(checkers.for_key(keys.signing).accepts(message, s) for s in signatures)
        approved = [checkers.for_key(terms.key_of(role)).accepts(terms.approval, s) for role, s in approvals.items()]
    except (KeyError, TypeError, ValueError) as e:
        raise InvalidReceipt(f"The receipt is incomplete: {e}") from None

    checks = [
        Check("signature", signed, "The enclave's key signed this." if signed else "The signature doesn't fit."),
        Check(
            "approvals", all(approved), "Both sides approved these terms." if all(approved) else "One didn't approve."
        ),
    ]
    try:
        evidence = reader.read(raw_evidence, finished)
    except InvalidEvidence as e:
        checks.append(Check("evidence", False, str(e)))
    else:
        expected = workload or terms.workload
        checks += appraise(evidence, binding=keys.binding(nonce), workload=expected, allow_software=allow_software)
        if workload and workload != terms.workload:
            checks.append(Check("terms", False, "The two sides agreed to other code than the code you expect."))
    return CheckedReceipt(statement, tuple(checks))
